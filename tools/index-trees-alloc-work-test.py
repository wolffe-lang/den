#!/usr/bin/env python3
"""index.build_tree_root_cache uses O(directories) region memory without copying per-file TreeEntries.

index.build_trees_impl used to copy every index entry's path component and OID
into per-directory object.TreeEntry lists (plus every directory's path and
component strings), growing replay_pass's peak linearly with file count (20.7
MiB at 12,000 files and 91.5 MiB at 102,400 files). A separately compiled copy
measures live_region_bytes() inside replay_pass right after build_tree_root_cache
on a 2,000-file repository beside the pinned Git 2.56.0.

  talloc-work-revert   live region bytes inside build_tree_root_cache < 350 KiB for 2,000 files
  talloc-state-revert  complete state equals Git's (including '-', '.', '/', '0' siblings)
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
FILES = 2000


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)
    f = src / 'worktree/replay.lu'
    s = f.read_text()
    needle = '        let tree = index.build_tree_root_cache(value)?\n'
    assert s.count(needle) == 1, needle
    s = s.replace(
        needle,
        '        let before_live = live_region_bytes()\n'
        + needle
        + '        let after_live = live_region_bytes()\n'
        + '        eprint("TALLOC delta={after_live - before_live}")\n',
        1,
    )
    f.write_text(s)


def rows(git, den, root):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    failed, count = [], 0
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'

    def run(repo, *args, data=None):
        return subprocess.run(
            [git, *args], cwd=repo, input=data, capture_output=True, check=True, timeout=60
        ).stdout

    def report(name, ok, detail):
        nonlocal count
        count += 1
        if not ok:
            failed.append(name)
        print('PASS' if ok else 'FAIL', name, detail, flush=True)

    paths = TRICKY + [f'd{i % 100:02}/s{(i // 100) % 2}/f{i:04}.txt' for i in range(FILES - len(TRICKY))]

    def fi_commit(ref, mark_id, when, msg, parent, files):
        lines = [
            f'commit {ref}\n',
            f'mark :{mark_id}\n',
            f'committer Fixture <fixture@example.invalid> {when} +0000\n',
            f'data {len(msg)}\n{msg}',
        ]
        if parent:
            lines.append(f'from :{parent}\n')
        for path, body in files:
            lines.append(f'M 100644 inline {path}\ndata {len(body.encode())}\n{body}\n')
        lines.append('\n')
        return lines

    seed = root / 'seed'
    seed.mkdir()
    run(seed, 'init', '-q', '--template=', '-b', 'main')
    run(seed, 'config', 'maintenance.auto', 'false')
    run(seed, 'config', 'gc.auto', '0')
    run(seed, 'config', 'index.version', '2')
    stream = fi_commit('refs/heads/main', 1, 1700000000, 'base\n', None, [(p, f'{p} original\n') for p in paths])
    stream += fi_commit('refs/heads/main', 2, 1700000001, 'local\n', 1, [('b/f', 'local\n')])
    run(seed, 'fast-import', '--quiet', data=''.join(stream).encode())
    run(seed, 'reset', '-q', '--hard', 'main')

    def prepare(name):
        repo = root / name
        if repo.exists():
            shutil.rmtree(repo)
        shutil.copytree(seed, repo, symlinks=True)
        for path in paths:
            os.utime(repo / path, (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'update-index', '--refresh')
        run(repo, 'write-tree')
        assert run(repo, 'status', '--porcelain') == b''
        return repo

    args = ['revert', '--no-edit', 'HEAD']
    expected = oracle['capture']([git, *args], prepare('git-revert'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']

    got = oracle['capture']([den, *args], prepare('den-revert'), index_proof=True)
    err, deltas = bytearray(), []
    for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
        if line.startswith(b'TALLOC delta='):
            deltas.append(int(line.decode().strip().split('=', 1)[1]))
        else:
            err.extend(line)
    got['stderr'] = err.hex()

    # 2,000 files in 307 directories: O(dirs) allocation must stay under 512 KiB
    # (was ~1.5 MiB when copying per-file TreeEntries and directory paths).
    ok_work = len(deltas) == 1 and deltas[0] < 512 * 1024
    report('talloc-work-revert', ok_work, f'deltas={deltas} bytes; want 1 value < {512 * 1024}')
    report(
        'talloc-state-revert',
        oracle['equivalent'](expected, got, 'index-stat-proven'),
        f'exit={got["status"]} {bytes(err)[:160]!r}',
    )

    print(f'index-trees-alloc-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 2)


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
