#!/usr/bin/env python3
"""index.build_trees serializes trees in linear index order and omits bodies for proofs.

index.build_trees used to delegate each directory to object.build_tree (which
runs quadratic duplicate checks and reverse-order insertion sort over sibling
directories) and always retained every TreeObject body even when replay_pass
needed only the root id and TREE cache. A separately compiled copy counts
object.build_tree calls and retained TreeObject bodies inside replay_pass beside
the pinned Git 2.56.0, including sibling names that cross '-', '.', '/' and '0'.

  btree-work-*         zero object.build_tree calls across pick, revert and merge
  btree-pass-bodies    zero TreeObject bodies retained inside revert's replay_pass
  btree-state-*        complete state equals Git's, including '-', '.', '/', '0' siblings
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
CASES = {
    'pick': ['cherry-pick', 'side'],
    'revert': ['revert', '--no-edit', 'HEAD'],
    'merge': MERGE,
}
# Include sibling names whose byte order differs from Git tree order when
# directory trailing '/' (47) crosses '-' (45), '.' (46) and '0' (48).
TRICKY = [
    'a', 'a-file', 'a.file', 'a0file',
    'a-dir/f', 'a.dir/f', 'a0dir/f',
    'b-file', 'b.file', 'b/f', 'b0file',
]
PATHS = TRICKY + [f'd{i:02}/f{j}.txt' for i in range(64) for j in range(2)]


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)

    def change(path, old, new):
        f = src / path
        s = f.read_text()
        assert s.count(old) == 1, (path, old)
        f.write_text(s.replace(old, new))

    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1, (path, name)
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])

    enter('object/tree.lu', 'build_tree', '    eprint("BTREE object_build_tree")\n')
    t = src / 'index/trees.lu'
    ts = t.read_text()
    needle = '(mut objects).push(TreeObject {'
    assert ts.count(needle) == 1, needle
    t.write_text(ts.replace(needle, 'eprint("BTREE body")\n        ' + needle))
    line = '        ready = replay_entries(ctx, value, expected, written, proven) else false\n'
    change('worktree/replay.lu', line,
           '        eprint("BTREE pass_begin")\n' + line + '        eprint("BTREE pass_end")\n')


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

    seed = root / 'seed'
    seed.mkdir()
    run(seed, 'init', '-q', '--template=', '-b', 'main')
    run(seed, 'config', 'maintenance.auto', 'false')
    run(seed, 'config', 'gc.auto', '0')
    run(seed, 'config', 'index.version', '2')
    for path in PATHS:
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(f'{path} original\n')
    run(seed, 'add', '.')
    run(seed, 'commit', '-qm', 'base')
    run(seed, 'checkout', '-qb', 'side')
    (seed / 'b/f').write_text('incoming\n')
    run(seed, 'commit', '-qam', 'side')
    run(seed, 'checkout', '-q', 'main')
    (seed / 'd01/f0.txt').write_text('local\n')
    run(seed, 'commit', '-qam', 'local')

    def prepare(name):
        repo = root / name
        if repo.exists():
            shutil.rmtree(repo)
        shutil.copytree(seed, repo, symlinks=True)
        for path in PATHS:
            os.utime(repo / path, (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'update-index', '--refresh')
        run(repo, 'write-tree')
        assert run(repo, 'status', '--porcelain') == b''
        return repo

    def act(repo, args):
        got = oracle['capture']([den, *args], repo, index_proof=True)
        err, marks, pass_bodies, in_pass = bytearray(), [], 0, False
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'BTREE '):
                tag = line[6:].strip().decode()
                if tag == 'pass_begin':
                    in_pass = True
                elif tag == 'pass_end':
                    in_pass = False
                else:
                    marks.append(tag)
                    if in_pass and tag == 'body':
                        pass_bodies += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, marks, pass_bodies, bytes(err)

    for name, args in CASES.items():
        expected = oracle['capture']([git, *args], prepare('git-' + name), index_proof=True)
        assert expected['status'] == 0, (name, expected['stderr'])
        got, marks, pass_bodies, err = act(prepare('den-' + name), args)
        obt = marks.count('object_build_tree')
        report('btree-work-' + name, obt == 0, f'object_build_tree={obt}; want 0')
        if name == 'revert':
            report('btree-pass-bodies', pass_bodies == 0, f'pass_bodies={pass_bodies}; want 0')
        report(
            'btree-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    print(f'index-build-tree-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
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
