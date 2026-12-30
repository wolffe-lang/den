#!/usr/bin/env python3
"""status's minor page faults, phase by phase: where a warm `status --porcelain`
on the memory row's fixture (tools/status-fixture.py: 454 files) touches its
pages.

probes/status-phases ROOT faults makes the calls status makes, in its order and
with its arguments (status_command, then scan_status_ignoring_observed: the
options, the index read, HEAD, its tree, the walk, the attribute check, the
rows, the snapshot, the render, the write), and after each prints the
process's minor faults so far and the bytes its live regions hold. Its stdout
is the rendered status, which must equal `den status --porcelain`'s and the
pinned Git's byte for byte, so the phases are the ones status runs.

The probe runs as the memory row runs den for its faults: 9 times from the restored warm index
with optional locks off, from a copy of its binary in memory. The run with the
fewest faults in all is reported: each phase's faults (the difference from the
mark before it; the first counts exec, start-up and discovery, the last the
exit) and its live region bytes, in 64 KiB chunks. The probe is not den: its
code pages differ, its heap is status's.

This row records; tools/status-faults-test.py bounds. Linux only: elsewhere it
SKIPs by name, as the memory row does.
"""
import argparse
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys

R = Path(__file__).resolve().parent.parent
RUNS = 9
PHASES = ['start', 'options', 'index', 'head', 'tree', 'walk', 'attributes', 'rows', 'snapshot', 'render', 'write']
CHUNK = 65536


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), default='native')
    p.add_argument('--wolf', required=True)
    a = p.parse_args()
    name = 'status-phase-faults-' + a.tier
    if not sys.platform.startswith('linux'):
        print('SKIP %s reason=Linux only (proc_pid_stat(5); the fixture needs the pinned Linux Git)' % name,
              flush=True)
        return
    den = R / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL status-phase-faults-input: build target/%s/den first' % a.tier)
    git = str(Path(os.environ['DEN_GIT']).resolve())
    probe = R / 'target' / a.tier / 'status-phases'
    probe.parent.mkdir(parents=True, exist_ok=True)
    flags = ['--release'] if a.tier == 'release' else []
    subprocess.run([a.wolf, 'build', *flags, '--deny-warnings', str(R / 'probes/status-phases/main.lu'), '-o',
                    str(probe)], cwd=R, check=True)
    root = R / 'target' / ('status-phase-faults-' + a.tier)
    if root.exists():
        shutil.rmtree(root)
    q = subprocess.run([sys.executable, '-I', '-B', str(R / 'tools/status-fixture.py'), '--root', str(root)],
                       capture_output=True, timeout=600)
    if q.returncode:
        raise SystemExit('FAIL status-phase-faults-fixture: ' + q.stderr.decode('utf-8', 'replace')[-300:])
    repo = root / 'case'
    index = repo / '.git/index'
    warm = (root / 'warm.index').read_bytes()
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0')

    def once(argv, keep=()):
        index.write_bytes(warm)
        c0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        q = subprocess.run(argv, cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                           pass_fds=keep)
        c1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        return q, c1.ru_minflt - c0.ru_minflt

    theirs, _ = once([git, 'status', '--porcelain'])
    ours, _ = once([str(den), 'status', '--porcelain'])
    image = os.memfd_create('status-phases-' + a.tier)
    with open(probe, 'rb') as source, os.fdopen(os.dup(image), 'wb') as copy:
        shutil.copyfileobj(source, copy)
    in_memory = '/proc/self/fd/%d' % image
    problems, best = [], None
    for _ in range(RUNS):
        q, total = once([in_memory, '.', 'faults'], (image,))
        marks = []
        for line in q.stderr.decode('utf-8', 'replace').splitlines():
            if line.startswith('FAULTS '):
                fields = dict(f.split('=', 1) for f in line.split()[1:])
                marks.append((fields['phase'], fields['minflt'], fields['live']))
        if q.returncode != 0 or [m[0] for m in marks] != PHASES or not all(m[1].isdigit() for m in marks):
            problems.append('probe exit %d, marks %r' % (q.returncode, [m[:2] for m in marks]))
            break
        if (q.stdout, q.returncode) != (theirs.stdout, theirs.returncode):
            problems.append('the probe\'s status differs from the pinned Git\'s')
            break
        if best is None or total < best[0]:
            best = (total, [(m[0], int(m[1]), int(m[2])) for m in marks])
    os.close(image)
    if (ours.returncode, ours.stdout, ours.stderr) != (theirs.returncode, theirs.stdout, theirs.stderr):
        problems.append('den status differs from the pinned Git\'s')
    rows = []
    if best is not None and not problems:
        total, marks = best
        before = 0
        for phase, minflt, live in marks:
            rows.append(dict(phase=phase, faults=minflt - before, live=live, chunks=-(-live // CHUNK)))
            before = minflt
        rows.append(dict(phase='exit', faults=total - before, live=0, chunks=0))
        for r in rows:
            print('PHASE-FAULTS %s phase=%s faults=%d live=%d chunks=%d' % (a.tier, r['phase'], r['faults'],
                  r['live'], r['chunks']), flush=True)
        if sum(r['faults'] for r in rows) != total or any(r['faults'] < 0 for r in rows):
            problems.append('phase faults do not add up to the run\'s %d' % total)
    out = R / 'target/runs' / name
    out.mkdir(parents=True, exist_ok=True)
    (out / 'summary.json').write_text(json.dumps(dict(tier=a.tier, runs=RUNS, rows=rows, problems=problems),
                                                 indent=2) + '\n')
    shutil.rmtree(root)
    if problems:
        print('FAIL %s %s' % (name, '; '.join(problems)), flush=True)
        raise SystemExit(1)
    print('PASS %s %d phases, %d faults in all, the same status as den\'s and the pinned Git\'s' % (
        name, len(rows), sum(r['faults'] for r in rows)), flush=True)
    print('%s: %d rows, 0 failures; zero skips' % (name, len(rows)), flush=True)


if __name__ == '__main__':
    main()
