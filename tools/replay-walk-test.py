#!/usr/bin/env python3
"""A clean aligned replay takes one stat pass, never a second full walk.

Only a separately compiled test copy has counters or interruption points.
The real commands and the pinned Git work on independent, stat-warmed copies.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {'merge': ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side'],
            'pick': ['cherry-pick', 'side'], 'revert': ['revert', '--no-edit', 'HEAD']}
GUARDS = ('racy', 'nanoseconds', 'attributes', 'obstruction', 'staged', 'untracked-add')


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)
    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])
    enter('worktree/scan.lu', 'walk_submodules_observed', '    eprint("VISIT full")\n')
    enter('worktree/scan.lu', 'refresh_positions', '    eprint("VISIT indexed")\n')
    enter('worktree/scan.lu', 'scan_replay_commit_at', '    eprint("VISIT commit")\n')
    enter('worktree/scan.lu', 'scan_index_held', '    eprint("VISIT scan")\n')
    # After the write of AUTO_MERGE and before any worktree installation.
    f = src / 'refcmd/pick.lu'
    s = f.read_text()
    a = s.index('    replay_write(ctx, "AUTO_MERGE",')
    b = s.index('\n    }\n', a) + len('\n    }\n')
    f.write_text(s[:b] + '''    let late = env_get("DEN_VISIT_TEST") else ""
    if late == "late-file" { fs_rename("pending", "d0/a")? }
    if late == "late-directory" {
        fs_rename("d0", "saved")?
        fs_rename("pending", "d0")?
    }
    if late == "late-policy" { fs_rename("pending", "d0/.gitattributes")? }
    if late == "late-info" { fs_rename("pending", "{ctx.repo.gitdir}/info/attributes")? }
''' + s[b:])
    enter('commit/command.lu', 'dispatch', '''    if (env_get("DEN_VISIT_TEST") else "") == "late-index" {
        fs_rename("pending", ".git/index")?
    }
''')


def rows(git, den, root):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    seed = root / 'seed'
    seed.mkdir()

    def run(repo, *args):
        return subprocess.run([git, *args], cwd=repo, capture_output=True, check=True, timeout=60).stdout

    run(seed, 'init', '-q', '--template=', '-b', 'main')
    run(seed, 'config', 'index.version', '2')
    paths = ['d0/a', 'd1/b'] + [f'd{i % 8}/s{i % 3}/f{i}' for i in range(46)]
    for path in paths:
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(f'{path} original\n')
    run(seed, 'add', '.'); run(seed, 'commit', '-qm', 'base')
    run(seed, 'checkout', '-qb', 'side'); (seed / 'd0/a').write_text('incoming\n')
    run(seed, 'commit', '-qam', 'side')
    run(seed, 'checkout', '-qb', 'add-path', 'side^')
    (seed / 'blocked').write_text('incoming addition\n')
    run(seed, 'add', 'blocked'); run(seed, 'commit', '-qm', 'add')
    run(seed, 'checkout', '-q', 'main'); (seed / 'd1/b').write_text('local\n')
    run(seed, 'commit', '-qam', 'local')
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'
    failed = []
    names = [*COMMANDS, *GUARDS, 'late-file', 'late-directory', 'late-policy', 'late-index']
    names.append('late-info')
    for name in names:
        args = COMMANDS.get(name, COMMANDS['pick'])
        repo = root / name

        def prepare():
            shutil.copytree(seed, repo)
            for path in paths:
                os.utime(repo / path, (1600000000, 1600000000))
            run(repo, 'update-index', '--refresh'); run(repo, 'write-tree')
            assert run(repo, 'diff-index', '--cached', '--name-only', 'HEAD') == b''

        if name in COMMANDS:
            prepare()
            expected = oracle['capture']([git, *args], repo, index_proof=True)
            assert expected['status'] == 0, expected['stderr']
            shutil.rmtree(repo)
        prepare()
        index = repo / '.git/index'
        old = run(repo, 'rev-parse', 'HEAD')
        if name == 'racy':
            os.utime(index, (1600000000, 1600000000))
        if name == 'nanoseconds':
            data = bytearray(index.read_bytes())
            data[19] ^= 1
            data[-20:] = hashlib.sha1(data[:-20]).digest()
            index.write_bytes(data)
        if name == 'attributes':
            (repo / 'd7/.gitattributes').write_bytes(b'*.txt -text\n')
        if name == 'staged':
            (repo / 'd1/b').write_bytes(b'staged\n')
            os.utime(repo / 'd1/b', (1600000000, 1600000000))
            run(repo, 'add', 'd1/b'); run(repo, 'write-tree')
        if name == 'untracked-add':
            (repo / 'blocked').write_bytes(b'keep me\n')
            args = ['cherry-pick', 'add-path']
        if name in ('obstruction', 'late-directory'):
            (repo / 'other').mkdir()
            (repo / 'other/a').write_bytes(b'keep me\n')
            if name == 'obstruction':
                (repo / 'd0').rename(repo / 'saved')
                (repo / 'd0').symlink_to('other')
            else:
                (repo / 'pending').symlink_to('other')
        if name == 'late-file':
            (repo / 'pending').write_bytes(b'keep me\n')
        if name == 'late-info':
            (repo / '.git/info').mkdir(exist_ok=True)
        if name in ('late-policy', 'late-info'):
            (repo / 'pending').write_bytes(b'# new policy\n' if name == 'late-info' else b'[attr]bad text\n')
        if name == 'late-index':
            (repo / 'pending').write_bytes(index.read_bytes())
        os.environ['DEN_VISIT_TEST'] = name
        actual = oracle['capture']([den, *args], repo, index_proof=True)
        marks = []
        err = bytearray()
        for line in bytes.fromhex(actual['stderr']).splitlines(keepends=True):
            if line.startswith(b'VISIT '):
                marks.append(line[6:].strip().decode())
            else:
                err.extend(line)
        actual['stderr'] = err.hex()
        ok = not (repo / '.git/index.lock').exists()
        if name in COMMANDS:
            ok &= oracle['equivalent'](expected, actual, 'index-stat-proven') and marks == ['indexed']
        elif name == 'late-index':
            ok &= 'commit' in marks and run(repo, 'rev-parse', 'HEAD') == old
        else:
            ok &= 'full' in marks
            if name in ('obstruction', 'late-directory'):
                ok &= (repo / 'other/a').read_bytes() == b'keep me\n'
            if name == 'late-file':
                ok &= (repo / 'd0/a').read_bytes() == b'keep me\n'
            if name == 'late-policy':
                ok &= 'scan' in marks and (repo / 'd0/a').read_bytes() == b'd0/a original\n'
            if name == 'late-info':
                ok &= 'scan' in marks
            if name == 'untracked-add':
                ok &= (repo / 'blocked').read_bytes() == b'keep me\n'
            if name not in ('racy', 'nanoseconds', 'attributes', 'late-info'):
                ok &= actual['status'] != 0 and run(repo, 'rev-parse', 'HEAD') == old
            else:
                ok &= actual['status'] == 0 and (repo / 'd0/a').read_bytes() == b'incoming\n'
        if not ok:
            failed.append(name)
        print('PASS' if ok else 'FAIL', 'walk-' + name, 'exit=' + str(actual['status']), marks, bytes(err)[:192], flush=True)
    print(f'replay-walk: {len(names)} rows, {len(failed)} failures; zero skips', flush=True)
    return int(bool(failed))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', required=True)
    args = ap.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as td:
        temp = Path(td)
        mark(temp / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', temp / 'src/den.lu', '-o', temp / 'den'], check=True)
        return rows(git, temp / 'den', temp)


if __name__ == '__main__':
    raise SystemExit(main())
