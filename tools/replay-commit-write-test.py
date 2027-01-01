#!/usr/bin/env python3
"""Unchanged replay commits verify recorded trees without parsing TREE or rewriting index.

Inside commit.dispatch for a clean cherry-pick or revert, the locked index is
byte-for-byte the file pick_replay/revert_replay just installed and synced,
with a proven TREE record and zero refreshed files. It used to parse TREE twice
(recorded_trees and cached_trees), build two hex maps in stored_secured, and
re-serialize and rewrite the identical index. A separately compiled copy counts
parse_cache_counted and serialize_for_write calls inside commit.dispatch beside
the pinned Git 2.56.0, and checks that a missing tree still triggers rebuild.

  cwrite-work-pick      zero parse_cache and zero serialize_for_write in pick commit
  cwrite-work-revert    zero parse_cache and zero serialize_for_write in revert commit
  cwrite-work-commit    zero serialize_for_write in an ordinary commit, whose index is written from its value
  cwrite-missing-tree   deleted root tree before commit is rebuilt and passes fsck
  cwrite-state-*        complete state equals Git's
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

    enter('index/extensions.lu', 'parse_cache_counted', '    eprint("CWRITE parse_cache")\n')
    enter('index/index.lu', 'serialize_for_write', '    eprint("CWRITE serialize")\n')
    enter(
        'commit/command.lu',
        'dispatch',
        '    eprint("CWRITE commit_begin")\n'
        '    if (env_get("DEN_CWRITE_MISSING") else "") != "" {\n'
        '        fs.remove(env_get("DEN_CWRITE_MISSING") else "")?\n'
        '    }\n',
    )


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

    def act(repo, args, missing=''):
        os.environ['DEN_CWRITE_MISSING'] = missing
        got = oracle['capture']([den, *args], repo, index_proof=True)
        os.environ['DEN_CWRITE_MISSING'] = ''
        err, in_commit, parses, writes = bytearray(), False, 0, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'CWRITE '):
                tag = line[7:].strip().decode()
                if tag == 'commit_begin':
                    in_commit = True
                elif in_commit and tag == 'parse_cache':
                    parses += 1
                elif in_commit and tag == 'serialize':
                    writes += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, parses, writes, bytes(err)

    for name, args in (('pick', ['cherry-pick', 'side']), ('revert', ['revert', '--no-edit', 'HEAD'])):
        expected = oracle['capture']([git, *args], prepare('git-' + name), index_proof=True)
        assert expected['status'] == 0, (name, expected['stderr'])
        got, parses, writes, err = act(prepare('den-' + name), args)
        report(
            'cwrite-work-' + name,
            parses == 0 and writes == 0,
            f'parse_cache={parses} serialize={writes}; want 0, 0',
        )
        report(
            'cwrite-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    def prep_ordinary(name):
        repo = prepare(name)
        (repo / 'd0/a').write_text('staged ordinary change\n')
        os.utime(repo / 'd0/a', (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'add', 'd0/a')
        return repo

    expected = oracle['capture']([git, 'commit', '-m', 'ordinary'], prep_ordinary('git-commit'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']
    got, parses, writes, err = act(prep_ordinary('den-commit'), ['commit', '-m', 'ordinary'])
    report('cwrite-work-commit', writes == 0, f'serialize={writes}; want 0')
    report(
        'cwrite-state-commit',
        oracle['equivalent'](expected, got, 'index-stat-proven'),
        f'exit={got["status"]} {err[:160]!r}',
    )

    ref_repo = prepare('ref')
    run(ref_repo, 'cherry-pick', 'side')
    root_tree = run(ref_repo, 'rev-parse', 'HEAD^{tree}').decode().strip()
    lost = f'.git/objects/{root_tree[:2]}/{root_tree[2:]}'
    repo = prepare('missing')
    got, parses, writes, err = act(repo, ['cherry-pick', 'side'], lost)
    fsck = subprocess.run([git, 'fsck', '--full', '--strict'], cwd=repo, capture_output=True, timeout=60)
    ok = (
        got['status'] == 0
        and (repo / lost).exists()
        and fsck.returncode == 0
        and run(repo, 'rev-parse', 'HEAD^{tree}').decode().strip() == root_tree
    )
    report('cwrite-missing-tree', ok, f'exit={got["status"]} exists={(repo / lost).exists()} fsck={fsck.returncode} {err[:160]!r}')

    print(f'replay-commit-write: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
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
