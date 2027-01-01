#!/usr/bin/env python3
"""Hot-loop work counts and boundary cases for index parsing and cache-tree checking.

Builds a marked copy of src/ with probes/index-client (no counters in production source)
and checks a 12,000-file (5,001-directory) Git-built index:

  index-hotloop-pad-checks     evaluations of `pos - start & 7` in parse_counted (bound <= 12,000; base 96,000)
  index-hotloop-in-child-calls calls to `in_child` in check_table_spans (bound <= 14,500; base 17,998)
  index-hotloop-in-child-iters byte comparisons inside `in_child` (bound <= 36,000; base ~54,000)
  index-hotloop-cache-divs     `/ 6` divisions in scan_cache_counted (want 0; base 5,001)

Also tests all padding lengths 0..7 (valid and non-zero byte at every pad position),
special path bytes <= 47 (`!`, `-`, `.`, space), and cache-tree span sibling edge cases
(intervening files, out-of-order siblings, adjacent similar prefixes).
"""
import argparse
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def find_fn_span(text, sig):
    start = text.index(sig)
    brace = text.index(' {\n', start) + 1  # past the braces of an error set
    depth = 0
    pos = brace
    while pos < len(text):
        if text[pos] == '{':
            depth += 1
        elif text[pos] == '}':
            depth -= 1
            if depth == 0:
                return start, brace, pos
        pos += 1
    raise AssertionError(f'unclosed {sig}')


def mark(dst):
    tree = Path(shutil.copytree(ROOT / 'src', dst))

    # 1. Count `pos - start & 7` evaluations in a parse.
    idx_path = tree / 'index/index.lu'
    text = idx_path.read_text()
    helper = (
        'fn _pad_rem(mut c: int, x: int) -> int {\n'
        '    c += 1\n'
        '    x & 7\n'
        '}\n\n'
    )
    be_start = text.index('fn be4(')
    text = text[:be_start] + helper + text[be_start:]
    # The count travels with the parse, from one entry to the next.
    for old, new in (('struct ParseRun { ok: bool, special: bool }', 'struct ParseRun { ok: bool, special: bool, padc: int }'),
                     ('ParseRun { ok: true, special: false }', 'ParseRun { ok: true, special: false, padc: 0 }')):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    _, brace, end = find_fn_span(text, 'fn parse_entry(')
    body = text[brace + 1:end]
    assert 'pos - start & 7' in body, 'pad mask not found in parse_entry'
    body = body.replace('pos - start & 7', '_pad_rem(mut run.padc, pos - start)')
    text = text[:brace + 1] + body + text[end:]
    _, brace, end = find_fn_span(text, 'pub fn parse_counted(')
    body = text[brace + 1:end]
    ridx = body.rindex('    result\n')
    body = body[:ridx] + '    eprint("HOT-PAD checks={run.padc}")\n' + body[ridx:]
    text = text[:brace + 1] + body + text[end:]
    idx_path.write_text(text)

    # 2. Count in_child calls and byte comparisons in check_table_spans, and `/ 6` in scan_cache_counted.
    ext_path = tree / 'index/extensions.lu'
    etext = ext_path.read_text()

    # Add counted twin of in_child right before check_table_spans.
    _, ic_brace, ic_end = find_fn_span(etext, 'fn in_child(')
    ic_body = etext[ic_brace + 1:ic_end]
    # Count loop iterations inside in_child_counted.
    loop_re = re.search(r'(for\s+\w+\s+in\s+[^{]+\{|while\s+[^{]+\{)', ic_body)
    assert loop_re, 'loop not found in in_child'
    ic_counted_body = (
        '\n    calls += 1'
        + ic_body[:loop_re.end()]
        + ' iters += 1;'
        + ic_body[loop_re.end():]
    )
    ic_sig = etext[etext.index('fn in_child('):ic_brace]
    ic_counted_sig = ic_sig.replace('fn in_child(', 'fn _in_child_c(mut calls: int, mut iters: int, ')
    ic_counted = ic_counted_sig + '{' + ic_counted_body + '}\n\n'
    ts_start, ts_brace, ts_end = find_fn_span(etext, 'fn check_table_spans(')
    ts_body = etext[ts_brace + 1:ts_end]
    ts_body = '\n    var _icc: int = 0, _ici: int = 0' + ts_body.replace('in_child(', '_in_child_c(mut _icc, mut _ici, ')
    ts_body = ts_body + '    eprint("HOT-SPAN calls={_icc} iters={_ici}")\n'
    etext = etext[:ts_start] + ic_counted + etext[ts_start:ts_brace + 1] + ts_body + etext[ts_end:]

    # Count `/ 6` divisions in scan_cache_counted.
    _, sc_brace, sc_end = find_fn_span(etext, 'fn scan_cache_counted(')
    sc_body = etext[sc_brace + 1:sc_end]
    sc_body = '\n    var _divs: int = 0' + sc_body
    if '/ 6' in sc_body:
        sc_body = sc_body.replace(
            'if kids > (data.len - pos) / 6',
            '_divs += 1\n        if kids > (data.len - pos) / 6',
            1,
        )
    ridx = sc_body.rindex('    CacheTable {')
    sc_body = sc_body[:ridx] + '    eprint("HOT-CACHE divs={_divs}")\n' + sc_body[ridx:]
    etext = etext[:sc_brace + 1] + sc_body + etext[sc_end:]
    ext_path.write_text(etext)


def build_client(work, wolf, tier):
    mark(work / 'src')
    probe = work / 'probe'
    shutil.copytree(ROOT / 'probes/index-client', probe)
    pkg = (probe / 'wolf.pkg').read_text().replace('../../src/', '../src/')
    (probe / 'wolf.pkg').write_text(pkg)
    binary = work / 'index-client'
    cmd = [wolf, 'build', '--deny-warnings']
    if tier == 'release':
        cmd.append('--release')
    cmd += [str(probe / 'main.lu'), '-o', str(binary)]
    p = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stdout + p.stderr)
        raise SystemExit(p.returncode)
    return binary


def build_v2(entries, extensions=(), bad_pad_at=None):
    buf = bytearray(b'DIRC')
    buf += struct.pack('>II', 2, len(entries))
    for idx, (mode, path) in enumerate(entries):
        start = len(buf)
        buf += struct.pack('>10I', 0, 0, 0, 0, 0, 0, mode, 0, 0, 1)
        buf += bytes([0xAB]) * 20
        buf += struct.pack('>H', min(len(path), 4095))
        buf += path + b'\x00'
        pad_i = 0
        while (len(buf) - start) % 8 != 0:
            val = 0x42 if (bad_pad_at is not None and idx == 0 and pad_i == bad_pad_at) else 0
            buf.append(val)
            pad_i += 1
    for sig, payload in extensions:
        buf += sig + struct.pack('>I', len(payload)) + payload
    buf += bytes(20)
    return bytes(buf)


def tree_rec(comp, count, children):
    out = comp + b'\x00' + f'{count} {children}\n'.encode()
    if count >= 0:
        out += bytes([0x11]) * 20
    return out


def run_read(binary, path):
    p = subprocess.run([str(binary), 'read', str(path)], capture_output=True, text=True)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)
    return p.stdout.strip(), p.stderr


def run_git(git, cwd, args, data=None, env=None):
    p = subprocess.run([git, *args], cwd=cwd, input=data, capture_output=True, env=env)
    assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
    return p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', default=str(ROOT / '.wolf-bin/wolf'))
    ap.add_argument('--tier', choices=('native', 'release'), default='native')
    ap.add_argument('--work')
    a = ap.parse_args()
    git = os.environ['DEN_GIT']
    runpy.run_path(str(ROOT / 'tools/work-oracle.py'))['require_git'](git)
    work = Path(a.work) if a.work else ROOT / 'target/runs' / f'index-hotloop-work-{a.tier}'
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

    binary = build_client(work, str(Path(a.wolf).resolve()), a.tier)

    repo = work / 'repo'
    repo.mkdir()
    run_git(git, repo, ['init', '-q', '-b', 'main'], env=env)
    blob = run_git(git, repo, ['hash-object', '-w', '--stdin'], data=b'hello\n', env=env).strip().decode()
    lines = [f'100644 {blob} 0\td{i % 1000:03}/s{i // 1000 % 4}/f{i:05}.txt\n' for i in range(12000)]
    run_git(git, repo, ['update-index', '--index-info'], data=''.join(lines).encode(), env=env)
    run_git(git, repo, ['write-tree'], env=env)

    failures = 0
    rows = 0

    def check(name, ok, detail):
        nonlocal failures, rows
        rows += 1
        if not ok:
            failures += 1
        print(f'{"PASS" if ok else "FAIL"} {name}: {detail}', flush=True)

    out, err = run_read(binary, repo / '.git/index')
    padc = int(re.search(r'HOT-PAD checks=(\d+)', err).group(1))
    m_sp = re.search(r'HOT-SPAN calls=(\d+) iters=(\d+)', err)
    ic_calls, ic_iters = int(m_sp.group(1)), int(m_sp.group(2))
    divs = int(re.search(r'HOT-CACHE divs=(\d+)', err).group(1))

    check('index-hotloop-pad-checks', out == 'read ok 12000' and padc <= 12000,
          f'pad_checks={padc} out={out!r}; bound <= 12000')
    check('index-hotloop-in-child-calls', out == 'read ok 12000' and ic_calls <= 14500,
          f'in_child_calls={ic_calls}; bound <= 14500')
    check('index-hotloop-in-child-iters', out == 'read ok 12000' and ic_iters <= 36000,
          f'in_child_iters={ic_iters}; bound <= 36000')
    check('index-hotloop-cache-divs', out == 'read ok 12000' and divs == 0,
          f'cache_divs={divs}; want 0')

    # Boundary tests: every padding length 0..7 (valid and non-zero byte at each pad slot).
    cases_dir = work / 'cases'
    cases_dir.mkdir()
    for plen in range(1, 9):
        path = b'a' * plen
        pad_len = (8 - ((62 + plen + 1) % 8)) % 8
        p = cases_dir / f'pad-ok-{plen}.idx'
        p.write_bytes(build_v2([(0o100644, path)]))
        got, _ = run_read(binary, p)
        check(f'hotloop-pad-ok-len-{plen}', got == 'read ok 1', f'pad={pad_len} got={got!r}')
        for bad_i in range(pad_len):
            pb = cases_dir / f'pad-bad-{plen}-{bad_i}.idx'
            pb.write_bytes(build_v2([(0o100644, path)], bad_pad_at=bad_i))
            got, _ = run_read(binary, pb)
            check(f'hotloop-pad-bad-len-{plen}-at-{bad_i}', got == 'read error invalid_index',
                  f'pad={pad_len} at={bad_i} got={got!r}')

    # Bytes <= 47 in valid and invalid paths.
    special_entries = [
        (0o100644, b' !-.dir/!file-1.txt'),
        (0o100644, b'.hidden/.gitignore'),
        (0o100644, b'a-b/c.d'),
    ]
    ps = cases_dir / 'special-bytes.idx'
    ps.write_bytes(build_v2(special_entries))
    got, _ = run_read(binary, ps)
    check('hotloop-special-bytes-ok', got == 'read ok 3', f'got={got!r}')

    # Sibling edge cases: intervening files, out-of-order siblings, wrong span on 2nd sibling.
    sib_entries = [
        (0o100644, b'a/1.txt'),
        (0o100644, b'a_file.txt'),
        (0o100644, b'b/1.txt'),
        (0o100644, b'b/2.txt'),
        (0o100644, b'c/1.txt'),
    ]
    good_tree = tree_rec(b'', 5, 3) + tree_rec(b'a', 1, 0) + tree_rec(b'b', 2, 0) + tree_rec(b'c', 1, 0)
    rev_tree = tree_rec(b'', 5, 3) + tree_rec(b'c', 1, 0) + tree_rec(b'b', 2, 0) + tree_rec(b'a', 1, 0)
    bad_sib_tree = tree_rec(b'', 5, 3) + tree_rec(b'a', 1, 0) + tree_rec(b'b', 1, 0) + tree_rec(b'c', 1, 0)
    # Malicious: sibling 'b' count=2 starts at b/1, then 'b' repeated? (already rejected by scan_cache_counted)
    # Also test valid 'b' (count=2) followed by 'c' (count=1) with an extra b/3 between them -> invalid!
    sib_extra = [
        (0o100644, b'a/1.txt'),
        (0o100644, b'b/1.txt'),
        (0o100644, b'b/2.txt'),
        (0o100644, b'b/3.txt'),
        (0o100644, b'c/1.txt'),
    ]
    bad_b_tree = tree_rec(b'', 5, 3) + tree_rec(b'a', 1, 0) + tree_rec(b'b', 2, 0) + tree_rec(b'c', 1, 0)
    for cname, ents, tr, want in [
        ('sib-intervening-ok', sib_entries, good_tree, 'read ok 5'),
        ('sib-reversed-ok', sib_entries, rev_tree, 'read ok 5'),
        ('sib-short-count', sib_entries, bad_sib_tree, 'read error invalid_index'),
        ('sib-extra-in-b', sib_extra, bad_b_tree, 'read error invalid_index'),
    ]:
        pc = cases_dir / f'{cname}.idx'
        pc.write_bytes(build_v2(ents, extensions=[(b'TREE', tr)]))
        got, _ = run_read(binary, pc)
        check(f'hotloop-{cname}', got == want, f'got={got!r} want={want!r}')

    print(f'index-hotloop-work: {rows} rows, {failures} failures; zero skips', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
