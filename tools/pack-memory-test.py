#!/usr/bin/env python3
"""The memory of making a pack, and the pack itself (den#530).

  pack-memory-window       the writer's delta window keeps its objects' bytes and
                           little more, by count (src/pack_memory_test.lu)
  pack-memory-installed    entries written and indexed one by one, their sizes round
                           a deflate block, are read back whole
  pack-memory-write-*      the peak of a process that writes one object of 32 MiB,
                           made in memory, above the peak of one that writes 1 byte:
                           the object and at most 8 MiB more
  pack-memory-same-*       den pushes a repository, from loose objects and from a
                           pack: the pack that arrives has the digest recorded in
                           tests/pack-digests.json, and git fsck is clean
  FIGURE lines             the peak memory, processor time and pack size of den and
                           of the pinned Git for the same push. No verdict.

A digest changes when den makes another pack of the same objects. That is allowed
only on purpose: --record writes the file anew.

Run through tools/env with the pinned Git.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

R = Path(__file__).resolve().parent.parent
GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
MIB = 1 << 20
# A small parent for each measured run: a child's peak starts at its parent's.
LAUNCH = '''
import json, os, sys
pid = os.fork()
if pid == 0:
    os.execvp(sys.argv[2], sys.argv[2:])
_, status, use = os.wait4(pid, 0)
peak = use.ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
open(sys.argv[1], 'w').write(json.dumps([os.waitstatus_to_exitcode(status), peak, use.ru_utime + use.ru_stime]))
'''


def lines(r, size):
    return b''.join(b'%08d a line of text that repeats\n' % r.randrange(10 ** 7) for _ in range(size // 41 + 1))[:size]


def repositories():
    """Name, and one commit after another as {file: bytes}."""
    r = random.Random(530)
    yield 'edges', [{'%s%d' % (kind, size): make(size) for size in
                     (0, 1, 32767, 32768, 32769, 65535, 65536, 65537, MIB - 1, MIB, MIB + 1)
                     for kind, make in (('r', r.randbytes), ('t', lambda n: lines(r, n)))}]
    yield 'limit', [{'under': r.randbytes(16 * MIB), 'over': r.randbytes(16 * MIB + 1)}]
    text, history = lines(r, 200000), []
    for n in range(60):
        at = r.randrange(len(text))
        text = text[:at] + b'edit %d\n' % n + text[at + r.randrange(50):]
        history.append({'file': text, 'small%d' % (n % 7): b'%d\n' % n})
    yield 'history', history
    base = r.randbytes(3 * MIB)
    yield 'half', [{'a': base, 'b': base[:MIB] + r.randbytes(2 * MIB), 'c': base[:2 * MIB + 77] + b'end'}]
    yield 'many', [{'d%d/f%d' % (n % 20, n): lines(r, 40 + n) for n in range(1500)}]


class Test:
    def __init__(self, args):
        self.args = args
        self.git = str(Path(os.environ['DEN_GIT']).resolve())
        assert hashlib.sha256(Path(self.git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
        self.den, self.probe = (R / 'target' / args.tier / name for name in ('den', 'pack-memory-test'))
        for path in (self.den, self.probe):
            if not path.is_file():
                raise SystemExit('FAIL pack-memory-input: build ' + str(path.relative_to(R)) + ' first')
        self.out = R / 'target/runs' / ('pack-memory-' + args.tier)
        shutil.rmtree(self.out, ignore_errors=True)
        (self.out / 'objects/pack').mkdir(parents=True)
        self.env = dict(os.environ, TMPDIR=str(self.out), PACK_MEMORY_DIR=str(self.out))
        self.failed, self.passed = [], 0

    def verdict(self, row, problems, shown=''):
        print(('FAIL ' if problems else 'PASS ') + 'pack-memory-' + row + ' ' + '; '.join(problems) + str(shown), flush=True)
        if problems:
            self.failed.append(row)
        else:
            self.passed += 1

    def run(self, *argv, cwd=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=self.env, capture_output=True, timeout=600)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode(errors='replace').strip()

    def measured(self, argv, cwd=None, **extra):
        note = self.out / 'measured'
        q = subprocess.run(['python3', '-I', '-c', LAUNCH, str(note), *map(str, argv)], cwd=cwd, env={**self.env, **extra},
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
        assert q.returncode == 0, q.stderr[-300:]
        code, peak, cpu = json.loads(note.read_text())
        return dict(exit=code, peak=peak, cpu=round(cpu, 2), said=(q.stdout + q.stderr).decode(errors='replace')[-300:])

    def counted(self):
        q = subprocess.run([str(self.probe)], env=self.env, capture_output=True, text=True, timeout=600)
        for row in ('window', 'installed'):
            passed = ('PASS pack-memory-' + row) in q.stdout.splitlines()
            line = [l for l in q.stdout.splitlines() if l.startswith(('FAIL pack-memory-' + row, 'WINDOW' if row == 'window' else ' -'))]
            self.verdict(row, [] if passed else ['exit %d %s' % (q.returncode, q.stderr[-200:])], ' '.join(line))
        for kind in ('random', 'text'):
            floor, full = (self.measured([self.probe], PACK_MEMORY_BYTES=str(n), PACK_MEMORY_KIND=kind) for n in (1, 32 * MIB))
            more = (full['peak'] - floor['peak']) / MIB
            problems = ['exit %d: %s' % (m['exit'], m['said']) for m in (floor, full) if m['exit']]
            if more > 40:
                problems.append('%.1f MiB for an object of 32' % more)
            self.verdict('write-' + kind, problems, ' above=%.1f MiB cpu=%.2f' % (more, full['cpu']))

    def push(self, tool, work, name):
        """The push, and the pack as the remote keeps it."""
        remote = self.out / 'remote.git'
        shutil.rmtree(remote, ignore_errors=True)
        self.run(self.git, 'init', '-q', '--bare', '-b', 'main', remote)
        for key, value in (('receive.unpackLimit', '1'), ('gc.auto', '0'), ('receive.autogc', 'false')):
            self.run(self.git, 'config', key, value, cwd=remote)
        argv = [self.den, 'push', '-q'] if tool == 'den' else [self.git, 'push', '-q', '--no-thin']
        got = self.measured([*argv, remote.as_uri(), 'main:refs/heads/main', 'v1:refs/tags/v1'], cwd=work)
        packs = list((remote / 'objects/pack').glob('*.pack'))
        data = packs[0].read_bytes() if len(packs) == 1 else b''
        got.update(bytes=len(data), digest=hashlib.sha256(data).hexdigest())
        if tool == 'den' and not got['exit']:
            self.run(self.git, 'fsck', '--full', cwd=remote)
        return got

    def same(self):
        held = R / 'tests/pack-digests.json'
        known = json.loads(held.read_text()) if held.exists() else {}
        made = {}
        for name, commits in repositories():
            work = self.out / 'work'
            shutil.rmtree(work, ignore_errors=True)
            self.run(self.git, 'init', '-q', '-b', 'main', work)
            self.run(self.git, 'config', 'gc.auto', '0', cwd=work)
            self.run(self.git, 'config', 'maintenance.auto', 'false', cwd=work)
            for n, files in enumerate(commits):
                for path, data in files.items():
                    (work / path).parent.mkdir(parents=True, exist_ok=True)
                    (work / path).write_bytes(data)
                self.run(self.git, 'add', '.', cwd=work)
                self.run(self.git, 'commit', '-q', '-m', 'commit %d' % n, cwd=work)
            self.run(self.git, 'tag', '-a', '-m', 'tag', 'v1', cwd=work)
            for source in ('loose', 'packed'):
                if source == 'packed':
                    self.run(self.git, 'repack', '-adq', cwd=work)
                row = name + '-' + source
                den, git = self.push('den', work, name), self.push('git', work, name)
                made[row] = [den['bytes'], den['digest']]
                problems = ['%s: exit %d %s' % (tool, got['exit'], got['said']) for tool, got in (('den', den), ('git', git)) if got['exit']]
                if not self.args.record and known.get(row) != made[row]:
                    problems.append('a pack of %d bytes, %s; recorded: %s' % (den['bytes'], den['digest'][:16], known.get(row)))
                self.verdict('same-' + row, problems)
                print('FIGURE %s | %s' % (row, ' | '.join('%s: peak=%.1f MiB cpu=%.2f s pack=%d' % (
                    tool, got['peak'] / MIB, got['cpu'], got['bytes']) for tool, got in (('den', den), ('git', git)))), flush=True)
        if self.args.record:
            held.write_text(json.dumps(made, indent=1, sort_keys=True) + '\n')
        shutil.rmtree(self.out / 'work')
        shutil.rmtree(self.out / 'remote.git')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--record', action='store_true', help='write tests/pack-digests.json from this den')
    test = Test(parser.parse_args())
    test.counted()
    test.same()
    if test.failed:
        raise SystemExit('FAIL pack-memory: %d of %d rows: %s' % (
            len(test.failed), len(test.failed) + test.passed, ', '.join(test.failed)))
    print('pack-memory: %s %d rows; zero skips' % (test.args.tier, test.passed))


if __name__ == '__main__':
    main()
