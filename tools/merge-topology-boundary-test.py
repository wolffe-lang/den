"""Keep ambiguous moves and directory conflicts out of ordinary file resolution."""
import argparse
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
O = runpy.run_path(str(ROOT / 'tools/oracle.py'))
run = runpy.run_path(str(ROOT / 'tools/merge-topology-test.py'))['run']
MERGE = ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side']
REFUSED = ('rename-add', 'rename-delete', 'rename-modify', 'rename-rename', 'mode',
           'duplicate-source', 'duplicate-target', 'directory')


def seed(git, repo, kind):
    repo.mkdir()

    def g(*args):
        return run(git, repo, *args)

    def commit(name):
        g('add', '-A')
        g('commit', '-qm', name)

    g('init', '-q', '--template=', '-b', 'main', '--object-format=sha1')
    g('config', 'core.filemode', 'true')
    g('config', 'index.version', '2')
    a, b, z = (repo / name for name in ('a', 'b', 'z'))
    a.write_bytes(b'first\n'); b.write_bytes(b'other\n')
    if kind == 'duplicate-source':
        (repo / 'extra').write_bytes(a.read_bytes())
    commit('base')
    g('checkout', '-qb', 'side')
    if kind == 'survivors':
        a.unlink(); b.write_bytes(b''); b.chmod(0o755)
    elif kind == 'directory':
        a.unlink(); a.mkdir(); (a / 'child').write_bytes(b'unrelated\n')
    else:
        g('mv', 'a', 'z')
        if kind == 'mode':
            z.chmod(0o755)
        if kind == 'duplicate-source':
            (repo / 'extra').unlink()
        if kind == 'duplicate-target':
            (repo / 'extra').write_bytes(z.read_bytes())
    commit('incoming')
    g('checkout', '-q', 'main')
    if kind == 'survivors':
        a.write_bytes(b'local\n'); b.unlink()
    else:
        b.write_bytes(b'edit\n')
        if kind == 'rename-add':
            z.write_bytes(b'ours\n')
        elif kind == 'rename-delete':
            a.unlink()
        elif kind in ('rename-modify', 'directory'):
            a.write_bytes(b'ours\n')
        elif kind == 'rename-rename':
            g('mv', 'a', 'other')
    commit('local')
    if kind == 'untracked':
        z.write_bytes(b'not tracked\n')
    elif kind == 'symlink':
        z.symlink_to('b')
    elif kind == 'locked':
        (repo / '.git/index.lock').write_bytes(b'foreign\n')


def check(git, den, work, kind, evidence):
    original = work / 'seed'
    seed(git, original, kind)
    repo = work / 'case'
    outcomes = []
    for tool in (git, den):
        shutil.copytree(original, repo, symlinks=True)
        if kind != 'locked':
            run(git, repo, 'update-index', '--refresh')
        before = O['snapshot'](repo), O['worktree_snapshot'](repo)
        result = O['capture']([tool, *MERGE], repo, index_proof=True)
        row = [result]
        if kind == 'survivors' and result['status'] == 1:
            row.append(O['capture']([tool, 'merge', '--abort'], repo, index_proof=True))
        evidence.write(json.dumps(dict(kind=kind, arm='git' if tool == git else 'den',
                                       before=before, results=row), separators=(',', ':')) + '\n')
        if kind in REFUSED and tool == den:
            reason = 'modify/delete conflict' if kind == 'directory' else 'rename topology'
            assert result['status'] == 2 and not result['stdout']
            assert bytes.fromhex(result['stderr']) == f'den: not yet implemented: merge {reason}\n'.encode()
            assert (result['repository'], result['worktree']) == before
        elif kind in ('untracked', 'symlink', 'locked'):
            assert result['status'] != 0 and result['worktree'] == before[1]
            assert not bytes.fromhex(result['stderr']).startswith(b'den: not yet implemented:')
            for name in ('.git/refs/heads/main', '.git/index.lock'):
                assert result['repository'].get(name) == before[0].get(name)
        outcomes.append(row)
        shutil.rmtree(repo)
    if kind == 'survivors':
        assert [x['status'] for x in outcomes[0]] == [1, 0]
        stages = O['INDEX_PROOF']['entries'](bytes.fromhex(outcomes[0][0]['repository']['.git/index']['hex']))
        assert [x['key'] for x in stages] == [(b'a', 1), (b'a', 2), (b'b', 1), (b'b', 3)]
        assert outcomes[0][0]['worktree']['b'] == {'mode': 0o755, 'hex': ''}
        with contextlib.redirect_stdout(io.StringIO()):
            assert len(outcomes[1]) == 2 and all(O['equivalent'](a, b, 'index-stat-proven')
                                                  for a, b in zip(*outcomes))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', required=True, choices=('native', 'release'))
    tier = p.parse_args().tier
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    den = ROOT / 'target' / tier / 'den'
    failed = []
    out = ROOT / 'target/runs/vc07-evidence'
    out.mkdir(parents=True, exist_ok=True)
    with gzip.open(out / f'boundary-{tier}.jsonl.gz', 'wt', compresslevel=1) as evidence:
        for kind in (*REFUSED, 'untracked', 'symlink', 'locked', 'survivors'):
            with tempfile.TemporaryDirectory(dir=ROOT / 'target/tmp') as td:
                try:
                    check(git, den, Path(td), kind, evidence)
                except AssertionError as exc:
                    failed.append(kind)
                    print('FAIL topo-' + kind, exc, flush=True)
                else:
                    print('PASS topo-' + kind, flush=True)
    print('topology boundary:', 12, 'rows,', len(failed), 'failures; zero skips')
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
