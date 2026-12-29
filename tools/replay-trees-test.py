#!/usr/bin/env python3
"""A merge, pick or revert builds the trees of each index once, and checks what it reuses.

An index names every directory's tree in its TREE record. Building those trees from the entries is the costly way to
know them, and one command used to do it up to seven times for two indexes: the one it reads and the one it writes.
A separately compiled copy prints each build with its result, and can replace a file between two steps. The pinned
Git works beside it on independent, stat-warmed copies.

  trees-count-*         at most one full build and at most one incremental update in a clean or
                        conflicted merge, pick and revert; at most one full build in a refused pick
  trees-two-*           the builds and updates of a command give at most two results, the last one
                        the index it leaves
  trees-state-*         the complete state equals Git's
  trees-lying-*         a TREE record that is right about the root and wrong about one directory is not relied on:
                        no short pass, and the commit Git makes from an honest index
  trees-late-index      the same, for an index put in place between the plan and the lock
  trees-late-unmerged   an unmerged index put in place of the installed one before the pick's own check
  trees-late-staged     another staged file put in place before the commit takes its lock
  trees-missing         a tree just written disappears before the commit, which writes it again
  trees-missing-unchanged  a missing unchanged tree object falls back to a full build and passes fsck
  trees-racy-proven     a racy index declines replay_pass but still updates trees incrementally from proven
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MERGE = ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side']
CASES = {'merge': ('clean', MERGE), 'merge-conflict': ('conflict', MERGE), 'pick': ('clean', ['cherry-pick', 'side']),
         'pick-conflict': ('conflict', ['cherry-pick', 'side']), 'revert': ('clean', ['revert', '--no-edit', 'HEAD']),
         'revert-conflict': ('undo', ['revert', '--no-edit', 'side'])}
PATHS = ['d0/a', 'd1/b'] + [f'd{i % 8}/s{i % 3}/f{i}' for i in range(46)]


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
    change('index/trees.lu', '    TreeAssembly { root: oid.from_bytes("sha1", dirs[0].id)?, objects: objects, cache: cache }\n',
           '    eprint("TREES {oid.hex(oid.from_bytes("sha1", dirs[0].id)?)?} {oid.hex(object.identify("blob", cache)?)?}")\n'
           '    TreeAssembly { root: oid.from_bytes("sha1", dirs[0].id)?, objects: objects, cache: cache }\n')
    inc_line = '    TreeAssembly { root: oid.from_bytes("sha1", root_id)?, objects: objects, cache: cache }\n'
    if inc_line in (src / 'index/trees.lu').read_text():
        change('index/trees.lu', inc_line,
               '    eprint("TREES-INC {oid.hex(oid.from_bytes("sha1", root_id)?)?} {oid.hex(object.identify("blob", cache)?)?}")\n'
               + inc_line)
    change('worktree/replay.lu', '    ReplayPass {\n        count: value.entries.len,', '    eprint("TREES-PASS")\n    ReplayPass {\n        count: value.entries.len,')
    seam = '    if (env_get("DEN_TREES_TEST") else "") == "%s" { %s }\n'
    change('refcmd/pick.lu', '    var parses = 0\n    var tx = index_start_from(',
           seam % ('late-index', 'fs_rename("pending", ".git/index")?') + '    var parses = 0\n    var tx = index_start_from(')
    enter('refcmd/pick.lu', 'pick_commit', seam % ('late-unmerged', 'fs_rename("pending", ".git/index")?')
          + seam % ('missing', 'fs.remove(env_get("DEN_TREES_PATH") else "")?'))
    enter('commit/command.lu', 'dispatch', seam % ('late-staged', 'fs_rename("pending", ".git/index")?'))


def entries_end(raw):
    """Where a version-2 index's extensions start."""
    assert raw[:8] == b'DIRC' + struct.pack('>I', 2)
    at = 12
    for _ in range(struct.unpack('>I', raw[8:12])[0]):
        end = raw.index(b'\0', at + 62) + 1
        at += (end - at + 7) // 8 * 8
    return at


def lying(raw, old, new):
    """The index with one directory's id in its TREE record replaced, checksummed."""
    at = entries_end(raw)
    record, old, new = raw[at:-20], bytes.fromhex(old), bytes.fromhex(new)
    assert record[:4] == b'TREE' and record.count(old) == 1 and old != new
    body = raw[:at] + record.replace(old, new)
    return body + hashlib.sha1(body).digest()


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
        run(repo, 'config', 'index.version', '2')

        def commit(path, body, message):
            if kind == 'link' and path == 'd0/a':
                (repo / path).unlink(missing_ok=True)
                (repo / path).symlink_to(body)
            else:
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
        commit('d0/a', 'incoming', 'side')
        if kind != 'undo':
            run(repo, 'checkout', '-q', 'main')
        else:
            run(repo, 'checkout', '-qB', 'main')
        commit('d1/b' if kind == 'clean' else 'd0/a', 'local', 'local')
        return repo
    seeds = {kind: seed(kind) for kind in ('clean', 'conflict', 'undo', 'link')}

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

    def act(repo, args, seam=''):
        """den's capture without the marks, (root, record) of each full build and incremental update, message, short pass."""
        os.environ['DEN_TREES_TEST'] = seam
        got = oracle['capture']([den, *args], repo, index_proof=True)
        os.environ['DEN_TREES_TEST'] = ''
        err, full_builds, inc_builds, results, short = bytearray(), [], [], [], False
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'TREES '):
                item = tuple(line.decode().split()[1:])
                full_builds.append(item)
                results.append(item)
            elif line.startswith(b'TREES-INC '):
                item = tuple(line.decode().split()[1:])
                inc_builds.append(item)
                results.append(item)
            elif line == b'TREES-PASS\n':
                short = True
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, full_builds, inc_builds, results, bytes(err), short

    def record(raw):
        """The TREE record's id as a blob, or none."""
        at = entries_end(raw)
        while at < len(raw) - 20:
            size = struct.unpack('>I', raw[at + 4:at + 8])[0]
            if raw[at:at + 4] == b'TREE':
                data = raw[at + 8:at + 8 + size]
                return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
            at += 8 + size
        return None

    for name, (kind, args) in CASES.items():
        expected = oracle['capture']([git, *args], prepare(kind, 'work'), index_proof=True)
        assert expected['status'] == (0 if kind == 'clean' else 1), (name, expected['stderr'])
        repo = prepare(kind, 'work')
        got, full_builds, inc_builds, results, err, short = act(repo, args)
        report(
            'trees-count-' + name,
            len(full_builds) <= 1 and len(inc_builds) <= 1 and len(results) >= 1,
            f'{len(full_builds)} full, {len(inc_builds)} incremental; want <=1 full, <=1 incremental, >=1 total',
        )
        kinds = list(dict.fromkeys(results))
        last = kind != 'clean' or results and results[-1][1] == record((repo / '.git/index').read_bytes())
        report(
            'trees-two-' + name,
            1 <= len(kinds) <= 2 and last,
            f'{len(kinds)} different results in {len(results)} builds/updates, last is the index left: {bool(last)}',
        )
        report('trees-state-' + name, oracle['equivalent'](expected, got, 'index-stat-proven'), f'exit={got["status"]} {err[:160]!r}')

    def unchanged(repo, old):
        return run(repo, 'rev-parse', 'HEAD') == old and not (repo / '.git/index.lock').exists()

    repo = prepare('link', 'work')
    old = run(repo, 'rev-parse', 'HEAD')
    got, full_builds, inc_builds, results, err, short = act(repo, ['cherry-pick', 'side'])
    report('trees-count-refused', got['status'] != 0 and len(full_builds) <= 1 and len(inc_builds) == 0 and unchanged(repo, old),
           f'{len(full_builds)} full, {len(inc_builds)} inc exit={got["status"]} {err[:120]!r}')

    def tree(repo, name):
        return run(repo, 'rev-parse', name).decode().strip()
    for name in ('pick', 'revert', 'merge', 'late-index'):
        kind, args = CASES['pick' if name == 'late-index' else name]
        repo = prepare(kind, 'work')
        run(repo, *args)
        honest = tree(repo, 'HEAD')
        repo = prepare(kind, 'work')
        where, other = ('d1', 'HEAD^') if name == 'revert' else ('d0', 'side')
        raw = lying((repo / '.git/index').read_bytes(), tree(repo, 'HEAD:' + where), tree(repo, f'{other}:{where}'))
        # For late-index the plan reads the honest file, and the lock finds this one.
        (repo / ('pending' if name == 'late-index' else '.git/index')).write_bytes(raw)
        got, full_builds, inc_builds, results, err, short = act(repo, args, name if name == 'late-index' else '')
        made = tree(repo, 'HEAD')
        report('trees-' + ('' if name == 'late-index' else 'lying-') + name, got['status'] == 0 and made == honest and not short,
               f'exit={got["status"]} the honest commit={made == honest} short pass={short} {err[:160]!r}')

    other = prepare('conflict', 'other')
    assert subprocess.run([git, 'cherry-pick', 'side'], cwd=other, capture_output=True).returncode == 1
    repo = prepare('clean', 'work')
    old = run(repo, 'rev-parse', 'HEAD')
    (repo / 'pending').write_bytes((other / '.git/index').read_bytes())
    got, full_builds, inc_builds, results, err, short = act(repo, ['cherry-pick', 'side'], 'late-unmerged')
    said = all(text in err for text in (b'error: Committing is not possible because you have unmerged files.\n',
                                       b'\nhint: as appropriate to mark resolution and make a commit.\n', b'\nfatal: Exiting because of an unresolved conflict.\n'))
    report('trees-late-unmerged', got['status'] != 0 and said and unchanged(repo, old), f'exit={got["status"]} {err[:400]!r}')

    other = prepare('clean', 'other')
    run(other, 'cherry-pick', 'side')
    # Every other tree of the result is a parent's: only the root is new.
    result = run(other, 'rev-parse', 'HEAD^{tree}').decode().strip()
    (other / 'd2/s2/f2').write_bytes(b'staged\n')
    run(other, 'add', 'd2/s2/f2')
    repo = prepare('clean', 'work')
    old = run(repo, 'rev-parse', 'HEAD')
    subprocess.run([git, 'hash-object', '-w', '--stdin'], cwd=repo, input=b'staged\n', capture_output=True, check=True)
    (repo / 'pending').write_bytes((other / '.git/index').read_bytes())
    got, full_builds, inc_builds, results, err, short = act(repo, ['cherry-pick', 'side'], 'late-staged')
    moved = run(repo, 'rev-parse', 'HEAD') != old
    ok = got['status'] == 0 and moved and run(repo, 'show', 'HEAD:d2/s2/f2') == b'staged\n' and run(repo, 'show', 'HEAD:d0/a') == b'incoming\n'
    report('trees-late-staged', ok, f'exit={got["status"]} moved={moved} {err[:200]!r}')

    repo = prepare('clean', 'work')
    lost = f'.git/objects/{result[:2]}/{result[2:]}'
    assert not (repo / lost).exists()
    os.environ['DEN_TREES_PATH'] = lost
    got, full_builds, inc_builds, results, err, short = act(repo, ['cherry-pick', 'side'], 'missing')
    whole = subprocess.run([git, 'fsck', '--full', '--strict'], cwd=repo, capture_output=True, timeout=60)
    ok = got['status'] == 0 and (repo / lost).exists() and whole.returncode == 0 and run(repo, 'rev-parse', 'HEAD^{tree}').decode().strip() == result
    report('trees-missing', ok, f'exit={got["status"]} written again={(repo / lost).exists()} fsck={whole.returncode} {err[:200]!r}')

    # An unchanged loose tree missing before the command falls back to a full build and is restored.
    repo = prepare('clean', 'work')
    clean_tree = tree(repo, 'HEAD:d3')
    missing_clean = repo / '.git/objects' / clean_tree[:2] / clean_tree[2:]
    assert missing_clean.exists(), missing_clean
    missing_clean.unlink()
    got, full_builds, inc_builds, results, err, short = act(repo, ['cherry-pick', 'side'])
    whole = subprocess.run([git, 'fsck', '--full', '--strict'], cwd=repo, capture_output=True, timeout=60)
    ok = (
        got['status'] == 0
        and len(inc_builds) == 1
        and len(full_builds) >= 1
        and results[-1] == full_builds[-1]
        and missing_clean.exists()
        and whole.returncode == 0
        and run(repo, 'rev-parse', 'HEAD^{tree}').decode().strip() == result
    )
    report(
        'trees-missing-unchanged',
        ok,
        f'exit={got["status"]} full={len(full_builds)} inc={len(inc_builds)} restored={missing_clean.exists()} fsck={whole.returncode} {err[:160]!r}',
    )

    # A racy index declines replay_pass, yet the plan's proven record still drives incremental assembly.
    repo = prepare('clean', 'work')
    os.utime(repo / '.git/index', (1600000000, 1600000000))
    got, full_builds, inc_builds, results, err, short = act(repo, ['cherry-pick', 'side'])
    ok = (
        got['status'] == 0
        and not short
        and len(inc_builds) == 1
        and len(full_builds) <= 1
        and run(repo, 'rev-parse', 'HEAD^{tree}').decode().strip() == result
    )
    report(
        'trees-racy-proven',
        ok,
        f'exit={got["status"]} short={short} full={len(full_builds)} inc={len(inc_builds)} {err[:160]!r}',
    )
    print(f'replay-trees: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 28)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', required=True)
    args = ap.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as td:
        temp = Path(td)
        mark(temp / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', temp / 'src/den.lu', '-o', temp / 'den'], check=True)
        return rows(git, temp / 'den', temp)


if __name__ == '__main__':
    raise SystemExit(main())
