"""Ordinary commit takes Git's whole-second stat shortcut, including its blind spot.

Run from tools/env with optional locks off. Restore .git on the *same* worktree
between Git and den: inode, ctime and mtime, raw index bytes and both reflogs
are comparable. Only den's commit receives the first-read census. The large
cases are one staged edit, 12,000 paths, 5,000 commits and the original pack.
"""
import argparse
from pathlib import Path
import os
import re
import runpy
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
fixture = runpy.run_path(str(ROOT / 'tools/commit-head-test.py'))
git = fixture['git']
entries = runpy.run_path(str(ROOT / 'tools/index-proof.py'))['entries']
GIT = os.environ['DEN_GIT']
NS = 1_000_000_000


def date(path, t):
    os.utime(path, ns=(t, t))
    assert path.stat().st_mtime_ns == t


def command(repo, tool, args, library=None):
    env = os.environ.copy()
    log = repo.parent / 'read-log'
    with log.open('wb') as stream:
        if library:
            env['DYLD_INSERT_LIBRARIES' if sys.platform == 'darwin' else 'LD_PRELOAD'] = str(library)
            env.update(DEN_READ_FD=str(stream.fileno()), DEN_READ_WORK='1')
        p = subprocess.run([tool, *args], cwd=repo, capture_output=True, env=env,
                           pass_fds=(stream.fileno(),) if library else ())
    lines = log.read_text().splitlines()
    if library:
        assert lines and lines.pop(0) == 'loaded'
    return (p.returncode, p.stdout, p.stderr), sorted(lines)


def compare(repo, den, library, *, staged=True, quiet=True, unknown=False, statuses=False, probe=None):
    save = repo.parent / 'save'
    shutil.copytree(repo / '.git', save)
    variants = []
    for tool in [GIT, den] + ([probe] if probe else []):
        if tool != GIT:
            shutil.rmtree(repo / '.git')
            if probe and tool == den:
                shutil.copytree(save, repo / '.git')
            else:
                save.rename(repo / '.git')
        gitdir = repo / '.git'
        status = ['status', '--porcelain']
        before = command(repo, tool, status)[0] if statuses else None
        if unknown and tool != GIT:
            original = (gitdir / 'index').read_bytes()
            (gitdir / 'observe-missing-time').touch()
        argv = ['commit'] + (['-q'] if quiet else []) + ['-m', 'ratio']
        if tool == probe:
            # The client dispatches the same quiet command and reports only
            # its counter. Keep the unmodified CLI comparison independent.
            assert quiet and not statuses and staged
            argv.insert(0, 'refresh-count')
        result, reads = command(repo, tool, argv, library if tool != GIT else None)
        if tool == probe:
            count = re.fullmatch(rb'refresh-records ([0-9]+)\n', result[1])
            assert count, result
            kept = int(count[1])
            result = result[0], b'', result[2]
        if unknown and tool != GIT:
            assert reads.count('unknown') == 1 and (gitdir / 'held-by-census').read_bytes() == original
            reads.remove('unknown')
        after = command(repo, tool, status)[0] if statuses else None
        state = {name: (gitdir / name).read_bytes() for name in
                 ['HEAD', 'refs/heads/main', 'index', 'COMMIT_EDITMSG', 'logs/HEAD', 'logs/refs/heads/main']}
        state.update(result=result, before=before, after=after, commit=git(repo, 'cat-file', 'commit', 'HEAD'),
                     locks=sorted(str(p) for p in gitdir.rglob('*.lock')))
        if tool == den:
            actual_reads = reads
        variants.append(state)
    expected, actual = variants[:2]
    assert expected['result'][0] == (0 if staged else 1) and not expected['locks']
    differences = [k for k in expected if expected[k] != actual[k]]
    if probe:
        assert actual_reads == reads and actual == variants[2], 'counted command differs from den'
        return expected, differences, actual_reads, kept
    return expected, differences, actual_reads


def small(root, staged, hidden):
    # A genuine in-place edit with the old mtime. Retry only if setup crossed
    # the ctime second; never retry a verdict. b is always older than a.
    repo = root / 'work'
    for attempt in range(5):
        if repo.exists():
            shutil.rmtree(repo)
        if attempt:
            time.sleep(1.01 - time.time_ns() % NS / NS)
        git(root, 'init', '-q', '-b', 'main', repo)
        t = (time.time_ns() // NS - 10) * NS + NS // 4
        a, b, idx = repo / 'a', repo / 'b', repo / '.git/index'
        a.write_bytes(b'abcd\n')
        b.write_bytes(b'base\n')
        date(a, t)
        date(b, t - 2*NS)
        git(repo, 'add', '.')
        git(repo, 'commit', '-q', '-m', 'start')
        if staged:
            b.write_bytes(b'staged\n')
            date(b, t - 2*NS)
            git(repo, 'add', 'b')
        if hidden:
            a.write_bytes(b'dcba\n')
            date(a, t)
        words = entries(idx.read_bytes())[0]['words']
        st = a.stat()
        if words[0] == st.st_ctime_ns // NS:
            assert st.st_ino & 0xffffffff == words[5] and words[9] == st.st_size
            assert words[2]*NS + words[3] == t
            date(idx, t + 4*NS)
            return repo, t
    raise AssertionError('could not keep ctime and inode in the same second')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), required=True)
    p.add_argument('--den', type=Path)
    p.add_argument('--library', type=Path)
    p.add_argument('--refresh-only', action='store_true',
                   help='run the refresh count cases and their body and state checks')
    args = p.parse_args()
    den = (args.den or ROOT / 'target' / args.tier / 'den').resolve()
    client = den.with_name('commit-client')
    out = ROOT / 'target/runs' / ('commit-stat-' + args.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    library = (args.library or out / 'reads.so').resolve()
    if not args.library:
        flags = ['-dynamiclib'] if sys.platform == 'darwin' else ['-shared', '-fPIC', '-ldl']
        subprocess.run(['cc', '-O2', ROOT / 'tools/commit-reads.c', *flags, '-o', library], check=True)
    failures = 0

    def row(name, differences, reads, want):
        nonlocal failures
        ok = not differences and reads == want
        print('PASS' if ok else 'FAIL', 'commit-stat-' + name,
              f'bodies={len(reads)} expected={len(want)} differences={differences}', flush=True)
        failures += int(not ok)

    def retention(name, kept, want):
        nonlocal failures
        ok = kept == want
        print('PASS' if ok else 'FAIL', 'commit-refresh-kept-' + name,
              f'records={kept} expected={want}', flush=True)
        failures += int(not ok)

    def case(name, staged=True, hidden=False):
        folder = out / name
        folder.mkdir()
        return small(folder, staged, hidden)

    repo, _ = case('unknown')
    _, diff, reads, kept = compare(repo, den, library, unknown=True, probe=client)
    retention('unknown', kept, 2)
    row('unknown', diff, reads, ['a', 'b'])
    if not args.refresh_only:
        repo, _ = case('summary')
        _, diff, reads = compare(repo, den, library, quiet=False)
        row('summary', diff, reads, [])
        repo, t = case('refresh')
        date(repo / 'a', t + NS)
        oracle, diff, reads = compare(repo, den, library)
        assert entries(oracle['index'])[0]['words'][2] == t // NS + 1
        row('refresh', diff, reads, ['a'])
        for name, staged, racy in [('blind', False, False), ('racy', False, True), ('racy-staged', True, True)]:
            repo, t = case(name, staged, True)
            if racy:
                date(repo / '.git/index', t + NS // 2)
            oracle, diff, reads = compare(repo, den, library, staged=staged, statuses=True)
            dirty = b' M a\n' if racy else b''
            assert oracle['before'] == (0, dirty + (b'M  b\n' if staged else b''), b'')
            assert oracle['after'] == (0, dirty, b'')
            if staged:
                # Otherwise writing a newer index would make this edit disappear.
                assert entries(oracle['index'])[0]['words'][9] == 0
            else:
                assert (b'modified:   a' in oracle['result'][1]) == racy
            row(name, diff, reads, ['a'] * (1 if staged else 2) if racy else [])
            if not racy:
                date(repo / 'a', t + 2*NS)
                oracle, diff, reads = compare(repo, den, library, staged=False, statuses=True)
                assert oracle['before'] == oracle['after'] == (0, b' M a\n', b'')
                assert b'modified:   a' in oracle['result'][1]
                row('visible', diff, reads, ['a', 'a'])
    # A stat-clean nested attributes file still has to be checked, even
    # though refresh has no use for the file record itself.
    repo, t = case('nested-attributes')
    attrs = repo / 'nested/.gitattributes'
    attrs.parent.mkdir()
    attrs.write_bytes(b'[attr]custom text\n')
    date(attrs, t)
    git(repo, 'add', 'nested/.gitattributes')
    idx = repo / '.git/index'
    date(idx, t + 4*NS)
    before = idx.read_bytes(), git(repo, 'rev-parse', 'HEAD')
    result, _ = command(repo, den, ['commit', '-q', '-m', 'ratio'])
    after = idx.read_bytes(), git(repo, 'rev-parse', 'HEAD')
    ok = (result == (2, b'', b'den: not yet implemented: worktree attributes: macro definition\n')
          and before == after and not (repo / '.git/index.lock').exists())
    print('PASS' if ok else 'FAIL', 'commit-stat-nested-attributes', result, flush=True)
    failures += int(not ok)

    repo = fixture['staged'](out)
    first = 'd000/s0/f00000.txt'
    paths = git(repo, 'ls-files').decode().splitlines()
    assert len(paths) == 12000 and first == paths[0]
    t = (max((repo / f).stat().st_mtime_ns for f in paths) // NS + 2)*NS + NS // 4
    date(repo / first, t)
    git(repo, 'add', first)
    idx = repo / '.git/index'
    initial = out / 'initial'
    shutil.copytree(repo / '.git', initial)
    for name, written, want in [('warm', t + 2*NS, []), ('one-racy', t + NS//2, [first]), ('all-racy', NS, paths)]:
        shutil.rmtree(repo / '.git')
        shutil.copytree(initial, repo / '.git')
        date(idx, written)
        racy = [e['name'].decode() for e in entries(idx.read_bytes()) if e['words'][2] >= written // NS]
        assert racy == want, (name, len(racy))
        _, diff, reads, kept = compare(repo, den, library, probe=client)
        row(name, diff, reads, want)
        retention(name, kept, len(want))
    return int(failures != 0)


if __name__ == '__main__':
    raise SystemExit(main())
