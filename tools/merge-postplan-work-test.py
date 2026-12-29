#!/usr/bin/env python3
"""Merge post-plan releases tree bodies, matches trees linearly and diffs stat rows.

A true merge used to copy all merged TreeObject bodies out of region assembling
(assembled_trees), match theirs against ours directories with a nested quadratic
loop in read_changed_trees, and copy every unchanged file of before and after
for commit.change_rows in merge_stat. A separately compiled copy counts those
operations beside the pinned Git 2.56.0.

  merge-work-assembled-root   merge releases tree bodies via assembled_root
  merge-work-changed-trees    linear tree matching in read_changed_trees
  merge-work-stat-rows        merge_stat passes only differing entries to change_rows
  merge-work-state-*          complete state equals Git's (edit, rename/mode, conflict)
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MERGE = ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side']
DIRS = 64
PATHS = [f'd{i:02}/f{j}.txt' for i in range(DIRS) for j in range(2)]


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)

    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1, (path, name)
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])

    enter('refcmd/pick.lu', 'assembled_root', '    eprint("MWORK assembled_root")\n')
    merge_src = (src / 'refcmd/merge.lu').read_text()
    if 'fn same_name(' in merge_src:
        enter('refcmd/merge.lu', 'same_name', '    eprint("MWORK cmp")\n')
    if 'fn tree_entry_compare(' in merge_src:
        enter('refcmd/merge.lu', 'tree_entry_compare', '    eprint("MWORK cmp")\n')
    enter('commit/summary.lu', 'change_rows', '    eprint("MWORK rows {before.len} {after.len}")\n')


def rows(git, den, root):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    failed, count = [], 0
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'

    def run(repo, *args):
        return subprocess.run([git, *args], cwd=repo, capture_output=True, check=True, timeout=60).stdout

    def report(name, ok, detail):
        nonlocal count
        count += 1
        if not ok:
            failed.append(name)
        print('PASS' if ok else 'FAIL', name, detail, flush=True)

    def seed(kind):
        repo = root / ('seed-' + kind)
        repo.mkdir()
        run(repo, 'init', '-q', '--template=', '-b', 'main')
        run(repo, 'config', 'maintenance.auto', 'false')
        run(repo, 'config', 'gc.auto', '0')
        run(repo, 'config', 'index.version', '2')
        for path in PATHS:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(f'{path} original\n')
        run(repo, 'add', '.')
        run(repo, 'commit', '-qm', 'base')
        run(repo, 'checkout', '-qb', 'side')
        if kind == 'edit':
            (repo / 'd00/f0.txt').write_text('incoming\n')
            run(repo, 'add', 'd00/f0.txt')
        elif kind == 'structural':
            (repo / 'd00/f0.txt').unlink()
            (repo / 'd00/f1.txt').chmod(0o755)
            (repo / 'd02/added.txt').write_text('brand new file\n')
            run(repo, 'add', '-A')
        else:
            (repo / 'd00/f0.txt').write_text('incoming\n')
            run(repo, 'add', 'd00/f0.txt')
        run(repo, 'commit', '-qm', 'side')
        run(repo, 'checkout', '-q', 'main')
        if kind == 'conflict':
            (repo / 'd00/f0.txt').write_text('local\n')
            run(repo, 'add', 'd00/f0.txt')
        else:
            (repo / 'd01/f0.txt').write_text('local\n')
            run(repo, 'add', 'd01/f0.txt')
        run(repo, 'commit', '-qm', 'local')
        return repo

    seeds = {kind: seed(kind) for kind in ('edit', 'structural', 'conflict')}

    def prepare(kind, name):
        repo = root / name
        if repo.exists():
            shutil.rmtree(repo)
        shutil.copytree(seeds[kind], repo, symlinks=True)
        for p in repo.rglob('*.txt'):
            os.utime(p, (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'update-index', '--refresh')
        run(repo, 'write-tree')
        assert run(repo, 'status', '--porcelain') == b''
        return repo

    def act(repo):
        got = oracle['capture']([den, *MERGE], repo, index_proof=True)
        err, marks = bytearray(), []
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'MWORK '):
                marks.append(line[6:].strip().decode())
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, marks, bytes(err)

    for kind in ('edit', 'structural', 'conflict'):
        expected = oracle['capture']([git, *MERGE], prepare(kind, 'git-' + kind), index_proof=True)
        assert expected['status'] == (1 if kind == 'conflict' else 0), (kind, expected['stderr'])
        got, marks, err = act(prepare(kind, 'den-' + kind))
        same = oracle['equivalent'](expected, got, 'index-stat-proven')
        report('merge-work-state-' + kind, same, f'exit={got["status"]} {err[:160]!r}')
        if kind == 'edit':
            assembled = marks.count('assembled_root')
            cmps = marks.count('cmp')
            row_marks = [m for m in marks if m.startswith('rows ')]
            report('merge-work-assembled-root', assembled == 1, f'assembled_root={assembled}; want 1')
            report('merge-work-changed-trees', cmps <= 4 * DIRS, f'cmp={cmps}; bound {4 * DIRS}')
            ok_rows = len(row_marks) == 1 and all(int(x) == 0 for x in row_marks[0].split()[1:])
            report('merge-work-stat-rows-edit', ok_rows, f'rows={row_marks}; want ["rows 0 0"]')
        elif kind == 'structural':
            row_marks = [m for m in marks if m.startswith('rows ')]
            ok_rows = len(row_marks) == 1 and all(int(x) <= 4 for x in row_marks[0].split()[1:])
            report('merge-work-stat-rows-structural', ok_rows, f'rows={row_marks}; want <= 4 each')

    print(f'merge-postplan-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 7)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', required=True)
    args = ap.parse_args()
    git = os.environ['DEN_GIT']
    runpy.run_path(str(ROOT / 'tools/work-oracle.py'))['require_git'](git)
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as td:
        temp = Path(td)
        mark(temp / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', temp / 'src/den.lu', '-o', temp / 'den'], check=True)
        return rows(git, temp / 'den', temp)


if __name__ == '__main__':
    raise SystemExit(main())
