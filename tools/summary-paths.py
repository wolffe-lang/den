"""Compare large path summaries and their publication boundaries against Git."""
import argparse
import hashlib
import os
from pathlib import Path
import resource
import shutil
import subprocess
import tempfile

GIT = os.environ['DEN_GIT']
ROOT = Path(__file__).resolve().parents[1]


def check(ok, why):
    if not ok:
        raise ValueError(why)


def call(repo, tool, args, *, limited=False):
    def cap():
        budget = 512 * (1 << 20)
        resource.setrlimit(resource.RLIMIT_AS, (budget, budget))
    p = subprocess.run([tool, *args], cwd=repo, input=b'', capture_output=True, timeout=300,
                       preexec_fn=cap if limited else None)
    return p.returncode, p.stdout, p.stderr


def git(repo, *args):
    code, out, err = call(repo, GIT, args)
    check(code == 0, (args, code, err[:300]))
    return out


def files(repo, n, version):
    for i in range(n):
        # Repeated bodies isolate the path count from object-store size.
        (repo / f'f{i:06d}.txt').write_text(f'{version} {i % 19}\n')


def fixture(parent, kind, n):
    source = parent / 'source'
    git(parent, 'init', '--template=', '-q', '-b', 'main', source)
    if kind in ('added', 'pull-added'):
        (source / 'anchor').write_bytes(b'base\n')
    elif kind == 'lines':
        (source / 'file.txt').write_bytes(b'old\n' * 1000)
    else:
        files(source, n, 'old')
    git(source, 'add', '.')
    git(source, 'commit', '-qm', 'base')
    if kind in ('pull', 'lines', 'pull-added'):
        seed = parent / 'seed'
        git(parent, 'clone', '--template=', '-q', source, seed)
        if kind == 'lines':
            (source / 'file.txt').write_bytes(b'new\n' * (n - 1000))
        else:
            files(source, n, 'new')
        git(source, 'add', '.')
        git(source, 'commit', '-qm', 'next')
        args = ['pull', '--ff-only', 'origin', 'main']
    elif kind in ('added', 'deleted'):
        seed = source
        if kind == 'added':
            files(seed, n, 'new')
            git(seed, 'add', '.')
        else:
            git(seed, 'rm', '-q', '-r', '--', '.')
        args = ['commit', '-m', 'next']
    else:
        seed = source
        files(seed, n, 'new')
        args = ['commit', '-a', '-m', 'next']
    git(seed, 'config', 'gc.auto', '0')
    git(seed, 'config', 'maintenance.auto', 'false')
    return seed, args


def snapshot(repo):
    # Compare logical index entries, not host inode and stat cache values.
    check(not (repo / '.git/index.lock').exists(), 'orphan index lock')
    check(not (repo / '.git/MERGE_HEAD').exists(), 'leftover merge state')
    status = git(repo, 'status', '--porcelain=v1', '-z')
    check(not status, ('dirty worktree', status[:200]))
    git(repo, 'fsck', '--full')
    return (git(repo, 'show-ref', '--head'), git(repo, 'ls-files', '--stage', '-z'),
            git(repo, 'cat-file', 'commit', 'HEAD'), git(repo, 'ls-tree', '-rz', 'HEAD'))


def same_result(g, d):
    if g != d or g[0] != 0:
        raise ValueError(('git/den exit', g[0], d[0], 'stdout bytes', len(g[1]), len(d[1]),
                          'stderr tail', g[2][-180:], d[2][-180:]))


def parity(parent, den, kind, n):
    seed, args = fixture(parent, kind, n)
    old = git(seed, 'rev-parse', 'HEAD')
    results, states = [], []
    for name, tool in [('oracle', GIT), ('candidate', den)]:
        repo = parent / name
        shutil.copytree(seed, repo, symlinks=True)
        result = call(repo, tool, args)
        results.append(result)
        moved = git(repo, 'rev-parse', 'HEAD') != old
        if result[0] != 0:
            print('OBSERVED', name, kind, n, 'head-moved', moved, flush=True)
        if len(results) == 2:
            same_result(*results)
        check(moved, 'unchanged HEAD')
        states.append(snapshot(repo))
        shutil.rmtree(repo)
    check(states[0] == states[1], 'different refs, commit, tree or index')
    if kind == 'lines':
        check(f'{n - 1000} insertions(+), 1000 deletions(-)'.encode() in results[0][1], 'line counts')
    else:
        check(f'{n} files changed'.encode() in results[0][1], 'summary missing')
    if kind in ('added', 'pull-added'):
        check(results[0][1].count(b' create mode ') == n, 'create summary truncated')
    if kind == 'deleted':
        check(results[0][1].count(b' delete mode ') == n, 'delete summary truncated')
    if kind in ('pull', 'pull-added'):
        check(results[0][1].count(b'.txt |') == n, 'stat truncated')


def bad_count(parent, den):
    seed, args = fixture(parent, 'modified', 3)
    index = seed / '.git/index'
    contents = index.read_bytes()[:8] + b'\xff' * 4
    index.write_bytes(contents + hashlib.sha1(contents).digest())
    old = git(seed, 'rev-parse', 'HEAD')
    for tool in (GIT, den):
        status, out, err = call(seed, tool, args, limited=True)
        check(status == 128 and not out and err and b'trap' not in err, (status, err[:160]))
        check(git(seed, 'rev-parse', 'HEAD') == old and not (seed / '.git/index.lock').exists(), 'published')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--den', type=Path, default=ROOT / 'target/release/den')
    parser.add_argument('--only')
    opt = parser.parse_args()
    rows = [(f'summary-{kind}-{n}', (kind, n)) for kind in ('modified', 'pull')
            for n in (1999, 2000, 2001, 4096)]
    rows += [(f'summary-lines-{n}', ('lines', n)) for n in (1999, 2000, 2001, 16000)]
    rows += [(f'summary-added-{n}', ('added', n)) for n in (1999, 2000, 2001, 3000, 5000)]
    rows += [('summary-deleted-3000', ('deleted', 3000)),
             ('summary-pull-added-2001', ('pull-added', 2001))]
    rows.append(('summary-bad-index-count', ()))
    if opt.only:
        rows = [row for row in rows if row[0] == opt.only]
    check(rows, 'empty summary selection')
    failed = 0
    for name, args in rows:
        try:
            with tempfile.TemporaryDirectory() as parent:
                if args:
                    parity(Path(parent), opt.den.resolve(), *args)
                else:
                    bad_count(Path(parent), opt.den.resolve())
        except Exception as exc:
            print('FAIL', name, flush=True)
            print(str(exc)[:500], flush=True)
            failed += 1
        else:
            print('PASS', name, flush=True)
    return int(failed != 0)


if __name__ == '__main__':
    raise SystemExit(main())
