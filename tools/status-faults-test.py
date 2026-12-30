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

Its page faults, from exec to exit, are a report beside the pinned Git's, with
the kernel and the page size. They were the check once, at most 415 and 365, and
could not be: they count the loader, the libraries and what the kernel maps at a
time, so one binary read 413 on one host and 417 on another. den and Git each
run 9 times from the restored warm index with optional locks off
(GIT_OPTIONAL_LOCKS=0), straight from this process: a child's faults count from
its exec. den runs from a copy of its binary in memory (memfd_create(2), executed
as /proc/self/fd/N), so that the count does not follow how the page cache holds
the file the build wrote. A fault may still map many pages: on Linux 6.8 some
1,000 pages of den's code were there after 430 faults in all.

Linux only: the counter is for glibc and the fixture needs the pinned Linux Git,
so elsewhere the row SKIPs by name.
"""
import argparse
import os
import platform
from pathlib import Path
import resource
import shutil
import subprocess
import sys

R = Path(__file__).resolve().parent.parent
CHUNK = 65536
HELD = {'native': 1160888, 'release': 1160888}
LENGTH = 119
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
    name = 'status-window-warm-' + a.tier
    if not sys.platform.startswith('linux'):
        print('SKIP %s reason=Linux only (the counter is for glibc; the fixture needs the pinned Linux Git)' % name,
              flush=True)
        return
    den = R / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL status-faults-input: build target/%s/den first' % a.tier)
    git = str(Path(os.environ['DEN_GIT']).resolve())
    root = padded(R / 'target' / ('status-faults-' + a.tier))
    if root.exists():
        shutil.rmtree(root)
    repo, index, warm = fixture(root)
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0')
    shim, report = root / 'status-window.so', root / 'window'
    subprocess.run(['cc', '-O2', '-Wall', '-Werror', '-shared', '-fPIC', str(R / 'tools/status-window.c'), '-o', str(shim),
                    '-ldl'], check=True)
    image = os.memfd_create('den-' + a.tier)
    with open(den, 'rb') as source, os.fdopen(os.dup(image), 'wb') as copy:
        shutil.copyfileobj(source, copy)
    argv = ['/proc/self/fd/%d' % image, 'status', '--porcelain']
    mine, ours, den_counts = least_faults(argv, repo, index, warm, env, (image,))
    runs = [window(argv, repo, index, warm, env, (image,), shim, report) for _ in range(3)]
    os.close(image)
    git_least, theirs, git_counts = least_faults([git, 'status', '--porcelain'], repo, index, warm, env)
    # Keep formatting and output outside both measurement loops, and every sample.
    report_counts(name, 'den', den_counts)
    report_counts(name, 'git', git_counts)
    print('FAULTS %s den=%d git=%d runs=%d kernel=%s page=%d (a report, no bound)' % (
        name, mine, git_least, RUNS, platform.release(), resource.getpagesize()), flush=True)
    seen = [run for run, _ in runs]
    for run in seen:
        print('WINDOW %s %s' % (name, ' '.join('%s=%d' % pair for pair in run.items())), flush=True)
    problems = judge_window(seen, [ours] + [out for _, out in runs], theirs, HELD[a.tier])
    print(('FAIL ' if problems else 'PASS ') + name + ' ' + (
        '; '.join(problems) or 'at most %d bytes held, bound %d' % (max(run['peak'] for run in seen), HELD[a.tier])),
        flush=True)
    shutil.rmtree(root)
    if problems:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
