"""Count tree reads between writing the index tree and creating the stash commits.

A quiet push with only an unstaged change has already read and validated the
entire HEAD tree. The staged control has a different root and must validate
that full tree. Both cases check the saved trees, ancestry and reset against
Git. Two damaged loose trees must stop the push before publication.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FIRST = 'd00/s0/f'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), required=True)
    args = parser.parse_args()
    probe = ROOT / 'target' / args.tier / 'stash-client'
    git = os.environ['DEN_GIT']
    rows = []

    def row(name, ok, detail):
        print(('PASS ' if ok else 'FAIL ') + name + ': ' + detail, flush=True)
        rows.append(ok)

    def g(repo, *argv):
        p = subprocess.run([git, *argv], cwd=repo, capture_output=True, timeout=60)
        assert p.returncode == 0, (argv, p.stderr[-300:])
        return p.stdout.strip()

    def fixture(repo, staged, packed):
        repo.mkdir()
        g(repo, 'init', '-q', '-b', 'main')
        for d in range(32):
            for s in range(4):
                path = f'd{d:02}/s{s}/f'
                (repo / path).parent.mkdir(parents=True)
                (repo / path).write_bytes((path + '\n').encode())
        g(repo, 'add', '.')
        g(repo, 'commit', '-qm', 'base')
        if packed:
            g(repo, 'repack', '-adq')
            assert list((repo / '.git/objects/pack').glob('*.pack'))
        if staged:
            (repo / FIRST).write_bytes(b'staged change\n')
            g(repo, 'add', FIRST)
        (repo / FIRST).write_bytes(b'unstaged change over the index\n')
        root = g(repo, 'write-tree').decode()
        assert (root == g(repo, 'rev-parse', 'HEAD^{tree}').decode()) == (not staged)
        count = 1 + len(g(repo, 'ls-tree', '-rd', root).splitlines())
        assert count == 161
        return root, count

    def push(repo):
        p = subprocess.run([probe, 'push-work'], cwd=repo, capture_output=True, timeout=120)
        found = re.fullmatch(rb'reads=(\d+)\n', p.stdout)
        assert found, (p.returncode, p.stdout, p.stderr[-300:])
        return p, int(found[1])

    def saved(repo):
        return (g(repo, 'rev-parse', 'HEAD', 'refs/stash^1', 'refs/stash^2^1',
                  'refs/stash^{tree}', 'refs/stash^2^{tree}'),
                g(repo, 'ls-files', '--stage'), g(repo, 'status', '--porcelain'))

    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        for staged, label in ((False, 'same'), (True, 'different')):
            repo = Path(tmp) / label
            root, count = fixture(repo, staged, True)
            oracle = shutil.copytree(repo, Path(tmp) / (label + '-git'))
            g(oracle, 'stash', 'push', '-q')
            expected = saved(oracle)
            assert expected[0].splitlines()[-1] == root.encode() and not expected[2]
            p, reads = push(repo)
            ok = p.returncode == 0 and not p.stderr and saved(repo) == expected
            row(f'stash-{label}-tree-result', ok, f'exit={p.returncode} stderr={p.stderr[-200:]!r}')
            want = count if staged else 0
            row(f'stash-{label}-tree-reads', ok and reads == want,
                f'reads={reads} trees={count} want={want}')

        for staged, label in ((False, 'head'), (True, 'index')):
            repo = Path(tmp) / ('damaged-' + label)
            root, _ = fixture(repo, staged, False)
            child = g(repo, 'rev-parse', root + ':d00/s0').decode()
            path = repo / '.git/objects' / child[:2] / child[2:]
            assert path.is_file()
            path.chmod(0o644)
            path.write_bytes(b'damaged tree')
            before = (repo / FIRST).read_bytes()
            p, reads = push(repo)
            ok = (p.returncode == 128 and p.stderr.startswith(b'fatal: ') and
                  (reads > 0 if staged else reads == 0) and not (repo / '.git/refs/stash').exists()
                  and not (repo / '.git/logs/refs/stash').exists() and not (repo / '.git/index.lock').exists()
                  and (repo / FIRST).read_bytes() == before)
            row(f'stash-damaged-{label}-tree', ok, f'exit={p.returncode} reads={reads} stderr={p.stderr[-200:]!r}')

    print(f'stash-tree-work: {len(rows)} rows, {rows.count(False)} failures; zero skips', flush=True)
    return int(not all(rows))


if __name__ == '__main__':
    raise SystemExit(main())
