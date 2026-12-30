#!/usr/bin/env python3
"""What lies in a pack is sent as it lies there (den#532).

Every row writes the repository's packs itself, entry by entry, with streams
that no encoder of den's makes. A sent entry is copied when its stream is, byte
for byte, the one in the source pack. The remote is Git's: it keeps the pack it
is sent and `git fsck --full` must find nothing.

What is copied, and in what form:
  pack-copy-push        whole objects and deltas by offset, over a push
  pack-copy-serve       the same, cloned by Git from den
  pack-copy-by-offset   deltas by name in the source: sent by offset
  pack-copy-by-name     deltas by offset in the source, and a server that does
                        not offer ofs-delta: sent by name
  pack-copy-forward     deltas by name that lie before their bases
  pack-copy-far         every other object left out: distances written anew
  pack-copy-large       entries of 100,000 bytes and of 3 MiB, whole and deltas
  pack-copy-chain-50    a chain of 50 deltas is sent as it is
  pack-copy-chain-60    of a chain of 60 one object is made, so that none in the
                        new pack is deeper than 50
  pack-copy-two-packs   a delta whose base is copied from another pack
  pack-copy-loose       objects that lie loose too are copied from the pack
  pack-copy-left-out    a delta on an object the remote has is made; one on that
                        is copied
  pack-copy-gone        packs deleted after den opened them are copied all the same
                        (src/pack_copy_test.lu)
  pack-copy-mixed       a history half packed, half loose: the pack's size is at
                        most Git's and a tenth more, and 256 bytes

One place of the pack broken, small, above 64 KiB and above 1 MiB:
  pack-copy-broken-*    its stream, header, base or the CRC in the index, with a
                        sound loose copy: a sound pack arrives, the broken bytes
                        do not; without: nothing is sent and no ref moves
  pack-copy-lie         an index that gives an object another's entry, with its
                        true CRC, with a sound loose copy and without: Git sends
                        it and is refused, and so is den; no ref moves
  pack-copy-type-*      a tree that calls another tree a file, packed and loose;
                        nothing else names that tree, or a commit calls it one:
                        den itself refuses, and sends nothing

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
import zlib

R = Path(__file__).resolve().parent.parent
GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
KINDS = {'commit': 1, 'tree': 2, 'blob': 3, 'tag': 4}
OFFSET, NAME = 6, 7


def name_of(kind, data):
    return hashlib.sha1(b'%s %d\0' % (kind.encode(), len(data)) + data).hexdigest()


def stream(data):
    """A zlib stream den's encoder does not make: small stored blocks (RFC 1950, 1951)."""
    out = [b'\x78\x01']
    for at in range(0, max(len(data), 1), 5000):
        part = data[at:at + 5000]
        out.append(struct.pack('<BHH', at + 5000 >= len(data), len(part), 65535 - len(part)) + part)
    return b''.join(out) + struct.pack('>I', zlib.adler32(data))


def header(kind, size):
    first, rest, out = kind << 4 | size & 15, size >> 4, b''
    while rest:
        out, first, rest = out + bytes([first | 128]), rest & 127, rest >> 7
    return out + bytes([first])


def distance(n):
    out = bytes([n & 127])
    while n >= 128:
        n = (n >> 7) - 1
        out = bytes([n & 127 | 128]) + out
    return out


def varint(n):
    out = b''
    while n >= 128:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def delta(old, new):
    """gitformat-pack(5): what new shares with old at both ends is copied, the rest inserted."""
    front = 0
    while front < min(len(old), len(new)) and old[front] == new[front]:
        front += 1
    back = 0
    while back < min(len(old), len(new)) - front and old[-1 - back] == new[-1 - back]:
        back += 1

    def copied(at, size):
        out = b''
        while size:
            n = min(size, 65535)
            out += b'\xb7' + struct.pack('<I', at)[:3] + struct.pack('<H', n)
            at, size = at + n, size - n
        return out
    middle = new[front:len(new) - back]
    out = varint(len(old)) + varint(len(new)) + copied(0, front)
    for at in range(0, len(middle), 127):
        part = middle[at:at + 127]
        out += bytes([len(part)]) + part
    return out + copied(len(old) - back, back)


class Pack:
    """Entries in order; each a name, and its base's name and form for a delta."""
    def __init__(self, objects):
        self.objects, self.data, self.at, self.streams, self.crc = objects, b'', {}, {}, {}
        self.data = b'PACK' + struct.pack('>II', 2, 0)

    def add(self, name, base=None, form=OFFSET, lie=None):
        kind, content = self.objects[lie or name]
        if base:
            content = delta(self.objects[base][1], content)
        body, at = stream(content), len(self.data)
        front = header(form if base else KINDS[kind], len(content))
        if base:
            front += distance(at - self.at[base]) if form == OFFSET else bytes.fromhex(base)
        self.at[name], self.streams[name], self.crc[name] = at, body, zlib.crc32(front + body)
        self.data += front + body

    def write(self, directory, title, broken=None, bad_crc=None):
        """broken: a position in the pack whose byte is turned over; bad_crc: a name."""
        data = self.data[:8] + struct.pack('>I', len(self.at)) + self.data[12:]
        if broken is not None:
            data = data[:broken] + bytes([data[broken] ^ 0x20]) + data[broken + 1:]
        data += hashlib.sha1(data).digest()
        names = sorted(self.at)
        index = b'\xfftOc' + struct.pack('>I', 2)
        index += b''.join(struct.pack('>I', sum(int(n[:2], 16) <= k for n in names)) for k in range(256))
        index += b''.join(map(bytes.fromhex, names))
        index += b''.join(struct.pack('>I', self.crc[n] ^ (n == bad_crc)) for n in names)
        index += b''.join(struct.pack('>I', self.at[n]) for n in names) + data[-20:]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / ('pack-%s.pack' % title)).write_bytes(data)
        (directory / ('pack-%s.idx' % title)).write_bytes(index + hashlib.sha1(index).digest())


def read_pack(path, offsets):
    """{name: (form, base's name or None, stream)} of a pack whose offsets are known."""
    data, names, out = path.read_bytes(), {at: name for name, at in offsets.items()}, {}
    ends = sorted(offsets.values())[1:] + [len(data) - 20]
    for at, end in zip(sorted(offsets.values()), ends):
        form, pos, base = data[at] >> 4 & 7, at, None
        while data[pos] & 128:
            pos += 1
        pos += 1
        if form == OFFSET:
            n = data[pos] & 127
            while data[pos] & 128:
                pos += 1
                n = (n + 1 << 7) + (data[pos] & 127)
            pos, base = pos + 1, names[at - n]
        elif form == NAME:
            pos, base = pos + 20, data[pos:pos + 20].hex()
        out[names[at]] = (form, base, data[pos:end])
    return out


class Rows:
    def __init__(self, args):
        self.git = str(Path(os.environ['DEN_GIT']).resolve())
        assert hashlib.sha256(Path(self.git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
        self.den, self.probe = (str(R / 'target' / args.tier / name) for name in ('den', 'pack-copy-test'))
        for path in (self.den, self.probe):
            if not Path(path).is_file():
                raise SystemExit('FAIL pack-copy-input: build ' + os.path.relpath(path, R) + ' first')
        self.only = set(filter(None, args.only.split(',')))
        self.out = R / 'target/runs' / ('pack-copy-' + args.tier)
        shutil.rmtree(self.out, ignore_errors=True)
        (self.out / 'tmp').mkdir(parents=True)
        self.env = dict(os.environ, TMPDIR=str(self.out / 'tmp'), GIT_PROTOCOL='version=2')
        self.random, self.failed, self.passed = random.Random(533), [], 0

    def verdict(self, row, problems, shown=None):
        left = os.listdir(self.out / 'tmp')
        if left:
            problems = problems + ['left behind: %s' % left[:3]]
            for name in left:
                (self.out / 'tmp' / name).unlink()
        print(('FAIL ' if problems else 'PASS ') + 'pack-copy-' + row + ' ' + '; '.join(problems[:5]) +
              (' ' if problems else '') + json.dumps(shown or {}, sort_keys=True), flush=True)
        if problems:
            self.failed.append(row)
        else:
            self.passed += 1

    def run(self, *argv, cwd=None, data=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=self.env, input=data, capture_output=True, timeout=300)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode(errors='replace').strip()

    # -- fixtures ---------------------------------------------------------
    def history(self, versions, extra=()):
        """A commit for each version of the file 'f' (with extra files in all): the
        objects, and the names of the blobs, trees and commits in that order."""
        objects, blobs, trees, commits = {}, [], [], []

        def add(kind, data):
            name = name_of(kind, data)
            objects[name] = (kind, data)
            return name
        files = [(title, add('blob', data)) for title, data in extra]
        for n, data in enumerate(versions):
            blobs.append(add('blob', data))
            rows = sorted(files + [('f', blobs[-1])])
            trees.append(add('tree', b''.join(b'100644 %s\0' % t.encode() + bytes.fromhex(b) for t, b in rows)))
            who = 'T <t@example.invalid> %d +0000' % (1700000000 + n)
            commits.append(add('commit', ('tree %s\n%sauthor %s\ncommitter %s\n\nversion %d\n' % (
                trees[-1], 'parent %s\n' % commits[-1] if commits else '', who, who, n)).encode()))
        return objects, blobs, trees, commits, [b for _, b in files]

    def versions(self, count, size=4000):
        text = bytearray(b''.join(b'%08d\n' % self.random.randrange(10 ** 8) for _ in range(size // 9 + 1))[:size])
        out = []
        for n in range(count):
            at = self.random.randrange(size - 20)
            text[at:at + 11] = b'version%04d' % n
            out.append(bytes(text))
        return out

    def place(self, row, tip):
        """work, whose main is tip and whose objects the row adds, and an empty remote.git."""
        where = self.out / row
        work, remote = where / 'work', where / 'remote.git'
        for path, more in ((work, []), (remote, ['--bare'])):
            self.run(self.git, 'init', '-q', *more, '-b', 'main', path)
        (work / '.git/refs/heads/main').write_text(tip + '\n')
        for key, value in (('receive.unpackLimit', '1'), ('fetch.unpackLimit', '1'), ('gc.auto', '0'),
                           ('maintenance.auto', 'false'), ('receive.autogc', 'false')):
            self.run(self.git, 'config', key, value, cwd=remote)
        return work, remote

    def loose(self, gitdir, objects, names):
        for name in names:
            kind, data = objects[name]
            path = gitdir / 'objects' / name[:2] / name[2:]
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(zlib.compress(b'%s %d\0' % (kind.encode(), len(data)) + data))

    # -- one transfer -----------------------------------------------------
    def push(self, tool, work, remote, spec='main'):
        argv = [self.git, 'push', '-q', '--no-thin'] if tool == 'git' else [self.den, 'push', '-q']
        try:
            q = subprocess.run([*argv, remote.as_uri(), spec + ':refs/heads/' + spec], cwd=work, env=self.env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        except subprocess.TimeoutExpired:
            return 124, 'stopped after 60 seconds'
        return q.returncode, q.stderr.decode(errors='replace')

    def received(self, remote):
        """The remote's packed entries, its refs, its packs' size and what fsck says."""
        entries, size = {}, 0
        for index in (remote / 'objects/pack').glob('*.idx'):
            lines = self.run(self.git, 'show-index', data=index.read_bytes()).splitlines()
            entries.update(read_pack(index.with_suffix('.pack'), {l.split()[1]: int(l.split()[0]) for l in lines}))
            size += index.with_suffix('.pack').stat().st_size
        refs = self.run(self.git, 'for-each-ref', '--format=%(refname) %(objectname)', cwd=remote)
        fsck = subprocess.run([self.git, 'fsck', '--full'], cwd=remote, env=self.env, capture_output=True, timeout=120)
        said = [l for l in (fsck.stdout + fsck.stderr).decode(errors='replace').splitlines()
                if not l.startswith(('notice: ', 'dangling '))]
        return entries, refs, size, said

    def depth(self, entries, name):
        n = 0
        while entries[name][1]:
            name, n = entries[name][1], n + 1
        return n

    def judge(self, row, work, remote, code, said, packs, names, made=(), form=OFFSET):
        """Every one of names arrived; all but made carry a source pack's stream, deltas in form."""
        entries, refs, size, fsck = self.received(remote)
        problems = ['exit %d: %s' % (code, said[-200:])] if code else []
        problems += ['fsck: ' + l for l in fsck[:3]]
        if 'refs/heads/main ' + self.run(self.git, 'rev-parse', 'main', cwd=work) not in refs.split('\n'):
            problems.append('refs: %r' % refs)
        if set(entries) != set(names):
            problems.append('%d objects for %d' % (len(entries), len(names)))
        known = {n: {p.streams[n] for p in packs if n in p.streams} for n in entries}
        copied = {n for n in entries if entries[n][2] in known[n]}
        if copied != set(names) - set(made):
            problems.append('%d copied, not %d; made: %s' % (
                len(copied), len(set(names) - set(made)), sorted(set(names) - copied - set(made))[:3]))
        wrong = [n for n in copied if entries[n][0] not in (1, 2, 3, 4, form)]
        if wrong:
            problems.append('%d deltas in the other form' % len(wrong))
        deepest = max((self.depth(entries, n) for n in entries), default=0)
        if deepest > 50:
            problems.append('a chain of %d' % deepest)
        forms = [e[0] for e in entries.values()]
        self.verdict(row, problems, dict(copied=len(copied), objects=len(entries), deepest=deepest, pack=size,
                                         offset=forms.count(OFFSET), name=forms.count(NAME)))

    def simple(self, row, pack, objects, tip, made=(), form=OFFSET, more=(), before=None, loose=()):
        work, remote = self.place(row, tip)
        for n, p in enumerate([pack, *more]):
            p.write(work / '.git/objects/pack', 'ab'[n] * 40)
        self.loose(work / '.git', objects, loose)
        if before:
            before(work, remote)
        code, said = self.push('den', work, remote)
        self.judge(row, work, remote, code, said, [pack, *more], objects, made, form)

    # -- what is copied ---------------------------------------------------
    def forms(self):
        objects, blobs, trees, commits, _ = self.history(self.versions(12))

        def laid(form, forward=False):
            pack = Pack(objects)
            for name in commits + trees:
                pack.add(name)
            order = list(zip(blobs, [None] + blobs))
            for name, base in reversed(order) if forward else order:
                pack.add(name, base, form)
            return pack
        self.simple('push', laid(OFFSET), objects, commits[-1])
        self.simple('by-offset', laid(NAME), objects, commits[-1])
        self.simple('forward', laid(NAME, True), objects, commits[-1])
        self.simple('loose', laid(OFFSET), objects, commits[-1], loose=blobs[::3] + trees[::2] + commits[:1])
        self.simple('by-name', laid(OFFSET), objects, commits[-1], form=NAME, before=lambda work, remote: self.run(
            self.git, 'config', 'repack.useDeltaBaseOffset', 'false', cwd=remote))
        row = 'serve'
        work, remote = self.place(row, commits[-1])
        pack = laid(OFFSET)
        pack.write(work / '.git/objects/pack', 'a' * 40)
        serve = self.out / 'serving'
        serve.write_text('#!/bin/sh\nexec "%s" upload-pack "$@"\n' % self.den)
        serve.chmod(0o755)
        q = subprocess.run([self.git, 'fetch', '-q', '--upload-pack=' + str(serve), work.as_uri(), 'main:refs/heads/main'],
                           cwd=remote, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
        self.judge(row, work, remote, q.returncode, q.stderr.decode(errors='replace'), [pack], objects)

    def far(self):
        """Unreachable objects between the reachable ones: no distance stays."""
        objects, blobs, trees, commits, _ = self.history(self.versions(12))
        everything = dict(objects)
        waste = []
        for n in range(24):
            data = self.random.randbytes(self.random.randrange(1, 9000))
            waste.append(name_of('blob', data))
            everything[waste[-1]] = ('blob', data)
        pack = Pack(everything)
        for name in commits + trees:
            pack.add(name)
        for n, name in enumerate(blobs):
            pack.add(name, blobs[n - 1] if n else None)
            pack.add(waste[2 * n])
            pack.add(waste[2 * n + 1])
        self.simple('far', pack, objects, commits[-1])

    def large(self):
        r = self.random
        big = [r.randbytes(100000), r.randbytes(3 << 20)]
        for data in list(big):
            at = len(data) // 3
            big.append(data[:at] + r.randbytes(len(data) // 2) + data[at + len(data) // 2:])
        objects, blobs, trees, commits, files = self.history(self.versions(2), [('big%d' % n, d) for n, d in enumerate(big)])
        everything = dict(objects)
        waste = name_of('blob', b'waste')
        everything[waste] = ('blob', b'waste')
        pack = Pack(everything)
        pack.add(files[0])
        pack.add(files[1])
        pack.add(waste)
        for name, base in ((files[2], files[0]), (files[3], files[1])):
            pack.add(name, base)
        for name in blobs + trees + commits:
            pack.add(name)
        self.simple('large', pack, objects, commits[-1])

    def chains(self):
        for length in (50, 60):
            objects, blobs, trees, commits, _ = self.history(self.versions(length + 1, 900))
            pack = Pack(objects)
            for name in commits + trees:
                pack.add(name)
            for n, name in enumerate(blobs):
                pack.add(name, blobs[n - 1] if n else None)
            self.simple('chain-%d' % length, pack, objects, commits[-1], made=blobs[51:52])

    def two(self):
        """Both packs hold the base; the tip's commit and tree lead den to either first."""
        objects, blobs, trees, commits, _ = self.history(self.versions(12))
        one, other = Pack(objects), Pack(objects)
        for name in commits[:6] + trees[:6] + blobs[:6]:
            one.add(name)
        other.add(blobs[0])
        for name in commits[6:] + trees[6:]:
            other.add(name)
        for n in range(6, 12):
            other.add(blobs[n], blobs[0])
        self.simple('two-packs', one, objects, commits[-1], more=[other])

    def left_out(self):
        objects, blobs, trees, commits, _ = self.history(self.versions(6))
        pack = Pack(objects)
        for name in commits + trees:
            pack.add(name)
        for n, name in enumerate(blobs):
            pack.add(name, blobs[n - 1] if n else None)
        row = 'left-out'
        work, remote = self.place(row, commits[-1])
        pack.write(work / '.git/objects/pack', 'a' * 40)
        self.loose(remote, objects, (blobs[0], trees[0], commits[0]))
        (remote / 'refs/heads/old').write_text(commits[0] + '\n')
        code, said = self.push('den', work, remote)
        self.judge(row, work, remote, code, said, [pack], blobs[1:] + trees[1:] + commits[1:], made=blobs[1:2])

    def gone(self):
        objects, blobs, trees, commits, _ = self.history(self.versions(12))
        pack = Pack(objects)
        for name in commits + trees:
            pack.add(name)
        for n, name in enumerate(blobs):
            pack.add(name, blobs[n - 1] if n else None)
        work, _ = self.place('gone', commits[-1])
        pack.write(work / '.git/objects/pack', 'a' * 40)
        names = self.out / 'gone/names'
        names.write_text(''.join(objects))
        q = subprocess.run([str(self.probe)], env=dict(self.env, PACK_COPY_DIR=str(work / '.git'), PACK_COPY_NAMES=str(names)),
                           capture_output=True, text=True, timeout=60)
        problems = ['exit %d %s' % (q.returncode, q.stderr[-200:])] if q.returncode else []
        if not problems:
            path = Path(q.stdout.split()[-1])
            lines = self.run(self.git, 'index-pack', path) and self.run(
                self.git, 'show-index', data=path.with_suffix('.idx').read_bytes()).splitlines()
            entries = read_pack(path, {l.split()[1]: int(l.split()[0]) for l in lines})
            if {n: e[2] for n, e in entries.items()} != pack.streams:
                problems.append('%d entries, not the %d of the pack as they were' % (len(entries), len(pack.streams)))
            path.unlink()   # readable by its owner only, and what target/runs keeps is read by others
        self.verdict('gone', problems)

    def mixed(self):
        sizes = {}
        objects, blobs, trees, commits, _ = self.history(self.versions(60, 6000))
        for tool in ('git', 'den'):
            work, remote = self.place('mixed-' + tool, commits[-1])
            self.loose(work / '.git', objects, objects)
            old = '\n'.join(blobs[:40] + trees[:40] + commits[:40]) + '\n'
            self.run(self.git, 'pack-objects', '-q', '--threads=1', work / '.git/objects/pack/pack', data=old.encode(), cwd=work)
            self.run(self.git, 'prune-packed', '-q', cwd=work)
            code, said = self.push(tool, work, remote)
            entries, _, sizes[tool], fsck = self.received(remote)
            assert tool == 'den' or not code, said
        problems = ['exit %d: %s' % (code, said[-200:])] if code else []
        problems += ['fsck: ' + l for l in fsck[:3]]
        if set(entries) != set(objects):
            problems.append('%d objects for %d' % (len(entries), len(objects)))
        if sizes['den'] > sizes['git'] * 1.1 + 256:
            problems.append('%(den)d bytes for Git\'s %(git)d' % sizes)
        self.verdict('mixed', problems, sizes)

    # -- damage -----------------------------------------------------------
    def broken(self):
        r = self.random
        for size, data in (('small', self.versions(1)[0]), ('64k', r.randbytes(100000)), ('1m', r.randbytes(5 << 19))):
            at = len(data) // 2
            new = data[:at] + b'changed' + data[at + 7:]
            inserted = data[:at] + r.randbytes(len(data) // 2) + data[at + len(data) // 2:]
            objects, blobs, trees, commits, _ = self.history([data, inserted if size != 'small' else new])

            def laid(form):
                pack = Pack(objects)
                for name in commits + trees:
                    pack.add(name)
                pack.add(blobs[0])
                pack.add(blobs[1], blobs[0], form)
                return pack
            pack, named = laid(OFFSET), laid(NAME)
            victim = blobs[1]
            entry = pack.at[victim]
            ends = {p: p.at[victim] + len(p.data) - p.at[victim] - len(p.streams[victim]) for p in (pack, named)}
            cases = [
                ('stream', pack, dict(broken=ends[pack] + len(pack.streams[victim]) * 9 // 10), victim),
                ('header', pack, dict(broken=entry), victim),
                ('distance', pack, dict(broken=ends[pack] - 1), victim),
                ('name', named, dict(broken=ends[named] - 1), victim),
                ('base', pack, dict(broken=pack.at[blobs[0]] + 20), blobs[0]),
                ('crc', pack, dict(bad_crc=victim), victim),
            ]
            for place, source, how, hurt in cases:
                for copies in ('loose', 'none'):
                    row = 'broken-%s-%s-%s' % (place, size, copies)
                    work, remote = self.place(row, commits[-1])
                    source.write(work / '.git/objects/pack', 'a' * 40, **how)
                    # What the broken entry is needed for is loose too: a delta on a broken base is broken.
                    if copies == 'loose':
                        self.loose(work / '.git', objects, blobs)
                    code, said = self.push('den', work, remote)
                    if copies == 'loose':
                        self.judge(row, work, remote, code, said, [source], objects, made=[hurt])
                        continue
                    entries, refs, _, fsck = self.received(remote)
                    problems = [] if code and said.strip() else ['exit %d and %r, not a named failure' % (code, said)]
                    if entries or refs or fsck:
                        problems.append('the remote changed: %d objects, %r, %r' % (len(entries), refs, fsck[:2]))
                    self.verdict(row, problems, dict(said=said.strip()[-80:]))
                    shutil.rmtree(self.out / row)

    def lie(self):
        objects, blobs, trees, commits, _ = self.history(self.versions(2))
        pack = Pack(objects)
        for name in commits + trees + blobs[:1]:
            pack.add(name)
        pack.add(blobs[1], lie=blobs[0])
        problems, shown = [], {}
        for tool, copies in (('git', blobs[1:]), ('den', blobs[1:]), ('git', []), ('den', [])):
            work, remote = self.place('lie-%s-%d' % (tool, len(copies)), commits[-1])
            pack.write(work / '.git/objects/pack', 'a' * 40)
            self.loose(work / '.git', objects, copies)
            code, said = self.push(tool, work, remote)
            entries, refs, _, fsck = self.received(remote)
            shown['%s, %d sound copies' % (tool, len(copies))] = [code, said.strip().splitlines()[-1][-90:] if said.strip() else '']
            if not code or not said.strip():
                problems.append('%s: exit %d and %r, not a named failure' % (tool, code, said))
            if entries or refs or fsck:
                problems.append('%s: the remote changed: %r %r' % (tool, refs, fsck[:2]))
        self.verdict('lie', problems, shown)

    def type(self):
        """A tree that calls another tree a file: alone, and beside a commit that calls it a tree."""
        for stored, beside in (('packed', False), ('loose', False), ('packed', True), ('loose', True)):
            objects, blobs, trees, commits, _ = self.history(self.versions(2))
            wrong = b'100644 f\0' + bytes.fromhex(trees[0])
            tree = name_of('tree', wrong)
            objects[tree] = ('tree', wrong)
            text = objects[commits[1]][1].replace(trees[1].encode(), tree.encode())
            names = [trees[0], blobs[0], tree]
            if beside:
                names.append(commits[0])
            else:
                text = text.replace(b'parent %s\n' % commits[0].encode(), b'')
            tip = name_of('commit', text)
            objects[tip] = ('commit', text)
            names.append(tip)
            row = 'type-%s-%s' % (stored, 'beside' if beside else 'alone')
            work, remote = self.place(row, tip)
            if stored == 'packed':
                pack = Pack(objects)
                for name in names:
                    pack.add(name)
                pack.write(work / '.git/objects/pack', 'a' * 40)
            else:
                self.loose(work / '.git', objects, names)
            code, said = self.push('den', work, remote)
            entries, refs, _, fsck = self.received(remote)
            problems = []
            if not code or '(push: invalid)' not in said:
                problems.append('exit %d and %r, not a refusal of den\'s own' % (code, said))
            if entries or refs or fsck:
                problems.append('the remote changed: %d objects, %r, %r' % (len(entries), refs, fsck[:2]))
            self.verdict(row, problems, dict(said=said.strip()[-80:]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--only', default='', help='comma-separated groups: ' + ', '.join(GROUPS))
    rows = Rows(parser.parse_args())
    for group in GROUPS:
        if not rows.only or group in rows.only:
            getattr(rows, group)()
    if rows.failed:
        raise SystemExit('FAIL pack-copy: %d of %d rows: %s' % (
            len(rows.failed), len(rows.failed) + rows.passed, ', '.join(rows.failed)))
    print('pack-copy: %d rows; zero skips' % rows.passed)


GROUPS = ('forms', 'far', 'large', 'chains', 'two', 'left_out', 'gone', 'mixed', 'broken', 'lie', 'type')
if __name__ == '__main__':
    main()
