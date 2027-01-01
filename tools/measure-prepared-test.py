#!/usr/bin/env python3
"""den#192: every peak den's tools read is read with the measured program's file evicted from the page cache.

A peak resident set read through tools/minimal-parent.c counts the measured program's own file pages that the
kernel maps in, and how many it maps depends on that file's state in the page cache. In den#192's paired take, a
wholly cached den binary read 0.4 to 1.2 MiB higher on native than the same binary evicted before each run, and two
wholly cached files of den read 600 to 700 KiB apart. Evicted before every run, a binary read the lowest peaks with
the least spread. So the parent's --evict evicts the command's own file (fdatasync, then
posix_fadvise(POSIX_FADV_DONTNEED)) before starting it, and writes REPORT.state: "evicted <path> <resident>/<pages>"
(pages read with mincore after the eviction), or "unsupported <path>" where the host has no posix_fadvise (macOS).
Every measured run, of den and of Git alike, passes --evict.

Rows:
  measure-prepared-callers       every call that starts the parent in TOOLS passes --evict, read from each tool's
                                 source; red by the tool's name (and when a listed tool starts the parent nowhere)
  measure-prepared-den-native    a fresh copy of target/native/den, wholly cached, run through the parent with
                                 --evict: REPORT.state reads "evicted" with at most 5% of the file's pages resident
  measure-prepared-den-release   the same for target/release/den
  measure-prepared-git           the same for the pinned Git (DEN_GIT)
The last three need posix_fadvise and SKIP by name without it (macOS).
"""
import argparse
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ('add-scale-test.py', 'diff-scale-test.py', 'hash-scale-test.py', 'helper-failure-test.py',
         'index-scale-test.py', 'large-blob-test.py', 'pull-memory-test.py', 'pull-scale-test.py',
         'read-scale-test.py', 'refs-scale-test.py', 'speed-measure.py', 'status-scale-test.py', 'summary-scale-test.py',
         'walk-memory-test.py')
LIMIT = 0.05


def parent_calls(source):
    """Every call whose command list starts with the parent: (line, has --evict)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not node.args or not isinstance(node.args[0], ast.List):
            continue
        elts = node.args[0].elts
        if not elts or 'parent' not in ast.unparse(elts[0]):
            continue
        found.append((node.lineno, any(isinstance(e, ast.Constant) and e.value == '--evict' for e in elts)))
    return found


def callers():
    wrong = []
    for name in TOOLS:
        calls = parent_calls((ROOT / 'tools' / name).read_text())
        if not calls:
            wrong.append(f'{name}: starts the parent nowhere')
        wrong += [f'{name}:{line}: no --evict' for line, ok in calls if not ok]
    return wrong


def residency(path):
    """Resident pages of path, and its pages (mincore over a private mapping)."""
    import ctypes
    import mmap
    page = os.sysconf('SC_PAGE_SIZE')
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mmap.restype = ctypes.c_void_p
    libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    size = path.stat().st_size
    pages = (size + page - 1) // page
    fd = os.open(path, os.O_RDONLY)
    try:
        addr = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_PRIVATE, fd, 0)
        if addr is None or addr == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_errno(), 'mmap')
        try:
            vec = ctypes.create_string_buffer(pages)
            if libc.mincore(addr, size, vec) != 0:
                raise OSError(ctypes.get_errno(), 'mincore')
            return sum(b & 1 for b in vec.raw), pages
        finally:
            libc.munmap(addr, size)
    finally:
        os.close(fd)


def evicted(parent, work, program, argv):
    """Run program through the parent with --evict; the row's complaint, or None, and what REPORT.state read."""
    report = work / 'usage'
    state = Path(str(report) + '.state')
    for p in (report, state):
        p.unlink(missing_ok=True)
    before = residency(program)
    q = subprocess.run([str(parent), '--evict', str(report), str(program), *argv], cwd=work,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    if q.returncode != 0:
        return f'parent exit {q.returncode}', ''
    if not state.exists():
        return 'no REPORT.state', ''
    text = state.read_text().strip()
    words = text.split()
    if len(words) != 3 or words[0] != 'evicted' or words[1] != str(program):
        return f'REPORT.state reads {text!r}', text
    resident, pages = map(int, words[2].split('/'))
    if pages == 0 or resident > LIMIT * pages:
        return f'{resident}/{pages} resident after the eviction (more than {LIMIT:.0%})', text
    return None, f'{text} (resident before {before[0]}/{before[1]})'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tiers', default='native,release')
    a = p.parse_args()
    failed = 0

    def verdict(name, problem, detail=''):
        nonlocal failed
        failed += problem is not None
        print(('FAIL ' if problem else 'PASS ') + name + (': ' + problem if problem else '') +
              (f' [{detail}]' if detail else ''), flush=True)

    wrong = callers()
    verdict('measure-prepared-callers', '; '.join(wrong) if wrong else None, f'{len(TOOLS)} tools')
    work = ROOT / 'target' / 'measure-prepared'
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    parent = work / 'minimal-parent'
    subprocess.run(['cc', '-O2', '-Wall', '-Werror', '-o', str(parent), str(ROOT / 'tools/minimal-parent.c')],
                   check=True)
    programs = []
    if not hasattr(os, 'posix_fadvise'):
        for name in [f'measure-prepared-den-{t}' for t in a.tiers.split(',')] + ['measure-prepared-git']:
            print(f'SKIP {name}: this host has no posix_fadvise (macOS); the parent cannot evict here', flush=True)
        shutil.rmtree(work, ignore_errors=True)
        print(f'measure-prepared: {failed} failures', flush=True)
        return 1 if failed else 0
    for tier in a.tiers.split(','):
        source = ROOT / 'target' / tier / 'den'
        if not source.exists():
            verdict(f'measure-prepared-den-{tier}', f'build target/{tier}/den first')
            continue
        copy = work / f'den-{tier}'
        shutil.copyfile(source, copy)
        os.chmod(copy, 0o755)
        programs.append((f'measure-prepared-den-{tier}', copy, ['--version']))
    git = os.environ.get('DEN_GIT')
    if git:
        programs.append(('measure-prepared-git', Path(git).resolve(), ['--version']))
    else:
        verdict('measure-prepared-git', 'no DEN_GIT (run under tools/env with the pinned Git)')
    for name, program, argv in programs:
        subprocess.run([str(program), *argv], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # cached first
        problem, detail = evicted(parent, work, program, argv)
        verdict(name, problem, detail)
    shutil.rmtree(work, ignore_errors=True)
    print(f'measure-prepared: {failed} failures', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
