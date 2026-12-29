#!/usr/bin/env python3
"""Aligned replays avoid copying all plan.files into flat_files and scanning paths twice.

pick_replay, revert_replay and merge_command_with used to materialize a full
flat_files(plan.files) copy of every path in the repository and then run
replay_target twice across every entry even when only one file changed. A
separately compiled copy counts flat_files and replay_target calls beside the
pinned Git 2.56.0.

  aflat-work-*       flat_files=0 and replay_target=0 on aligned clean/conflicted pick, revert, merge
  aflat-state-*      complete state equals Git's
  aflat-fallback-add adding a file falls back cleanly and equals Git's complete state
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
    'pick': ('clean', ['cherry-pick', 'side']),
    'revert': ('clean', ['revert', '--no-edit', 'HEAD']),
    'merge': ('clean', MERGE),
    'pick-conflict': ('conflict', ['cherry-pick', 'side']),
    'revert-conflict': ('undo', ['revert', '--no-edit', 'side']),
    'merge-conflict': ('conflict', MERGE),
}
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

    enter('refcmd/merge.lu', 'flat_files', '    eprint("AFLAT flat_files")\n')
    enter('worktree/replay.lu', 'replay_target', '    eprint("AFLAT replay_target")\n')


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
        if kind == 'add':
            (repo / 'd0/added.txt').write_text('new file\n')
            run(repo, 'add', 'd0/added.txt')
            run(repo, 'commit', '-qm', 'add')
        else:
            (repo / 'd0/a').write_text('incoming\n')
            run(repo, 'commit', '-qam', 'side')
        if kind == 'undo':
            run(repo, 'checkout', '-qB', 'main', 'side')
        else:
            run(repo, 'checkout', '-q', 'main')
        (repo / ('d1/b' if kind in ('clean', 'add') else 'd0/a')).write_text('local\n')
        run(repo, 'commit', '-qam', 'local')
        return repo

    seeds = {kind: seed(kind) for kind in ('clean', 'conflict', 'undo', 'add')}

    def prepare(kind, name):
        repo = root / name
        if repo.exists():
            shutil.rmtree(repo)
        shutil.copytree(seeds[kind], repo, symlinks=True)
        for path in PATHS:
            os.utime(repo / path, (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'update-index', '--refresh')
        run(repo, 'write-tree')
        assert run(repo, 'status', '--porcelain') == b''
        return repo

    def act(repo, args):
        got = oracle['capture']([den, *args], repo, index_proof=True)
        err, flat_calls, target_calls = bytearray(), 0, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line == b'AFLAT flat_files\n':
                flat_calls += 1
            elif line == b'AFLAT replay_target\n':
                target_calls += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, flat_calls, target_calls, bytes(err)

    for name, (kind, args) in CASES.items():
        expected = oracle['capture']([git, *args], prepare(kind, 'git-' + name), index_proof=True)
        assert expected['status'] == (0 if kind == 'clean' else 1), (name, expected['stderr'])
        got, flat_calls, target_calls, err = act(prepare(kind, 'den-' + name), args)
        report(
            'aflat-work-' + name,
            flat_calls == 0 and target_calls == 0,
            f'flat_files={flat_calls} replay_target={target_calls}; want 0, 0',
        )
        report(
            'aflat-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    args = ['cherry-pick', 'side']
    expected = oracle['capture']([git, *args], prepare('add', 'git-add'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']
    got, flat_calls, target_calls, err = act(prepare('add', 'den-add'), args)
    ok = flat_calls >= 1 and oracle['equivalent'](expected, got, 'index-stat-proven')
    report('aflat-fallback-add', ok, f'exit={got["status"]} flat_files={flat_calls} {err[:120]!r}')

    print(f'replay-aligned-flat-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 13)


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
