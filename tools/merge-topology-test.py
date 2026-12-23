#!/usr/bin/env python3
"""Compare disjoint exact moves and both sides of a modify/delete conflict.

Merge and cherry-pick apply side. Revert applies side's parent to a later
commit, so its incoming deletion is the inverse of an addition. Never treat
an unsupported command as a matching conflict or an unchanged index as proof.
"""
import argparse
import contextlib
import gzip
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORACLE = runpy.run_path(str(ROOT / 'tools/oracle.py'))
COMMANDS = {'merge': ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side'],
            'cherry-pick': ['cherry-pick', 'side'], 'revert': ['revert', '--no-edit', 'side']}
GROUPS = ('md-ours', 'md-theirs', 'rename-in', 'rename-ours')


def run(git, repo, *args):
    return subprocess.run([git, *args], cwd=repo, capture_output=True, check=True, timeout=60).stdout


def seed(git, repo, command, group, nested, packed):
    repo.mkdir()
    source, other, moved = ('dir/a', 'second/b', 'dir/z') if nested else ('a', 'b', 'z')

    def g(*args):
        return run(git, repo, *args)

    def put(name, data):
        (repo / name).parent.mkdir(exist_ok=True, parents=True)
        (repo / name).write_bytes(data)

    def commit(message):
        g('add', '-A')
        g('commit', '-qm', message)

    inverse = command == 'revert'
    g('init', '-q', '--template=', '-b', 'main', '--object-format=sha1')
    g('config', 'gc.auto', '0')
    g('config', 'maintenance.auto', 'false')
    g('config', 'index.version', '2')
    put(other, b'base b\n')
    for i in range(6):
        put(f'keep{i}', f'other {i}\n'.encode())
    if not (inverse and group == 'md-ours'):
        put(source, b'base a\n')
    commit('base')
    g('checkout', '-qb', 'side')
    if group == 'md-ours':
        if inverse:
            put(source, b'target added\n')
        else:
            (repo / source).unlink()
    elif group == 'md-theirs':
        put(source, b'incoming edit\n')
    elif group == 'rename-in':
        g('mv', source, moved)
    else:
        put(other, b'incoming edit to b\n')
    commit('change side')
    g('checkout', '-q', 'main')
    if inverse:
        g('reset', '--hard', '-q', 'side')
    if group == 'md-ours':
        put(source, b'local\n')
    elif group == 'md-theirs':
        (repo / source).unlink()
    elif group == 'rename-in':
        put(other, b'local edit to b\n')
    else:
        g('mv', source, moved)
    commit('change main')
    if packed:
        g('repack', '-adfq', '--window=0', '--depth=0', '--no-write-bitmap-index')
        g('prune-packed', '-q')
    assert len(list((repo / '.git/objects/pack').glob('*.pack'))) == int(packed)
    assert not g('status', '--porcelain')
    if group.startswith('rename'):
        branch = 'side' if group == 'rename-in' else 'main'
        assert g('diff', '--name-status', '-M', branch + '^', branch) == f'R100\t{source}\t{moved}\n'.encode()
    return source, other, moved


def verify_git(git, repo, command, group, paths, before, result):
    source, other, moved = paths
    conflict = group.startswith('md-')
    inverse = command == 'revert'
    assert result['status'] == int(conflict), (command, group, result['stderr'])
    state = result['repository']
    assert '.git/index.lock' not in state
    head = run(git, repo, 'rev-parse', 'HEAD').strip()
    assert (head == before) == conflict
    for i in range(6):
        assert (repo / f'keep{i}').read_bytes() == f'other {i}\n'.encode()
    stages = run(git, repo, 'ls-files', '-u', '-z')
    if conflict:
        stage, survivor = (2, 'HEAD') if group == 'md-ours' else (3, 'side^' if inverse else 'side')
        expected = b''
        for slot, ref in ((1, 'side' if inverse else 'side^'), (stage, survivor)):
            oid = run(git, repo, 'rev-parse', ref + ':' + source).strip()
            expected += b'100644 ' + oid + f' {slot}\t{source}\0'.encode()
        assert stages == expected, (stages, expected)
        data = run(git, repo, 'show', survivor + ':' + source)
        assert data == (repo / source).read_bytes() == run(git, repo, 'show', 'AUTO_MERGE:' + source)
        assert b'<<<<<<<' not in data and b'CONFLICT (modify/delete)' in bytes.fromhex(result['stdout'])
        marker = {'merge': 'MERGE_HEAD', 'cherry-pick': 'CHERRY_PICK_HEAD', 'revert': 'REVERT_HEAD'}[command]
        assert (repo / '.git' / marker).read_bytes() == run(git, repo, 'rev-parse', 'side')
        assert source.encode() in (repo / '.git/MERGE_MSG').read_bytes()
    else:
        assert not stages
        reverse = inverse and group == 'rename-in'
        present, absent = (source, moved) if reverse else (moved, source)
        assert (repo / present).read_bytes() == b'base a\n' and not (repo / absent).exists()
        assert (repo / other).read_bytes() == (b'local edit to b\n' if group == 'rename-in' else
                                               b'base b\n' if inverse else b'incoming edit to b\n')
        parents = run(git, repo, 'rev-list', '-n1', '--parents', 'HEAD').split()[1:]
        assert parents == [before] + ([run(git, repo, 'rev-parse', 'side').strip()] if command == 'merge' else [])


def matrix(git, den, work, evidence):
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'
    failures = 0
    seen = set()
    with gzip.open(evidence, 'xt', compresslevel=1) as saved:
        for group in GROUPS:
            bad = []
            for command, nested, packed in itertools.product(COMMANDS, (False, True), (False, True)):
                key = f'{group}/{command}/' + ('nested' if nested else 'flat') + ('/packed' if packed else '/loose')
                assert key not in seen
                seen.add(key)
                with tempfile.TemporaryDirectory(dir=work) as td:
                    base, repo = Path(td) / 'seed', Path(td) / 'client'
                    names = seed(git, base, command, group, nested, packed)
                    head = run(git, base, 'rev-parse', 'HEAD').strip()
                    states = {}
                    for arm, exe in [('git', git), ('den', den)]:
                        shutil.copytree(base, repo, symlinks=True)
                        for name in run(git, repo, 'ls-files', '-z').split(b'\0')[:-1]:
                            os.utime(repo / name.decode(), (1600000000, 1600000000))
                        run(git, repo, 'update-index', '--refresh')
                        assert run(git, repo, 'write-tree') == run(git, repo, 'rev-parse', 'HEAD^{tree}')
                        states[arm + '_before'] = dict(repository=ORACLE['snapshot'](repo),
                                                        worktree=ORACLE['worktree_snapshot'](repo))
                        states[arm] = ORACLE['capture']([exe, *COMMANDS[command]], repo, index_proof=True)
                        if arm == 'git':
                            verify_git(git, repo, command, group, names, head, states[arm])
                        shutil.rmtree(repo)
                    with contextlib.redirect_stdout(io.StringIO()):
                        equal = ORACLE['equivalent'](states['git'], states['den'], 'index-stat-proven')
                    saved.write(json.dumps(dict(key=key, equal=equal, **states), separators=(',', ':')) + '\n')
                    if not equal:
                        bad.append(key)
                        print('DIFF', key, 'Git', states['git']['status'], 'den', states['den']['status'],
                              bytes.fromhex(states['den']['stderr'])[:240], flush=True)
            failures += len(bad)
            print('FAIL' if bad else 'PASS', 'topo-' + group, f'{len(bad)}/12 mismatches', flush=True)
    assert len(seen) == 48
    print(f'merge-topology: {len(seen)} cases, {failures} mismatches; zero skips', flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', required=True, choices=('native', 'release'))
    args = parser.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    out = ROOT / 'target/runs/vc07-evidence'
    out.mkdir(parents=True, exist_ok=True)
    evidence = out / f'topology-{args.tier}.jsonl.gz'
    evidence.unlink(missing_ok=True)
    raise SystemExit(matrix(git, ROOT / 'target' / args.tier / 'den', ROOT / 'target/tmp', evidence))
