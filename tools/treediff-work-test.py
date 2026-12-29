#!/usr/bin/env python3
"""Object-read and tree-inflation work counts for two-revision `den diff A B`.

Builds a marked copy of src/ (no counters in production source) counting every
object read (kind and inflated byte length) and runs beside pinned Git 2.56.0:

  treediff-commits-work   `diff HEAD~ HEAD -- file` on 12,000 files: <= 12 reads,
                          <= 6 tree reads, <= 70,000 tree bytes (base: 16, 8, ~120 KB)
  treediff-trees-work     `diff HEAD~^{tree} HEAD^{tree} -- file` on 12,000 files:
                          <= 6 tree reads, <= 70,000 tree bytes (base: 10, ~180 KB)
  treediff-tags-work      `diff t1 t2 -- file` through annotated tags: <= 6 tree reads
  treediff-dir-work       `diff HEAD~ HEAD -- d001`: <= 12 tree reads
  treediff-blobs          `diff HEAD~:file HEAD:file`: matches Git
  treediff-blob-vs-commit `diff HEAD~:file HEAD`: refuses with invalid_tree
  treediff-full-small     `diff HEAD~ HEAD` (no pathspec, add/del/mod/mode/link): matches Git
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'


def mark(dst):
    tree = Path(shutil.copytree(ROOT / 'src', dst))
    store = tree / 'object/store.lu'
    text = store.read_text()

    # Instrument read_object, read_loaded, read_cached right before returning `out`.
    for fn_name in ('read_object', 'read_loaded', 'read_cached'):
        sig = f'pub fn {fn_name}('
        start = text.index(sig)
        end = text.index('\n}\n', start)
        body = text[start:end]
        needle = '\n    out'
        assert body.endswith(needle), (fn_name, body[-80:])
        repl = '\n    eprint("TREEDIFF-OBJ kind={out.kind} bytes={out.data.len}")\n    out'
        text = text[:start] + body[:-len(needle)] + repl + text[end:]

    # Instrument read_with at both return paths.
    sig = 'pub fn read_with('
    start = text.index(sig)
    end = text.index('\n}\n', start)
    body = text[start:end]
    pack_ret = '            return Object { kind: value.kind, data: copy value.data }'
    assert pack_ret in body, 'read_with pack return not found'
    body = body.replace(
        pack_ret,
        '            eprint("TREEDIFF-OBJ kind={value.kind} bytes={value.data.len}")\n' + pack_ret,
        1,
    )
    loose_ret = '    decoded(input, id, max_output)?'
    assert body.endswith(loose_ret), body[-120:]
    body = (
        body[:-len(loose_ret)]
        + '    let _v = decoded(input, id, max_output)?\n'
        + '    eprint("TREEDIFF-OBJ kind={_v.kind} bytes={_v.data.len}")\n'
        + '    _v'
    )
    text = text[:start] + body + text[end:]
    store.write_text(text)
    return tree


def run_git(git, cwd, args, data=None, env=None):
    p = subprocess.run([git, *args], cwd=cwd, input=data, capture_output=True, env=env)
    assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
    return p.stdout


def parse_objs(stderr_bytes):
    objs = []
    clean = []
    for line in stderr_bytes.splitlines(keepends=True):
        m = re.match(rb'^TREEDIFF-OBJ kind=(\S+) bytes=(\d+)\r?\n?$', line)
        if m:
            objs.append((m.group(1).decode(), int(m.group(2))))
        else:
            clean.append(line)
    return objs, b''.join(clean)


def run_cmd(exe, cwd, args, env):
    p = subprocess.run([str(exe), *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, env=env)
    return p.returncode, p.stdout, p.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', default=str(ROOT / '.wolf-bin/wolf'))
    ap.add_argument('--tier', choices=('native', 'release'), default='native')
    ap.add_argument('--work')
    a = ap.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'unexpected DEN_GIT'
    work = Path(a.work) if a.work else ROOT / 'target/runs' / f'treediff-work-{a.tier}'
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME='Den Tester',
        GIT_AUTHOR_EMAIL='den@example.invalid',
        GIT_COMMITTER_NAME='Den Tester',
        GIT_COMMITTER_EMAIL='den@example.invalid',
        GIT_AUTHOR_DATE='1700000000 +0000',
        GIT_COMMITTER_DATE='1700000000 +0000',
        LC_ALL='C',
        TZ='UTC0',
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL='/dev/null',
    )
    core = Path(git).parent.parent / 'libexec/git-core'
    if core.is_dir():
        env['GIT_EXEC_PATH'] = str(core)

    src_marked = mark(work / 'src')
    binary = work / 'den-marked'
    cmd = [str(Path(a.wolf).resolve()), 'build', '--deny-warnings']
    if a.tier == 'release':
        cmd.append('--release')
    cmd += [str(src_marked / 'den.lu'), '-o', str(binary)]
    p = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stdout + p.stderr)
        raise SystemExit(p.returncode)

    # 12,000-file packed repo with two commits and two annotated tags.
    repo = work / 'repo12k'
    repo.mkdir()
    run_git(git, repo, ['init', '-q', '-b', 'main'], env=env)
    run_git(git, repo, ['config', 'gc.auto', '0'], env=env)
    run_git(git, repo, ['config', 'commit.gpgsign', 'false'], env=env)
    blob1 = run_git(git, repo, ['hash-object', '-w', '--stdin'], data=b'original line\n', env=env).strip().decode()
    blob2 = run_git(git, repo, ['hash-object', '-w', '--stdin'], data=b'updated line\n', env=env).strip().decode()
    target = 'd001/s0/f00001.txt'
    lines = [f'100644 {blob1} 0\td{i % 1000:03}/s{i // 1000 % 4}/f{i:05}.txt\n' for i in range(12000)]
    run_git(git, repo, ['update-index', '--index-info'], data=''.join(lines).encode(), env=env)
    t1 = run_git(git, repo, ['write-tree'], env=env).strip().decode()
    c1 = run_git(git, repo, ['commit-tree', '-m', 'base', t1], env=env).strip().decode()
    run_git(git, repo, ['update-ref', 'HEAD', c1], env=env)
    run_git(git, repo, ['tag', '-a', 't1', '-m', 'tag1'], env=env)
    run_git(git, repo, ['update-index', '--index-info'], data=f'100644 {blob2} 0\t{target}\n'.encode(), env=env)
    t2 = run_git(git, repo, ['write-tree'], env=env).strip().decode()
    c2 = run_git(git, repo, ['commit-tree', '-p', c1, '-m', 'second', t2], env=env).strip().decode()
    run_git(git, repo, ['update-ref', 'HEAD', c2], env=env)
    run_git(git, repo, ['tag', '-a', 't2', '-m', 'tag2'], env=env)
    run_git(git, repo, ['repack', '-adfq', '--window=0', '--depth=0', '--no-write-bitmap-index'], env=env)
    run_git(git, repo, ['prune-packed', '-q'], env=env)

    failures = 0
    rows = 0

    def check(name, ok, detail):
        nonlocal failures, rows
        rows += 1
        if not ok:
            failures += 1
        print(f'{"PASS" if ok else "FAIL"} {name}: {detail}', flush=True)

    def compare_row(name, cwd, argv, max_total=None, max_trees=None, max_tree_bytes=None):
        g_rc, g_out, g_err = run_cmd(git, cwd, argv, env)
        d_rc, d_out, d_err_raw = run_cmd(binary, cwd, argv, env)
        objs, d_err = parse_objs(d_err_raw)
        same = (g_rc, g_out, g_err) == (d_rc, d_out, d_err)
        total = len(objs)
        trees = sum(1 for k, _ in objs if k == 'tree')
        tbytes = sum(sz for k, sz in objs if k == 'tree')
        ok = same
        if max_total is not None:
            ok = ok and total <= max_total
        if max_trees is not None:
            ok = ok and trees <= max_trees
        if max_tree_bytes is not None:
            ok = ok and tbytes <= max_tree_bytes
        detail = f'same={same} total={total} trees={trees} tree_bytes={tbytes}'
        if max_total is not None:
            detail += f' (bounds total<={max_total} trees<={max_trees} tree_bytes<={max_tree_bytes})'
        elif max_trees is not None:
            detail += f' (bounds trees<={max_trees}' + (f' tree_bytes<={max_tree_bytes}' if max_tree_bytes is not None else '') + ')'
        if not same:
            detail += f' DIFF rc=({g_rc},{d_rc}) err=({g_err[:80]!r},{d_err[:80]!r})'
        check(name, ok, detail)

    compare_row('treediff-commits-work', repo, ['diff', 'HEAD~', 'HEAD', '--', target],
                max_total=12, max_trees=6, max_tree_bytes=70000)
    compare_row('treediff-trees-work', repo, ['diff', 'HEAD~^{tree}', 'HEAD^{tree}', '--', target],
                max_trees=6, max_tree_bytes=70000)
    compare_row('treediff-tags-work', repo, ['diff', 't1', 't2', '--', target],
                max_trees=6, max_tree_bytes=70000)
    compare_row('treediff-dir-work', repo, ['diff', 'HEAD~', 'HEAD', '--', 'd001'],
                max_trees=12)
    compare_row('treediff-blobs', repo, ['diff', blob1, blob2])

    # Blob vs commit must refuse cleanly with invalid_tree.
    d_rc, _, d_err_raw = run_cmd(binary, repo, ['diff', f'HEAD~:{target}', 'HEAD'], env)
    _, d_err = parse_objs(d_err_raw)
    check('treediff-blob-vs-commit', d_rc != 0 and b'invalid_tree' in d_err,
          f'rc={d_rc} err={d_err!r}')

    # Small repo full tree diff (add, delete, modify, chmod, symlink, nested dirs).
    small = work / 'small'
    small.mkdir()
    run_git(git, small, ['init', '-q', '-b', 'main'], env=env)
    run_git(git, small, ['config', 'commit.gpgsign', 'false'], env=env)
    (small / 'a/b').mkdir(parents=True)
    (small / 'keep.txt').write_text('keep\n')
    (small / 'del.txt').write_text('gone\n')
    (small / 'a/b/mod.txt').write_text('v1\n')
    (small / 'exec.sh').write_text('#!/bin/sh\necho 1\n')
    os.chmod(small / 'exec.sh', 0o644)
    (small / 'link').symlink_to('keep.txt')
    run_git(git, small, ['add', '.'], env=env)
    run_git(git, small, ['commit', '-qm', 's1'], env=env)
    (small / 'del.txt').unlink()
    (small / 'a/b/mod.txt').write_text('v2\n')
    (small / 'add.txt').write_text('new\n')
    os.chmod(small / 'exec.sh', 0o755)
    (small / 'link').unlink()
    (small / 'link').symlink_to('add.txt')
    run_git(git, small, ['add', '-A'], env=env)
    run_git(git, small, ['commit', '-qm', 's2'], env=env)
    compare_row('treediff-full-small', small, ['diff', 'HEAD~', 'HEAD'])

    print(f'treediff-work: {rows} rows, {failures} failures; zero skips', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
