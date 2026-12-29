#!/usr/bin/env python3
"""Cache-tree check work and malformed-input error order for index.parse and index.serialize.

Builds a marked copy of src/ with probes/index-client (no counters in production source)
and checks a 12,000-file (5,001-directory) Git-built index on both read and write:

  index-check-read-bytes   bytes allocated inside region tree_check during index.parse
                           (bounded at 3x the TREE extension size + 32 KiB)
  index-check-read-nodes   CacheNode records materialized during index.parse (want 0)
  index-check-read-work    binary-search + sort steps during index.parse (bound <= 2 * dirs)
  index-check-write-bytes  bytes allocated inside region tree_check during index.serialize
  index-check-write-nodes  CacheNode records materialized during index.serialize (want 0)
  index-check-write-work   binary-search + sort steps during index.serialize (bound <= 2 * dirs)

Also verifies 22 malformed, out-of-order, boundary and error-precedence cases on index.parse
and index.serialize against exact expected outcomes.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'


def inject_block_end(text, marker, line):
    idx = text.index(marker)
    brace = text.index('{', idx)
    depth = 0
    pos = brace
    while pos < len(text):
        ch = text[pos]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return text[:pos] + line + text[pos:]
        pos += 1
    raise AssertionError(f'unclosed block for {marker}')


def instrument_fn(text, fn_name, loop_needle, var_name, label, return_needle, before=False):
    sig = f'fn {fn_name}('
    if sig not in text:
        return text
    start = text.index(sig)
    brace = text.index('{', start)
    depth = 0
    pos = brace
    while pos < len(text):
        if text[pos] == '{':
            depth += 1
        elif text[pos] == '}':
            depth -= 1
            if depth == 0:
                end = pos
                break
        pos += 1
    body = text[brace + 1:end]
    assert loop_needle in body, (fn_name, loop_needle)
    assert return_needle in body, (fn_name, return_needle)
    body = f'\n    var {var_name}: int = 0' + body
    repl = (f'{var_name} += 1; ' + loop_needle) if before else (loop_needle + f' {var_name} += 1;')
    body = body.replace(loop_needle, repl, 1)
    ridx = body.rindex(return_needle)
    emit = f'    if {var_name} > 0 {{ eprint("{label} {{{var_name}}}") }}\n'
    body = body[:ridx] + emit + body[ridx:]
    return text[:brace + 1] + body + text[end:]


def mark(dst):
    tree = Path(shutil.copytree(ROOT / 'src', dst))
    ext_path = tree / 'index/extensions.lu'
    text = ext_path.read_text()
    text = inject_block_end(
        text,
        'region tree_check {',
        '        eprint("CHECK-BYTES {region_bytes(tree_check)}")\n    ',
    )
    text = instrument_fn(text, 'parse_cache_counted', '(mut nodes).push(', '_cn', 'CHECK-NODES', '    nodes\n', before=True)
    text = instrument_fn(text, 'node_order', 'while i < mid && j < hi {', '_ss', 'CHECK-SORT', '    order\n')
    text = instrument_fn(text, 'first_from', 'while lo < hi {', '_bs', 'CHECK-SEARCH', '    lo\n')
    for m in re.finditer(r'(?m)^fn ([a-z_][a-z0-9_]*)\(', text):
        name = m.group(1)
        if name in ('first_from', 'node_order', 'parse_cache_counted'):
            continue
        start = m.start()
        brace = text.index('{', start)
        depth, pos = 0, brace
        while pos < len(text):
            if text[pos] == '{':
                depth += 1
            elif text[pos] == '}':
                depth -= 1
                if depth == 0:
                    end = pos
                    break
            pos += 1
        body = text[brace + 1:end]
        if 'while lo < hi {' in body and '\n    lo\n' in body:
            text = instrument_fn(text, name, 'while lo < hi {', '_bs', 'CHECK-SEARCH', '    lo\n')
        elif 'while i < mid && j < hi {' in body and '\n    order\n' in body:
            text = instrument_fn(text, name, 'while i < mid && j < hi {', '_ss', 'CHECK-SORT', '    order\n')
    ext_path.write_text(text)
    return tree


def parse_marks(stderr_bytes):
    out = dict(bytes=0, nodes=0, search=0, sort=0)
    clean = []
    for line in stderr_bytes.decode(errors='replace').splitlines():
        if line.startswith('CHECK-BYTES '):
            out['bytes'] += int(line.split()[1])
        elif line.startswith('CHECK-NODES '):
            out['nodes'] += int(line.split()[1])
        elif line.startswith('CHECK-SEARCH '):
            out['search'] += int(line.split()[1])
        elif line.startswith('CHECK-SORT '):
            out['sort'] += int(line.split()[1])
        else:
            clean.append(line)
    return out, '\n'.join(clean)


def build_index(entries, extensions=(), version=2):
    """Build a raw Git v2/v3/v4 index file with SHA-1 trailer.
    entries: list of (path_bytes, mode, stage, extended, oid_bytes)
    extensions: list of (sig_bytes_4, payload_bytes)
    """
    buf = bytearray(b'DIRC' + struct.pack('>II', version, len(entries)))
    prev = b''
    for path, mode, stage, ext, oid in entries:
        start = len(buf)
        flags = ((stage & 3) << 12) | min(len(path), 4095)
        if ext != 0:
            flags |= 0x4000
        buf += struct.pack('>10I20sH', 0, 0, 0, 0, 0, 0, mode, 0, 0, 0, oid, flags)
        if flags & 0x4000:
            buf += struct.pack('>H', ext)
        if version == 4:
            prefix = 0
            while prefix < len(prev) and prefix < len(path) and prev[prefix] == path[prefix]:
                prefix += 1
            strip = len(prev) - prefix
            rev = [strip & 0x7f]
            while strip >= 128:
                strip = strip // 128 - 1
                rev.append((strip & 0x7f) | 0x80)
            buf += bytes(reversed(rev))
            buf += path[prefix:] + b'\0'
        else:
            buf += path + b'\0'
            while (len(buf) - start) % 8 != 0:
                buf += b'\0'
        prev = path
    for sig, payload in extensions:
        buf += sig + struct.pack('>I', len(payload)) + payload
    buf += hashlib.sha1(buf).digest()
    return bytes(buf)


def tree_rec(comp, count, children, oid=b'\x11' * 20):
    head = comp + b'\0' + f'{count} {children}\n'.encode()
    return head + (oid if count >= 0 else b'')


def tree_ext_size(raw):
    pos = raw.find(b'TREE', 12)
    assert pos > 0, 'TREE extension missing'
    return struct.unpack('>I', raw[pos + 4:pos + 8])[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--wolf', type=Path, required=True)
    p.add_argument('--tier', choices=('native', 'release'), default='native')
    p.add_argument('--files', type=int, default=12000)
    a = p.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'

    work = ROOT / 'target' / f'index-check-work-{a.tier}'
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    marked_src = mark(work / 'src')
    probe_dir = work / 'probe'
    shutil.copytree(ROOT / 'probes/index-client', probe_dir)
    # Point the temporary probe at the marked src copy.
    pkg = probe_dir / 'wolf.pkg'
    pkg.write_text(pkg.read_text().replace('../../src/', '../src/'))
    probe = work / 'index-client-marked'
    flags = ['--release'] if a.tier == 'release' else []
    subprocess.run(
        [str(a.wolf.resolve()), 'build', *flags, '--deny-warnings', str(probe_dir / 'main.lu'), '-o', str(probe)],
        check=True,
        timeout=900,
    )

    env = dict(
        os.environ,
        LC_ALL='C',
        TZ='UTC0',
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL='/dev/null',
        GIT_AUTHOR_NAME='Test',
        GIT_COMMITTER_NAME='Test',
        GIT_AUTHOR_EMAIL='t@e.invalid',
        GIT_COMMITTER_EMAIL='t@e.invalid',
        GIT_AUTHOR_DATE='1700000000 +0000',
        GIT_COMMITTER_DATE='1700000000 +0000',
    )

    def run_git(cwd, *args, inp=None):
        q = subprocess.run([git, *args], cwd=cwd, env=env, input=inp,
                           stdin=None if inp is not None else subprocess.DEVNULL,
                           capture_output=True, check=True, timeout=180)
        return q.stdout

    # Build a 12,000-file (5,001-directory) Git index with full cache tree.
    repo = work / 'repo-12k'
    repo.mkdir()
    run_git(repo, 'init', '-q', '-b', 'main')
    blob = run_git(repo, 'hash-object', '-w', '--stdin', inp=b'x\n').decode().strip()
    names = sorted(f'd{i % 1000:03}/s{i // 1000 % 4}/f{i:05}.txt' for i in range(a.files))
    lines = ''.join(f'100644 {blob} 0\t{n}\n' for n in names).encode()
    run_git(repo, 'update-index', '--index-info', inp=lines)
    run_git(repo, 'write-tree')
    idx_path = repo / '.git/index'
    idx_bytes = idx_path.read_bytes()
    ext_size = tree_ext_size(idx_bytes)
    dirs = 5001 if a.files == 12000 else (1 + len({n.rsplit('/', 1)[0] for n in names}) + len({n.split('/', 1)[0] for n in names}))

    rows = []

    def report(name, ok, detail):
        rows.append((name, ok))
        print(('PASS ' if ok else 'FAIL ') + f'{name}: {detail}', flush=True)

    # 1. Read work on 12,000-file index
    q = subprocess.run([str(probe), 'read', str(idx_path)], capture_output=True, timeout=180)
    assert q.returncode == 0 and q.stdout.decode().strip() == f'read ok {a.files}', (q.returncode, q.stdout, q.stderr)
    rm, clean_err = parse_marks(q.stderr)
    assert clean_err == '', clean_err
    bytes_bound = 3 * ext_size + 32768
    work_bound = 2 * dirs
    report('index-check-read-bytes', 0 < rm['bytes'] <= bytes_bound,
           f'region_bytes={rm["bytes"]} (TREE={ext_size} B); bound <= {bytes_bound}')
    report('index-check-read-nodes', rm['nodes'] == 0,
           f'CacheNode allocs={rm["nodes"]}; want 0')
    report('index-check-read-work', rm['search'] + rm['sort'] <= work_bound,
           f'search={rm["search"]} sort={rm["sort"]} total={rm["search"] + rm["sort"]}; bound <= {work_bound}')

    # 2. Write (roundtrip = parse + serialize) work on 12,000-file index
    rt_out = work / 'roundtrip.index'
    q = subprocess.run([str(probe), 'roundtrip', str(idx_path), str(rt_out)], capture_output=True, timeout=180)
    assert q.returncode == 0 and rt_out.read_bytes() == idx_bytes, (q.returncode, q.stderr[:200])
    tm, clean_err = parse_marks(q.stderr)
    assert clean_err == '', clean_err
    wm = {k: tm[k] - rm[k] for k in rm}
    report('index-check-write-bytes', 0 < wm['bytes'] <= bytes_bound,
           f'region_bytes={wm["bytes"]} (TREE={ext_size} B); bound <= {bytes_bound}')
    report('index-check-write-nodes', wm['nodes'] == 0,
           f'CacheNode allocs={wm["nodes"]}; want 0')
    report('index-check-write-work', wm['search'] + wm['sort'] <= work_bound,
           f'search={wm["search"]} sort={wm["sort"]} total={wm["search"] + wm["sort"]}; bound <= {work_bound}')

    # 3. Edge cases & exact error precedence matrix
    oid1 = bytes.fromhex(blob)
    e = lambda p, mode=0o100644, stage=0, ext=0: (p, mode, stage, ext, oid1)

    def check_case(name, raw, want_out):
        f = work / f'case-{name}.idx'
        f.write_bytes(raw)
        q = subprocess.run([str(probe), 'read', str(f)], capture_output=True, timeout=60)
        got = q.stdout.decode().strip()
        ok = q.returncode == 0 and got == want_out
        report(f'index-check-case-{name}', ok, f'got={got!r} want={want_out!r}')

    # Prefix boundary paths: a, a.txt, a/f, a0/f, a00/f, d10/x, d2/x
    base_entries = [
        e(b'a'), e(b'a.txt'), e(b'a/f'), e(b'a0/f'), e(b'a00/f'), e(b'd10/x'), e(b'd2/x'),
    ]
    # Valid TREE with reverse-ordered siblings and mixed lengths (not cache_before order)
    t_rev = (
        tree_rec(b'', 7, 5)
        + tree_rec(b'd2', 1, 0)
        + tree_rec(b'd10', 1, 0)
        + tree_rec(b'a00', 1, 0)
        + tree_rec(b'a0', 1, 0)
        + tree_rec(b'a', 1, 0)
    )
    check_case('out-of-order-siblings', build_index(base_entries, [(b'TREE', t_rev)]), 'read ok 7')

    # Alphabetical order (d10 before d2, violates length-first cache_before)
    t_alpha = (
        tree_rec(b'', 7, 5)
        + tree_rec(b'a', 1, 0)
        + tree_rec(b'a0', 1, 0)
        + tree_rec(b'a00', 1, 0)
        + tree_rec(b'd10', 1, 0)
        + tree_rec(b'd2', 1, 0)
    )
    check_case('alpha-siblings', build_index(base_entries, [(b'TREE', t_alpha)]), 'read ok 7')

    # Duplicate sibling at root (adjacent)
    t_dup_adj = tree_rec(b'', -1, 2) + tree_rec(b'a', -1, 0) + tree_rec(b'a', -1, 0)
    check_case('dup-root-adj', build_index(base_entries, [(b'TREE', t_dup_adj)]), 'read error invalid_index')

    # Duplicate sibling at root (non-adjacent)
    t_dup_nonadj = tree_rec(b'', -1, 3) + tree_rec(b'a', -1, 0) + tree_rec(b'd2', -1, 0) + tree_rec(b'a', -1, 0)
    check_case('dup-root-nonadj', build_index(base_entries, [(b'TREE', t_dup_nonadj)]), 'read error invalid_index')

    # Duplicate sibling in nested directory (non-adjacent)
    nested_e = [e(b'p/a/x'), e(b'p/b/x'), e(b'q/a/x')]
    t_dup_nest = (
        tree_rec(b'', -1, 1)
        + tree_rec(b'p', -1, 3)
        + tree_rec(b'a', -1, 0)
        + tree_rec(b'b', -1, 0)
        + tree_rec(b'a', -1, 0)
    )
    check_case('dup-nested-nonadj', build_index(nested_e, [(b'TREE', t_dup_nest)]), 'read error invalid_index')

    # Same component name under two different parents: valid!
    t_same_comp = (
        tree_rec(b'', 3, 2)
        + tree_rec(b'p', 2, 2)
        + tree_rec(b'a', 1, 0)
        + tree_rec(b'b', 1, 0)
        + tree_rec(b'q', 1, 1)
        + tree_rec(b'a', 1, 0)
    )
    check_case('same-comp-diff-parents', build_index(nested_e, [(b'TREE', t_same_comp)]), 'read ok 3')

    # Invalidated parent with valid children: valid!
    t_inv_parent_ok = (
        tree_rec(b'', -1, 2)
        + tree_rec(b'p', -1, 2)
        + tree_rec(b'a', 1, 0)
        + tree_rec(b'b', 1, 0)
        + tree_rec(b'q', 1, 1)
        + tree_rec(b'a', 1, 0)
    )
    check_case('invalidated-parent-valid-child', build_index(nested_e, [(b'TREE', t_inv_parent_ok)]), 'read ok 3')

    # Invalidated parent with wrong child span: refused!
    t_inv_parent_bad = (
        tree_rec(b'', -1, 2)
        + tree_rec(b'p', -1, 2)
        + tree_rec(b'a', 2, 0)
        + tree_rec(b'b', 1, 0)
        + tree_rec(b'q', 1, 1)
        + tree_rec(b'a', 1, 0)
    )
    check_case('invalidated-parent-bad-child', build_index(nested_e, [(b'TREE', t_inv_parent_bad)]), 'read error invalid_index')

    # Valid parent with invalidated child: valid!
    t_val_parent_inv_child = (
        tree_rec(b'', 3, 2)
        + tree_rec(b'p', 2, 2)
        + tree_rec(b'a', -1, 0)
        + tree_rec(b'b', 1, 0)
        + tree_rec(b'q', 1, 1)
        + tree_rec(b'a', 1, 0)
    )
    check_case('valid-parent-invalidated-child', build_index(nested_e, [(b'TREE', t_val_parent_inv_child)]), 'read ok 3')

    # Empty directory count=0 when truly empty vs non-empty
    t_empty_ok = tree_rec(b'', 7, 1) + tree_rec(b'empty', 0, 0)
    check_case('empty-dir-ok', build_index(base_entries, [(b'TREE', t_empty_ok)]), 'read ok 7')
    t_empty_bad = tree_rec(b'', 7, 1) + tree_rec(b'a', 0, 0)
    check_case('empty-dir-nonempty', build_index(base_entries, [(b'TREE', t_empty_bad)]), 'read error invalid_index')

    # Span count off by +1 and -1
    t_off_plus = tree_rec(b'', 7, 1) + tree_rec(b'a', 2, 0)
    check_case('span-off-plus', build_index(base_entries, [(b'TREE', t_off_plus)]), 'read error invalid_index')
    t_off_minus = tree_rec(b'', 6, 1) + tree_rec(b'a', 1, 0)
    check_case('span-off-minus', build_index(base_entries, [(b'TREE', t_off_minus)]), 'read error invalid_index')

    # Unmerged entry inside valid span (refused) vs invalidated span (accepted)
    unmerged_e = [e(b'a/f', stage=2), e(b'b/f', stage=0)]
    t_unm_bad = tree_rec(b'', -1, 2) + tree_rec(b'a', 1, 0) + tree_rec(b'b', 1, 0)
    check_case('unmerged-in-valid-span', build_index(unmerged_e, [(b'TREE', t_unm_bad)]), 'read error invalid_index')
    t_unm_ok = tree_rec(b'', -1, 2) + tree_rec(b'a', -1, 0) + tree_rec(b'b', 1, 0)
    check_case('unmerged-in-invalid-span', build_index(unmerged_e, [(b'TREE', t_unm_ok)]), 'read ok 2')

    # Intent-to-add entry inside valid span (refused) vs invalidated span (accepted)
    ita_e = [e(b'a/f', ext=0x2000), e(b'b/f')]
    check_case('ita-in-valid-span', build_index(ita_e, [(b'TREE', t_unm_bad)], version=3), 'read error invalid_index')
    check_case('ita-in-invalid-span', build_index(ita_e, [(b'TREE', t_unm_ok)], version=3), 'read ok 2')

    # Error precedence: bad TREE syntax beats bad entry mode
    bad_mode_e = [e(b'a/f', mode=0o100600)]
    check_case('err-order-tree-before-entry', build_index(bad_mode_e, [(b'TREE', b'\0x 0\n')]), 'read error invalid_index')

    # Error precedence: unknown extension before bad TREE syntax -> Unsupported
    check_case('err-order-unknown-before-tree',
               build_index([e(b'a/f')], [(b'ZZZZ', b''), (b'TREE', b'\0x 0\n')]),
               'read error Unsupported(index extension ZZZZ)')

    # Error precedence: bad TREE syntax before unknown extension -> invalid_index
    check_case('err-order-tree-before-unknown',
               build_index([e(b'a/f')], [(b'TREE', b'\0x 0\n'), (b'ZZZZ', b'')]),
               'read error invalid_index')

    # Error precedence: valid TREE syntax + sparse dir entry + bad TREE span -> Unsupported(index sparse directory)
    sparse_e = [e(b'a/f', mode=0o40000)]
    check_case('err-order-entry-before-span-sparse',
               build_index(sparse_e, [(b'TREE', tree_rec(b'', 99, 0))]),
               'read error Unsupported(index sparse directory)')

    # Error precedence: valid TREE syntax + bad entry mode + bad TREE span -> invalid_tree
    check_case('err-order-entry-before-span-mode',
               build_index(bad_mode_e, [(b'TREE', tree_rec(b'', 99, 0))]),
               'read error invalid_tree')

    # Error precedence: valid TREE + malformed REUC (bad mode) -> invalid_tree
    bad_reuc = b'a\0' + b'100600\0' + b'0\0' + b'0\0' + oid1
    check_case('err-order-reuc-bad-mode',
               build_index([e(b'a/f')], [(b'TREE', tree_rec(b'', 1, 0)), (b'REUC', bad_reuc)]),
               'read error invalid_tree')

    # Duplicate TREE extension -> invalid_index
    check_case('dup-tree-ext',
               build_index([e(b'a/f')], [(b'TREE', tree_rec(b'', 1, 0)), (b'TREE', tree_rec(b'', 1, 0))]),
               'read error invalid_index')

    # Version 4 index with TREE
    check_case('v4-with-tree', build_index(base_entries, [(b'TREE', t_alpha)], version=4), 'read ok 7')

    failures = sum(not ok for _, ok in rows)
    print(f'index-check-work: {len(rows)} rows, {failures} failures; zero skips', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
