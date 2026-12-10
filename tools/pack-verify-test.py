#!/usr/bin/env python3
"""Full verification (verify-pack, fsck --full and install's validation) on packs written here from gitformat-pack(5),
plus a generated pack of edited large files beside Git. Each row prints PASS or FAIL with its name; timing and memory
rows also print a READING line.

- verify-held-base-identity: an OFS chain B <- C <- D, every body over 16 KiB, where B's stored stream inflates to a
  body of B's size that is not B (its index CRC matches the stored bytes), and C copies no byte of B's changed range.
  So C and D rebuilt from the stored B are C and D, and only B's own identity check can catch it. verify-pack, fsck
  --full and install each refuse by name (pack object identity).
- verify-held-base-crc: the same pack with B's index CRC taken over B's true stream: refused by name (pack entry CRC).
- verify-held-base-after-children: C and D as REF deltas placed before B in the pack: refused by name (pack object
  identity).
- verify-cycle-coverage: two REF deltas naming each other beside an intact blob: no root reaches them, and the pack
  is refused by name (pack delta cycle), never accepted.
- verify-two-faults-order: a root R1 with a later OFS child C1 whose identity is wrong, and between them a root R2
  with a stale CRC: verify-pack and fsck name the first fault in offset order (pack entry CRC); install, which reads
  in index order, names the fault whose name sorts first.
- verify-two-faults-masked-base: a REF child C first, an entry X with a stale CRC next, and C's base B last, stored
  wrong with its CRC matching: today's message, the first fault in offset order as a read reaches it (pack entry CRC).
- verify-chain-listing: verify-pack -v on the generated pack is byte for byte Git's.
- verify-chain-speed: den's CPU for verify-pack on the generated pack over Git's (-c pack.threads=2), least of two
  takes each, at most SPEED_BOUND[tier].
- verify-chain-memory: den's peak resident size verifying the generated pack at most the pack's largest root-to-object
  sum of body sizes (from Git's cat-file, black box) plus MEMORY_SLACK.
Usage: pack-verify-test.py [--tier T] [--den PATH] [--git PATH] [--out DIR] [--row NAME]"""
import argparse
import hashlib
import os
import random
import resource
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

# The release build shortens den's verification about 1.6 times against Git's; each tier has its own bound, at least
# twice its reading after the change and about half its reading before it (Linux: native 14.4 and 2.15, release 8.75
# and 1.32).
SPEED_BOUND = {'native': 8.0, 'release': 4.0}
MEMORY_SLACK = 48 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]
a = argparse.ArgumentParser()
a.add_argument('--tier', default='native', choices=('native', 'release'))
a.add_argument('--den')
a.add_argument('--git', default=os.environ.get('DEN_GIT'))
a.add_argument('--out')
a.add_argument('--row', action='append')
A = a.parse_args()
DEN = Path(A.den) if A.den else ROOT / 'target' / A.tier / 'den'
CLIENT = DEN.with_name('pack-write-client')
OUT = Path(A.out) if A.out else ROOT / 'target' / ('pack-verify-' + A.tier)
if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir(parents=True)
ENV = dict(PATH=os.environ.get('PATH', '/usr/bin:/bin'), HOME=str(OUT / 'home'), LC_ALL='C', TZ='UTC',
           GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_AUTHOR_DATE='1700000000 +0000',
           GIT_COMMITTER_DATE='1700000000 +0000')
failures = []


def sha1(b):
    return hashlib.sha1(b).digest()


def oid(body, kind='blob'):
    return sha1(kind.encode() + b' ' + str(len(body)).encode() + b'\0' + body)


def u32(n):
    return struct.pack('>I', n)


def varint(n):
    b = bytearray()
    while n >= 128:
        b.append((n & 127) | 128)
        n >>= 7
    b.append(n)
    return bytes(b)


def header(t, n):
    b = bytearray([(t << 4) | (n & 15)])
    n >>= 4
    while n:
        b[-1] |= 128
        b.append(n & 127)
        n >>= 7
    return bytes(b)


def ofs(n):
    b = [n & 127]
    while n >> 7:
        n = (n >> 7) - 1
        b.append(128 | (n & 127))
    return bytes(reversed(b))


def copy_op(off, n):
    cmd, args = 0x80, bytearray()
    for i in range(4):
        if (off >> (8 * i)) & 255:
            cmd |= 1 << i
            args.append((off >> (8 * i)) & 255)
    for i in range(3):
        if (n >> (8 * i)) & 255:
            cmd |= 1 << (4 + i)
            args.append((n >> (8 * i)) & 255)
    return bytes([cmd]) + bytes(args)


def delta(base, ops, target):
    """ops: ('copy', off, n) or ('insert', bytes); checked against target."""
    out, built = bytearray(varint(len(base)) + varint(len(target))), bytearray()
    for op in ops:
        if op[0] == 'copy':
            off, n = op[1], op[2]
            while n:
                k = min(n, 0xffff)
                out += copy_op(off, k)
                built += base[off:off + k]
                off += k
                n -= k
        else:
            data = op[1]
            for i in range(0, len(data), 127):
                out.append(len(data[i:i + 127]))
                out += data[i:i + 127]
            built += data
    assert bytes(built) == target
    return bytes(out)


def make(entries, crc_override=None):
    """entries: (type, name_body, raw, base) with base an index into entries (OFS) or a 20-byte name (REF).
    crc_override: {entry index: body whose own stream's CRC the index records instead}."""
    data = bytearray(b'PACK' + u32(2) + u32(len(entries)))
    records, offsets = [], []
    for i, (t, body, raw, base) in enumerate(entries):
        pos = len(data)
        offsets.append(pos)
        ref = ofs(pos - offsets[base]) if t == 6 else base if t == 7 else b''
        encoded = header(t, len(raw)) + ref + zlib.compress(raw)
        crc = zlib.crc32(encoded)
        if crc_override and i in crc_override:
            crc = zlib.crc32(header(t, len(crc_override[i])) + ref + zlib.compress(crc_override[i]))
        data.extend(encoded)
        records.append((oid(body), crc, pos))
    pack = bytes(data) + sha1(data)
    records.sort()
    fan = b''.join(u32(sum(x[0][0] <= n for x in records)) for n in range(256))
    idx = (b'\xfftOc' + u32(2) + fan + b''.join(x[0] for x in records) + b''.join(u32(x[1]) for x in records) +
           b''.join(u32(x[2]) for x in records) + pack[-20:])
    return pack, idx + sha1(idx)


def repo(name, pack, idx):
    r = OUT / name
    d = r / 'objects' / 'pack'
    d.mkdir(parents=True)
    (r / 'refs' / 'heads').mkdir(parents=True)
    (r / 'HEAD').write_text('ref: refs/heads/main\n')
    (r / 'config').write_text('[core]\n\trepositoryformatversion = 0\n\tbare = true\n')
    (d / 'pack-fixture.pack').write_bytes(pack)
    (d / 'pack-fixture.idx').write_bytes(idx)
    return r


def check(name, ok, detail=''):
    if name not in wanted:
        return
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else ' ' + str(detail)[:600]), flush=True)
    if not ok:
        failures.append(name)


def refused(r, expected, install_expected=None):
    """verify-pack and fsck --full refuse naming expected, the first fault in offset order; install refuses naming
    install_expected (default expected), the first fault in its own index order, and leaves no pack behind."""
    idx = r / 'objects' / 'pack' / 'pack-fixture.idx'
    v = subprocess.run([str(DEN), 'verify-pack', str(idx)], capture_output=True, env=ENV)
    f = subprocess.run([str(DEN), 'fsck', '--full'], cwd=r, capture_output=True, env=ENV)
    got = dict(verify=(v.returncode, v.stderr.decode(errors='replace')), fsck=(f.returncode, (f.stdout + f.stderr).decode(errors='replace')))
    ok = v.returncode != 0 and expected in got['verify'][1] and not v.stdout and f.returncode != 0 and expected in got['fsck'][1]
    if CLIENT.exists():
        target = OUT / (r.name + '-install')
        target.mkdir()
        subprocess.run(['git' if not A.git else A.git, 'init', '-q', '--bare', str(target)], env=ENV, check=True)
        before = sorted(p.name for p in (target / 'objects' / 'pack').iterdir()) if (target / 'objects' / 'pack').exists() else []
        i = subprocess.run([str(CLIENT), str(target), '--install', str(r / 'objects/pack/pack-fixture.pack'), str(idx)],
                           capture_output=True, env=ENV)
        after = sorted(p.name for p in (target / 'objects' / 'pack').iterdir()) if (target / 'objects' / 'pack').exists() else []
        got['install'] = (i.returncode, i.stderr.decode(errors='replace'))
        ok = ok and i.returncode != 0 and (install_expected or expected) in got['install'][1] and before == after
    return ok, got


def held_base(variant):
    rng = random.Random(268)
    b = rng.randbytes(65536)
    stored_b = b[:1000] + bytes(x ^ 0x5a for x in b[1000:1100]) + b[1100:]
    c = b[:60000] + b'C-EDIT' + b[60006:]
    d = c[:30000] + b'D-EDIT-' + c[30007:]
    c_ops = [('copy', 0, 1000), ('insert', b[1000:1100]), ('copy', 1100, 58900), ('insert', b'C-EDIT'), ('copy', 60006, 65536 - 60006)]
    d_ops = [('copy', 0, 30000), ('insert', b'D-EDIT-'), ('copy', 30007, 65536 - 30007)]
    cd, dd = delta(b, c_ops, c), delta(c, d_ops, d)
    if variant == 'after-children':
        return make([(7, c, cd, oid(b)), (7, d, dd, oid(c)), (3, b, stored_b, b'')])
    return make([(3, b, stored_b, b''), (6, c, cd, 0), (6, d, dd, 1)], {0: b} if variant == 'crc' else None)


def rows_corrupt():
    for variant, expected in (('identity', 'pack object identity'), ('crc', 'pack entry CRC'),
                              ('after-children', 'pack object identity')):
        pack, idx = held_base(variant)
        ok, got = refused(repo('held-base-' + variant, pack, idx), expected)
        check('verify-held-base-' + variant, ok, got)
    # Two REF deltas naming each other, beside an intact blob.
    x, y = b'x body\n' * 10, b'y body\n' * 10
    pack, idx = make([(3, b'intact\n', b'intact\n', b''), (7, x, delta(y, [('insert', x)], x), oid(y)),
                      (7, y, delta(x, [('insert', y)], y), oid(x))])
    ok, got = refused(repo('cycle-coverage', pack, idx), 'pack delta cycle')
    check('verify-cycle-coverage', ok, got)
    # Two faults: R1 (intact), R2 (stale CRC), C1 (OFS on R1, wrong identity).
    rng = random.Random(2681)
    r1, r2 = rng.randbytes(40000), b'second root\n' * 50
    c1 = r1[:20000] + b'C1' + r1[20002:]
    wrong = c1[:-1] + b'!'
    pack, idx = make([(3, r1, r1, b''), (3, r2, r2, b''), (6, wrong, delta(r1, [('copy', 0, 20000), ('insert', b'C1'),
                      ('copy', 20002, 20000 - 2)], c1), 0)], {1: b'other second root\n'})
    # install reads its slots in index (name) order without a cache, so it names the fault whose name sorts first.
    faults = {oid(r2): 'pack entry CRC', oid(wrong): 'pack object identity'}
    ok, got = refused(repo('two-faults-order', pack, idx), 'pack entry CRC', faults[min(faults)])
    check('verify-two-faults-order', ok, got)
    # C (REF to B) first, X (stale CRC) next, B last, stored wrong with its CRC matching.
    b = rng.randbytes(65536)
    stored_b = b[:500] + bytes(v ^ 0x33 for v in b[500:600]) + b[600:]
    c = b[:40000] + b'CC' + b[40002:]
    c_ops = [('copy', 0, 500), ('insert', b[500:600]), ('copy', 600, 39400), ('insert', b'CC'), ('copy', 40002, 65536 - 40002)]
    xb = b'x entry\n' * 30
    pack, idx = make([(7, c, delta(b, c_ops, c), oid(b)), (3, xb, xb, b''), (3, b, stored_b, b'')], {1: b'not x\n'})
    # Without a cache install checks C's base on the way, so C's slot fails as B's does.
    faults = {oid(c): 'pack object identity', oid(xb): 'pack entry CRC', oid(b): 'pack object identity'}
    ok, got = refused(repo('two-faults-masked-base', pack, idx), 'pack entry CRC', faults[min(faults)])
    check('verify-two-faults-masked-base', ok, got)


def generated():
    """den#268's shape, smaller: 40 files of 2,500 lines edited 10 at a time over 120 commits, repacked by Git at
    depth 50, window 10."""
    d = OUT / 'edited.git'
    subprocess.run([A.git, 'init', '--bare', '-q', str(d)], env=ENV, check=True)
    rng = random.Random(20261209)
    words = [''.join(rng.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(rng.randint(2, 9))) for _ in range(4000)]
    pool = [(' '.join(rng.choice(words) for _ in range(9)) + '\n').encode() for _ in range(50000)]
    files = [[pool[rng.randrange(len(pool))] for _ in range(2500)] for _ in range(40)]
    stream = bytearray()

    def commit(n, paths):
        msg = b'change %d\n' % n
        stream.extend(b'commit refs/heads/main\ncommitter Fixture <fixture@example.invalid> %d +0000\ndata %d\n%s'
                      % (1700000000 + n, len(msg), msg))
        for i in paths:
            body = b''.join(files[i])
            stream.extend(b'M 100644 inline f%03d.txt\ndata %d\n%s\n' % (i, len(body), body))
    commit(0, range(40))
    for n in range(1, 121):
        for i in rng.sample(range(40), 10):
            lines = files[i]
            for _ in range(20):
                lines[rng.randrange(len(lines))] = pool[rng.randrange(len(pool))]
            for _ in range(5):
                lines.insert(rng.randrange(len(lines)), pool[rng.randrange(len(pool))])
        commit(n, rng.sample(range(40), 10))
    subprocess.run([A.git, '-c', 'gc.auto=0', 'fast-import', '--quiet'], cwd=d, input=bytes(stream), env=ENV, check=True)
    subprocess.run([A.git, '-C', str(d), '-c', 'pack.threads=2', 'repack', '-adfq', '--depth=50', '--window=10'],
                   env=ENV, check=True)
    subprocess.run([A.git, '-C', str(d), 'prune-packed'], env=ENV, check=True)
    return d, next((d / 'objects' / 'pack').glob('*.idx'))


# A child's peak counts from its fork: on Linux a process forked from this test, which holds the generated pack's
# history, starts at this test's size and keeps it through exec (both tools read about 390 MB there). So each run
# starts from a small parent, a fresh interpreter that only forks, execs and reports the child's own usage; its own
# size is the floor any reading can show (READING floor_kib).
PARENT = """import os, sys
pid = os.fork()
if pid == 0:
    os.execv(sys.argv[2], sys.argv[2:])
_, status, ru = os.wait4(pid, 0)
peak = ru.ru_maxrss if sys.platform == 'darwin' else ru.ru_maxrss * 1024
open(sys.argv[1], 'w').write(f'{os.waitstatus_to_exitcode(status)} {ru.ru_utime + ru.ru_stime} {peak}')
"""


def measured(argv, cwd):
    report = OUT / 'usage.txt'
    p = subprocess.run([sys.executable, '-I', '-S', '-c', PARENT, str(report), *argv], cwd=cwd, env=ENV,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert p.returncode == 0 and report.exists(), ('the measuring parent failed', p.returncode, p.stderr[-300:])
    code, cpu, peak = report.read_text().split()
    report.unlink()
    return int(code), float(cpu), int(peak), p.stderr


def walk_peak(git, d):
    out = subprocess.run([git, '-C', str(d), 'cat-file', '--batch-all-objects',
                          '--batch-check=%(objectname) %(objectsize) %(deltabase)'], env=ENV, capture_output=True,
                         check=True).stdout.decode().split('\n')
    size, base = {}, {}
    for line in out:
        if line:
            n, s, b = line.split()
            size[n] = int(s)
            if b.strip('0'):
                base[n] = b
    best = 0
    for n in size:
        total, m = size[n], n
        while m in base:
            m = base[m]
            total += size[m]
        best = max(best, total)
    return best


def rows_generated(wanted):
    if not A.git:
        check('verify-chain-input', False, 'no --git and no DEN_GIT')
        return
    d, idx = generated()
    if 'verify-chain-listing' in wanted:
        g = subprocess.run([A.git, '-c', 'pack.threads=2', 'verify-pack', '-v', str(idx)], cwd=d, env=ENV, capture_output=True)
        v = subprocess.run([str(DEN), 'verify-pack', '-v', str(idx)], cwd=d, env=ENV, capture_output=True)
        check('verify-chain-listing', g.returncode == v.returncode == 0 and g.stdout == v.stdout and g.stderr == v.stderr,
              (g.returncode, v.returncode, len(g.stdout), len(v.stdout), v.stderr[-300:]))
    if wanted & {'verify-chain-speed', 'verify-chain-memory'}:
        dens, gits = [], []
        for _ in range(2):
            gits.append(measured([A.git, '-c', 'pack.threads=2', 'verify-pack', str(idx)], d))
            dens.append(measured([str(DEN), 'verify-pack', str(idx)], d))
        ok_runs = all(x[0] == 0 for x in dens + gits)
        den_cpu, git_cpu = min(x[1] for x in dens), min(x[1] for x in gits)
        den_peak, git_peak = max(x[2] for x in dens), max(x[2] for x in gits)
        floor = measured([shutil.which('true') or '/usr/bin/true'], d)[2]
        peak_bodies = walk_peak(A.git, d)
        if 'verify-chain-speed' in wanted:
            ratio = den_cpu / git_cpu
            print(f'READING verify-chain-speed den_cpu_ms={den_cpu * 1000:.0f} git_cpu_ms={git_cpu * 1000:.0f} '
                  f'ratio={ratio:.2f} bound={SPEED_BOUND[A.tier]:g}', flush=True)
            check('verify-chain-speed', ok_runs and ratio <= SPEED_BOUND[A.tier],
                  f'den took {ratio:.1f} times Git\'s CPU (bound {SPEED_BOUND[A.tier]:g} at {A.tier}); exits '
                  f'{[x[0] for x in dens + gits]}')
        if 'verify-chain-memory' in wanted:
            bound = peak_bodies + MEMORY_SLACK
            print(f'READING verify-chain-memory den_peak_kib={den_peak // 1024} git_peak_kib={git_peak // 1024} '
                  f'path_bodies_kib={peak_bodies // 1024} bound_kib={bound // 1024} floor_kib={floor // 1024}', flush=True)
            check('verify-chain-memory', ok_runs and den_peak <= bound,
                  f'den peaked at {den_peak // 1024} KiB (bound {bound // 1024} KiB)')


ALL = ['verify-held-base-identity', 'verify-held-base-crc', 'verify-held-base-after-children', 'verify-cycle-coverage',
       'verify-two-faults-order', 'verify-two-faults-masked-base', 'verify-chain-listing', 'verify-chain-speed',
       'verify-chain-memory']
wanted = set(A.row or ALL)
assert wanted <= set(ALL), sorted(wanted - set(ALL))
if wanted & set(ALL[:6]):
    rows_corrupt()
if wanted & set(ALL[6:]):
    rows_generated(wanted)
print(f'pack-verify: {len(failures)} failures', flush=True)
sys.exit(1 if failures else 0)
