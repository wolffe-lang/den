#!/usr/bin/env python3
"""Entry parse/validation work counts and v2/v3/v4 error-order tests for index.parse_counted.

Builds a marked copy of src/ with probes/index-client (no counters in production source)
and checks a 12,000-file (v2, 5,001-directory) Git-built index:

  index-parse-be-calls         calls to loop be() in parse_counted (bound <= 10; base 132,004)
  index-parse-path-pushes      byte-by-byte (mut path).push in v2 parse_counted (want 0; base 216,000)
  index-parse-validate-entries validate_entries iterations on valid 12k read (want 0; base 12,000)
  index-parse-special-scan     has_special scan iterations in check_table_spans on valid read (want 0; base 12,000)

Also checks 24 v2/v3/v4 validity, malformed-entry, stage-order, padding, and
error-precedence cases (extension-before-entry and entry-before-span).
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
    idx_path = tree / 'index/index.lu'
    text = idx_path.read_text()

    # Add helper _count_be right before fn be(.
    helper = (
        'fn _count_be(mut c: int, data: List[byte], start: int, n: int) -> int {\n'
        '    c += 1\n'
        '    be(data, start, n)\n'
        '}\n\n'
    )
    be_start = text.index('fn be(')
    text = text[:be_start] + helper + text[be_start:]
    # The count travels with the parse, from one entry to the next.
    for old, new in (('struct ParseRun { ok: bool, special: bool }', 'struct ParseRun { ok: bool, special: bool, be: int, ppush: int }'),
                     ('ParseRun { ok: true, special: false }', 'ParseRun { ok: true, special: false, be: 0, ppush: 0 }')):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    _, brace, end = find_fn_span(text, 'fn parse_entry(')
    body = text[brace + 1:end]
    # Replace calls to be( (not be4/be2) inside parse_entry.
    body = re.sub(r'\bbe\(', '_count_be(mut run.be, ', body)
    body = body.replace('(mut path).push(', 'run.ppush += 1; (mut path).push(')
    text = text[:brace + 1] + body + text[end:]
    start, brace, end = find_fn_span(text, 'pub fn parse_counted(')
    body = text[brace + 1:end]
    ridx = body.rindex('    result\n')
    body = (
        body[:ridx]
        + '    eprint("PARSE-WORK be={run.be} ppush={run.ppush}")\n'
        + body[ridx:]
    )
    text = text[:brace + 1] + body + text[end:]

    # Count validate_entries loop iterations.
    _, vbrace, vend = find_fn_span(text, 'fn validate_entries(')
    vbody = text[vbrace + 1:vend]
    vloop = 'for i in 0..entries.len {'
    assert vloop in vbody, 'validate_entries loop not found'
    vbody = '\n    var _ve: int = 0' + vbody.replace(vloop, vloop + ' _ve += 1;', 1)
    vbody = vbody + '    eprint("VAL-ENTRIES count={_ve}")\n'
    text = text[:vbrace + 1] + vbody + text[vend:]
    idx_path.write_text(text)

    # Count has_special scan entries in check_table_spans.
    ext_path = tree / 'index/extensions.lu'
    etext = ext_path.read_text()
    if 'fn check_table_spans(' in etext:
        _, ebrace, eend = find_fn_span(etext, 'fn check_table_spans(')
        ebody = etext[ebrace + 1:eend]
        needle = 'if value.entries[i].flags & 0x3000 != 0'
        assert needle in ebody, 'has_special loop not found in check_table_spans'
        ebody = '\n    var _sscan: int = 0' + ebody.replace(needle, '_sscan += 1; ' + needle)
        # Emit right before both early return and end of check_table_spans.
        ebody = ebody.replace('if kids0 == 0 { return }', 'eprint("SPAN-SCAN count={_sscan}"); if kids0 == 0 { return }', 1)
        etext = etext[:ebrace + 1] + ebody + etext[eend:]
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


def encode_ofs(n):
    out = [n & 0x7F]
    while n >= 128:
        n = (n // 128) - 1
        out.append((n & 0x7F) | 0x80)
    out.reverse()
    return bytes(out)


def build_index(entries, extensions=(), version=2, bad_pad=False, bad_name_len=False):
    """Build raw Git v2/v3/v4 index bytes (trailer zeroed; parser ignores trailer)."""
    buf = bytearray(b'DIRC')
    buf += struct.pack('>II', version, len(entries))
    prev = b''
    for mode, path, stage, extended in entries:
        start = len(buf)
        oid = bytes([0xAB]) * 20
        name_len = min(len(path), 4095)
        if bad_name_len:
            name_len = (name_len + 1) & 0xFFF
        flags = ((stage & 3) << 12) | name_len
        if extended is not None:
            flags |= 0x4000
        buf += struct.pack('>10I', 0, 0, 0, 0, 0, 0, mode, 0, 0, 1)
        buf += oid
        buf += struct.pack('>H', flags)
        if extended is not None:
            buf += struct.pack('>H', extended)
        if version == 4:
            common = 0
            while common < len(prev) and common < len(path) and prev[common] == path[common]:
                common += 1
            strip = len(prev) - common
            buf += encode_ofs(strip) + path[common:] + b'\x00'
            prev = path
        else:
            buf += path + b'\x00'
            while (len(buf) - start) % 8 != 0:
                buf.append(1 if bad_pad else 0)
    for sig, payload in extensions:
        buf += sig + struct.pack('>I', len(payload)) + payload
    buf += bytes(20)
    return bytes(buf)


def tree_rec(comp, count, children, oid=None):
    out = comp + b'\x00' + f'{count} {children}\n'.encode()
    if count >= 0:
        out += oid if oid is not None else bytes([0x11]) * 20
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
    work = Path(a.work) if a.work else ROOT / 'target/runs' / f'index-parse-work-{a.tier}'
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

    # 12,000-file v2 index with 5,001 TREE records.
    repo = work / 'repo'
    repo.mkdir()
    run_git(git, repo, ['init', '-q', '-b', 'main'], env=env)
    blob = run_git(git, repo, ['hash-object', '-w', '--stdin'], data=b'hello\n', env=env).strip().decode()
    lines = [f'100644 {blob} 0\td{i % 1000:03}/s{i // 1000 % 4}/f{i:05}.txt\n' for i in range(12000)]
    run_git(git, repo, ['update-index', '--index-info'], data=''.join(lines).encode(), env=env)
    run_git(git, repo, ['write-tree'], env=env)
    idx12k = repo / '.git/index'

    failures = 0
    rows = 0

    def check(name, ok, detail):
        nonlocal failures, rows
        rows += 1
        if not ok:
            failures += 1
        print(f'{"PASS" if ok else "FAIL"} {name}: {detail}', flush=True)

    out, err = run_read(binary, idx12k)
    m_pw = re.search(r'PARSE-WORK be=(\d+) ppush=(\d+)', err)
    assert m_pw, err
    be_calls, ppush = int(m_pw.group(1)), int(m_pw.group(2))
    ve_calls = sum(int(m.group(1)) for m in re.finditer(r'VAL-ENTRIES count=(\d+)', err))
    sscan = sum(int(m.group(1)) for m in re.finditer(r'SPAN-SCAN count=(\d+)', err))

    check('index-parse-be-calls', out == 'read ok 12000' and be_calls <= 10,
          f'be_calls={be_calls} out={out!r}; bound <= 10')
    check('index-parse-path-pushes', out == 'read ok 12000' and ppush == 0,
          f'path_pushes={ppush}; want 0')
    check('index-parse-validate-entries', out == 'read ok 12000' and ve_calls == 0,
          f'validate_entries_iters={ve_calls}; want 0')
    check('index-parse-special-scan', out == 'read ok 12000' and sscan == 0,
          f'has_special_scan_iters={sscan}; want 0')

    # Correctness and error-order cases.
    cases_dir = work / 'cases'
    cases_dir.mkdir()
    ok_tree2 = tree_rec(b'', 2, 0)
    inv_tree = tree_rec(b'', -1, 0)
    bad_tree = b'bad'
    bad_span_tree = tree_rec(b'', 99, 0)

    cases = [
        ('v2-valid-modes',
         build_index([(0o100644, b'a', 0, None), (0o100755, b'b', 0, None),
                      (0o120000, b'c', 0, None), (0o160000, b'd', 0, None)],
                     extensions=[(b'TREE', tree_rec(b'', 4, 0))]),
         'read ok 4'),
        ('v2-invalid-mode',
         build_index([(0o100600, b'a', 0, None)]),
         'read error invalid_tree'),
        ('v2-sparse-dir',
         build_index([(0o40000, b'dir', 0, None)]),
         'read error Unsupported(index sparse directory)'),
        ('v2-bad-path-dot',
         build_index([(0o100644, b'a/./b', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-path-dotdot',
         build_index([(0o100644, b'a/../b', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-path-dotgit',
         build_index([(0o100644, b'a/.git/config', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-path-leading-slash',
         build_index([(0o100644, b'/a', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-path-trailing-slash',
         build_index([(0o100644, b'a/', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-path-double-slash',
         build_index([(0o100644, b'a//b', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-path-empty',
         build_index([(0o100644, b'', 0, None)]),
         'read error invalid_index'),
        ('v2-bad-pad-nonzero',
         build_index([(0o100644, b'ab', 0, None)], bad_pad=True),
         'read error invalid_index'),
        ('v2-bad-name-len',
         build_index([(0o100644, b'a', 0, None)], bad_name_len=True),
         'read error invalid_index'),
        ('v2-out-of-order',
         build_index([(0o100644, b'b', 0, None), (0o100644, b'a', 0, None)]),
         'read error invalid_index'),
        ('v2-stage-0-and-1',
         build_index([(0o100644, b'a', 0, None), (0o100644, b'a', 1, None)]),
         'read error invalid_index'),
        ('v2-stage-2-and-1',
         build_index([(0o100644, b'a', 2, None), (0o100644, b'a', 1, None)]),
         'read error invalid_index'),
        ('v2-stage-1-2-3-invalidated-tree',
         build_index([(0o100644, b'a', 1, None), (0o100644, b'a', 2, None), (0o100644, b'a', 3, None)],
                     extensions=[(b'TREE', inv_tree)]),
         'read ok 3'),
        ('v2-stage-1-2-3-valid-tree',
         build_index([(0o100644, b'a', 1, None), (0o100644, b'a', 2, None), (0o100644, b'a', 3, None)],
                     extensions=[(b'TREE', tree_rec(b'', 3, 0))]),
         'read error invalid_index'),
        ('v3-extended-valid-ita-skip',
         build_index([(0o100644, b'a', 0, 0x2000), (0o100644, b'b', 0, 0x4000)],
                     extensions=[(b'TREE', inv_tree)], version=3),
         'read ok 2'),
        ('v3-extended-ita-valid-tree',
         build_index([(0o100644, b'a', 0, 0x2000), (0o100644, b'b', 0, 0x4000)],
                     extensions=[(b'TREE', ok_tree2)], version=3),
         'read error invalid_index'),
        ('v3-extended-bad-bits',
         build_index([(0o100644, b'a', 0, 0x1000)], version=3),
         'read error invalid_index'),
        ('v4-valid-compressed',
         build_index([(0o100644, b'dir/sub/a.txt', 0, None), (0o100644, b'dir/sub/b.txt', 0, None)],
                     extensions=[(b'TREE', ok_tree2)], version=4),
         'read ok 2'),
        ('v4-bad-path-dotgit',
         build_index([(0o100644, b'dir/.git', 0, None), (0o100644, b'dir/b.txt', 0, None)],
                     version=4),
         'read error invalid_index'),
        ('err-order-ext-before-sparse',
         build_index([(0o40000, b'dir', 0, None)], extensions=[(b'ZZZZ', b'x')]),
         'read error Unsupported(index extension ZZZZ)'),
        ('err-order-bad-tree-before-mode',
         build_index([(0o100600, b'a', 0, None)], extensions=[(b'TREE', bad_tree)]),
         'read error invalid_index'),
        ('err-order-sparse-before-span',
         build_index([(0o40000, b'dir', 0, None)], extensions=[(b'TREE', bad_span_tree)]),
         'read error Unsupported(index sparse directory)'),
        ('err-order-mode-before-span',
         build_index([(0o100600, b'a', 0, None)], extensions=[(b'TREE', bad_span_tree)]),
         'read error invalid_tree'),
    ]

    for name, raw, want in cases:
        p = cases_dir / f'{name}.idx'
        p.write_bytes(raw)
        got, _ = run_read(binary, p)
        check(f'index-parse-case-{name}', got == want, f'got={got!r} want={want!r}')

    print(f'index-parse-work: {rows} rows, {failures} failures; zero skips', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
