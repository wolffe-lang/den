#!/usr/bin/env python3
"""status's memory, counted in minor page faults: one warm `status --porcelain`
on the speed rows' fixture (tools/status-fixture.py: 454 files), den against
its bound and beside the pinned Git.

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
allocation of 46 bytes and up per list it reaches), 20 after. Status's phases
(the index read, HEAD's tree, the walk, the rows, the render) each touched new
pages, about 259 in all on this fixture (tools/status-phase-faults-test.py),
because nothing they allocated was freed. The bounds, warm status:

  status-faults-warm-native    at most 406 faults (448 before; 571 before that)
  status-faults-warm-release   at most 359 faults (422 before; 545 before that)

Status's phases now each run in a region of their own and hand the next phase
only what it needs: the rows and the render take the pages the walk freed, and
the tree some of what the index read freed. The index read touches more than
before, because its entries are copied out of its region whole, and the walk
takes few of the pages freed before it. Each bound is the change's measure plus
8: the least of 62 samples, two memory copies of the head's binary at 31 each,
from a measure that ran the base and the head interleaved in one hold (398 and
351; the base read 447 and 399). Every comparison of den's memory is taken that
way, never across two holds, whose spread alone moves a peak by 0.5 MiB.

Hosts read the same binary differently (the C library's and the loader's pages
fault as each kernel maps them), so each bound rests on a recorded basis per
host: that host's measure of the binary, plus 8. The container names its host
in DEN_FAULT_HOST (tools/in-container passes "hosted" on a hosted CI runner;
test bundles on the pool pass "pool"). A missing or unrecognised name takes the
lower basis. The row prints the basis it used. Until a hosted measure is
recorded apart from the pool's, the hosted basis is the pool's.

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
MARGIN = 8
# Each host's basis per tier: the least of its measure of the bound's binary.
BASES = {
    'pool': {'native': 398, 'release': 351},
    'hosted': {'native': 398, 'release': 351},
}


def basis(tier, host, bases=BASES):
    """The basis the row uses on a host: (label, least, bound). A host not in bases takes the lower basis."""
    if host in bases:
        return host, bases[host][tier], bases[host][tier] + MARGIN
    lower = min(sorted(bases), key=lambda h: bases[h][tier])
    return 'lower:%s (host %r not recorded)' % (lower, host), bases[lower][tier], bases[lower][tier] + MARGIN


def self_test():
    """The basis each host name chooses, on bases that differ, and on the recorded ones."""
    split = {'pool': {'native': 440, 'release': 414}, 'hosted': {'native': 443, 'release': 416}}
    cases = [('pool', 'pool', 448), ('hosted', 'hosted', 451), ('', 'lower:pool', 448), ('cloud', 'lower:pool', 448)]
    for host, label, bound in cases:
        got = basis('native', host, split)
        assert got[0].split(' ')[0] == label and got[2] == bound, (host, got)
    flipped = {'pool': {'native': 445, 'release': 414}, 'hosted': {'native': 441, 'release': 416}}
    assert basis('native', 'elsewhere', flipped)[0].startswith('lower:hosted') and basis('native', 'elsewhere', flipped)[2] == 449
    assert basis('release', 'elsewhere', flipped)[0].startswith('lower:pool')
    for tier in ('native', 'release'):
        for host in BASES:
            assert basis(tier, host)[2] == BASES[host][tier] + MARGIN
    print('PASS status-faults-basis-self-test: a recorded host takes its own basis, a missing or unrecorded one the '
          'lower, per tier; every recorded bound is its basis plus %d' % MARGIN, flush=True)
RUNS = 9


def least_faults(argv, repo, index, warm, env, keep=()):
    """The least minor faults of RUNS runs of argv in repo, each from the warm
    index, with the descriptors keep left open in the child; the first run's
    process output, which every run must repeat."""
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
    return min(counts), first


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), default='native')
    p.add_argument('--self-test', action='store_true')
    a = p.parse_args()
    if a.self_test:
        self_test()
        return
    name = 'status-faults-warm-' + a.tier
    if not sys.platform.startswith('linux'):
        print('SKIP %s reason=Linux only (a macOS page is 16 KiB; the fixture needs the pinned Linux Git)' % name,
              flush=True)
        return
    den = R / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL status-faults-input: build target/%s/den first' % a.tier)
    git = str(Path(os.environ['DEN_GIT']).resolve())
    root = R / 'target' / ('status-faults-' + a.tier)
    if root.exists():
        shutil.rmtree(root)
    q = subprocess.run([sys.executable, '-I', '-B', str(R / 'tools/status-fixture.py'), '--root', str(root)],
                       capture_output=True, timeout=600)
    if q.returncode:
        raise SystemExit('FAIL status-faults-fixture: ' + q.stderr.decode('utf-8', 'replace')[-300:])
    repo = root / 'case'
    index = repo / '.git/index'
    warm = (root / 'warm.index').read_bytes()
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0')
    image = os.memfd_create('den-' + a.tier)
    with open(den, 'rb') as source, os.fdopen(os.dup(image), 'wb') as copy:
        shutil.copyfileobj(source, copy)
    in_memory = '/proc/self/fd/%d' % image
    mine, ours = least_faults([in_memory, 'status', '--porcelain'], repo, index, warm, env, (image,))
    os.close(image)
    theirs_faults, theirs = least_faults([git, 'status', '--porcelain'], repo, index, warm, env)
    problems = []
    if ours != theirs:
        problems.append('den status exit %d differs from Git\'s %d, or its output does' % (ours[0], theirs[0]))
    label, least, bound = basis(a.tier, os.environ.get('DEN_FAULT_HOST', ''))
    print('BASIS %s host=%s least=%d bound=%d' % (name, label, least, bound), flush=True)
    if mine > bound:
        problems.append('%d faults over the bound %d' % (mine, bound))
    print('FAULTS %s den=%d git=%d bound=%d runs=%d' % (name, mine, theirs_faults, bound, RUNS), flush=True)
    print(('PASS ' if not problems else 'FAIL ') + name + ('' if not problems else ' ' + '; '.join(problems)),
          flush=True)
    shutil.rmtree(root)
    if problems:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
