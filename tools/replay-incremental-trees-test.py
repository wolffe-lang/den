#!/usr/bin/env python3
"""Incremental tree assembly hashes only dirty directories and skips eager cached_trees.

tree_objects used to copy all files into a blank index, rebuild and hash every
directory in the repository, and eagerly parse the entire TREE cache via
index.cached_trees before locking/assembling. When the locked index already has
a proven TREE record and the merged file list keeps the same path set, only
ancestors of changed files need to be serialized and hashed while unchanged
subtrees are verified present without parsing CacheNodes.

  itree-work-*         at most 6 tree hashes inside assembled_root (3 dirty dirs
                       built plus up to 3 written) and 0 cached_trees calls on
                       clean and conflicted replays
  itree-state-*        complete state equals Git's
  itree-missing-clean  a missing unchanged tree object triggers fallback rebuild
                       and passes git fsck --full --strict
  itree-fallback-add   an added path falls back cleanly and equals Git's state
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
    'pick': ('clean', ['cherry-pick', 'side']),
    'revert': ('clean', ['revert', '--no-edit', 'HEAD']),
    'merge': ('clean', MERGE),
    'pick-conflict': ('conflict', ['cherry-pick', 'side']),
    'revert-conflict': ('undo', ['revert', '--no-edit', 'side']),
    'merge-conflict': ('conflict', MERGE),
}
PATHS = [f'd{i:02}/s{j}/f{k}.txt' for i in range(32) for j in range(2) for k in range(2)]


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

    enter('object/raw.lu', 'identify', '    if kind == "tree" { eprint("ITREE hash") }\n')
    enter('index/extensions.lu', 'cached_trees', '    eprint("ITREE cached_trees")\n')
    enter('refcmd/pick.lu', 'assembled_root', '    eprint("ITREE asm_begin")\n')
    line = '    (mut out).pop() else |_| { return invalid_index }\n'
    change('refcmd/pick.lu', line, '    eprint("ITREE asm_end")\n' + line)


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
        for path in PATHS:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(f'{path} original\n')
        run(repo, 'add', '.')
        run(repo, 'commit', '-qm', 'base')
        run(repo, 'checkout', '-qb', 'side')
        if kind == 'add':
            (repo / 'd00/s0/added.txt').write_text('new file\n')
            run(repo, 'add', 'd00/s0/added.txt')
        else:
            (repo / 'd00/s0/f0.txt').write_text('incoming\n')
            run(repo, 'add', 'd00/s0/f0.txt')
        run(repo, 'commit', '-qm', 'side')
        if kind == 'undo':
            run(repo, 'checkout', '-qB', 'main')
        else:
            run(repo, 'checkout', '-q', 'main')
        target = 'd00/s0/f0.txt' if kind in ('conflict', 'undo') else 'd01/s0/f0.txt'
        (repo / target).write_text('local\n')
        run(repo, 'add', target)
        run(repo, 'commit', '-qm', 'local')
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
        err, in_asm, asm_hashes, cached = bytearray(), False, 0, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'ITREE '):
                tag = line[6:].strip().decode()
                if tag == 'asm_begin':
                    in_asm = True
                elif tag == 'asm_end':
                    in_asm = False
                elif tag == 'hash' and in_asm:
                    asm_hashes += 1
                elif tag == 'cached_trees':
                    cached += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, asm_hashes, cached, bytes(err)

    for name, (kind, args) in CASES.items():
        git_repo = prepare(kind, 'git-' + name)
        expected = oracle['capture']([git, *args], git_repo, index_proof=True)
        assert expected['status'] == (0 if kind == 'clean' else 1), (name, expected['stderr'])
        want_tree = tree_ext((git_repo / '.git/index').read_bytes())
        den_repo = prepare(kind, 'den-' + name)
        got, asm_hashes, cached, err = act(den_repo, args)
        got_tree = tree_ext((den_repo / '.git/index').read_bytes())
        report(
            'itree-work-' + name,
            asm_hashes <= 6 and cached == 0,
            f'asm_hashes={asm_hashes} cached_trees={cached}; want <= 6, 0',
        )
        same_state = oracle['equivalent'](expected, got, 'index-stat-proven')
        same_tree = got_tree == want_tree
        report(
            'itree-state-' + name,
            same_state and same_tree,
            f'exit={got["status"]} state={same_state} tree={same_tree} {err[:160]!r}',
        )

    # Missing unchanged loose tree object: must detect absence and rebuild/write it.
    repo = prepare('clean', 'missing-clean')
    clean_tree = run(repo, 'rev-parse', 'HEAD:d05/s1').decode().strip()
    lost = repo / '.git/objects' / clean_tree[:2] / clean_tree[2:]
    assert lost.exists(), lost
    lost.unlink()
    got, asm_hashes, cached, err = act(repo, ['cherry-pick', 'side'])
    fsck = subprocess.run([git, 'fsck', '--full', '--strict'], cwd=repo, capture_output=True, timeout=60)
    ok = got['status'] == 0 and lost.exists() and fsck.returncode == 0
    report('itree-missing-clean', ok, f'exit={got["status"]} restored={lost.exists()} fsck={fsck.returncode} {err[:160]!r}')

    expected = oracle['capture']([git, 'cherry-pick', 'side'], prepare('add', 'git-add'), index_proof=True)
    assert expected['status'] == 0, expected['stderr']
    got, asm_hashes, cached, err = act(prepare('add', 'den-add'), ['cherry-pick', 'side'])
    report(
        'itree-fallback-add',
        oracle['equivalent'](expected, got, 'index-stat-proven'),
        f'exit={got["status"]} asm_hashes={asm_hashes} {err[:160]!r}',
    )

    print(f'replay-incremental-trees: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 14)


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
