#!/usr/bin/env python3
"""Index file read work and edge-case tests for worktree.read_index and worktree.read_index_held.

Builds a marked copy of src/ (no counters in production source) and checks a
12,000-file (~1.19 MiB) Git-built index on both read_index and read_index_held:

  index-read-work-pushes        byte-by-byte pushes in repository.read_bytes on 12k index (want 0)
  index-read-held-work-pushes   same for read_index_held (want 0)
  index-read-region-bytes       bytes allocated in read_index region (no 2x file buffer bloat)
  index-read-held-region-bytes  same for read_index_held
  index-read-held-bytes-exact   read_index_held preserves exact on-disk bytes

Also verifies edge cases on both read_index and read_index_held: missing index,
symlink to valid index, dangling symlink, empty file, truncated file, directory
at .git/index, >1 GB sparse file limit, >16 MiB sparse file fallback, small file.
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

PROBE_PKG = """pkg {
    name: "index-read-probe",
    edition: "1",
    capabilities: [env, fs],
    deps: {
        worktree: {path: "../src/worktree"},
        index: {path: "../src/index"},
    },
}
"""

PROBE_MAIN = """use index
use worktree

fn bytes_equal(a: List[byte], b: List[byte]) -> bool {
    if a.len != b.len { return false }
    for i in 0..a.len { if a[i] != b[i] { return false } }
    true
}

fn run_read(root: str) -> str {
    let ctx = worktree.discover(root) else |e| { return "discover-err {e}" }
    var count = 0
    var rbytes = 0
    var failed = false
    region r {
        let value = worktree.read_index(ctx) else |_| {
            failed = true
            index.empty(2) else |_| { return "err unexpected" }
        }
        if !failed {
            count = value.entries.len
            rbytes = region_bytes(r)
        }
    }
    if failed {
        let _ = worktree.read_index(ctx) else |e| { return "err {e}" }
        return "err unexpected"
    }
    "ok {count} {rbytes}"
}

fn run_held(root: str) -> str {
    let ctx = worktree.discover(root) else |e| { return "discover-err {e}" }
    var count = 0
    var present = false
    var blen = 0
    var matched = false
    var rbytes = 0
    var failed = false
    region r {
        let held = worktree.read_index_held(ctx) else |_| {
            failed = true
            index.unheld(2) else |_| { return "err unexpected" }
        }
        if !failed {
            count = held.value.entries.len
            present = held.present
            blen = held.bytes.len
            rbytes = region_bytes(r)
            if present {
                let disk = fs_read_bytes("{ctx.repo.gitdir}/index") else |_| List[byte]()
                matched = bytes_equal(held.bytes, disk)
            } else {
                matched = blen == 0
            }
        }
    }
    if failed {
        let _ = worktree.read_index_held(ctx) else |e| { return "err {e}" }
        return "err unexpected"
    }
    "ok {count} {present} {blen} {matched} {rbytes}"
}

fn main() -> int {
    let args = env_args()
    if args.len != 2 {
        eprint("usage: index-read-probe read|held REPO")
        return 2
    }
    if args[0] == "read" {
        print(run_read(args[1]))
        return 0
    }
    if args[0] == "held" {
        print(run_held(args[1]))
        return 0
    }
    eprint("unknown command: {args[0]}")
    2
}
"""


def mark_repository(src_dir):
    repo_lu = src_dir / 'repository/repository.lu'
    text = repo_lu.read_text()
    needle_decl = '    var out = List[byte](), exceeded = false\n'
    assert needle_decl in text, 'read_bytes decl not found'
    text = text.replace(
        needle_decl,
        needle_decl + '    var _pushes: int = 0, _chunks: int = 0\n',
        1,
    )
    needle_push = '            for b in bytes { (mut out).push(b) }\n'
    assert needle_push in text, 'read_bytes push loop not found'
    text = text.replace(
        needle_push,
        '            _chunks += 1\n            for b in bytes { _pushes += 1; (mut out).push(b) }\n',
        1,
    )
    needle_end = '    if exceeded { return Unsupported(file_limit(cap)) }\n    out\n'
    assert needle_end in text, 'read_bytes return not found'
    text = text.replace(
        needle_end,
        '    if path.ends_with("/index") { eprint("READ-WORK pushes={_pushes} chunks={_chunks}") }\n'
        + needle_end,
        1,
    )
    repo_lu.write_text(text)


def build_probe(work, wolf, tier):
    src_copy = work / 'src'
    shutil.copytree(ROOT / 'src', src_copy)
    mark_repository(src_copy)
    probe_dir = work / 'probe'
    probe_dir.mkdir(parents=True)
    (probe_dir / 'wolf.pkg').write_text(PROBE_PKG)
    (probe_dir / 'main.lu').write_text(PROBE_MAIN)
    binary = work / 'index-read-probe'
    cmd = [wolf, 'build', '--deny-warnings']
    if tier == 'release':
        cmd.append('--release')
    cmd += [str(probe_dir / 'main.lu'), '-o', str(binary)]
    p = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stdout + p.stderr)
        raise SystemExit(p.returncode)
    return binary


def run_git(git, cwd, args, data=None, env=None):
    p = subprocess.run([git, *args], cwd=cwd, input=data, capture_output=True, env=env)
    assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
    return p.stdout


def parse_work(stderr):
    pushes = 0
    chunks = 0
    for m in re.finditer(r'READ-WORK pushes=(\d+) chunks=(\d+)', stderr):
        pushes += int(m.group(1))
        chunks += int(m.group(2))
    return pushes, chunks


def run_probe(binary, mode, repo):
    p = subprocess.run([str(binary), mode, str(repo)], capture_output=True, text=True)
    assert p.returncode == 0, (mode, p.returncode, p.stdout, p.stderr)
    return p.stdout.strip(), *parse_work(p.stderr)


def make_repo(git, path, files, env):
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    run_git(git, path, ['init', '-q', '-b', 'main'], env=env)
    blob = run_git(git, path, ['hash-object', '-w', '--stdin'], data=b'hello\n', env=env).strip().decode()
    if files == 12000:
        lines = [f'100644 {blob} 0\td{i % 1000:03}/s{i // 1000 % 4}/f{i:05}.txt\n' for i in range(files)]
    else:
        lines = [f'100644 {blob} 0\tf{i:02}.txt\n' for i in range(files)]
    run_git(git, path, ['update-index', '--index-info'], data=''.join(lines).encode(), env=env)
    run_git(git, path, ['write-tree'], env=env)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', default=str(ROOT / '.wolf-bin/wolf'))
    ap.add_argument('--tier', choices=('native', 'release'), default='native')
    ap.add_argument('--work')
    a = ap.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'unexpected DEN_GIT'
    work = Path(a.work) if a.work else ROOT / 'target/runs' / f'index-read-work-{a.tier}'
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
    )

    binary = build_probe(work, str(Path(a.wolf).resolve()), a.tier)
    repo12k = make_repo(git, work / 'repo12k', 12000, env)
    idx_size = (repo12k / '.git/index').stat().st_size
    assert idx_size > 1048576, f'expected >1 MiB index, got {idx_size}'

    failures = 0
    rows = 0

    def check(name, ok, detail):
        nonlocal failures, rows
        rows += 1
        if not ok:
            failures += 1
        print(f'{"PASS" if ok else "FAIL"} {name}: {detail}', flush=True)

    # 1. 12,000-file index read_index & read_index_held work and region bytes.
    out_r, push_r, chunk_r = run_probe(binary, 'read', repo12k)
    parts_r = out_r.split()
    ok_r = len(parts_r) == 3 and parts_r[0] == 'ok' and int(parts_r[1]) == 12000
    rbytes_r = int(parts_r[2]) if ok_r else -1
    check('index-read-work-pushes', ok_r and push_r == 0,
          f'pushes={push_r} chunks={chunk_r} out={out_r!r} (index={idx_size} B); want pushes=0')
    # Index struct for 12k entries + 1x file bytes is ~4.9 MiB; 2x file bytes would add 1.2 MiB.
    bound_bytes = idx_size + 12000 * 340
    check('index-read-region-bytes', ok_r and 0 < rbytes_r <= bound_bytes,
          f'region_bytes={rbytes_r} (index={idx_size} B); bound <= {bound_bytes}')

    out_h, push_h, chunk_h = run_probe(binary, 'held', repo12k)
    parts_h = out_h.split()
    ok_h = len(parts_h) == 6 and parts_h[0] == 'ok' and int(parts_h[1]) == 12000 and parts_h[2] == 'true'
    blen_h = int(parts_h[3]) if ok_h else -1
    matched_h = parts_h[4] == 'true' if ok_h else False
    rbytes_h = int(parts_h[5]) if ok_h else -1
    check('index-read-held-work-pushes', ok_h and push_h == 0,
          f'pushes={push_h} chunks={chunk_h} out={out_h!r} (index={idx_size} B); want pushes=0')
    check('index-read-held-bytes-exact', ok_h and blen_h == idx_size and matched_h,
          f'len={blen_h} want={idx_size} exact={matched_h}')
    check('index-read-held-region-bytes', ok_h and 0 < rbytes_h <= bound_bytes,
          f'region_bytes={rbytes_h} (index={idx_size} B); bound <= {bound_bytes}')

    # 2. Edge cases on both read_index and read_index_held.
    small = make_repo(git, work / 'small', 3, env)
    small_bytes = (small / '.git/index').read_bytes()
    out_sr, _, _ = run_probe(binary, 'read', small)
    out_sh, _, _ = run_probe(binary, 'held', small)
    check('index-read-edge-small',
          out_sr.startswith('ok 3 ') and out_sh.startswith(f'ok 3 true {len(small_bytes)} true '),
          f'read={out_sr!r} held={out_sh!r}')

    # Symlink to valid 12k index.
    real_idx = repo12k / '.git/index-real'
    (repo12k / '.git/index').rename(real_idx)
    (repo12k / '.git/index').symlink_to('index-real')
    out_lr, push_lr, _ = run_probe(binary, 'read', repo12k)
    out_lh, push_lh, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-symlink',
          out_lr.startswith('ok 12000 ') and out_lh.startswith(f'ok 12000 true {idx_size} true ')
          and push_lr == 0 and push_lh == 0,
          f'read={out_lr!r} pushes={push_lr} held={out_lh!r} pushes={push_lh}')

    # Dangling symlink.
    (repo12k / '.git/index').unlink()
    (repo12k / '.git/index').symlink_to('no-such-index')
    out_dr, _, _ = run_probe(binary, 'read', repo12k)
    out_dh, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-dangling-symlink',
          out_dr.startswith('ok 0 ') and out_dh.startswith('ok 0 false 0 true '),
          f'read={out_dr!r} held={out_dh!r}')

    # Missing index.
    (repo12k / '.git/index').unlink()
    out_mr, _, _ = run_probe(binary, 'read', repo12k)
    out_mh, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-missing',
          out_mr.startswith('ok 0 ') and out_mh.startswith('ok 0 false 0 true '),
          f'read={out_mr!r} held={out_mh!r}')

    # Empty file.
    (repo12k / '.git/index').write_bytes(b'')
    out_er, _, _ = run_probe(binary, 'read', repo12k)
    out_eh, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-empty',
          out_er == 'err invalid_index' and out_eh == 'err invalid_index',
          f'read={out_er!r} held={out_eh!r}')

    # Truncated file.
    (repo12k / '.git/index').write_bytes(b'DIRC\x00\x00\x00\x02\x00\x00')
    out_tr, _, _ = run_probe(binary, 'read', repo12k)
    out_th, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-truncated',
          out_tr == 'err invalid_index' and out_th == 'err invalid_index',
          f'read={out_tr!r} held={out_th!r}')

    # Directory at .git/index.
    (repo12k / '.git/index').unlink()
    (repo12k / '.git/index').mkdir()
    out_dirr, _, _ = run_probe(binary, 'read', repo12k)
    out_dirh, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-directory',
          out_dirr == 'err io' and out_dirh == 'err io',
          f'read={out_dirr!r} held={out_dirh!r}')

    # >1 GB sparse file limit.
    (repo12k / '.git/index').rmdir()
    with open(repo12k / '.git/index', 'wb') as f:
        os.ftruncate(f.fileno(), 1000000001)
    want_cap = 'err Unsupported(limit: a file larger than 1000000000 bytes)'
    out_cr, _, _ = run_probe(binary, 'read', repo12k)
    out_ch, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-over-cap',
          out_cr == want_cap and out_ch == want_cap,
          f'read={out_cr!r} held={out_ch!r}')

    # >16 MiB sparse file fallback.
    with open(repo12k / '.git/index', 'wb') as f:
        os.ftruncate(f.fileno(), 17000000)
    out_fr, _, _ = run_probe(binary, 'read', repo12k)
    out_fh, _, _ = run_probe(binary, 'held', repo12k)
    check('index-read-edge-large-fallback',
          out_fr == 'err invalid_index' and out_fh == 'err invalid_index',
          f'read={out_fr!r} held={out_fh!r}')

    print(f'index-read-work: {rows} rows, {failures} failures; zero skips', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
