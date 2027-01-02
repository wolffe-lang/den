#!/usr/bin/env python3
"""Uncommitted bytes under a deletion conflict or a move, beside Git.

Each case leaves bytes in the work tree that no commit holds, then merges or
cherry-picks. safe-: den keeps them wherever Git keeps them, and changes
nothing when Git refuses. parity-: den ends as Git does. limit-: a true merge
over a local change is a named refusal of den's, and it changes nothing.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {'merge': ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side'],
            'cherry-pick': ['cherry-pick', 'side']}
MINE = b'only in the work tree\n'
# Git merges these; den refuses any true merge over an unstaged change.
LIMITED = {('merge', 'dirty-survivor'), ('merge', 'dirty-beside-deleted'),
           ('merge', 'dirty-moved-file')}
REFUSAL = b'den: not yet implemented: merge dirty recursive recovery\n'
# case: (what the two commits do, path that holds the uncommitted bytes, how)
CASES = {
    'dirty-survivor': ('md-ours', 'a', 'dirty'),
    'staged-survivor': ('md-ours', 'a', 'staged'),
    'untracked-at-deleted': ('md-theirs', 'a', 'untracked'),
    'ignored-at-deleted': ('md-theirs', 'a', 'ignored'),
    'dirty-beside-deleted': ('md-theirs', 'keep', 'dirty'),
    'dirty-move-source': ('rename-in', 'a', 'dirty'),
    'staged-move-source': ('rename-in', 'a', 'staged'),
    'ignored-at-move-target': ('rename-in', 'z', 'ignored'),
    'dirty-moved-file': ('rename-ours', 'z', 'dirty'),
}


def seed(git, repo, command, case):
    shape, path, how = CASES[case]
    repo.mkdir()

    def g(*args):
        subprocess.run([git, *args], cwd=repo, capture_output=True, check=True, timeout=60)

    def commit(name):
        g('add', '-A')
        g('commit', '-qm', name)

    a, b = repo / 'a', repo / 'b'
    g('init', '-q', '--template=', '-b', 'main', '--object-format=sha1')
    g('config', 'gc.auto', '0')
    g('config', 'maintenance.auto', 'false')
    g('config', 'index.version', '2')
    a.write_bytes(b'base a\n')
    b.write_bytes(b'base b\n')
    (repo / 'keep').write_bytes(b'kept\n')
    commit('base')
    g('checkout', '-qb', 'side')
    if shape == 'md-ours':
        a.unlink()
    elif shape == 'md-theirs':
        a.write_bytes(b'incoming edit\n')
    elif shape == 'rename-in':
        g('mv', 'a', 'z')
    else:
        b.write_bytes(b'incoming edit to b\n')
    commit('change side')
    g('checkout', '-q', 'main')
    if shape == 'md-ours':
        a.write_bytes(b'local\n')
    elif shape == 'md-theirs':
        a.unlink()
    elif shape == 'rename-in':
        b.write_bytes(b'local edit to b\n')
    else:
        g('mv', 'a', 'z')
    commit('change main')
    if how == 'ignored':
        (repo / '.git/info').mkdir(exist_ok=True)
        (repo / '.git/info/exclude').write_bytes(path.encode() + b'\n')
    (repo / path).write_bytes(MINE)
    if how == 'staged':
        g('add', path)


def tree(repo):
    return {str(p.relative_to(repo)): p.read_bytes() for p in sorted(repo.rglob('*'))
            if p.is_file() and p.relative_to(repo).parts[0] != '.git'}


def act(tool, git, repo, command):
    done = subprocess.run([tool, *COMMANDS[command]], cwd=repo, capture_output=True, timeout=60)
    stages = subprocess.run([git, 'ls-files', '--stage'], cwd=repo, capture_output=True,
                            check=True, timeout=60).stdout
    return done.returncode, tree(repo), stages, done.stderr


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', required=True, choices=('native', 'release'))
    p.add_argument('--binary')
    args = p.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    den = args.binary or str(ROOT / 'target' / args.tier / 'den')
    (ROOT / 'target/tmp').mkdir(parents=True, exist_ok=True)
    unsafe = unlike = limited = 0
    for command in COMMANDS:
        for case in CASES:
            path = CASES[case][1]
            with tempfile.TemporaryDirectory(dir=ROOT / 'target/tmp') as td:
                original = Path(td) / 'seed'
                repo = Path(td) / 'case'
                seed(git, original, command, case)
                got = []
                for tool in (git, den):
                    shutil.copytree(original, repo, symlinks=True)
                    subprocess.run([git, 'update-index', '--refresh'], cwd=repo,
                                   capture_output=True, timeout=60)
                    before = tree(repo)
                    staged = subprocess.run([git, 'ls-files', '--stage'], cwd=repo,
                                            capture_output=True, check=True, timeout=60).stdout
                    got.append(act(tool, git, repo, command))
                    shutil.rmtree(repo)
            (gs, gt, gi, gerr), (ds, dt, di, derr) = got
            kept = gt.get(path) != MINE or dt.get(path) == MINE
            untouched = not (gs != 0 and gt == before) or (ds != 0 and dt == before)
            safe = kept and untouched
            name = f'{command}-{case}'
            if (command, case) in LIMITED:
                limited += 1
                same = (ds, dt, di, derr) == (2, before, staged, REFUSAL)
                row = 'limit-'
            else:
                same = (gs, gt, gi) == (ds, dt, di)
                row = 'parity-'
            print(('PASS' if safe else 'FAIL') + ' safe-' + name)
            print(('PASS' if same else 'FAIL') + ' ' + row + name)
            if not (safe and same):
                print(f'  git exit={gs} files={gt} stderr={gerr[-300:]!r}')
                print(f'  den exit={ds} files={dt} stderr={derr[-300:]!r}')
            unsafe += not safe
            unlike += not same
    print('topology safety:', len(COMMANDS) * len(CASES), 'cases,', unsafe, 'unsafe,',
          unlike, 'unexpected;', limited, 'at the dirty-merge limit; zero skips', flush=True)
    return int(bool(unsafe or unlike))


if __name__ == '__main__':
    raise SystemExit(main())
