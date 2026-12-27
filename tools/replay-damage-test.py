"""A damaged object inside a subtree that is identical in all three inputs of a cherry-pick, revert or merge.

Each row builds a small loose repository whose directory same/ has one tree id in base, ours and theirs, then cuts
one loose object under it (the tree of same/, or the blob same/file.txt) to half its bytes, so any read of it
fails. The pinned Git runs the command on one copy and den on another; den must print the same, exit the same and
leave every .git file and the worktree as Git does. The damaged file itself is compared byte for byte (both must
leave it as cut); every other loose object is compared inflated, as tools/oracle.py does.
Reference: Git 2.56.0 git-cherry-pick(1), git-revert(1), git-merge(1). The pinned executable is the only oracle.
"""
import argparse, json, os, pathlib, runpy, shutil, subprocess
R = pathlib.Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument('--tier', default='native')
ap.add_argument('--filter', default='')
a = ap.parse_args()
G = os.environ['DEN_GIT']; D = str(R / f'target/{a.tier}/den')
O = runpy.run_path(str(R / 'tools/oracle.py'))
base = R / f'target/replay-damage-{a.tier}'
if base.exists(): shutil.rmtree(base)
base.mkdir(parents=True)


def git(repo, *args, check=True):
    p = subprocess.run([G, *args], cwd=repo, capture_output=True)
    if check: assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p


def out(repo, *args):
    return git(repo, *args).stdout.decode().strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def seed(repo):
    repo.mkdir(); git(repo, 'init', '-q')
    # Git would start maintenance after a commit here, and its lock file could be copied with the fixture.
    for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')): git(repo, 'config', key, value)
    write(repo / 'a', 'first\nmiddle\nlast\n'); write(repo / 'c', 'other\n')
    write(repo / 'same/file.txt', ''.join('kept line %d\n' % i for i in range(40)))
    write(repo / 'same/inner/deep.txt', 'deep\n')
    git(repo, 'add', '.'); git(repo, 'commit', '-qm', 'base'); git(repo, 'branch', 'topic')
    write(repo / 'a', 'first\nmiddle\nours\n'); git(repo, 'commit', '-qam', 'ours')
    git(repo, 'switch', '-q', 'topic')
    write(repo / 'c', 'theirs\n'); git(repo, 'commit', '-qam', 'theirs')
    git(repo, 'switch', '-q', 'main')
    return dict(tree=out(repo, 'rev-parse', 'HEAD:same'), blob=out(repo, 'rev-parse', 'HEAD:same/file.txt'))


# The three inputs of each command, as git-cherry-pick(1), git-revert(1) and git-merge(1) describe them.
COMMANDS = [
    ('pick', ['cherry-pick', 'topic'], ['topic^', 'HEAD', 'topic']),
    ('revert', ['revert', '--no-edit', 'HEAD'], ['HEAD', 'HEAD', 'HEAD^']),
    ('merge', ['merge', '--no-edit', 'topic'], ['main^', 'HEAD', 'topic']),
]


def damaged_path(repo, oid):
    return repo / '.git/objects' / oid[:2] / oid[2:]


def cut(repo, oid):
    path = damaged_path(repo, oid)
    data = path.read_bytes()
    assert len(data) >= 16, (oid, len(data))
    path.chmod(0o644); path.write_bytes(data[:len(data) // 2]); path.chmod(0o444)
    return path.relative_to(repo).as_posix(), data[:len(data) // 2]


def equal(expected, actual, key, cut_bytes):
    """Both leave the cut file as cut; everything else as tools/oracle.py compares it."""
    left, right = dict(expected), dict(actual)
    left['repository'], right['repository'] = dict(left['repository']), dict(right['repository'])
    kept = [r['repository'].pop(key, None) for r in (left, right)]
    if any(k is None or bytes.fromhex(k['hex']) != cut_bytes for k in kept): return False
    if kept[0]['mode'] != kept[1]['mode']: return False
    return O['equivalent'](left, right, 'index-stat-proven')


rows = []
for name, args, inputs in COMMANDS:
    for kind in ('tree', 'blob'):
        row_name = 'damage-%s-%s' % (kind, name)
        if a.filter not in row_name: continue
        root = base / row_name; root.mkdir()
        fixture = root / 'fixture'; ids = seed(fixture)
        trees = {out(fixture, 'rev-parse', rev + ':same') for rev in inputs}
        assert trees == {ids['tree']}, (row_name, trees)
        key, cut_bytes = cut(fixture, ids[kind])
        # The cut is real: the pinned Git cannot read the object, and nothing else under .git changed.
        assert git(fixture, 'cat-file', '-p', ids[kind], check=False).returncode != 0, row_name
        # One path for both, so any path either prints is the same text.
        results, repo = {}, root / 'repo'
        for label, exe in (('git', G), ('den', D)):
            if repo.exists(): shutil.rmtree(repo)
            shutil.copytree(fixture, repo, symlinks=True)
            results[label] = O['capture']([exe, *args], repo, index_proof=True)
        expected, actual = results['git'], results['den']
        verified = equal(expected, actual, key, cut_bytes)
        print('GIT %s status=%d stderr=%r' % (row_name, expected['status'], bytes.fromhex(expected['stderr'])[:160]),
              flush=True)
        print('DEN %s status=%d stderr=%r' % (row_name, actual['status'], bytes.fromhex(actual['stderr'])[:160]),
              flush=True)
        print(row_name, 'PASS' if verified else 'FAIL', flush=True)
        rows.append(dict(name=row_name, args=args, damaged=key, git=expected, den=actual, verified=verified))
assert rows, 'empty selection'
(R / f'target/replay-damage-{a.tier}.json').write_text(json.dumps(rows, indent=2) + '\n')
failures = sum(not r['verified'] for r in rows)
print(f'replay-damage: {len(rows) - failures}/{len(rows)} equal to Git; {failures} failures')
raise SystemExit(bool(failures))
