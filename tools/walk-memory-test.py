#!/usr/bin/env python3
"""Memory of a full worktree walk: path count, edit count and one big clean file.

Both commands read full bodies, even when a stat-clean entry needs no write.
Keep edits fixed while varying the number of paths. Keep paths and edits fixed
while growing the last clean file by 64 MiB. Measure only the command. Git
makes a fresh stat-clean tree with the same inodes used for the measurement.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRUE = runpy.run_path(str(ROOT/'tools/measurement-command.py'))['true_program']
PIN = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
LARGE = 64 * 1024 * 1024
ROWS = ('add-edited', 'add-clean', 'push-edited', 'add-slope', 'push-slope', 'add-body', 'push-body')
ENV = dict(os.environ, SHELL='/bin/sh', GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
           GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
           GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid',
           GIT_AUTHOR_DATE='1700000001 +0000', GIT_COMMITTER_DATE='1700000001 +0000')


def require(ok, *msg):
    if not ok:
        raise ValueError(msg)


def git(a, repo, *args, data=None):
    p = subprocess.run([a.git, *args], cwd=repo, input=data, env=ENV, capture_output=True, timeout=180)
    require(p.returncode == 0, args, p.returncode, p.stderr[-500:])
    return p.stdout


def name(i):
    return f'd{i // 100:04d}/f{i:06d}'


def body(tag, i, n, extra):
    return f'{tag} {i:06d}\n'.encode() + (b'x' * extra if i == n - 1 else b'')


def prepare(a, repo, n, edits, extra):
    git(a, repo, 'init', '-q', '--template=', '-b', 'main')
    stream = bytearray()
    for tag, count, branch in [('base', n, 'main'), ('next', min(4096, n - 1), 'next')]:
        stream.extend((f'commit refs/heads/{branch}\ncommitter Fixture <fixture@example.invalid> '
                       '1700000000 +0000\ndata 4\nseed\n').encode())
        if branch == 'next':
            stream.extend(b'from refs/heads/main\n')
        for i in range(count):
            text = body(tag, i, n, extra)
            stream.extend(f'M 100644 inline {name(i)}\ndata {len(text)}\n'.encode())
            stream.extend(text)
            stream.extend(b'\n')
        stream.extend(b'\n')
    stream.extend(b'done\n')
    git(a, repo, 'fast-import', '--quiet', data=stream)
    git(a, repo, 'repack', '-adq', '--window=0', '--no-write-bitmap-index')
    git(a, repo, 'reset', '--hard', '-q', 'HEAD')
    for i in range(n):
        os.utime(repo/name(i), (1600000000, 1600000000))
    git(a, repo, 'update-index', '--refresh')
    git(a, repo, 'write-tree')
    for i in range(edits):
        (repo/name(i)).write_bytes(body('dirty', i, n, extra))
    require(git(a, repo, 'diff-files', '--name-only', '-z') ==
            b''.join(name(i).encode() + b'\0' for i in range(edits)), 'dirty paths')
    return git(a, repo, 'rev-parse', 'HEAD').strip()


def verify(a, repo, op, n, edits, extra, head):
    require(not (repo/'.git/index.lock').exists(), 'left lock')
    require(head == git(a, repo, 'rev-parse', 'HEAD').strip(), 'HEAD changed')
    push = op == 'push'
    if push:
        require(git(a, repo, 'rev-parse', 'refs/stash^1', 'refs/stash^2^1').splitlines() ==
                [head, head], 'stash parents')
        require(len(set(git(a, repo, 'rev-parse', 'refs/stash^2^{tree}', 'HEAD^{tree}').splitlines())) == 1,
                'index parent tree')
        require((repo/'.git/logs/refs/stash').read_bytes().split()[1] ==
                git(a, repo, 'rev-parse', 'refs/stash').strip(), 'stash log')
        git(a, repo, 'diff-index', '--cached', '--quiet', 'HEAD')
        result = git(a, repo, 'ls-tree', '-rz', 'refs/stash')
    else:
        require(not (repo/'.git/refs/stash').exists(), 'unexpected stash')
        result = git(a, repo, 'ls-files', '--stage', '-z')
    rows = result.split(b'\0')
    require(len(rows) == n + 1 and rows[-1] == b'', 'row count', len(rows))
    for i, row in enumerate(rows[:-1]):
        text = body('dirty' if i < edits else 'base', i, n, extra)
        digest = hashlib.sha1(b'blob %d\0' % len(text))
        digest.update(text)
        oid = digest.hexdigest().encode()
        wanted = b'100644 blob ' + oid if push else b'100644 ' + oid + b' 0'
        require(row == wanted + b'\t' + name(i).encode(), 'wrong entry', i, row)
        require((repo/name(i)).read_bytes() == (body('base', i, n, extra) if push and i < edits else text),
                'wrong file', i)
    git(a, repo, 'diff-files', '--quiet')
    git(a, repo, 'fsck', '--full', '--no-progress')
    return hashlib.sha256(result).hexdigest()


def cap():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3, 2 * 1024 ** 3))


def measure(a, repo, argv):
    report = a.work/'usage'
    report.unlink(missing_ok=True)
    p = subprocess.run([a.parent, '--evict', report, *argv], cwd=repo, env=ENV, stdin=subprocess.DEVNULL,
                       capture_output=True, preexec_fn=cap)
    require(p.returncode == 0, 'small parent', p.returncode, p.stderr[-400:])
    status, kib, user, system, wall = report.read_text().split()
    require(int(status) == 0 and not p.stderr, 'command', status, p.stderr[-400:])
    return dict(kib=int(kib), cpu=float(user) + float(system), wall=float(wall),
                stdout=hashlib.sha256(p.stdout).hexdigest())


def pair(a, op, n, edits, extra=0):
    key = f'{op}-{n}-{edits}-{extra}'
    if key in a.samples:
        return a.samples[key]['den']['kib']
    if a.tiny:
        n, edits, extra = min(n, 105), min(edits, 3), min(extra, 512)
    args = ['add', '-A'] if op == 'add' else ['stash', 'push']
    samples = {}
    for label, tool in [('git', a.git), ('den', a.den)]:
        with tempfile.TemporaryDirectory(dir=a.work) as folder:
            repo = Path(folder)
            head = prepare(a, repo, n, edits, extra)
            run = measure(a, repo, [tool, *args])
            run['digest'] = verify(a, repo, op, n, edits, extra, head)
            require(run['kib'] > 0, 'no memory sample', label)
            samples[label] = run
    print('SAMPLE', key, json.dumps(samples, sort_keys=True), flush=True)
    for field in ('stdout', 'digest'):
        require(samples['git'][field] == samples['den'][field], key, field)
    a.samples[key] = samples
    return samples['den']['kib']


def row(a, label):
    op, kind = label.split('-')
    if kind == 'body':
        delta = pair(a, op, 256, 3, LARGE) - pair(a, op, 256, 3)
        print('BODY', op, delta, 'KiB increase for one clean 64 MiB file')
        require(delta <= 65536 + 8192, 'payload growth', delta)
    elif kind == 'slope':
        delta = pair(a, op, 50000, 4096) - pair(a, op, 12500, 4096)
        limit = 5120 if op == 'add' else 12800
        print('SLOPE', op, delta * 1024 / 37500, 'bytes/path, max', limit)
        require(delta * 1024 <= limit * 37500, 'growth KiB', delta)
    else:
        peak = pair(a, op, 50000, 0 if kind == 'clean' else 4096)
        limit = 240000 if op == 'add' else 642924
        require(peak <= limit, 'peak KiB', peak, 'max', limit)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--den', type=Path, default=ROOT/'target/release/den')
    p.add_argument('--parent', type=Path)
    p.add_argument('--field-git', help='explicit comparison outside the pinned gate')
    p.add_argument('--tiny', action='store_true', help='rehearse fixtures only')
    a = p.parse_args()
    if not sys.platform.startswith('linux'):
        print('SKIP walk-memory: Linux peak RSS and address-space limit required')
        return 0
    if a.tiny and not a.field_git:
        p.error('tiny fixtures require a field Git')
    a.git = a.field_git or os.environ['DEN_GIT']
    if not a.field_git:
        require(hashlib.sha256(Path(a.git).read_bytes()).hexdigest() == PIN, 'Git digest')
    a.samples = {}
    failed = []
    (ROOT/'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'target') as tmp:
        a.work = Path(tmp)
        if not a.parent:
            a.parent = a.work/'parent'
            subprocess.run(['cc', '-O2', '-o', a.parent, ROOT/'tools/minimal-parent.c'], check=True)
        print('FLOOR KiB', measure(a, a.work, [TRUE()])['kib'])
        for label in ROWS:
            try:
                row(a, label)
                print('PASS walk-' + label, flush=True)
            except Exception as e:
                failed.append(label)
                print('FAIL walk-' + label, repr(e), flush=True)
    print('WALK-MEMORY', 'tiny' if a.tiny else 'full', len(ROWS), 'rows', len(a.samples),
          'pairs', len(failed), 'failed')
    require(len(ROWS) == len(set(ROWS)) == 7 and len(a.samples) == 9, 'incomplete coverage')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
