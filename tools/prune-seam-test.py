#!/usr/bin/env python3
"""prune-packed's seam: a loose object is removed only after a fresh read of its packed copy, even when the names it
takes as packed come from elsewhere (repack hands over the names its read back verified). Through the housekeeping
probe's prune-present mode, on packs written here from gitformat-pack(5):
- prune-seam-corrupt-copy: the packed copy of a loose blob is stored wrong, its CRC matching the stored bytes, so only
  its identity can tell: prune-present refuses by name (pack object identity) and the loose copy and the pack stay.
- prune-seam-good-copy: a loose blob whose packed copy is sound is removed, and its fan-out directory with it.
Usage: prune-seam-test.py [--tier T]"""
import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
a = argparse.ArgumentParser()
a.add_argument('--tier', default='native')
A = a.parse_args()
CLIENT = ROOT / 'target' / A.tier / 'housekeeping-client'
OUT = ROOT / 'target' / ('prune-seam-' + A.tier)
if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir(parents=True)
failures = []


def oid(body):
    return hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).digest()


def u32(n):
    return struct.pack('>I', n)


def header(n):
    b = bytearray([(3 << 4) | (n & 15)])
    n >>= 4
    while n:
        b[-1] |= 128
        b.append(n & 127)
        n >>= 7
    return bytes(b)


def make(entries):
    """entries: (name_body, stored_body); every CRC over the bytes stored."""
    data = bytearray(b'PACK' + u32(2) + u32(len(entries)))
    records = []
    for body, stored in entries:
        pos = len(data)
        encoded = header(len(stored)) + zlib.compress(stored)
        data.extend(encoded)
        records.append((oid(body), zlib.crc32(encoded), pos))
    pack = bytes(data) + hashlib.sha1(data).digest()
    records.sort()
    fan = b''.join(u32(sum(x[0][0] <= n for x in records)) for n in range(256))
    idx = (b'\xfftOc' + u32(2) + fan + b''.join(x[0] for x in records) + b''.join(u32(x[1]) for x in records) +
           b''.join(u32(x[2]) for x in records) + pack[-20:])
    return pack, idx + hashlib.sha1(idx).digest()


def repo(name, loose, entries):
    r = OUT / name
    (r / 'objects' / 'pack').mkdir(parents=True)
    (r / 'refs' / 'heads').mkdir(parents=True)
    (r / 'HEAD').write_text('ref: refs/heads/main\n')
    (r / 'config').write_text('[core]\n\trepositoryformatversion = 0\n\tbare = true\n')
    pack, idx = make(entries)
    (r / 'objects' / 'pack' / 'pack-seam.pack').write_bytes(pack)
    (r / 'objects' / 'pack' / 'pack-seam.idx').write_bytes(idx)
    for body in loose:
        h = oid(body).hex()
        d = r / 'objects' / h[:2]
        d.mkdir(exist_ok=True)
        (d / h[2:]).write_bytes(zlib.compress(b'blob ' + str(len(body)).encode() + b'\0' + body))
    return r


def check(name, ok, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else ' ' + str(detail)[:600]), flush=True)
    if not ok:
        failures.append(name)


body = b'a loose blob whose packed copy is stored wrong\n' * 40
wrong = body[:100] + b'X' + body[101:]
r = repo('corrupt-copy', [body], [(body, wrong)])
h = oid(body).hex()
before = (r / 'objects' / 'pack' / 'pack-seam.pack').read_bytes()
p = subprocess.run([str(CLIENT), str(r), 'prune-present', h], capture_output=True)
check('prune-seam-corrupt-copy', p.returncode != 0 and b'pack object identity' in p.stderr and
      (r / 'objects' / h[:2] / h[2:]).is_file() and (r / 'objects' / 'pack' / 'pack-seam.pack').read_bytes() == before,
      (p.returncode, p.stderr[-300:]))
good = b'a loose blob whose packed copy is sound\n' * 40
r = repo('good-copy', [good], [(good, good)])
g = oid(good).hex()
p = subprocess.run([str(CLIENT), str(r), 'prune-present', g], capture_output=True)
check('prune-seam-good-copy', p.returncode == 0 and not (r / 'objects' / g[:2]).exists(), (p.returncode, p.stderr[-300:]))
print(f'prune-seam: {len(failures)} failures', flush=True)
sys.exit(1 if failures else 0)
