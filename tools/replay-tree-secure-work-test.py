#!/usr/bin/env python3
"""Incremental tree assembly filters inside OIDs before calling stored_secured_inside.

object.stored_secured_inside hashes every OID in inside into a hex map whenever
any dirty tree is already stored. Passing all 3 * D trees from base, ours and
theirs for 3 dirty directories hashed every tree in the repository. A separately
compiled copy counts oid.hex calls inside stored_secured_inside beside the
pinned Git 2.56.0.

  tsec-work-*    stored_secured_inside hashes only O(dirty) OIDs on clean/conflicted pick, revert, merge
  tsec-state-*   complete state equals Git's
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
PATHS = [f'd{i % 16:02}/s{(i // 16) % 4}/f{i:03}.txt' for i in range(128)]


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)

    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1, (path, name)
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])

    enter('object/store.lu', 'stored_secured_inside', '    eprint("TSEC enter")\n    defer eprint("TSEC exit")\n')
    enter('oid/oid.lu', 'hex', '    eprint("TSEC hex")\n')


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
        (repo / PATHS[0]).write_text('incoming\n')
        run(repo, 'commit', '-qam', 'side')
        if kind == 'undo':
            run(repo, 'checkout', '-qB', 'main', 'side')
        else:
            run(repo, 'checkout', '-q', 'main')
        (repo / (PATHS[1] if kind == 'clean' else PATHS[0])).write_text('local\n')
        run(repo, 'commit', '-qam', 'local')
        return repo

    seeds = {kind: seed(kind) for kind in ('clean', 'conflict', 'undo')}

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
        err, depth, hex_calls = bytearray(), 0, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'TSEC '):
                tag = line[5:].strip().decode()
                if tag == 'enter':
                    depth += 1
                elif tag == 'exit':
                    depth -= 1
                elif tag == 'hex' and depth > 0:
                    hex_calls += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, hex_calls, bytes(err)

    for name, (kind, args) in CASES.items():
        expected = oracle['capture']([git, *args], prepare(kind, 'git-' + name), index_proof=True)
        assert expected['status'] == (0 if kind == 'clean' else 1), (name, expected['stderr'])
        got, hex_calls, err = act(prepare(kind, 'den-' + name), args)
        report('tsec-work-' + name, hex_calls <= 12, f'secure_hex={hex_calls}; want <= 12')
        report(
            'tsec-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    print(f'replay-tree-secure-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 12)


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
