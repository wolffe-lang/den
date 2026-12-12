#!/usr/bin/env python3
"""prune-packed's seam: a loose object is removed only after a fresh read of its packed copy, even when the names it
takes as packed come from elsewhere (repack hands over the names its read back verified). Through the housekeeping
probe's prune-present mode, on packs written here from gitformat-pack(5):
- prune-seam-corrupt-copy: the packed copy of a loose blob is stored wrong, its CRC matching the stored bytes, so only
  its identity can tell: prune-present refuses by name (pack object identity) and the loose copy and the pack stay.
- prune-seam-good-copy: a loose blob whose packed copy is sound is removed, and its fan-out directory with it.
No sync after removing packed loose objects (den#311), as Git, on the progress rows' compress fixture (9,000 small blobs
in one fast-import pack, every object also loose) plus a commit of 20 blobs that no pack holds (23 loose objects
only), built by the Git on PATH (the pinned oracle in the gate):
- prune-syncs-repack, prune-syncs-prune-packed (Linux and macOS: tools/sync-census.c preloaded): from the first
  removal of a loose object to the end, `repack -a -d -n -q` and `prune-packed` make no sync of any kind, and leave the
  loose files Git's same command leaves; prune-syncs-git: so does the Git on PATH, counted the same way.
- prune-cut, prune-kill, prune-lost-removals: prune-packed fails after one fan-out directory's removals, is killed
  between two removals, or loses the removals of three fan-out directories as a power loss may (the removed files put
  back byte for byte). Each time den and Git read every object as before,
  both fsck --full clean, the next prune-packed leaves Git's prune-packed's files, and a repack -a -d after it leaves
  every object readable and none loose that a pack holds. The 23 unpacked objects survive throughout.
Usage: prune-seam-test.py [--tier T]"""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
a = argparse.ArgumentParser()
a.add_argument('--tier', default='native')
A = a.parse_args()
CLIENT = ROOT / 'target' / A.tier / 'housekeeping-client'
DEN = ROOT / 'target' / A.tier / 'den'
GIT = shutil.which('git')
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


TINY_FILES = 9000
UNPACKED = 20


def git(args, cwd, data=None):
    p = subprocess.run([GIT, '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', *args], cwd=cwd, input=data,
                       capture_output=True)
    assert p.returncode == 0, (args, p.stderr[-400:])
    return p.stdout


def compress_fixture():
    """The progress rows' tiny shape (tools/progress-test.py Rows.maint), and a commit of UNPACKED loose blobs."""
    p = OUT / 'compress'
    git(['init', '-q', '-b', 'main', str(p)], OUT)
    stream = bytearray(b'commit refs/heads/main\ncommitter Progress Fixture <progress@example.invalid> 1700000000 '
                       b'+0000\ndata 5\ntiny\n')
    for n in range(TINY_FILES):
        data = hashlib.sha256(f'tiny {n}'.encode()).hexdigest().encode()[:31] + b'\n'
        stream.extend(f'M 100644 inline d{n // 100:02d}/f{n:04d}\ndata {len(data)}\n'.encode() + data + b'\n')
    git(['fast-import', '--quiet'], p, bytes(stream) + b'\ndone\n')
    packed = git(['cat-file', '--batch-all-objects', '--batch-check=%(objectname)'], p).split()
    batch = git(['cat-file', '--batch'], p, b''.join(n + b'\n' for n in packed))
    at = 0
    for name in packed:
        end = batch.index(b'\n', at)
        got, kind, size = batch[at:end].split()
        assert got == name, ('cat-file --batch order', got, name)
        raw = kind + b' ' + size + b'\0' + batch[end + 1:end + 1 + int(size)]
        at = end + 1 + int(size) + 1
        path = p / '.git/objects' / name[:2].decode() / name[2:].decode()
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(zlib.compress(raw))
        path.chmod(0o444)
    assert len(packed) == TINY_FILES + TINY_FILES // 100 + 2, ('compress objects', len(packed))
    # The loose-only blobs are committed (their tree, the root tree and the commit are loose only too), so that
    # nothing dangles: den's fsck --full does not yet order several dangling objects.
    blobs = [git(['hash-object', '-w', '--stdin'], p, f'unpacked {n}\n'.encode()).strip() for n in range(UNPACKED)]
    extra = git(['mktree'], p, b''.join(b'100644 blob %s\tu%02d\n' % (b, n) for n, b in enumerate(blobs))).strip()
    root = git(['mktree'], p, git(['ls-tree', 'HEAD'], p) + b'040000 tree %s\textra\n' % extra).strip()
    commit = git(['commit-tree', '-p', 'HEAD', '-m', 'unpacked', root.decode()], p).strip()
    git(['update-ref', 'refs/heads/main', commit.decode()], p)
    unpacked = sorted(set(git(['cat-file', '--batch-all-objects', '--batch-check=%(objectname)'], p).split()) -
                      set(packed))
    assert len(unpacked) == UNPACKED + 3, ('loose only', len(unpacked))
    packed, unpacked = [n.decode() for n in packed], [n.decode() for n in unpacked]
    return p, packed, unpacked, sorted(packed + unpacked)


def loose_files(p):
    """Every file under objects/ outside pack/ and info/, by relative path, with its bytes."""
    objects = p / '.git/objects'
    return {str(f.relative_to(objects)): f.read_bytes() for f in sorted(objects.glob('[0-9a-f][0-9a-f]/*'))}


def run(argv, cwd, **extra):
    env = dict(os.environ)
    env.update({k: str(v) for k, v in extra.items()})
    return subprocess.run([str(x) for x in argv], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=1800)


def intact(p, label):
    """den and Git read every object as before; both fsck --full clean."""
    problems = []
    listed = OUT / (label + '.names')
    listed.write_text(''.join(n + '\n' for n in NAMES))
    q = subprocess.run([GIT, 'cat-file', '--batch'], cwd=p, input=listed.read_bytes(), capture_output=True)
    if q.returncode or q.stdout != EXPECTED:
        problems.append('%s: Git read %d bytes, exit %d, not every object as before' % (label, len(q.stdout),
                                                                                         q.returncode))
    q = run([CLIENT, p / '.git', 'read', listed], p)
    if q.returncode or q.stdout != EXPECTED:
        problems.append('%s: den read %d bytes, exit %d, not every object as before %r' % (
            label, len(q.stdout), q.returncode, q.stderr[-200:]))
    for tool in (GIT, DEN):
        q = run([tool, 'fsck', '--full'], p)
        if q.returncode:
            problems.append('%s: %s fsck --full exit %d %r' % (label, Path(tool).name, q.returncode, q.stderr[-200:]))
    return problems


def settle(p, label):
    """The next prune-packed leaves Git's prune-packed's files; a repack -a -d after it converges."""
    problems = []
    q = run([DEN, 'prune-packed'], p)
    if q.returncode:
        problems.append('%s: the next prune-packed exit %d %r' % (label, q.returncode, q.stderr[-200:]))
    left = loose_files(p)
    if left != GIT_PRUNED:
        problems.append('%s: after the next prune-packed %d loose files, not Git\'s %d (missing %s, extra %s)' % (
            label, len(left), len(GIT_PRUNED), sorted(set(GIT_PRUNED) - set(left))[:3],
            sorted(set(left) - set(GIT_PRUNED))[:3]))
    q = run([DEN, 'repack', '-a', '-d', '-n', '-q'], p)
    if q.returncode:
        problems.append('%s: repack -a -d exit %d %r' % (label, q.returncode, q.stderr[-200:]))
    problems += intact(p, label + '-repacked')
    held = set(n.decode() for n in git(['cat-file', '--batch-all-objects', '--batch-check=%(objectname)'], p).split())
    still = [k for k in loose_files(p) if k.replace('/', '') not in UNPACKED_NAMES]
    if still or not set(NAMES) <= held:
        problems.append('%s: after repack -a -d %d packed objects still loose' % (label, len(still)))
    return problems


def verdict(name, problems, detail=None):
    check(name, not problems, problems)
    if detail is not None:
        print('READING %s %s' % (name, json.dumps(detail, sort_keys=True)), flush=True)


FIXTURE, PACKED, UNPACKED_LIST, NAMES = compress_fixture()
UNPACKED_NAMES = set(UNPACKED_LIST)
EXPECTED = git(['cat-file', '--batch'], FIXTURE, ''.join(n + '\n' for n in NAMES).encode())
BEFORE = loose_files(FIXTURE)
reference = OUT / 'git-pruned'
shutil.copytree(FIXTURE, reference, symlinks=True)
git(['prune-packed'], reference)
GIT_PRUNED = loose_files(reference)
assert len(GIT_PRUNED) == len(UNPACKED_LIST) and len(BEFORE) == len(NAMES), (len(GIT_PRUNED), len(BEFORE))
print('FIXTURE compress: %d packed, all also loose, %d loose only; Git %s' % (
    len(PACKED), len(UNPACKED_LIST), git(['version'], OUT).decode().strip()), flush=True)


def fanout_of(path):
    """(fan-out, True) for a loose object's file, (fan-out, False) for its directory, else (None, False)."""
    m = re.search(r'/objects/([0-9a-f]{2})(/[0-9a-f]{38})?$', path)
    return (m.group(1), m.group(2) is not None) if m else (None, False)


def census(tool, form):
    """Run TOOL FORM under the census on a fresh copy; count the syncs from its first loose removal to its end."""
    w = OUT / ('syncs-%s-%s' % (Path(tool).name, form[0]))
    shutil.copytree(FIXTURE, w, symlinks=True)
    log = OUT / ('syncs-%s-%s.log' % (Path(tool).name, form[0]))
    q = run([tool, *form], w, **{PRELOAD: LIBRARY, 'DEN_SYNC_LOG': log, 'DEN_SYNC_REMOVALS': 1})
    problems = [] if q.returncode == 0 else ['%s exit %d %r' % (' '.join(form), q.returncode, q.stderr[-200:])]
    lines = log.read_text(errors='replace').splitlines() if log.exists() else []
    loads = [line[5:] for line in lines if line.startswith('load ')]
    if os.path.realpath(tool) not in [os.path.realpath(x) for x in loads]:
        problems.append('the census library did not load into %s' % tool)
    removed, after = 0, []
    for line in lines:
        call, _, target = line.partition(' ')
        if call == 'unlink' and fanout_of(target)[1]:
            removed += 1
        elif call not in ('load', 'unlink', 'rmdir') and removed:
            after.append(line)
    left = loose_files(w)
    shutil.rmtree(w)
    return problems, after, left, dict(form=' '.join(form), removed=removed, syncs_after_first_removal=len(after),
                                       first=after[:3], census_lines=len(lines))


# prune-syncs: from its first removal of a loose object to its end, neither form makes any sync: none of a fan-out
# directory, of objects/ or of anything else, as the pinned Git's prune-packed and repack (prune-syncs-git, the premise,
# counted the same way). Both leave Git's loose files.
CENSUS = sys.platform.startswith('linux') or sys.platform == 'darwin'
if CENSUS:
    darwin = sys.platform == 'darwin'
    LIBRARY = OUT / ('sync-census.dylib' if darwin else 'sync-census.so')
    PRELOAD = 'DYLD_INSERT_LIBRARIES' if darwin else 'LD_PRELOAD'
    built = subprocess.run(['cc'] + (['-dynamiclib'] if darwin else ['-shared', '-fPIC']) +
                           ['-O2', '-o', str(LIBRARY), str(ROOT / 'tools/sync-census.c')] + ([] if darwin else ['-ldl']),
                           capture_output=True, timeout=120)
    if built.returncode:
        verdict('prune-syncs', ['sync census library: ' + built.stderr.decode(errors='replace')[-300:]])
        CENSUS = False
else:
    print('NOTE prune-syncs not run on %s: the census needs LD_PRELOAD or DYLD_INSERT_LIBRARIES' % sys.platform,
          flush=True)
if CENSUS:
    premise = []
    for form in (['repack', '-a', '-d', '-n', '-q'], ['prune-packed']):
        gp, gafter, gleft, gdetail = census(GIT, form)
        premise += gp + (['Git %s synced %d times after its first removal' % (form[0], len(gafter))] if gafter else [])
        print('READING prune-syncs-git-%s %s' % (form[0], json.dumps(gdetail, sort_keys=True)), flush=True)
        problems, after, left, detail = census(DEN, form)
        if after:
            problems.append('%d syncs after the first removal, none wanted: %s' % (len(after), after[:2]))
        if left != gleft:
            problems.append('%d loose files left, not the %d Git\'s %s leaves' % (len(left), len(gleft), form[0]))
        verdict('prune-syncs-' + form[0], problems, detail)
    verdict('prune-syncs-git', premise)


def first_touched():
    return sorted(k for k in BEFORE if k.replace('/', '') not in UNPACKED_NAMES)[0][:2]


# prune-cut: the seam fails after the first fan-out directory's removals.
w = OUT / 'cut'
shutil.copytree(FIXTURE, w, symlinks=True)
q = run([CLIENT, w / '.git', 'prune-packed', 'cut-after-fanout'], w)
gone = sorted(set(BEFORE) - set(loose_files(w)))
fan = first_touched()
problems = [] if q.returncode != 0 else ['the cut seam did not fail']
if gone != sorted(k for k in BEFORE if k[:2] == fan and k.replace('/', '') not in UNPACKED_NAMES):
    problems.append('the cut removed %d files outside or short of fan-out %s: %s' % (len(gone), fan, gone[:3]))
problems += intact(w, 'cut') + settle(w, 'cut')
verdict('prune-cut', problems, dict(removed_before_cut=len(gone), fanout=fan))

# prune-kill: SIGKILL while the seam holds between the first and the second removal.
w = OUT / 'kill'
shutil.copytree(FIXTURE, w, symlinks=True)
fan = first_touched()
start = len(list((w / '.git/objects' / fan).iterdir()))
held = subprocess.Popen([str(CLIENT), str(w / '.git'), 'prune-packed', 'hold-between-removals'], cwd=w,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
deadline, problems = time.monotonic() + 300, []
while len(list((w / '.git/objects' / fan).iterdir())) == start:
    if held.poll() is not None or time.monotonic() > deadline:
        problems.append('no removal reached the hold (exit %r)' % held.poll())
        break
    time.sleep(0.01)
time.sleep(0.2)
if held.poll() is None:
    os.kill(held.pid, signal.SIGKILL)
held.communicate(timeout=60)
gone = sorted(set(BEFORE) - set(loose_files(w)))
if held.returncode != -signal.SIGKILL or len(gone) != 1:
    problems.append('killed at the hold: exit %r, %d files removed, not one' % (held.returncode, len(gone)))
problems += intact(w, 'kill') + settle(w, 'kill')
verdict('prune-kill', problems, dict(removed_before_kill=len(gone), fanout=fan))

# prune-lost-removals: a full prune-packed, then the removed files of three fan-out directories put back byte for
# byte, as a power loss may leave them when the removals were never synced.
w = OUT / 'lost'
shutil.copytree(FIXTURE, w, symlinks=True)
q = run([DEN, 'prune-packed'], w)
problems = [] if q.returncode == 0 else ['prune-packed exit %d %r' % (q.returncode, q.stderr[-200:])]
touched = sorted(set(k[:2] for k in BEFORE if k.replace('/', '') not in UNPACKED_NAMES))
lost = [touched[0], touched[len(touched) // 2], touched[-1]]
back = 0
for key, data in BEFORE.items():
    if key[:2] in lost and key not in GIT_PRUNED:
        path = w / '.git/objects' / key
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o444)
        back += 1
problems += intact(w, 'lost') + settle(w, 'lost')
verdict('prune-lost-removals', problems, dict(put_back=back, fanouts=lost))
print(f'prune-seam: {len(failures)} failures', flush=True)
sys.exit(1 if failures else 0)
