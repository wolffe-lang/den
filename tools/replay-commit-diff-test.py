#!/usr/bin/env python3
"""Direct replay commits diff HEAD against the proven TREE without flattening the repo.

commit.dispatch used to flatten all of HEAD into snapshot.head_entries and copy
all of tx.value twice via flat_index(tx.value) even when the locked index held a
proven TREE record and only one file differed. A separately compiled copy counts
flat_index calls and the entry counts passed to commit summary changes() beside
the pinned Git 2.56.0.

  cdiff-work-pick        zero flat_index calls and <= 2 entries per side on pick
  cdiff-work-revert      zero flat_index calls and <= 2 entries per side on revert
  cdiff-work-mode        zero flat_index calls and <= 2 entries per side on mode edit
  cdiff-work-empty       zero flat_index calls on --allow-empty pick
  cdiff-work-commit      one flat_index call (not two) on ordinary commit
  cdiff-state-*          complete state equals Git's
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRICKY = [
    'a', 'a-file', 'a.file', 'a0file',
    'a-dir/f', 'a.dir/f', 'a0dir/f',
    'b-file', 'b.file', 'b/f', 'b0file',
]
PATHS = TRICKY + [f'd{i:02}/f{j}.txt' for i in range(48) for j in range(2)]


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)

    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1, (path, name)
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])

    enter('commit/command.lu', 'flat_index', '    eprint("CDIFF flat_index")\n')
    enter('commit/summary.lu', 'changes', '    eprint("CDIFF changes {before.len} {after.len}")\n')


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
    run(seed, 'checkout', '-qb', 'mode-branch', 'main')
    (seed / 'b/f').chmod(0o755)
    run(seed, 'add', 'b/f')
    run(seed, 'commit', '-qm', 'chmod')
    run(seed, 'checkout', '-q', 'main')
    (seed / 'd01/f0.txt').write_text('local\n')
    run(seed, 'commit', '-qam', 'local')
    run(seed, 'checkout', '-qb', 'empty-branch', 'main')
    run(seed, 'commit', '--allow-empty', '-qm', 'empty')
    run(seed, 'checkout', '-q', 'main')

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
        err, flats, change_sizes = bytearray(), 0, []
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'CDIFF '):
                tag = line[6:].strip().decode()
                if tag == 'flat_index':
                    flats += 1
                elif tag.startswith('changes '):
                    parts = tag.split()
                    change_sizes.append((int(parts[1]), int(parts[2])))
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, flats, change_sizes, bytes(err)

    cases = [
        ('pick', ['cherry-pick', 'side'], 0, 1),
        ('revert', ['revert', '--no-edit', 'HEAD'], 0, 1),
        ('mode', ['cherry-pick', 'mode-branch'], 0, 1),
        ('empty', ['cherry-pick', '--allow-empty', 'empty-branch'], 0, 0),
    ]
    for name, args, want_flats, want_side in cases:
        expected = oracle['capture']([git, *args], prepare('git-' + name), index_proof=True)
        assert expected['status'] == 0, (name, expected['stderr'])
        got, flats, sizes, err = act(prepare('den-' + name), args)
        ok_size = (
            (not sizes if want_side == 0 else False)
            or (len(sizes) == 1 and sizes[0][0] == want_side and sizes[0][1] == want_side)
        )
        report(
            'cdiff-work-' + name,
            flats == want_flats and ok_size,
            f'flat_index={flats} (want {want_flats}) changes={sizes} (want {want_side},{want_side})',
        )
        report(
            'cdiff-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    def prep_ordinary(name):
        repo = prepare(name)
        (repo / 'd00/f0.txt').write_text('staged ordinary change\n')
        os.utime(repo / 'd00/f0.txt', (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'add', 'd00/f0.txt')
        return repo

    args = ['commit', '-m', 'ordinary']
    expected = oracle['capture']([git, *args], prep_ordinary('git-commit'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']
    got, flats, sizes, err = act(prep_ordinary('den-commit'), args)
    report('cdiff-work-commit', flats == 1, f'flat_index={flats}; want 1')
    report(
        'cdiff-state-commit',
        oracle['equivalent'](expected, got, 'index-stat-proven'),
        f'exit={got["status"]} {err[:160]!r}',
    )

    print(f'replay-commit-diff: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 10)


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
