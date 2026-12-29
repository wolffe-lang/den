#!/usr/bin/env python3
"""replay_entries and replay_commit_diff read HEAD's tree OID without inflating HEAD's root tree.

worktree.tree_id reads both the commit object and the entire root tree object to
verify its type, then discards the inflated root tree. replay_entries and
replay_commit_diff called tree_id right beside code that already reads and checks
HEAD's root tree. A separately compiled copy counts tree_id calls inside
replay_entries and replay_commit_diff beside the pinned Git 2.56.0.

  rroot-work-pick     zero tree_id calls in replay_entries/replay_commit_diff on clean pick
  rroot-work-revert   zero tree_id calls in replay_entries/replay_commit_diff on clean revert
  rroot-work-merge    zero tree_id calls in replay_entries on clean merge
  rroot-empty-pick    empty --allow-empty pick still verifies HEAD tree via tree_id and equals Git
  rroot-state-*       complete state equals Git's
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATHS = ['d0/a', 'd1/b'] + [f'd{i % 8}/s{i % 3}/f{i}' for i in range(46)]


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)

    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1, (path, name)
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])

    enter('worktree/replay.lu', 'replay_entries', '    eprint("RROOT enter")\n    defer eprint("RROOT exit")\n')
    enter('worktree/replay.lu', 'replay_commit_diff', '    eprint("RROOT enter")\n    defer eprint("RROOT exit")\n')
    enter('worktree/model.lu', 'tree_id', '    eprint("RROOT tree_id")\n')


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
    (seed / 'd0/a').write_text('incoming\n')
    run(seed, 'commit', '-qam', 'side')
    run(seed, 'checkout', '-q', 'main')
    (seed / 'd1/b').write_text('local\n')
    run(seed, 'commit', '-qam', 'local')
    run(seed, 'checkout', '-qb', 'empty-branch')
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
        err, depth, tree_id_calls = bytearray(), 0, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'RROOT '):
                tag = line[6:].strip().decode()
                if tag == 'enter':
                    depth += 1
                elif tag == 'exit':
                    depth -= 1
                elif tag == 'tree_id' and depth > 0:
                    tree_id_calls += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, tree_id_calls, bytes(err)

    cases = (
        ('pick', ['cherry-pick', 'side']),
        ('revert', ['revert', '--no-edit', 'HEAD']),
        ('merge', ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side']),
    )
    for name, args in cases:
        expected = oracle['capture']([git, *args], prepare('git-' + name), index_proof=True)
        assert expected['status'] == 0, (name, expected['stderr'])
        got, calls, err = act(prepare('den-' + name), args)
        report('rroot-work-' + name, calls == 0, f'tree_id_calls={calls}; want 0')
        report(
            'rroot-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    args = ['cherry-pick', '--allow-empty', 'empty-branch']
    expected = oracle['capture']([git, *args], prepare('git-empty'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']
    got, calls, err = act(prepare('den-empty'), args)
    ok = calls == 1 and oracle['equivalent'](expected, got, 'index-stat-proven')
    report('rroot-empty-pick', ok, f'exit={got["status"]} tree_id_calls={calls}; want 1 {err[:120]!r}')

    print(f'replay-root-read-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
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
