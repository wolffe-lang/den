"""Revert's per-tree bound on merge input counts only the bodies it compares, judged by Git.

A revert compares HEAD, the reverted commit and its parent and reads only the bodies that differ between them, as
cherry-pick does; its bound, 134217728 bytes of compared merge input in one tree, counts those bodies alone.
  revert-limit-unchanged  a 134221824-byte file the revert leaves alone and a small file it restores: the pinned
                          Git reverts it, and den must leave the same output, status, .git and worktree (before,
                          when every body of all three trees was read and counted, den refused it);
  revert-limit-changed    the reverted commit rewrote that file: Git reverts it; den reads the file's two bodies
                          and refuses at its bound, exit 128 with "fatal: limit: more than 134217728 bytes of
                          compared merge input in one tree", printing nothing else and changing no file under .git
                          or the worktree. A stated bound, not parity: the row holds where it sits.
Reference: Git 2.56.0 git-revert(1). The pinned executable is the only oracle.
"""
import argparse, json, os, pathlib, runpy, shutil, subprocess
R = pathlib.Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument('--tier', default='native')
a = ap.parse_args()
G = os.environ['DEN_GIT']; D = str(R / f'target/{a.tier}/den')
O = runpy.run_path(str(R / 'tools/oracle.py'))
base = R / f'target/revert-limit-{a.tier}'
if base.exists(): shutil.rmtree(base)
base.mkdir(parents=True)
BOUND = 134217728
SIZE = BOUND + 4096
REFUSAL = b'fatal: limit: more than 134217728 bytes of compared merge input in one tree\n'


def git(repo, *args):
    p = subprocess.run([G, *args], cwd=repo, capture_output=True)
    assert p.returncode == 0, (args, p.stdout, p.stderr)


def body(seed):
    line = (seed * 64)[:63] + b'\n'
    return (line * (SIZE // len(line) + 1))[:SIZE]


def seed(repo, changed):
    repo.mkdir(); git(repo, 'init', '-q')
    # Git would start maintenance after a commit here, and its lock file could be copied with the fixture.
    for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')): git(repo, 'config', key, value)
    (repo / 'big.bin').write_bytes(body(b'a')); (repo / 'a.txt').write_text('first\n')
    git(repo, 'add', '.'); git(repo, 'commit', '-qm', 'base')
    if changed: (repo / 'big.bin').write_bytes(body(b'b'))
    else: (repo / 'a.txt').write_text('second\n')
    git(repo, 'commit', '-qam', 'change')


rows = []
for name, changed in (('revert-limit-unchanged', False), ('revert-limit-changed', True)):
    root = base / name; root.mkdir()
    fixture = root / 'fixture'; seed(fixture, changed)
    results, repo = {}, root / 'repo'
    for label, exe in (('git', G), ('den', D)):
        if repo.exists(): shutil.rmtree(repo)
        shutil.copytree(fixture, repo, symlinks=True)
        before = (O['snapshot'](repo), O['worktree_snapshot'](repo))
        results[label] = (O['capture']([exe, 'revert', '--no-edit', 'HEAD'], repo, index_proof=True), before)
    (expected, _), (actual, before) = results['git'], results['den']
    if changed:
        verified = (expected['status'] == 0 and actual['status'] == 128 and actual['stdout'] == ''
                    and bytes.fromhex(actual['stderr']) == REFUSAL
                    and actual['repository'] == before[0] and actual['worktree'] == before[1])
    else:
        verified = expected['status'] == 0 and O['equivalent'](expected, actual, 'index-stat-proven')
    print('GIT %s status=%d stderr=%r' % (name, expected['status'], bytes.fromhex(expected['stderr'])[:160]), flush=True)
    print('DEN %s status=%d stderr=%r' % (name, actual['status'], bytes.fromhex(actual['stderr'])[:160]), flush=True)
    print(name, 'PASS' if verified else 'FAIL', flush=True)
    rows.append(dict(name=name, git=expected, den=actual, verified=verified))
    shutil.rmtree(root)
(R / f'target/revert-limit-{a.tier}.json').write_text(json.dumps(
    [dict(name=r['name'], verified=r['verified'], git=dict(status=r['git']['status'], stderr=r['git']['stderr']),
          den=dict(status=r['den']['status'], stderr=r['den']['stderr'])) for r in rows], indent=2) + '\n')
failures = sum(not r['verified'] for r in rows)
print(f'revert-limit: {len(rows) - failures}/{len(rows)} as stated; {failures} failures')
raise SystemExit(bool(failures))
