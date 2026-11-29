#!/usr/bin/env python3
"""den#193 fix 3: a cache tree damaged after a valid root is refused at the index read, by every command that reads
the index, exactly as before the change.

The fixture is an index the pinned Git wrote with a full cache tree, its TREE extension's record after the root then
made malformed (the first digit of its entry count made `x`; tools/index-tree-test.py's `damaged`), the trailer
recomputed. Git ignores a damaged cache tree and goes on; den refuses the index, a stated difference this change
leaves as it is. Each row runs one command on a fresh copy and requires den's exit status and stderr from before the
change, an empty stdout, and the repository as it was: the index's bytes, HEAD, the files under .git/objects and the
work tree.

  index-damage-<command>  for status, status-porcelain, diff, diff-cached, add, commit, reset-hard,
                          checkout-detach, stash, rm-cached, ls-files, write-tree, mv, restore-staged,
                          switch-detach and merge.

`index.parse` carries the refusal: every den command reads the index through worktree.read_index, which calls it.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess

GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
READ = 'fatal: invalid_index'
CANNOT = 'fatal: cannot read index: invalid_index'
ROWS = [
    ('status', ['status'], READ),
    ('status-porcelain', ['status', '--porcelain'], READ),
    ('diff', ['diff'], READ),
    ('diff-cached', ['diff', '--cached'], READ),
    ('add', ['add', 'd0'], READ),
    ('commit', ['commit', '-qm', 'x'], READ),
    ('reset-hard', ['reset', '--hard'], CANNOT),
    ('checkout-detach', ['checkout', '-q', '--detach'], CANNOT),
    ('stash', ['stash'], READ),
    ('rm-cached', ['rm', '-q', '--cached', 'd0/s0/f0.txt'], READ),
    ('ls-files', ['ls-files'], READ),
    ('write-tree', ['write-tree'], 'fatal: den: invalid_index'),
    ('mv', ['mv', 'd0/s0/f0.txt', 'd0/s0/g.txt'], READ),
    ('restore-staged', ['restore', '--staged', 'd0/s0/f0.txt'], READ),
    ('switch-detach', ['switch', '--detach'], CANNOT),
    ('merge', ['merge', 'main'], READ),
]


def state(repo):
    """The index's bytes, HEAD, every file under .git/objects with its bytes' digest, and the work tree's files."""
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    objects = sorted((str(p.relative_to(repo)), digest(p)) for p in (repo / '.git/objects').rglob('*') if p.is_file())
    work = sorted((str(p.relative_to(repo)), digest(p)) for p in repo.rglob('*')
                  if p.is_file() and '.git' not in p.relative_to(repo).parts)
    return dict(index=digest(repo / '.git/index'), head=(repo / '.git/HEAD').read_text(), objects=objects, work=work)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    den = root / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit(f'FAIL index-damage-input: build target/{a.tier}/den first')
    damaged = runpy.run_path(str(root / 'tools/index-tree-test.py'))['damaged']
    out = root / 'target/runs' / ('index-damage-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    def run(argv, cwd):
        p = subprocess.run([str(x) for x in argv], cwd=cwd, capture_output=True, timeout=120)
        assert p.returncode == 0, (argv, p.stdout[-300:], p.stderr[-300:])

    base = out / 'base'
    run([git, 'init', '-q', '-b', 'main', base], out)
    for i in range(12):
        f = base / f'd{i % 3}' / f's{i % 2}' / f'f{i}.txt'
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f'{i}\n')
    run([git, 'add', '.'], base)
    run([git, 'commit', '-qm', 'base'], base)
    run([git, 'read-tree', 'HEAD'], base)
    subprocess.run([git, 'update-index', '-q', '--refresh'], cwd=base, capture_output=True)
    bad = damaged((base / '.git/index').read_bytes())
    failures = 0
    for name, argv, message in ROWS:
        work = out / name
        shutil.copytree(base, work, symlinks=True)
        (work / '.git/index').write_bytes(bad)
        if name == 'stash':
            (work / 'd0/s0/f0.txt').write_text('changed\n')
        before = state(work)
        p = subprocess.run([str(den), *argv], cwd=work, capture_output=True, timeout=120)
        stderr = p.stderr.decode(errors='replace').strip()
        after = state(work)
        why = []
        if p.returncode != 128:
            why.append(f'exit {p.returncode}, not 128')
        if stderr != message:
            why.append(f'stderr {stderr!r}, not {message!r}')
        if p.stdout:
            why.append(f'stdout {p.stdout[:120]!r}')
        changed = [k for k in before if before[k] != after[k]]
        if changed:
            why.append('changed ' + ', '.join(changed))
        failures += bool(why)
        print(('FAIL ' if why else 'PASS ') + f'index-damage-{name}: `{" ".join(argv)}` ' +
              ('; '.join(why) if why else f'refused at the read: exit 128, {message!r}, the repository unchanged'),
              flush=True)
        shutil.rmtree(work)
    print(f'index-damage: {len(ROWS)} rows, {failures} failures', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
