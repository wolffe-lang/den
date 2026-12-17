#!/usr/bin/env python3
"""Bound the cost of replacing index entries (den#384).

At fixed tree size, vary only selected paths (source checkout) or old paths
changed by the stash. The difference in peaks includes path names and output,
not another copy of the index per replacement. Separately increase the total
file payload by 16 MiB. Whole-command ratios are independent of these slopes.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRUE = runpy.run_path(str(ROOT/'tools/measurement-command.py'))['true_program']
ORACLE = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
NOISE_KIB = 2048
PAYLOAD_KIB = 4096
BASE_KIB = 8192
ENV = dict(os.environ, GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
           GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid',
           GIT_AUTHOR_DATE='2001-01-01T00:00:00Z', GIT_COMMITTER_DATE='2001-01-01T00:00:00Z',
           SHELL='/bin/sh', GIT_OPTIONAL_LOCKS='1')


def check(ok, *message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def filename(i):
    return f'd{i//100:04d}/f{i:06d}'


def blob(i, tag, extra=0):
    key = f'{tag}:{i:06d}'.encode()
    return key + b' ' + sha(key).encode() + hashlib.shake_256(key).digest(extra) + b'\n'


def git(a, cwd, *args, data=None):
    p = subprocess.run([a.git, *map(str, args)], cwd=cwd, env=ENV, capture_output=True,
                       input=data, timeout=180)
    check(p.returncode == 0, args, p.returncode, p.stderr[-500:])
    return p.stdout


def seed(a, n, d, extra):
    folder = a.work / f'seed-{n}-{d}-{extra}'
    repo, bare = folder/'template', folder/'tree.git'
    if (folder/'ready').exists():
        return repo
    folder.mkdir()
    git(a, folder, 'init', '--bare', '--initial-branch=main', bare)
    script = bytearray()
    for branch, count, tag in [('main', n, 'base'), ('feature', d, 'next')]:
        script += (f'commit refs/heads/{branch}\ncommitter Fixture <fixture@example.invalid> '
                   f'{978307200 if branch == "main" else 978307201} +0000\ndata 1\nx\n').encode()
        if branch == 'feature':
            script += b'from refs/heads/main\n'
        for i in range(count):
            data = blob(i, tag, extra)
            script += f'M 100644 inline {filename(i)}\ndata {len(data)}\n'.encode() + data + b'\n'
        script += b'\n'
    git(a, bare, 'fast-import', '--quiet', data=script)
    git(a, folder, 'clone', '--quiet', '--no-local', bare, repo)
    check(git(a, repo, 'ls-files', '-z').count(b'\0') == n, 'fixture size')
    check(git(a, repo, 'diff', '--name-only', '-z', 'HEAD', 'origin/feature').count(b'\0') == d,
          'changed count')
    (folder/'ready').touch()
    return repo


def prepare(a, repo, op, n, d, selected, extra):
    shutil.copytree(seed(a, n, d, extra), repo, symlinks=True)
    if op == 'apply':
        for i in range(d):
            (repo/filename(i)).write_bytes(blob(i, 'dirty', extra))
        git(a, repo, 'stash', 'push', '--quiet', '-m', 'census')
        return ['stash', 'apply']
    paths = ['.'] if selected == n else [filename(i) for i in range(selected)]
    return ['checkout', 'origin/feature', '--', *paths]


def capped():
    if sys.platform.startswith('linux'):
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))


def measure(a, repo, argv):
    report = a.work/'usage'
    report.unlink(missing_ok=True)
    p = subprocess.run([str(a.parent), '--evict', '--timeout', '180', str(report), *argv],
                       cwd=repo, env=ENV, stdin=subprocess.DEVNULL, capture_output=True,
                       preexec_fn=capped)
    check(p.returncode == 0, 'minimal parent', p.returncode, p.stderr[-500:])
    rc, peak, user, system, wall, timeout = report.read_text().split()
    return dict(exit=int(rc), kib=int(peak), cpu=float(user)+float(system), wall=float(wall),
                timeout=int(timeout), stdout=sha(p.stdout), stderr=sha(p.stderr),
                diagnostic=p.stderr[-500:].decode(errors='replace'))


def state(a, repo, n, op, d, extra):
    files = hashlib.sha256()
    for i in range(n):
        path = repo/filename(i)
        tag = ('dirty' if op == 'apply' else 'next') if i < d else 'base'
        data = path.read_bytes()
        check(data == blob(i, tag, extra), 'wrong file', i)
        files.update(f'{i}:{path.lstat().st_mode}:'.encode() + hashlib.sha256(data).digest())
    check(not (repo/'.git/index.lock').exists(), 'left index lock')
    refs = ['HEAD', 'refs/stash'] if op == 'apply' else ['HEAD']
    return dict(files=files.hexdigest(), index=sha(git(a, repo, 'ls-files', '-s', '-z')),
                refs=git(a, repo, 'rev-parse', *refs).decode().splitlines())


def pair(a, op, n, d, selected, extra=0):
    key = f'{op}-{n}-{d}-{selected}-{extra}'
    if key in a.results:
        return a.results[key]
    if a.tiny:
        n, d, selected, extra = 12, 4, 12 if selected == n else 6, min(extra, 32)
    runs = {}
    for label, program in [('git', a.git), ('den', a.den)]:
        with tempfile.TemporaryDirectory(dir=a.work) as folder:
            repo = Path(folder)/'copy'
            args = prepare(a, repo, op, n, d, selected, extra)
            run = runs[label] = measure(a, repo, [program, *args])
            if run['exit'] == 0:
                run.update(state(a, repo, n, op, d if op == 'apply' else min(selected, d), extra))
    a.results[key] = runs
    print('SAMPLE', key, json.dumps(runs, sort_keys=True), flush=True)
    return runs


def checked(runs):
    g, r = runs['git'], runs['den']
    for label, sample in runs.items():
        check(not sample['timeout'] and sample['exit'] == 0, label, '1 GiB AS cap',
              sample['exit'], sample['diagnostic'])
    for key in ('files', 'index', 'refs', 'stdout', 'stderr'):
        check(g[key] == r[key], key, g[key], r[key])
    return r['kib']


def slope(a, op, n):
    if op == 'checkout':
        low, high = 32, 128
        samples = [pair(a, op, n, 64, k) for k in (low, high)]
    else:
        low, high = 16, 64
        samples = [pair(a, op, n, d, n) for d in (low, high)]
    start, end = map(checked, samples)
    delta = end-start
    print(f'DELTA {op} {n} {delta} KiB {delta*1024/((high-low)*n):.2f} bytes/pair')
    check(abs(delta) <= NOISE_KIB, 'growth KiB', delta, 'noise', NOISE_KIB)


def payload(a, op):
    samples = [pair(a, op, 512, 64, 512, extra) for extra in (0, 32768)]
    small, big = map(checked, samples)
    check(big-small <= PAYLOAD_KIB, 'payload growth KiB', big-small, 'limit', PAYLOAD_KIB)


def whole(a, op, n):
    sample = pair(a, op, n, 4096 if n == 50000 else 64, n)
    ceiling = 2*sample['git']['kib']+BASE_KIB
    peak = checked(sample)
    check(peak <= ceiling, 'whole peak KiB', peak, '2 x Git + 8 MiB', ceiling)


def timestamps(a):
    observed = []
    # Same paths and stable, non-racy mtimes; never compare wall clocks.
    for label, program in [('git', a.git), ('den', a.den)]:
        with tempfile.TemporaryDirectory(dir=a.work) as folder:
            repo = Path(folder)/'copy'
            args = prepare(a, repo, 'checkout', 8, 1, 8, 0)
            names = [repo/filename(i) for i in range(8)]
            for path in names:
                os.utime(path, (1600000000, 1600000000))
            git(a, repo, 'update-index', '--refresh')
            names[2].write_bytes(b'unstaged edit\n')
            for path in names[2:4]:
                os.utime(path, (1500000000, 1500000000))
            names[4].chmod(0o755)
            before = [p.stat().st_mtime_ns for p in names]
            result = measure(a, repo, [program, *args])
            check(result['exit'] == 0, result)
            touched = [p.stat().st_mtime_ns != stamp for p, stamp in zip(names, before)]
            print('MTIME', label, 'changed clean dirty stale wrong-mode clean clean clean', touched)
            observed.append((touched, state(a, repo, 8, 'checkout', 1, 0), result['stdout'], result['stderr']))
    check(observed[0][0][0] and observed[0][0][2], 'missing positive mtime control')
    check(observed[0] == observed[1], 'mtime or resulting state differs', observed)


def run(a):
    a.results = {}
    floor = [measure(a, a.work, [TRUE()]) for _ in range(3)]
    check(all(r['exit'] == 0 for r in floor), 'floor', floor)
    print('FLOOR KiB', [r['kib'] for r in floor])
    rows = []
    if a.whole:
        for n in (512, 1024, 2048, 50000):
            for op in ('checkout', 'apply'):
                rows.append((f'restore-whole-{op}-{n}', whole, (op, n)))
    else:
        rows.append(('restore-checkout-mtime', timestamps, ()))
        for op in ('checkout', 'apply'):
            for n in (512, 1024, 2048):
                rows.append((f'restore-slope-{op}-{n}', slope, (op, n)))
            rows.append((f'restore-payload-{op}', payload, (op,)))
    check(len(set(r[0] for r in rows)) == (8 if a.whole else 9), 'row count')
    failed = []
    for name, fn, args in rows:
        try:
            fn(a, *args)
            print('PASS', name, flush=True)
        except Exception as exc:
            print('FAIL', name, repr(exc), flush=True)
            failed.append(name)
    print('RESTORE-SCALE', len(rows), 'rows', len(failed), 'failed', flush=True)
    return int(bool(failed))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--den', default=str(ROOT/'target/release/den'))
    p.add_argument('--parent', type=Path)
    p.add_argument('--field-git', help='explicit development comparison, not pinned parity')
    p.add_argument('--tiny', action='store_true', help='harness rehearsal only')
    p.add_argument('--whole', action='store_true', help='separate whole-command target')
    a = p.parse_args()
    if a.tiny and not a.field_git:
        p.error('tiny fixtures require an explicit field Git')
    if not sys.platform.startswith('linux') and not a.tiny:
        print('SKIP restore-scale: requires Linux address-space limits')
        return 0
    a.git = a.field_git or os.environ['DEN_GIT']
    if a.field_git:
        print('FIELD', a.git, 'tiny', a.tiny)
    else:
        check(sha(Path(a.git).read_bytes()) == ORACLE, 'wrong Git')
    (ROOT/'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'target') as tmp:
        a.work = Path(tmp)
        if not a.parent:
            a.parent = a.work/'parent'
            subprocess.run(['cc', '-O2', '-o', a.parent, ROOT/'tools/minimal-parent.c'], check=True)
        return run(a)


if __name__ == '__main__':
    sys.exit(main())
