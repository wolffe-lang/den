#!/usr/bin/env python3
"""Observe Git's ordinary fast-forward pull across an unchanged nested subtree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
import time
import traceback
import zlib

PIN = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
COMMON = 'group/common'
KEEP = COMMON + '/keep.txt'
CHANGED = 'group/edit/change.txt'
CASES = ('clean', 'shared-missing', 'shared-missing-invalid-tree', 'shared-malformed',
         'shared-staged-valid-tree', 'shared-staged-invalid-tree')
DEN_CASES = ('clean', 'shared-staged-valid-tree', 'shared-staged-invalid-tree')
CASE_EVIDENCE = ('before.index', 'after.index', 'before.stage', 'after.stage', 'stdout', 'stderr', 'state.json')
TRACKED_REFS = ('HEAD', 'ORIG_HEAD', 'FETCH_HEAD', 'refs/heads/main', 'refs/remotes/origin/main')
PULL = ('pull', '--no-rebase', 'origin', 'main')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def saved(value):
    return value.decode('ascii', errors='backslashreplace')


def index_tree(data):
    """Only our plain SHA-1 v2 index fixtures; return TREE records by path."""
    assert hashlib.sha1(data[:-20]).digest() == data[-20:]
    sig, version, entries = struct.unpack_from('>4sII', data)
    assert sig == b'DIRC' and version == 2, (sig, version)
    pos = 12
    for _ in range(entries):
        flags = struct.unpack_from('>H', data, pos+60)[0]
        assert not flags & 0x4000, flags
        size = data.index(b'\0', pos+62) + 1 - pos
        pos += (size+7)//8*8
    result = {}
    while pos < len(data)-20:
        sig, n = struct.unpack_from('>4sI', data, pos)
        pos += 8
        end = pos+n
        if sig == b'TREE':
            def visit(at, path):
                null = data.index(b'\0', at, end)
                newline = data.index(b'\n', null+1, end)
                component = data[at:null].decode('ascii')
                name = f'{path}/{component}' if path else component
                count, children = map(int, data[null+1:newline].split())
                at = newline+1
                oid = data[at:at+20].hex() if count >= 0 else None
                if oid is not None:
                    at += 20
                assert name not in result
                result[name] = dict(count=count, children=children, oid=oid)
                for _ in range(children):
                    at = visit(at, name)
                return at
            assert visit(pos, '') == end
        pos = end
    assert pos == len(data)-20
    return result


def normalize(data, root):
    return data.replace(root.as_uri().encode(), b'file://<fixture>').replace(os.fsencode(root), b'<fixture>')


def check_row(case, row, old, new, common):
    before, after = row['before'], row['after']
    missing = case == 'shared-missing-invalid-tree'
    malformed = case == 'shared-malformed'
    failed = missing or malformed
    old_short, new_short = old[:7], new[:7]
    fetch = ('From file://<fixture>/origin\n * branch            main       -> FETCH_HEAD\n'
             f'   {old_short}..{new_short}  main       -> origin/main\n')
    updating = f'Updating {old_short}..{new_short}\n'
    normal_stdout = (updating+'Fast-forward\n group/edit/change.txt | 2 +-\n'
                     ' 1 file changed, 1 insertion(+), 1 deletion(-)\n')
    expected_stderr = ('fatal: too-short tree object\n'
                       'error: file://<fixture>/origin did not send all necessary objects\n') if malformed else fetch
    if missing:
        expected_stderr += f'fatal: unable to read tree ({common})\n'
    assert (row['exit'], row['stdout'], row['stderr']) == (
        1 if malformed else 128 if missing else 0,
        '' if malformed else updating if missing else normal_stdout, expected_stderr), row
    assert after['refs']['HEAD'] == 'ref: refs/heads/main\n'
    assert after['refs']['refs/heads/main'] == (old if failed else new)+'\n'
    assert after['refs']['ORIG_HEAD'] == (None if malformed else old+'\n')
    assert after['refs']['refs/remotes/origin/main'] == (None if malformed else new+'\n')
    assert after['refs']['FETCH_HEAD'] == ('' if malformed else f"{new}\t\tbranch 'main' of file://<fixture>/origin\n")
    assert before['common_loose'] == after['common_loose']
    assert row['after_tree_display_exit'] == (128 if malformed or case.startswith('shared-missing') else 0)
    if failed:
        for key in ('index_sha256', 'tree', 'stage', 'worktree'):
            assert before[key] == after[key], key
    else:
        assert before['index_sha256'] != after['index_sha256']
        prev, next = (s['stage'].split('\0') for s in (before, after))
        assert prev[0] == next[0] and prev[1] != next[1], (prev, next)
        assert before['worktree'][KEEP] == after['worktree'][KEEP]
        assert bytes.fromhex(after['worktree'][CHANGED]['bytes_hex']) == b'new tracked file\n'
        assert before['worktree'][CHANGED]['mode'] == after['worktree'][CHANGED]['mode']
        common_node = after['tree'][COMMON]
        assert common_node['oid'] == (None if case in ('shared-missing','shared-staged-invalid-tree')
                                      else before['tree'][COMMON]['oid'])
        root, group = (after['tree'][p]['count'] for p in ('','group'))
        assert root == group == (2 if case == 'clean' else -1)
        assert after['tree']['group/edit']['count'] == 1
    print(f'PASS pull-ff-cache-oracle-{case} exit={row["exit"]}', flush=True)


def publish_evidence(root, destination):
    # The GitHub upload runs outside the test container. Copy data, not modes,
    # and never include the fixture repositories, environment, or scratch HOME.
    previous_umask = os.umask(0o022)
    try:
        destination.mkdir(parents=True)
        for name in ('summary.json', 'failure.txt'):
            path = root/name
            if path.is_file():
                (destination/name).write_bytes(path.read_bytes())
        for case in (*CASES, *(f'den-{case}' for case in DEN_CASES)):
            files = [name for name in CASE_EVIDENCE if (root/case/name).is_file()]
            if files:
                (destination/case).mkdir()
                for name in files:
                    (destination/case/name).write_bytes((root/case/name).read_bytes())
    finally:
        os.umask(previous_umask)


def record_take(target, output, run):
    scratch = target/'tmp/pull-ff-cache-oracle'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='take-', dir=scratch) as tmp:
        root = Path(tmp)
        destination = output or target/'runs/pull-ff-cache-oracle'/root.name
        if destination.exists():
            raise FileExistsError(destination)
        try:
            run(root)
        except Exception:
            (root/'failure.txt').write_bytes(normalize(traceback.format_exc().encode(), root))
            raise
        finally:
            publish_evidence(root, destination)
            print(f'fast-forward cache evidence: {destination}', flush=True)
    return destination


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--git', default=os.environ.get('DEN_GIT'), required='DEN_GIT' not in os.environ, type=Path)
    ap.add_argument('--out', type=Path, help='new directory for the exported evidence')
    ap.add_argument('--den', type=Path, help='also check the compatible pull transition cases')
    args = ap.parse_args()
    git = args.git.resolve()
    git_sha = digest(git.read_bytes())
    assert git_sha == PIN, f'unpinned Git: {git_sha}'
    os.umask(0o022)
    target = Path(__file__).resolve().parents[1]/'target'
    den = args.den.resolve() if args.den else None
    output = args.out.resolve() if args.out else None
    record_take(target, output, lambda root: exercise(root, git, git_sha, den))


def exercise(root, git, git_sha, den):
    for name in ('home', 'xdg', 'hooks', 'template'):
        (root/name).mkdir()
    cfg = root/'gitconfig'
    cfg.write_text('[user]\n\tname = Den Tester\n\temail = den@example.invalid\n'
                   '[color]\n\tui = never\n[core]\n\tautocrlf = false\n\tfilemode = true\n'
                   f'\thooksPath = {root/"hooks"}\n[init]\n\ttemplateDir = {root/"template"}\n'
                   '[commit]\n\tgpgsign = false\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n')
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(HOME=str(root/'home'), XDG_CONFIG_HOME=str(root/'xdg'), SHELL='/bin/sh', LC_ALL='C', TZ='UTC',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=str(cfg), GIT_INDEX_VERSION='2',
               GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000', PAGER='cat',
               GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0', GIT_MERGE_AUTOEDIT='no',
               PATH=str(git.parent)+os.pathsep+env.get('PATH','/usr/bin:/bin'))

    def run(cwd, *argv):
        return subprocess.run([git, *argv], cwd=cwd, env=env, capture_output=True, timeout=45)

    def ok(cwd, *argv):
        p = run(cwd, *argv)
        assert p.returncode == 0, (argv, p.returncode, p.stdout, p.stderr)
        return p.stdout

    ver = ok(root, '--version').strip()
    assert ver == b'git version 2.56.0', ver
    # The canonical prefix is installed under the oracle's private DESTDIR.
    env['GIT_EXEC_PATH'] = str(git.parent.parent/'libexec/git-core')
    upload = Path(env['GIT_EXEC_PATH'])/'git-upload-pack'
    assert upload.is_file(), upload
    print(f'ORACLE version={saved(ver)} sha256={git_sha} pinned={git_sha==PIN} upload={digest(upload.read_bytes())}', flush=True)

    seed, origin = root/'seed', root/'origin'
    ok(root, 'init', '--object-format=sha1', '-q', '-b', 'main', seed)
    for name, body in {KEEP:b'unchanged shared file\n', CHANGED:b'old tracked file\n'}.items():
        p = seed/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
    ok(seed, 'add', '--', KEEP, CHANGED)
    ok(seed, 'commit', '-qm', 'Seed tracked trees')
    old = saved(ok(seed, 'rev-parse', 'HEAD').strip())
    ok(root, 'clone', '--no-hardlinks', '-q', seed, origin)
    (origin/CHANGED).write_bytes(b'new tracked file\n')
    advanced = dict(env, GIT_AUTHOR_DATE='1700000120 +0000', GIT_COMMITTER_DATE='1700000120 +0000')
    ok(origin, 'add', '--', CHANGED)
    x = subprocess.run([git, 'commit', '-qm', 'Edit a sibling tree'], cwd=origin, env=advanced, capture_output=True)
    assert x.returncode == 0, x
    new = saved(ok(origin, 'rev-parse', 'HEAD').strip())
    old_tree = saved(ok(origin, 'rev-parse', f'{old}^{{tree}}').strip())
    common = saved(ok(origin, 'rev-parse', f'{old}:{COMMON}').strip())
    assert ok(origin, 'rev-parse', f'{new}:{COMMON}').strip().decode() == common
    assert ok(origin, 'rev-parse', f'{new}:group').strip() != ok(origin, 'rev-parse', f'{old}:group').strip()
    assert ok(origin, 'cat-file', '-t', common).strip() == b'tree'
    print(f'SHAPE old={old} new={new} shared_nested={common}', flush=True)

    def shot(repo, obj, dest, name):
        idx = (repo/'.git/index').read_bytes()
        (dest/f'{name}.index').write_bytes(idx)
        refs = {n: saved(normalize((repo/'.git'/n).read_bytes(), root)) if (repo/'.git'/n).exists() else None
                for n in TRACKED_REFS}
        show = ok(repo, 'show-ref')
        stage = ok(repo, 'ls-files', '--stage', '-z')
        (dest/f'{name}.stage').write_bytes(stage)
        work = {}
        for p in sorted((repo/'group').rglob('*')):
            mode = stat.S_IMODE(p.lstat().st_mode)
            work[str(p.relative_to(repo))] = dict(mode=mode, bytes_hex=p.read_bytes().hex() if p.is_file() else None)
        return dict(index_sha256=digest(idx), tree=index_tree(idx), stage=saved(stage), refs=refs,
                    show_ref=saved(show), worktree=work, common_loose=digest(obj.read_bytes()) if obj.exists() else None)

    def prepare(case, prefix=''):
        d = root/(prefix+case)
        d.mkdir()
        work = d/'work'
        ok(root, 'clone', '--no-hardlinks', '-q', seed, work)
        ok(work, 'remote', 'set-url', 'origin', origin.as_uri())
        assert not list((work/'.git/objects/pack').glob('*.pack'))
        obj = work/'.git/objects'/common[:2]/common[2:]
        assert obj.is_file() and obj.stat().st_nlink == 1
        assert saved(ok(work, 'write-tree').strip()) == old_tree
        if case == 'shared-missing-invalid-tree':
            ok(work, 'update-index', '--force-remove', '--', KEEP)
            ok(work, 'add', '--', KEEP)
        if case.startswith('shared-missing'):
            obj.unlink()
        if case == 'shared-malformed':
            # A loose object at the intact expected name with a tree header and
            # malformed body, in this case's private copy only.
            mode = stat.S_IMODE(obj.stat().st_mode)
            obj.unlink()
            obj.write_bytes(zlib.compress(b'tree 2\0xx'))
            obj.chmod(mode)
        if case.startswith('shared-staged-'):
            (work/KEEP).write_bytes(b'staged and stat-clean, differs from the upstream tree\n')
            ok(work, 'add', '--', KEEP)
            if case == 'shared-staged-valid-tree':
                assert saved(ok(work, 'write-tree').strip()) != old_tree
        idx = work/'.git/index'
        newest = max((work/KEEP).stat().st_mtime_ns, (work/CHANGED).stat().st_mtime_ns)
        while time.time_ns() < newest + 1_000_000_000:
            time.sleep(0.05)
        os.utime(idx)
        assert idx.stat().st_mtime_ns >= newest + 1_000_000_000
        assert ok(work, 'diff-files', '--name-only') == b''
        before = shot(work, obj, d, 'before')
        if case == 'shared-staged-valid-tree':
            assert before['tree']['']['count'] == 2 and before['tree'][COMMON]['count'] == 1
            assert before['tree'][COMMON]['oid'] != common
        elif case.endswith('invalid-tree'):
            assert before['tree']['']['count'] == -1 and before['tree'][COMMON]['count'] == -1, before['tree']
        else:
            assert before['tree'][COMMON]['oid'] == common
        assert before['refs']['refs/heads/main'] == old+'\n'
        return d, work, obj, before

    def record(d, work, obj, before, p):
        (d/'stdout').write_bytes(p.stdout)
        (d/'stderr').write_bytes(p.stderr)
        after = shot(work, obj, d, 'after')
        # A receiver fetch can exceptionally repair a damaged pre-existing
        # object; distinguish that from the consumer ignoring it.
        after_kind = run(work, 'cat-file', '-t', common)
        after_pretty = run(work, 'cat-file', '-p', common)
        rec = dict(exit=p.returncode, stdout=saved(normalize(p.stdout, root)), stderr=saved(normalize(p.stderr, root)),
                   before=before, after=after, after_kind_exit=after_kind.returncode,
                   after_tree_display_exit=after_pretty.returncode, after_tree_display_stderr=saved(after_pretty.stderr))
        (d/'state.json').write_text(json.dumps(rec, indent=2)+'\n')
        return rec

    rows = {}
    for case in CASES:
        d, work, obj, before = prepare(case)
        row = record(d, work, obj, before, run(work, *PULL))
        check_row(case, row, old, new, common)
        rows[case] = row
        # Receiver fetch diagnostics are a separate boundary. Compare ordinary
        # pull transitions here only on inputs that reach the transition.
        if den is not None and case in DEN_CASES:
            d, work, obj, before = prepare(case, 'den-')
            actual = subprocess.run([den, *PULL], cwd=work, env=env, capture_output=True, timeout=45)
            result = record(d, work, obj, before, actual)
            for key in ('exit', 'stdout', 'stderr'):
                assert row[key] == result[key], (case, key, row[key], result[key])
            for key in ('tree', 'stage', 'refs', 'worktree'):
                assert row['after'][key] == result['after'][key], (case, key, row['after'][key], result['after'][key])
            print(f'PASS pull-ff-cache-transition-{case}', flush=True)
    assert rows['clean']['exit'] == 0 and rows['clean']['after']['refs']['refs/heads/main'] == new+'\n'
    (root/'summary.json').write_text(json.dumps(dict(git=saved(ver), git_sha256=git_sha, pinned=git_sha==PIN,
                                                 old=old, new=new, shared=common, cases=rows), indent=2)+'\n')
    print(f'ORACLE-END cases={len(rows)} pinned={git_sha==PIN}', flush=True)


if __name__ == '__main__':
    main()
