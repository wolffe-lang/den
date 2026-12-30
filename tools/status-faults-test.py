#!/usr/bin/env python3
"""status's memory: one warm `status --porcelain` on the speed rows' fixture
(tools/status-fixture.py: 454 files), den against its bounds and beside the
pinned Git.

What it holds (den#540). tools/status-window.c, preloaded into the unchanged
den, stands before the C library's allocator and keeps the bytes that are live
from the first look for the repository to the first write of the result. The
loader, the libraries and den's own start lie before that window, and no kernel
has a say in it: the count is of blocks asked for, not of pages mapped.

  status-window-warm-native    at most 1,160,888 bytes over what was live before
  status-window-warm-release   the same

The bound is the most den held in 31 runs on each tier, 1,128,120 bytes, plus
half a chunk of 64 KiB. One more chunk kept to status's end held 1,192,120 at
the least. The runs differ by 80 bytes; the row reads three and refuses if they
differ by more than 4 KiB. status holds its files' paths, and its lists grow in
steps: at a path of 20 characters it held 32 KiB less than at 119. So the
fixture for this row lies at a path of 119 characters, wherever the checkout is.
The page faults up to the window and inside it are printed, and bound to
nothing. If a change makes den hold less, or the toolchain moves, measure again
by the same rule; never raise the bound by hand.

Its page faults, from exec to exit.

Each tool runs 9 times from the restored warm index with optional locks off
(GIT_OPTIONAL_LOCKS=0), straight from this process. A run's faults are the
RUSAGE_CHILDREN difference across that one child: a child's faults count from
its exec, so this process's own size does not enter them (a peak would; peaks
are read through tools/minimal-parent.c and are not bound here). The row keeps
the least of the 9.

den runs from a copy of its binary in memory (memfd_create(2), executed as
/proc/self/fd/N), not from the file the build wrote. A fault maps the binary's
pages as the host's page cache holds them: a kernel that caches a file in large
folios maps more pages per fault, so the same binary read 11 to 14 fewer faults
from a fresh build directory than from a memory copy, and its count moved by 11
between two build directories. A memory copy maps one page per fault on every
host, so the row counts den's work and not the cache's layout. Git runs from its
pinned path: its count is printed beside den's and bound to nothing.

A minor fault is a page the process touches for the first time. den's ambient
region never frees (wolf-lang#191), so its faults past start-up follow the
bytes a status allocates: 28 chunks of 64 KiB on this fixture while den
deep-copied values it was done with (a plain push copies its operand, one
allocation of 46 bytes and up per list it reaches), 20 after; it allocates less
now. The bounds, warm status:

  status-faults-warm-native    at most 415 faults
  status-faults-warm-release   at most 365 faults

Each is a measure plus 8, half a chunk. The rule: two heads of den, and one of
them with a planted list of one chunk kept to status's end, run interleaved in
one hold with Git, each from a copy in memory, 31 rounds, three times over with
new copies. The bound is the larger of the two heads' least of 31 in any pass
(407 and 357), plus 8. It stands only if no nine samples in a row would fail it
(the highest least of nine was 409 and 359) and the planted chunk is over it in
every pass (its least was 418 and 369). The earlier bounds, 448 and 422, were
set the same way when den allocated more, and let that chunk through.

What they hold for: the pinned toolchain (wolf-toolchain.toml) and 4 KiB pages.
Another compiler or library lays memory out anew, and another page size counts
something else; the row refuses the latter. If a move of the toolchain turns
the row red, or makes den allocate less, measure again by the same rule. Never
loosen a bound by hand.

What they miss: a rise of less than one chunk. The planted one costs 12 to 15
faults and clears the bounds by 3 and 4.

Linux only: a macOS page is 16 KiB and the fixture needs the pinned Linux Git,
so elsewhere each row SKIPs by name.
"""
import argparse
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys

R = Path(__file__).resolve().parent.parent
BOUND = {'native': 415, 'release': 365}
CHUNK = 65536
HELD = {'native': 1160888, 'release': 1160888}
LENGTH = 119
PAGE = 4096
RUNS = 9


def least_faults(argv, repo, index, warm, env, keep=()):
    """The least minor faults of RUNS runs of argv in repo, each from the warm
    index, with the descriptors keep left open in the child; the first run's
    process output, which every run must repeat; and all counts in run order."""
    counts, first = [], None
    for _ in range(RUNS):
        index.write_bytes(warm)
        c0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        q = subprocess.run(argv, cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                           pass_fds=keep)
        c1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        out = (q.returncode, q.stdout, q.stderr)
        if first is None:
            first = out
        elif out != first:
            raise SystemExit('FAIL status-faults-harness: %s did not repeat its output' % argv[0])
        counts.append(c1.ru_minflt - c0.ru_minflt)
    return min(counts), first, counts


def window(argv, repo, index, warm, env, keep, shim, report):
    """What the counter in shim says of one warm run, and the run's output."""
    index.write_bytes(warm)
    report.unlink(missing_ok=True)
    q = subprocess.run(argv, cwd=repo, env=dict(env, LD_PRELOAD=str(shim), STATUS_WINDOW_REPORT=str(report)),
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=120, pass_fds=keep)
    line = report.read_text() if report.exists() else ''
    return {key: int(value) for key, value in (word.split('=') for word in line.split())}, (
        q.returncode, q.stdout, q.stderr)


def judge_window(seen, outputs, theirs, bound):
    """What is wrong with the runs of the window, if anything."""
    if not all(seen):
        return ['the window did not open and close']
    problems = [] if all(out == theirs for out in outputs) else ['den status under the counter differs from Git\'s']
    peaks = [run['peak'] for run in seen]
    if max(peaks) - min(peaks) > 4096:
        problems.append('the runs differ: %s' % ','.join(map(str, peaks)))
    if max(peaks) > bound:
        problems.append('%d bytes held, %d over the bound %d' % (max(peaks), max(peaks) - bound, bound))
    return problems


def fixture(root):
    """The fixture made at root, a new directory: its work tree, index and warm index."""
    q = subprocess.run([sys.executable, '-I', '-B', str(R / 'tools/status-fixture.py'), '--root', str(root)],
                       capture_output=True, timeout=600)
    if q.returncode:
        raise SystemExit('FAIL status-faults-fixture: ' + q.stderr.decode('utf-8', 'replace')[-300:])
    return root / 'case', root / 'case/.git/index', (root / 'warm.index').read_bytes()


def padded(root):
    """A directory beside root, its path LENGTH characters long."""
    short = str(root) + '-'
    if len(short) >= LENGTH:
        raise SystemExit('FAIL status-window-path: the checkout\'s path is %d characters too long' % (len(short) + 1 - LENGTH))
    return Path(short + 'p' * (LENGTH - len(short)))


def report_counts(name, tool, counts):
    print(f'FAULT-SAMPLES {name} {tool}=' + ','.join(map(str, counts)), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), default='native')
    a = p.parse_args()
    name = 'status-faults-warm-' + a.tier
    if not sys.platform.startswith('linux'):
        print('SKIP %s reason=Linux only (a macOS page is 16 KiB; the fixture needs the pinned Linux Git)' % name,
              flush=True)
        return
    if resource.getpagesize() != PAGE:
        raise SystemExit('FAIL %s the bound is for pages of %d bytes, not %d' % (name, PAGE, resource.getpagesize()))
    den = R / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL status-faults-input: build target/%s/den first' % a.tier)
    git = str(Path(os.environ['DEN_GIT']).resolve())
    root = R / 'target' / ('status-faults-' + a.tier)
    far = padded(root)
    for path in (root, far):
        if path.exists():
            shutil.rmtree(path)
    repo, index, warm = fixture(root)
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0')
    image = os.memfd_create('den-' + a.tier)
    with open(den, 'rb') as source, os.fdopen(os.dup(image), 'wb') as copy:
        shutil.copyfileobj(source, copy)
    in_memory = '/proc/self/fd/%d' % image
    mine, ours, den_counts = least_faults([in_memory, 'status', '--porcelain'], repo, index, warm, env, (image,))
    held_at = fixture(far)
    shim, report = far / 'status-window.so', far / 'window'
    subprocess.run(['cc', '-O2', '-Wall', '-Werror', '-shared', '-fPIC', str(R / 'tools/status-window.c'), '-o', str(shim),
                    '-ldl'], check=True)
    runs = [window([in_memory, 'status', '--porcelain'], *held_at, env, (image,), shim, report) for _ in range(3)]
    os.close(image)
    theirs_faults, theirs, git_counts = least_faults([git, 'status', '--porcelain'], repo, index, warm, env)
    # Keep formatting and output outside both measurement loops. Do not sort
    # the observations or discard any on a bound failure.
    report_counts(name, 'den', den_counts)
    report_counts(name, 'git', git_counts)
    held_name, seen = 'status-window-warm-' + a.tier, [run for run, _ in runs]
    held_problems = judge_window(seen, [out for _, out in runs], theirs, HELD[a.tier])
    for run in seen:
        print('WINDOW %s %s' % (held_name, ' '.join('%s=%d' % pair for pair in run.items())), flush=True)
    print(('FAIL ' if held_problems else 'PASS ') + held_name + ' ' + (
        '; '.join(held_problems) or 'at most %d bytes held, bound %d' % (max(run['peak'] for run in seen), HELD[a.tier])),
        flush=True)
    problems = []
    if ours != theirs:
        problems.append('den status exit %d differs from Git\'s %d, or its output does' % (ours[0], theirs[0]))
    if mine > BOUND[a.tier]:
        problems.append('%d faults over the bound %d' % (mine, BOUND[a.tier]))
    print('FAULTS %s den=%d git=%d bound=%d runs=%d' % (name, mine, theirs_faults, BOUND[a.tier], RUNS), flush=True)
    print(('PASS ' if not problems else 'FAIL ') + name + ('' if not problems else ' ' + '; '.join(problems)),
          flush=True)
    shutil.rmtree(root)
    shutil.rmtree(far)
    if problems or held_problems:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
