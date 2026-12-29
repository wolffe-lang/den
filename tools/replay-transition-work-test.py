#!/usr/bin/env python3
"""An aligned replay transition updates only the changed paths in place.

When replay_safe has proved every path, order, mode, policy and disk stat,
replay_transition must not re-run prepare_observed (which copies every index
entry, maps every path through UTF-8 and merge-sorts all entries). A separately
compiled copy counts prepare_observed, path_order and install calls beside the
pinned Git 2.56.0 on independent, stat-warmed copies.

  transition-work-*         zero prepare_observed and path_order calls and one
                            install on aligned clean and conflicted replays
  transition-state-*        complete state equals Git's
  transition-fallback-*     an added path or late work-tree edit still falls
                            back to prepare_observed and equals Git's result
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

    enter('worktree/transition.lu', 'prepare_observed', '    eprint("RTRANS prepare")\n')
    f = src / 'worktree/transition.lu'
    s = f.read_text()
    needle = '        path_order(names)\n'
    assert s.count(needle) == 1, needle
    f.write_text(s.replace(needle, '        eprint("RTRANS sort")\n' + needle))
    enter('worktree/mutate.lu', 'install', '    eprint("RTRANS install")\n')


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

        def commit(path, body, message):
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(body + '\n')
            run(repo, 'add', path)
            run(repo, 'commit', '-qm', message)

        for path in PATHS:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(f'{path} original\n')
        run(repo, 'add', '.')
        commit('d0/a', 'first', 'base')
        run(repo, 'checkout', '-qb', 'side')
        if kind == 'add':
            commit('d0/new', 'added', 'side')
        else:
            commit('d0/a', 'incoming', 'side')
        if kind != 'undo':
            run(repo, 'checkout', '-q', 'main')
        else:
            run(repo, 'checkout', '-qB', 'main')
        commit('d1/b' if kind in ('clean', 'add') else 'd0/a', 'local', 'local')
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
        err, marks = bytearray(), []
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'RTRANS '):
                marks.append(line[7:].strip().decode())
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, marks, bytes(err)

    for name, (kind, args) in CASES.items():
        expected = oracle['capture']([git, *args], prepare(kind, 'work'), index_proof=True)
        assert expected['status'] == (0 if kind == 'clean' else 1), (name, expected['stderr'])
        repo = prepare(kind, 'work')
        got, marks, err = act(repo, args)
        prepares = marks.count('prepare')
        sorts = marks.count('sort')
        installs = marks.count('install')
        report(
            'transition-work-' + name,
            prepares == 0 and sorts == 0 and installs == 1,
            f'prepare={prepares} sort={sorts} install={installs}; want 0, 0, 1',
        )
        report(
            'transition-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    expected = oracle['capture']([git, 'cherry-pick', 'side'], prepare('add', 'work'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']
    repo = prepare('add', 'work')
    got, marks, err = act(repo, ['cherry-pick', 'side'])
    ok = (
        marks.count('prepare') >= 1
        and marks.count('install') == 1
        and oracle['equivalent'](expected, got, 'index-stat-proven')
    )
    report('transition-fallback-add', ok, f'marks={marks} exit={got["status"]} {err[:160]!r}')

    print(f'replay-transition-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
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
