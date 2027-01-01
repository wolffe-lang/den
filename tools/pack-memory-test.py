#!/usr/bin/env python3
"""The memory of making a pack, and the pack itself (den#530).

  pack-memory-window       the writer's delta window keeps its objects' bytes and
                           little more, by count (src/pack_memory_test.lu)
  pack-memory-installed    entries written and indexed one by one, their sizes round
                           a deflate block, are read back whole
  pack-memory-write-*      the peak of a process that writes one object of 32 MiB,
                           made in memory, above the peak of one that writes 1 byte:
                           the object and at most 8 MiB more
  pack-memory-read-*       the peak of a process that reads one loose object of 32 MiB
                           above the peak of one that reads 1 byte: the same bound
  pack-memory-packed-*     the same for an object of 32 MiB in a pack, no delta
  pack-memory-broken-*     an entry above 64 KiB in a pack, no delta, broken in one
                           place: what the pack writer's reader says is what
                           tests/packed-refusals.json recorded, from before the entry
                           was read into its reader's own list
  pack-memory-damaged-*    a loose object above 64 KiB, broken in one place: what
                           cat-file -p and the pack writer's reader say is what
                           tests/loose-refusals.json recorded, from before the object
                           was read in windows
  pack-memory-same-*       den pushes a repository: from loose objects, the pack that
                           arrives has the digest recorded in
                           tests/pack-digests.json; from one pack that Git made, it
                           is that pack, byte for byte (den#532). git fsck is clean
  FIGURE lines             the peak memory, processor time and pack size of den and
                           of the pinned Git for the same push. No verdict.

A digest changes when den makes another pack of the same objects. That is allowed
only on purpose: --record writes the three files anew.

Run through tools/env with the pinned Git.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import zlib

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


def stored(raw):
    """A zlib stream of raw in stored blocks. Another zlib may deflate otherwise; this one is the same everywhere."""
    out = b'\x78\x01'
    for at in range(0, max(len(raw), 1), 65535):
        part = raw[at:at + 65535]
        out += struct.pack('<BHH', at + 65535 >= len(raw), len(part), 65535 - len(part)) + part
    return out + struct.pack('>I', zlib.adler32(raw))


def packed(directory, name, kind, size, stream, crc=None):
    """A pack of one entry and its index (gitformat-pack(5)); crc: the one the index claims."""
    first, rest = kind << 4 | size & 15, size >> 4
    entry = b''
    while rest:
        entry, first, rest = entry + bytes([first | 128]), rest & 127, rest >> 7
    entry += bytes([first]) + stream
    pack = b'PACK' + struct.pack('>II', 2, 1) + entry
    pack += hashlib.sha1(pack).digest()
    oid = bytes.fromhex(name)
    index = b'\xfftOc' + struct.pack('>I', 2) + b''.join(struct.pack('>I', n >= oid[0]) for n in range(256))
    index += oid + struct.pack('>II', zlib.crc32(entry) if crc is None else crc, 12) + pack[-20:]
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir()
    (directory / 'pack-one.pack').write_bytes(pack)
    (directory / 'pack-one.idx').write_bytes(index + hashlib.sha1(index).digest())
    return zlib.crc32(entry)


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

    def store(self, gitdir, data, kind='blob'):
        note = self.out / 'object'
        note.write_bytes(data)
        return self.run(self.git, '--git-dir', gitdir, 'hash-object', '-w', '-t', kind, '--literally', note)

    def read(self):
        gitdir = self.out / 'read.git'
        self.run(self.git, 'init', '-q', '--bare', gitdir)
        small = self.store(gitdir, b'x')
        r = random.Random(531)
        large = [(kind, self.store(gitdir, data)) for kind, data in (
            ('random', r.randbytes(32 * MIB)), ('text', lines(r, 32 * MIB)))]
        for row in ('read-', 'packed-'):
            if row == 'packed-':
                names = '\n'.join([small] + [name for _, name in large])
                subprocess.run([self.git, '--git-dir', str(gitdir), 'pack-objects', '-q', '--window=0', str(gitdir / 'objects/pack/pack')],
                               input=names.encode(), env=self.env, stdout=subprocess.DEVNULL, check=True, timeout=600)
                self.run(self.git, '--git-dir', gitdir, 'prune-packed', '-q')
            for kind, name in large:
                floor, full = (self.measured([self.probe], PACK_MEMORY_READ=n, PACK_MEMORY_DIR=str(gitdir)) for n in (small, name))
                more = (full['peak'] - floor['peak']) / MIB
                problems = ['exit %d: %s' % (m['exit'], m['said']) for m in (floor, full) if m['exit']]
                if more > 40:
                    problems.append('%.1f MiB for an object of 32' % more)
                self.verdict(row + kind, problems, ' above=%.1f MiB cpu=%.2f' % (more, full['cpu']))
        shutil.rmtree(gitdir)

    def damaged(self):
        """One place broken at a time, in the file of an object that compresses and of one that does not."""
        held = R / 'tests/loose-refusals.json'
        known = json.loads(held.read_text()) if held.exists() else {}
        made, gitdir, r = {}, self.out / 'damage.git', random.Random(532)
        self.run(self.git, 'init', '-q', '--bare', gitdir)
        for kind, data in (('random', r.randbytes(300000)), ('text', lines(r, 3000000))):
            # den's own encoder writes it: its bytes are the same on every host.
            note = self.out / 'object'
            note.write_bytes(data)
            name = self.run(self.den, 'hash-object', '-w', note, cwd=gitdir)
            path = gitdir / 'objects' / name[:2] / name[2:]
            sound, header = path.read_bytes(), b'blob %d\0' % len(data)
            path.chmod(0o644)
            assert len(sound) > 65536, 'the fixture is too small'
            flip = lambda at: sound[:at] + bytes([sound[at] ^ 0x41]) + sound[at + 1:]
            again = stored
            cases = {'sound': sound, 'cut': sound[:-1000], 'cut-in-sum': sound[:-2], 'longer': sound + b'x',
                     'half': sound[:len(sound) // 2], 'header-only': again(header), 'empty': b'',
                     'size-more': again(b'blob %d\0' % (len(data) + 1) + data), 'size-less': again(b'blob %d\0' % (len(data) - 1) + data),
                     'size-huge': again(b'blob 999999999999\0' + data), 'size-none': again(b'blob \0' + data),
                     'kind': again(b'blub %d\0' % len(data) + data), 'other-kind': again(b'tree %d\0' % len(data) + data),
                     'other-bytes': again(header + data[:-1] + b'!'), 'plain': header + data}
            for at in (0, 1, 2, 3, 40, 5000, 65535, len(sound) // 2, len(sound) - 5, len(sound) - 1):
                # The middle has no number in its name: how large a file is made may change.
                place = 'middle' if at == len(sound) // 2 else at if at < len(sound) // 2 else at - len(sound)
                cases['byte%s' % ('-' + place if place == 'middle' else place)] = flip(at)
            differ = []
            for case, raw in cases.items():
                path.write_bytes(raw)
                q = subprocess.run([str(self.den), 'cat-file', '-p', name], cwd=gitdir, env=self.env, capture_output=True, timeout=120)
                writer = subprocess.run([str(self.probe)], env=dict(self.env, PACK_MEMORY_READ=name, PACK_MEMORY_DIR=str(gitdir)),
                                        capture_output=True, text=True, timeout=120)
                got = [q.returncode, q.stderr.decode(errors='replace').replace(str(self.out), 'OUT'),
                       hashlib.sha256(q.stdout).hexdigest()[:16], writer.returncode, writer.stdout + writer.stderr]
                made[kind + '-' + case] = got
                if not self.args.record and known.get(kind + '-' + case) != got:
                    differ.append('%s: %r, recorded %r' % (case, got, known.get(kind + '-' + case)))
                if (got[0] == 0) != (case == 'sound') or (got[3] == 0) != (case == 'sound') or case == 'sound' and q.stdout != data:
                    differ.append('%s: exit %d' % (case, got[0]))
            self.verdict('damaged-' + kind, differ[:4], ' %d cases' % len(cases))
        if self.args.record:
            held.write_text(json.dumps(made, indent=1, sort_keys=True) + '\n')
        shutil.rmtree(gitdir)

    def broken(self):
        """The same for an entry of a pack, its index made to fit where the damage is to be found past the CRC."""
        held = R / 'tests/packed-refusals.json'
        known = json.loads(held.read_text()) if held.exists() else {}
        made, gitdir, r = {}, self.out / 'broken.git', random.Random(533)
        self.run(self.git, 'init', '-q', '--bare', gitdir)
        folder = gitdir / 'objects/pack'
        for kind, data in (('random', r.randbytes(300000)), ('text', lines(r, 3000000))):
            note = self.out / 'object'
            note.write_bytes(data)
            name = self.run(self.den, 'hash-object', note, cwd=gitdir)
            # Stored blocks: another zlib may deflate otherwise, these are the same everywhere.
            sound, size = stored(data), len(data)
            crc = packed(folder, name, 3, size, sound)
            flip = lambda at: sound[:at] + bytes([sound[at] ^ 0x41]) + sound[at + 1:]
            cases = {'sound': (3, size, sound), 'cut': (3, size, sound[:-1000]), 'cut-in-sum': (3, size, sound[:-2]),
                     'half': (3, size, sound[:len(sound) // 2]), 'empty': (3, size, b''), 'crc': (3, size, sound, crc ^ 1),
                     'size-more': (3, size + 1, sound), 'size-less': (3, size - 1, sound), 'size-huge': (3, 999999999999, sound),
                     'other-kind': (2, size, sound), 'no-kind': (5, size, sound), 'other-bytes': (3, size, stored(data[:-1] + b'!')),
                     'sum': (3, size, flip(len(sound) - 1))}
            for at in (0, 1, 2, 3, 40, 5000, 65535, len(sound) // 2, len(sound) - 1):
                cases['byte%d' % (at if at < len(sound) // 2 else at - len(sound))] = (3, size, flip(at), crc)
            differ = []
            for case, entry in cases.items():
                packed(folder, name, *entry)
                q = subprocess.run([str(self.probe)], env=dict(self.env, PACK_MEMORY_READ=name, PACK_MEMORY_DIR=str(gitdir)),
                                   capture_output=True, text=True, timeout=120)
                got = made[kind + '-' + case] = [q.returncode, q.stdout + q.stderr]
                if not self.args.record and known.get(kind + '-' + case) != got:
                    differ.append('%s: %r, recorded %r' % (case, got, known.get(kind + '-' + case)))
                if (got[0] == 0) != (case == 'sound'):
                    differ.append('%s: exit %d' % (case, got[0]))
            self.verdict('broken-' + kind, differ[:4], ' %d cases' % len(cases))
        if self.args.record:
            held.write_text(json.dumps(made, indent=1, sort_keys=True) + '\n')
        shutil.rmtree(gitdir)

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
                if source == 'loose':
                    made[row], wanted = [den['bytes'], den['digest']], known.get(row)
                else:
                    pack, = (work / '.git/objects/pack').glob('*.pack')
                    wanted = [pack.stat().st_size, hashlib.sha256(pack.read_bytes()).hexdigest()]
                problems = ['%s: exit %d %s' % (tool, got['exit'], got['said']) for tool, got in (('den', den), ('git', git)) if got['exit']]
                if wanted != [den['bytes'], den['digest']] and not (self.args.record and source == 'loose'):
                    problems.append('a pack of %d bytes, %s, not %s' % (den['bytes'], den['digest'][:16], wanted))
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
    parser.add_argument('--record', action='store_true', help='write the digests and refusals from this den')
    test = Test(parser.parse_args())
    test.counted()
    test.read()
    test.damaged()
    test.broken()
    test.same()
    if test.failed:
        raise SystemExit('FAIL pack-memory: %d of %d rows: %s' % (
            len(test.failed), len(test.failed) + test.passed, ', '.join(test.failed)))
    print('pack-memory: %s %d rows; zero skips' % (test.args.tier, test.passed))


if __name__ == '__main__':
    main()
