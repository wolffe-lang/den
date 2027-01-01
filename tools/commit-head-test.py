"""Quiet staged commit: exact old-tree reads and git's damaged-subtree boundary.

Only the count uses a library: materialize the 5,001 old tree objects loose
beside the clone's pack, then observe each first read (not a presence check).
The comparison and the count run in the same worktree after restoring .git,
so the index, including every stat word, can be compared byte for byte.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
GIT = os.environ['DEN_GIT']
COMMAND = ['commit', '-q', '-m', 'ratio']


def git(repo, *args, data=None):
    return subprocess.run([GIT, *args], input=data, cwd=repo, capture_output=True, check=True).stdout


def staged(root):
    """ratio-scale-test's staged checkout, without making the pull seeds."""
    origin = root / 'origin.git'
    git(root, 'init', '-q', '--bare', '-b', 'main', origin)
    paths = [f'd{i % 1000:03}/s{(i // 1000) % 4}/f{i:05}.txt' for i in range(12000)]
    stream = []
    for c in range(5000):
        changed = paths if not c else [paths[(c * 7 + k * 131) % len(paths)] for k in range(3)]
        stream.append(f'commit refs/heads/main\ncommitter Den Tester <den@example.invalid> {1700000000+c} +0000\n')
        message = f'change {c}\n'
        stream.append(f'data {len(message)}\n{message}')
        for path in changed:
            body = f'{path} revision {c}\n' + 'line of text\n' * 20
            stream.append(f'M 100644 inline {path}\ndata {len(body)}\n{body}\n')
        stream.append('\n')
    git(origin, 'fast-import', '--quiet', data=''.join(stream).encode())
    repo = root / 'work'
    git(root, 'clone', '-q', '--no-local', origin, repo)
    git(repo, 'config', 'gc.auto', '0')
    git(repo, 'config', 'maintenance.auto', 'false')
    assert git(repo, 'rev-list', '--count', 'HEAD') == b'5000\n'
    assert len(git(repo, 'ls-files').splitlines()) == len(paths)
    with (repo / paths[0]).open('a') as f:
        f.write('a different first file, longer than the one it replaces\n')
    time.sleep(1.2)
    git(repo, 'update-index', '-q', '--refresh')
    git(repo, 'add', paths[0])
    assert git(repo, 'diff', '--cached', '--name-only') == (paths[0] + '\n').encode()
    assert not git(repo, 'diff', '--name-only')
    return repo


def loose(repo, name):
    return repo / '.git/objects' / name[:2] / name[2:]


def old_trees(repo):
    root = git(repo, 'rev-parse', 'HEAD^{tree}').strip().decode()
    names = {'': root}
    for line in git(repo, 'ls-tree', '-rd', 'HEAD').decode().splitlines():
        entry, path = line.split('\t')
        names[path] = entry.split()[2]
    assert len(set(names.values())) == len(names) == 5001
    raw = git(repo, 'cat-file', '--batch', data=''.join(n + '\n' for n in names.values()).encode())
    pos = 0
    for name in names.values():
        end = raw.index(b'\n', pos)
        oid, kind, size = raw[pos:end].split()
        assert oid.decode() == name and kind == b'tree'
        pos = end + 1 + int(size)
        body = b'tree ' + size + b'\0' + raw[end+1:pos]
        assert hashlib.sha1(body).hexdigest() == name
        path = loose(repo, name)
        path.parent.mkdir(exist_ok=True)
        with path.open('xb') as f:
            f.write(zlib.compress(body))
        pos += 1
    assert pos == len(raw)
    # Loose alone: a reader asks the packs first, and the census sees loose reads.
    packs = list((repo / '.git/objects/pack').iterdir())
    trees = {n.encode() for n in names.values()}
    kept = [line.split()[0] for line in git(repo, 'rev-list', '--objects', '--all').splitlines()]
    git(repo, 'pack-objects', '-q', '.git/objects/pack/pack',
        data=b''.join(n + b'\n' for n in kept if n not in trees))
    for path in packs:
        path.unlink()
    return names


def observe(repo, tool, log=None, library=None):
    env = os.environ.copy()
    if log:
        env['DYLD_INSERT_LIBRARIES' if sys.platform == 'darwin' else 'LD_PRELOAD'] = str(library)
        env['DEN_READ_FD'] = str(log.fileno())
    p = subprocess.run([tool, *COMMAND], cwd=repo, env=env, capture_output=True,
                       pass_fds=(log.fileno(),) if log else ())
    state = dict(status=p.returncode, stdout=p.stdout, stderr=p.stderr,
                 head=git(repo, 'rev-parse', 'HEAD'), commit=git(repo, 'cat-file', 'commit', 'HEAD'),
                 locks=sorted(str(f.relative_to(repo)) for f in (repo / '.git').rglob('*.lock')))
    for name in ['HEAD', 'refs/heads/main', 'index', 'COMMIT_EDITMSG', 'logs/HEAD', 'logs/refs/heads/main']:
        state[name] = hashlib.sha256((repo / '.git' / name).read_bytes()).hexdigest()
    return state


def paired(repo, den, status, log=None, library=None):
    backup = repo.parent / 'save'
    shutil.copytree(repo / '.git', backup)
    expected = observe(repo, GIT)
    assert expected['status'] == status and not expected['locks'], expected
    shutil.rmtree(repo / '.git')
    backup.rename(repo / '.git')
    actual = observe(repo, den, log, library)
    return {k: (expected[k], actual[k]) for k in expected if expected[k] != actual[k]}


def damage(root, den, location, how):
    repo = root / 'work'
    git(root, 'init', '-q', '-b', 'main', repo)
    for directory in ('d/nested', 'd.ext', 'other'):
        (repo / directory).mkdir(parents=True)
        (repo / directory / 'file').write_text(directory + ' first\n')
    git(repo, 'add', '.')
    git(repo, 'commit', '-q', '-m', 'first')
    (repo / 'd/nested/file').write_text('staged\n')
    git(repo, 'add', 'd/nested/file')
    path = loose(repo, git(repo, 'rev-parse', 'HEAD:' + location if location else 'HEAD^{tree}').strip().decode())
    path.unlink()
    if how == 'corrupt':
        path.write_bytes(b'bad tree\n')
    return paired(repo, den, 0 if location == 'd.ext' else 128)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), required=True)
    parser.add_argument('--den', type=Path)
    parser.add_argument('--library', type=Path)
    args = parser.parse_args()
    den = (args.den or ROOT / 'target' / args.tier / 'den').resolve()
    out = ROOT / 'target/runs' / ('commit-head-' + args.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    failed = 0

    def row(name, ok, details):
        nonlocal failed
        print('PASS' if ok else 'FAIL', 'commit-head-' + name, details, flush=True)
        failed += int(not ok)

    for where, path in [('root', ''), ('staged', 'd/nested'), ('unrelated', 'd.ext')]:
        for how in ['missing', 'corrupt']:
            name = where + '-' + how
            root = out / name
            root.mkdir()
            diff = damage(root, den, path, how)
            row(name, not diff, diff or 'as git: status, streams, HEAD, tree, index, message, reflogs and locks')
    repo = staged(out)
    names = old_trees(repo)
    library = args.library or out / 'reads.so'
    if not args.library:
        flags = ['-dynamiclib'] if sys.platform == 'darwin' else ['-shared', '-fPIC', '-ldl']
        subprocess.run(['cc', '-O2', ROOT / 'tools/commit-reads.c', *flags, '-o', library], check=True)
    reads = out / 'reads'
    with reads.open('wb') as f:
        diff = paired(repo, den, 0, f, library.resolve())
    row('parity', not diff, diff or '12000 paths, 5000 commits, one staged path: as git')
    observed = reads.read_text().splitlines()
    assert observed and observed[0] == 'loaded' and observed.count('loaded') == 1
    ids = set(names.values())
    actual = [line for line in observed if line in ids]
    expected = [names[p] for p in ('', 'd000', 'd000/s0')]
    row('reads', actual == expected, f'{len(actual)} old tree reads ({len(set(actual))} distinct); '
        'expected root, d000, d000/s0, once each')
    return int(failed != 0)


if __name__ == '__main__':
    raise SystemExit(main())
