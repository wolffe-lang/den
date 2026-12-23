#!/usr/bin/env python3
"""Count replay work and intervene at its publication boundaries in a test copy only.

The normal command has no pause, fault or observation switches. The marked
copy counts planning calls before and after the lock, empty blob identities
and assembly attempts. Check ordinary results against Git, not a mark alone.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = b'REPLAY-WORK '


def mark(destination):
    src = shutil.copytree(ROOT / 'src', destination)

    def change(file, old, new):
        p = src / file
        s = p.read_text()
        assert s.count(old) == 1, (p, old)
        p.write_text(s.replace(old, new))

    def enter(file, name, text):
        s = (src / file).read_text()
        key = 'fn ' + name + '('
        pos = s.index(key)
        sig = s[pos:s.index(' {\n', pos) + 3]
        change(file, sig, sig + text)

    pick = 'refcmd/pick.lu'
    enter(pick, 'replay_plan_kept', '    eprint("REPLAY-WORK plan")\n')
    enter(pick, 'replay_write', '    if name == "sequencer/head" { eprint("REPLAY-WORK sequence") }\n')
    # Change only the input that the command must read again under its lock.
    s = (src / pick).read_text()
    start = s.index('fn pick_replay(' if 'fn pick_replay(' in s else 'fn pick_one_action(')
    a = s.index('    var tx = index_start', start)
    b = s.index('    defer index.abort(mut tx)\n', a) + len('    defer index.abort(mut tx)\n')
    change(pick, s[a:b], '''    let intervention = env_get("DEN_REPLAY_TEST") else ""
    if intervention == "replace" { fs_rename("replacement", "{ctx.repo.gitdir}/index")? }
    if intervention == "remove" { fs.remove("{ctx.repo.gitdir}/index")? }
''' + s[a:b] + '    eprint("REPLAY-WORK lock")\n')
    enter('object/raw.lu', 'identify',
          '    if kind == "blob" && data.len == 0 { eprint("REPLAY-WORK empty") }\n')
    line = '            supplied[oid.hex(file.id)?] = copy file.data'
    change('refcmd/revert.lu', line,
           '            if file.data.len == 0 { eprint("REPLAY-WORK supplied") }\n' + line)
    enter('refcmd/merge.lu', 'tree_objects', '''    eprint("REPLAY-WORK assembly")
    if (env_get("DEN_REPLAY_TEST") else "") == "before" { return io }
''')
    line = '        if !stored[i] { let _ = object.write_missing(reader, "tree", tree.objects[i].data)? }'
    change('refcmd/merge.lu', line, '''        if !stored[i] {
            let _ = object.write_missing(reader, "tree", tree.objects[i].data)?
            eprint("REPLAY-WORK wrote")
            if (env_get("DEN_REPLAY_TEST") else "") == "after" { return io }
        }''')


def rows(git, den, root):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    seed = root / 'seed'
    seed.mkdir()

    def run(where, *args):
        return subprocess.run([git, *args], cwd=where, capture_output=True, check=True, timeout=60).stdout

    run(seed, 'init', '-q', '-b', 'main', '--template=')
    run(seed, 'config', 'index.version', '2')
    for i in range(32):
        (seed / f'f{i}').write_text(f'base {i}\n')
    (seed / 'f1').write_bytes(b'')
    run(seed, 'add', '.')
    run(seed, 'commit', '-qm', 'base')
    run(seed, 'checkout', '-qb', 'side')
    (seed / 'f0').write_text('other\n')
    run(seed, 'commit', '-qam', 'side')
    run(seed, 'checkout', '-qb', 'next')
    (seed / 'f2').write_text('later\n')
    run(seed, 'commit', '-qam', 'next')
    run(seed, 'checkout', '-q', 'main')
    (seed / 'f1').write_text('local\n')
    run(seed, 'commit', '-qam', 'ours')
    original = run(seed, 'rev-parse', 'HEAD')
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'
    failures = []
    writes = []
    seen = []

    def check(name, ok, detail):
        assert name not in seen
        seen.append(name)
        if not ok:
            failures.append(name)
        print('PASS' if ok else 'FAIL', 'replay-' + name, detail, flush=True)

    for mode in ('single', 'sequence', 'replace', 'remove', 'before', 'after', 'empty'):
        args = ['cherry-pick', 'side']
        if mode == 'sequence':
            args.append('next')
        if mode == 'empty':
            args = ['revert', '--no-edit', 'HEAD']
        repo = root / mode
        if mode in ('single', 'sequence', 'empty'):
            shutil.copytree(seed, repo)
            expected = oracle['capture']([git, *args], repo, index_proof=True)
            assert expected['status'] == 0, expected['stderr']
            shutil.rmtree(repo)
        shutil.copytree(seed, repo)
        if mode == 'replace':
            index = repo / '.git/index'
            old = index.read_bytes()
            run(repo, 'update-index', '--index-version=4')
            assert old != index.read_bytes()
            index.rename(repo / 'replacement')
            index.write_bytes(old)
        os.environ['DEN_REPLAY_TEST'] = mode
        actual = oracle['capture']([str(den), *args], repo, index_proof=True)
        marks = []
        err = bytearray()
        for line in bytes.fromhex(actual['stderr']).splitlines(keepends=True):
            if line.startswith(PREFIX):
                marks.append(line[len(PREFIX):].strip().decode())
            else:
                err.extend(line)
        actual['stderr'] = err.hex()
        status = actual['status']
        assert not (repo / '.git/index.lock').exists(), mode
        detail = f'exit={status} marks={marks} stderr={bytes(err)[:160]!r}'
        if mode in ('single', 'sequence', 'empty'):
            assert oracle['equivalent'](expected, actual, 'index-stat-proven'), (mode, detail)
        order = [m for m in marks if m in ('plan', 'lock', 'sequence')]
        if mode == 'single':
            check('one-plan', order == ['plan', 'lock'], detail)
        elif mode == 'sequence':
            check('sequence-first', order == ['plan', 'sequence', 'plan', 'lock', 'plan', 'lock'], detail)
        elif mode in ('replace', 'remove'):
            fresh = order.count('lock') == 1 and order[-2:] == ['lock', 'plan']
            unchanged = run(repo, 'rev-parse', 'HEAD') == original
            ok = (status == 0 and not unchanged and not (repo / 'replacement').exists()) if mode == 'replace' else (status != 0 and unchanged)
            check('index-' + mode, fresh and ok, detail)
        elif mode in ('before', 'after'):
            ok = status != 0 and run(repo, 'rev-parse', 'HEAD') == original and (repo / 'f0').read_bytes() == b'base 0\n'
            writes.append((ok and marks.count('assembly') == 1 and marks.count('wrote') == int(mode == 'after'), detail))
            if mode == 'after':
                check('write-once', len(writes) == 2 and all(x[0] for x in writes), [x[1] for x in writes])
        else:
            check('empty-work', 0 < marks.count('empty') < 12, detail)
            check('empty-supplied', 'supplied' in marks and (repo / 'f1').read_bytes() == b'', detail)
    assert len(seen) == 7
    print(f'replay-phase: {len(seen)} rows, {len(failures)} failures; zero skips', flush=True)
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True)
    args = parser.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as temp:
        path = Path(temp)
        mark(path / 'src')
        binary = path / 'den'
        subprocess.run([args.wolf, 'build', '--deny-warnings', path / 'src/den.lu', '-o', binary], cwd=ROOT, check=True)
        return rows(git, binary, path)


if __name__ == '__main__':
    raise SystemExit(main())
