"""Cherry-pick, revert and merge across nested directories, judged by Git: the skip rule's rows.

A merge of trees may take a directory's entries without reading its tree only where they are proven equal to
what the read would give. These rows change files at several depths on each side, add a directory, delete a file,
and keep identical directories beside names that share their prefix (a-x and a.txt beside a/, same-x/ beside
same/), so a skip that is not proven, or a directory range that runs past its own slash, changes the result.
The pinned Git runs each command on one copy and den on another at the same path; den must print the same, exit
the same and leave every .git file and the worktree as Git does (tools/oracle.py, index entries stat-proven).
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
pack_fixture = runpy.run_path(str(R / 'tools/packed-fixture.py'))['pack_fixture']
base = R / f'target/replay-subtree-{a.tier}'
if base.exists(): shutil.rmtree(base)
base.mkdir(parents=True)


def git(repo, *args):
    p = subprocess.run([G, *args], cwd=repo, capture_output=True)
    assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p.stdout.decode().strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


BASE = {'a/b/f.txt': 'f\n', 'a/b/g.txt': 'g\n', 'a/c.txt': 'c\n', 'a-x': 'ax\n', 'a.txt': 'at\n',
        'same/s.txt': 's\n', 'same/inner/t.txt': 't\n', 'same-x/u.txt': 'u\n', 'same.txt': 'st\n',
        'e/del.txt': 'del\n', 'e/keep.txt': 'keep\n', 'top': 'top\n'}


def seed(repo):
    repo.mkdir(); git(repo, 'init', '-q')
    # Git would start maintenance after a commit here, and its lock file could be copied with the fixture.
    for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')): git(repo, 'config', key, value)
    for path, text in BASE.items(): write(repo / path, text)
    git(repo, 'add', '.'); git(repo, 'commit', '-qm', 'base'); git(repo, 'branch', 'topic')
    write(repo / 'a/c.txt', 'c ours\n'); write(repo / 'same-x/u.txt', 'u ours\n'); git(repo, 'commit', '-qam', 'ours')
    git(repo, 'switch', '-q', 'topic')
    write(repo / 'a/b/f.txt', 'f theirs\n'); write(repo / 'a-x', 'ax theirs\n'); write(repo / 'n/new/file.txt', 'new\n')
    git(repo, 'rm', '-q', 'e/del.txt'); git(repo, 'add', '.'); git(repo, 'commit', '-qm', 'theirs one')
    write(repo / 'n/new/file.txt', 'new again\n'); write(repo / 'a/b/g.txt', 'g theirs\n'); git(repo, 'commit', '-qam', 'theirs two')
    git(repo, 'switch', '-q', 'main')
    return dict(one=git(repo, 'rev-parse', 'topic^'), two=git(repo, 'rev-parse', 'topic'))


CASES = [
    ('subtree-pick', [['cherry-pick', '@one']]),
    ('subtree-sequence', [['cherry-pick', '@one', '@two']]),
    ('subtree-revert', [['revert', '--no-edit', 'HEAD']]),
    ('subtree-merge', [['merge', '--no-edit', 'topic']]),
    ('subtree-merge-one', [['merge', '--no-ff', '--no-edit', '@one']]),
]

rows = []
for packed in (False, True):
    for name, steps in CASES:
        row_name = name + ('-packed' if packed else '')
        if a.filter not in row_name: continue
        root = base / row_name; root.mkdir()
        fixture = root / 'fixture'; ids = seed(fixture)
        if packed: pack_fixture(G, fixture)
        steps = [[ids[x[1:]] if x.startswith('@') else x for x in step] for step in steps]
        results, repo = {}, root / 'repo'
        for label, exe in (('git', G), ('den', D)):
            if repo.exists(): shutil.rmtree(repo)
            shutil.copytree(fixture, repo, symlinks=True)
            results[label] = [O['capture']([exe, *step], repo, index_proof=True) for step in steps]
        expected, actual = results['git'], results['den']
        verified = len(expected) == len(actual) and all(O['equivalent'](e, d, 'index-stat-proven') for e, d in zip(expected, actual))
        for k, (e, d) in enumerate(zip(expected, actual)):
            print('GIT %s step=%d status=%d stderr=%r' % (row_name, k, e['status'], bytes.fromhex(e['stderr'])[:160]), flush=True)
            print('DEN %s step=%d status=%d stderr=%r' % (row_name, k, d['status'], bytes.fromhex(d['stderr'])[:160]), flush=True)
        print(row_name, 'PASS' if verified else 'FAIL', flush=True)
        rows.append(dict(name=row_name, steps=steps, git=expected, den=actual, verified=verified))
assert rows, 'empty selection'
(R / f'target/replay-subtree-{a.tier}.json').write_text(json.dumps(rows, indent=2) + '\n')
failures = sum(not r['verified'] for r in rows)
print(f'replay-subtree: {len(rows) - failures}/{len(rows)} equal to Git; {failures} failures')
raise SystemExit(bool(failures))
