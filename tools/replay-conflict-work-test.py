#!/usr/bin/env python3
"""conflict_index batches stages and invalidates TREE without reparsing the cache.

Recording conflict stages used to call index.invalidate_tree once per stage
entry (parsing and sorting the whole TREE cache and copying the whole index
each time) and rebuild the entire entry list once per stage through UTF-8.
A separately compiled copy counts invalidate_tree and parse_cache_counted
calls inside conflict_index beside the pinned Git 2.56.0.

  conflict-work-*        zero invalidate_tree and parse_cache_counted calls
                         inside conflict_index for single-file and multi-file
                         conflicts across pick, revert and merge
  conflict-state-*       complete state and exact TREE bytes equal Git's
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MERGE = ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side']
CASES = {
    'pick': ('one', ['cherry-pick', 'side']),
    'revert': ('undo', ['revert', '--no-edit', 'side']),
    'merge': ('one', MERGE),
    'pick-multi': ('multi', ['cherry-pick', 'side']),
    'merge-multi': ('multi', MERGE),
}
PATHS = ['d0/a', 'd1/b', 'd2/s2/f2'] + [f'd{i % 8}/s{i % 3}/f{i}' for i in range(46)]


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

    enter('index/extensions.lu', 'invalidate_tree', '    eprint("CWORK invalidate")\n')
    enter('index/extensions.lu', 'parse_cache_counted', '    eprint("CWORK parse_cache")\n')
    for file in ('refcmd/pick.lu', 'refcmd/revert.lu', 'refcmd/merge.lu'):
        line = '    conflict_index(mut tx.value, plan.stages)?\n'
        change(file, line, '    eprint("CWORK begin")\n' + line + '    eprint("CWORK end")\n')


def tree_ext(raw):
    assert raw[:8] == b'DIRC' + struct.pack('>I', 2)
    at = 12
    for _ in range(struct.unpack('>I', raw[8:12])[0]):
        end = raw.index(b'\0', at + 62) + 1
        at += (end - at + 7) // 8 * 8
    while at < len(raw) - 20:
        size = struct.unpack('>I', raw[at + 4:at + 8])[0]
        if raw[at:at + 4] == b'TREE':
            return raw[at + 8:at + 8 + size]
        at += 8 + size
    return None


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

        def write_commit(edits, message):
            for path, body in edits:
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(body + '\n')
                run(repo, 'add', path)
            run(repo, 'commit', '-qm', message)

        for path in PATHS:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(f'{path} original\n')
        run(repo, 'add', '.')
        write_commit([('d0/a', 'first'), ('d1/b', 'first'), ('d2/s2/f2', 'first')], 'base')
        targets = ['d0/a', 'd1/b', 'd2/s2/f2'] if kind == 'multi' else ['d0/a']
        run(repo, 'checkout', '-qb', 'side')
        write_commit([(p, 'incoming ' + p) for p in targets], 'side')
        if kind == 'undo':
            run(repo, 'checkout', '-qB', 'main')
        else:
            run(repo, 'checkout', '-q', 'main')
        write_commit([(p, 'local ' + p) for p in targets], 'local')
        return repo

    seeds = {kind: seed(kind) for kind in ('one', 'undo', 'multi')}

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
        err, inside, marks = bytearray(), False, []
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'CWORK '):
                tag = line[6:].strip().decode()
                if tag == 'begin':
                    inside = True
                elif tag == 'end':
                    inside = False
                elif inside:
                    marks.append(tag)
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, marks, bytes(err)

    for name, (kind, args) in CASES.items():
        git_repo = prepare(kind, 'git-' + name)
        expected = oracle['capture']([git, *args], git_repo, index_proof=True)
        assert expected['status'] == 1, (name, expected['stderr'])
        want_tree = tree_ext((git_repo / '.git/index').read_bytes())

        den_repo = prepare(kind, 'den-' + name)
        got, marks, err = act(den_repo, args)
        got_tree = tree_ext((den_repo / '.git/index').read_bytes())
        invalidates = marks.count('invalidate')
        parses = marks.count('parse_cache')
        report(
            'conflict-work-' + name,
            invalidates == 0 and parses == 0,
            f'invalidate={invalidates} parse_cache={parses}; want 0, 0',
        )
        same_state = oracle['equivalent'](expected, got, 'index-stat-proven')
        same_tree = got_tree == want_tree
        report(
            'conflict-state-' + name,
            same_state and same_tree,
            f'exit={got["status"]} state={same_state} tree={same_tree} {err[:160]!r}',
        )

    print(f'replay-conflict-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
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
