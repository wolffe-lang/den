#!/usr/bin/env python3
"""Independent pack/idx writer from gitformat-pack; no implementation oracle code."""
import argparse, hashlib, json, os, pathlib, random, re, shutil, signal, struct, subprocess, time, zlib
P = argparse.ArgumentParser(); P.add_argument('--tier', default='native'); A = P.parse_args()
ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'target' / ('pack-' + A.tier); OUT.mkdir(parents=True, exist_ok=True)
CLIENT = ROOT / 'target' / A.tier / 'pack-client'
rows = []
def sha(b): return hashlib.sha1(b).digest()
def oid(kind, b): return sha(kind.encode() + b' ' + str(len(b)).encode() + b'\0' + b)
def u32(n): return struct.pack('>I', n)
def size(n):
    b = bytearray()
    while n >= 128: b.append((n & 127) | 128); n >>= 7
    b.append(n); return bytes(b)
def header(t, n):
    b = bytearray([(t << 4) | (n & 15)]); n >>= 4
    while n: b[-1] |= 128; b.append(n & 127); n >>= 7
    return bytes(b)
def ofs(n):
    b = [n & 127]
    while n >> 7:
        n = (n >> 7) - 1; b.append(128 | (n & 127))
    return bytes(reversed(b))
def insert(base, target):
    return size(len(base)) + size(len(target)) + b''.join(bytes([len(target[i:i+127])]) + target[i:i+127] for i in range(0, len(target), 127))
def make(entries, large=False):
    data = bytearray(b'PACK' + u32(2) + u32(len(entries))); records = []; offsets = []
    for t, body, raw, reference in entries:
        pos = len(data); offsets.append(pos)
        if t == 6: reference = ofs(pos - offsets[reference])
        encoded = header(t, len(raw)) + reference + zlib.compress(raw)
        data.extend(encoded); records.append((oid('blob', body), zlib.crc32(encoded), pos))
    pack = bytes(data) + sha(data)
    records.sort(); fan = b''.join(u32(sum(x[0][0] <= n for x in records)) for n in range(256))
    offsets_table = b''.join(u32(0x80000000+i if large else x[2]) for i,x in enumerate(records))
    extra = b''.join(struct.pack('>Q', x[2]) for x in records) if large else b''
    idx = b'\xfftOc' + u32(2) + fan + b''.join(x[0] for x in records) + b''.join(u32(x[1]) for x in records) + offsets_table + extra + pack[-20:]
    return pack, idx + sha(idx), records

def repo(name, pack, idx):
    r = OUT / name
    if r.exists(): shutil.rmtree(r)
    d = r / 'objects' / 'pack'; d.mkdir(parents=True)
    (r/'HEAD').write_text('ref: refs/heads/main\n'); (r/'config').write_text('[core]\nrepositoryformatversion = 0\nbare = true\n')
    (d/'pack-fixture.pack').write_bytes(pack); (d/'pack-fixture.idx').write_bytes(idx)
    return r

def check(name, r, body, expected=None, cap=16777216, name_id=None):
    full = oid('blob', body).hex(); arg = name_id or full
    p = subprocess.run([str(CLIENT), str(r), arg, str(cap)], capture_output=True, timeout=60)
    good = (p.returncode == 0 and p.stdout == f'blob {len(body)} {full}\n'.encode() + body and not p.stderr) if expected is None else (p.returncode == 1 and expected.encode() in p.stderr and not p.stdout)
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout_sha256=hashlib.sha256(p.stdout).hexdigest(), stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, p.stdout[:200], p.stderr, flush=True)

def resign_idx(idx): return idx[:-20] + sha(idx[:-20])
base = b'abcdef' * 20000
middle = base[:40000] + b'NEW' + base[40003:]
last = b'last body'
entries = [(3,base,base,b''), (6,middle,insert(base,middle),0), (7,last,insert(middle,last),oid('blob',middle))]
pack, idx, records = make(entries)
r = repo('ofs-ref', pack, idx)
for body in (base,middle,last):
    check('read-'+oid('blob',body).hex(),r,body)
    check('prefix-'+oid('blob',body).hex(),r,body,name_id=oid('blob',body).hex()[:7])
check('inclusive-cap',r,last,cap=len(last)); check('output-cap',r,last,expected='limit: an object larger than its read allows',cap=len(last)-1)
pack2, idx2, _ = make(entries, large=True)
r2 = repo('large-offset-table',pack2,idx2)
for body in (base,middle,last): check('large-offset-'+oid('blob',body).hex(),r2,body)
# Forward REF chain uses identity, not physical order.
p,i,_ = make([(7,last,insert(base,last),oid('blob',base)),(3,base,base,b'')])
check('forward-ref',repo('forward-ref',p,i),last)
# Copy with omitted size is 65536, with noncontiguous optional offset bytes.
copybase = bytes(range(256)) * 300
copybody = copybase[:65536]
p,i,_ = make([(3,copybase,copybase,b''),(6,copybody,size(len(copybase))+size(len(copybody))+b'\x80',0)])
check('copy-default-65536',repo('copy-default',p,i),copybody)
p,i,_ = make([(7,last,insert(base,last),oid('blob',base))])
check('thin-ref',repo('thin',p,i),last,expected='thin pack')
# Self-reference has no valid body identity in the pack; the cycle must be bounded.
p,i,_ = make([(7,last,insert(last,last),oid('blob',last))])
check('cycle',repo('cycle',p,i),last,expected='pack delta cycle')
chain = [(3,b'0',b'0',b'')]
for n in range(1,66):
    b = str(n).encode(); prev = str(n-1).encode(); chain.append((6,b,insert(prev,b),n-1))
p,i,_ = make(chain)
check('depth-limit',repo('depth',p,i),b'65',expected='limit: a delta chain deeper than 64')
check('depth-boundary',OUT/'depth',b'64')
flipped=bytearray(pack); flipped[-25]^=1
# A read checks the entry it reads (CRC32 and identity) and the
# idx-to-pack trailer binding, never the whole-pack hash; verify-pack keeps it.
# A flipped bit in the last entry's stream: the inflate meets it first, as the CRC is checked after it, over
# the bytes the stream used.
check('flipped-delta',repo('flipped-delta',bytes(flipped),idx),last,expected='pack zlib limit')
def verify(name, r, expected):
    p = subprocess.run([str(ROOT/'target'/A.tier/'den'), 'verify-pack', str(r/'objects'/'pack'/'pack-fixture.idx')], capture_output=True, timeout=60)
    good = p.returncode != 0 and expected.encode() in p.stderr and not p.stdout
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout_sha256=hashlib.sha256(p.stdout).hexdigest(), stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, p.stdout[:200], p.stderr, flush=True)
verify('flipped-delta-verify-pack',OUT/'flipped-delta','pack checksum')
# An incompressible object crosses many 64-KiB windows, not a full-pack allocation.
big = random.Random(901).randbytes(300000)
p,i,_ = make([(3,big,big,b'')]); check('window-crossing',repo('windows',p,i),big)
# Trailer failures do not disappear when resolving a prefix.
# A read does not check the idx's own checksum, as the pinned Git does not
# (its reads succeed); verify-pack does.
for name,p,i,reason in [('short-pack',pack[:11],idx,'pack truncated'),('bad-pack-trailer',pack[:-1]+bytes([pack[-1]^1]),idx,'pack index binding'),('bad-idx-trailer',pack,idx[:-1]+bytes([idx[-1]^1]),None),('short-idx',pack,idx[:1020],'pack index truncated')]:
    rr=repo(name,p,i); check(name,rr,last,expected=reason); check(name+'-prefix',rr,last,expected=reason,name_id=oid('blob',last).hex()[:7])
verify('bad-pack-trailer-verify-pack',OUT/'bad-pack-trailer','pack checksum')
verify('bad-idx-trailer-verify-pack',OUT/'bad-idx-trailer','pack index checksum')
# Malformed indexes, re-signed and with the checksum left stale: the
# structure and CRC guards fire either way, not the SHA. A read checks the
# entries it uses, as Git's reads do, and verify-pack every entry: with the
# entry at 12 moved to 13, reading `last` reaches its chain's offset-delta base
# at 12, which no idx entry names, and is refused there by name (Git reads the
# base at its pack offset; den's read checks each entry's CRC, by its slot).
for name,offset,value,reason,checked in [('fanout',8,u32(999),'pack index fanout','pack index fanout'),('crc',1032+20*3,b'\0'*4,'pack entry CRC','pack entry CRC'),('offset',1032+24*3+4*next(n for n,x in enumerate(records) if x[2]==12),u32(13),'pack OFS_DELTA base boundary','pack index offsets'),('pack-binding',len(idx)-40,b'\0'*20,'pack index binding','pack index binding')]:
    bad=idx[:offset]+value+idx[offset+len(value):]
    target = next(b for b in (base,middle,last) if oid('blob',b)==records[0][0]) if name=='crc' else last
    check(name,repo(name,pack,resign_idx(bad)),target,expected=reason)
    check(name+'-stale-sum',repo(name+'-stale-sum',pack,bad),target,expected=reason)
    verify(name+'-verify-pack',OUT/name,checked)
# Corrupt the delta instruction and repair every outer integrity layer.
for name,delta,reason in [('zero-op',size(len(base))+b'\x00\x00','pack delta invalid'),('truncated-copy',size(len(base))+b'\x01\x91','pack delta invalid'),('base-size',b'\x01\x01\x01x','pack delta invalid')]:
    p,i,_=make([(3,base,base,b''),(6,last,delta,0)]); check(name,repo(name,p,i),last,expected=reason)
# Correct pack+idx bytes but advertised object identity lies.
p,i,_=make([(3,last,b'wrong',b'')]); check('object-identity',repo('identity',p,i),last,expected='pack object identity')
# Multiple packs, loose precedence, .keep are transparent; duplicates deduplicate.
r=repo('multi',pack,idx); d=r/'objects'/'pack'; (d/'pack-other.pack').write_bytes(pack2); (d/'pack-other.idx').write_bytes(idx2); (d/'pack-fixture.keep').write_text('keep\n')
check('multi-duplicate-prefix',r,last,name_id=oid('blob',last).hex()[:7])
loose=r/'objects'/oid('blob',last).hex()[:2]; loose.mkdir(); (loose/oid('blob',last).hex()[2:]).write_bytes(zlib.compress(b'blob 9\0'+last))
check('loose-prefix-dedup',r,last,name_id=oid('blob',last).hex()[:7]); check('loose-read',r,last)
for marker,reason in [('multi-pack-index','multi-pack-index'),('pack-fixture.bitmap','pack bitmap')]:
    rr=repo('unsupported-'+marker,pack,idx); (rr/'objects'/'pack'/marker).write_bytes(b'unsupported')
    check(marker,rr,last,expected=reason)
for suffix,reason in [('pack','pack missing companion'),('idx','pack missing index')]:
 rr=repo('missing-'+suffix,pack,idx); (rr/'objects/pack'/('pack-fixture.'+suffix)).unlink()
 check('missing-'+suffix,rr,last,expected=reason)
# Signed idx structure mutations isolate sorted-name and large-offset validation:
# a read refuses the entry it uses (with two slots under one name, an offset
# delta's base is found by its identity, and the slot that names it is not at its
# offset), verify-pack the whole index.
for name,bad,reason,checked in [
 ('idx-order',idx[:1052]+idx[1032:1052]+idx[1072:],'pack OFS_DELTA base boundary','pack index name order'),
 ('idx-large-slot',idx[:1032+24*3]+u32(0x80000000)+idx[1032+24*3+4:],'pack index large offsets','pack index large offsets'),
 ('idx-v1',idx[:4]+u32(1)+idx[8:],'pack index version','pack index version')]:
 check(name,repo(name,pack,resign_idx(bad)),last,expected=reason)
 verify(name+'-verify-pack',OUT/name,checked)
# Independent copy/insert reconstruction with every optional copy field exercised.
rng=random.Random(909)
for case in range(96):
    source=rng.randbytes(90000)
    off=rng.randrange(0,70000); length=rng.randrange(1,min(18000,len(source)-off))
    target=source[off:off+length]+b'end'
    mask=128; operands=bytearray()
    for bit,n in enumerate([*(off.to_bytes(4,'little')),*(length.to_bytes(3,'little'))]):
        if n or (case+bit)%3==0: mask|=1<<bit; operands.append(n)
    delta=size(len(source))+size(len(target))+bytes([mask])+operands+b'\x03end'
    pp,ii,_=make([(3,source,source,b''),(6,target,delta,0)])
    check('copy-fields-'+str(case),repo('copy-fields-'+str(case),pp,ii),target)
# A batch reader (a checkout's, den#63) opened before its pack changes: its
# second read answers as a fresh read of the changed pack does, and a reader
# whose packs cannot open up front still serves loose objects.
def fresh_answer(r, full, cap):
    p = subprocess.run([str(CLIENT), str(r), full, str(cap)], capture_output=True, timeout=60)
    if p.returncode == 0: return p.stdout.split(b'\n', 1)[0].decode()
    return 'error ' + p.stderr.decode(errors='replace').strip()
def session_row(name, r, body, mutate=None, cap=16777216, must=None):
    full = oid('blob', body).hex(); argv = [str(CLIENT), '--session', str(r), full, str(cap)]
    first = fresh_answer(r, full, cap)
    if mutate is not None:
        pack_path = r/'objects'/'pack'/'pack-fixture.pack'; source = OUT/(name + '.source')
        source.write_bytes(mutate(pack_path.read_bytes())); argv += [str(pack_path), str(source)]
    p = subprocess.run(argv, capture_output=True, timeout=60)
    expected = 'first ' + first + '\n'
    if mutate is not None: expected += 'second ' + fresh_answer(r, full, cap) + '\n'
    # must: the answer the fixture is built to give, so a row cannot pass on
    # an unintended agreement.
    good = p.returncode == 0 and p.stdout.decode(errors='replace') == expected and not p.stderr and (must is None or must in expected)
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout=p.stdout.decode(errors='replace'), expected=expected, stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, p.stdout[:300], 'expected', expected, p.stderr, flush=True)
def flip(at):
    def mutate(b):
        i = at % len(b)
        return b[:i] + bytes([b[i] ^ 1]) + b[i+1:]
    return mutate
for name, mutate, must in [('same', lambda b: b, 'second blob 9 '), ('shorter', lambda b: b[:-1], 'second error'),
                           ('longer', lambda b: b + b'\0', 'second error'),
                           ('header', flip(7), 'pack version'), ('count', flip(11), 'pack object count'),
                           ('trailer', flip(-1), 'pack index binding'), ('entry', flip(-25), 'pack zlib limit')]:
    session_row('session-reread-' + name, repo('session-' + name, pack, idx), last, mutate, must=must)
session_row('session-read', repo('session-read', pack, idx), middle, must='first blob')
rr = repo('session-bitmap', pack, idx); (rr/'objects'/'pack'/'pack-fixture.bitmap').write_bytes(b'unsupported')
loose = rr/'objects'/oid('blob',last).hex()[:2]; loose.mkdir(); (loose/oid('blob',last).hex()[2:]).write_bytes(zlib.compress(b'blob 9\0'+last))
session_row('session-unopened-loose', rr, last, must='first blob 9 ')
session_row('session-unopened-packed', rr, base, must='pack bitmap')
# den#101: a repository whose packs were opened once answers every read and
# lookup as a fresh process does, through a pack changed under it, a pack
# added after it opened, or its pack removed for another holding the object,
# by full and by abbreviated names.
def opened_row(name, r, body, pairs=(), cap=16777216, must=None, abbrev=False):
    full = oid('blob', body).hex(); arg = full[:7] if abbrev else full
    argv = [str(CLIENT), '--opened', str(r), arg, str(cap)]
    first = fresh_answer(r, arg, cap)
    for dest, source in pairs: argv += [str(dest), str(source)]
    p = subprocess.run(argv, capture_output=True, timeout=60)
    expected = 'first ' + first + '\n'
    if pairs: expected += 'second ' + fresh_answer(r, arg, cap) + '\n'
    good = p.returncode == 0 and p.stdout.decode(errors='replace') == expected and not p.stderr and (must is None or must in expected)
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout=p.stdout.decode(errors='replace'), expected=expected, stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, p.stdout[:300], 'expected', expected, p.stderr, flush=True)
for name, mutate, must in [('same', lambda b: b, 'second blob 9 '), ('shorter', lambda b: b[:-1], 'second error'),
                           ('longer', lambda b: b + b'\0', 'second error'),
                           ('header', flip(7), 'pack version'), ('count', flip(11), 'pack object count'),
                           ('trailer', flip(-1), 'pack index binding'), ('entry', flip(-25), 'pack zlib limit')]:
    rr = repo('opened-' + name, pack, idx); pack_path = rr/'objects'/'pack'/'pack-fixture.pack'
    source = OUT/('opened-' + name + '.source'); source.write_bytes(mutate(pack_path.read_bytes()))
    opened_row('opened-reread-' + name, rr, last, [(pack_path, source)], must=must)
extra = b'an object only a later pack holds'
pack3, idx3, _ = make([(3, extra, extra, b'')])
pack4, idx4, _ = make([(3, last, last, b'')])
for suffix, data in (('pack3.pack', pack3), ('pack3.idx', idx3), ('pack4.pack', pack4), ('pack4.idx', idx4)):
    (OUT/suffix).write_bytes(data)
for abbrev in (False, True):
    tag = '-abbrev' if abbrev else ''
    rr = repo('opened-added' + tag, pack, idx); d = rr/'objects'/'pack'
    opened_row('opened-added' + tag, rr, extra, [(d/'pack-other.pack', OUT/'pack3.pack'), (d/'pack-other.idx', OUT/'pack3.idx')],
               must='second blob', abbrev=abbrev)
    rr = repo('opened-removed' + tag, pack, idx); d = rr/'objects'/'pack'
    opened_row('opened-removed' + tag, rr, last, [(d/'pack-other.pack', OUT/'pack4.pack'), (d/'pack-other.idx', OUT/'pack4.idx'),
                                                    (d/'pack-fixture.pack', '-'), (d/'pack-fixture.idx', '-')],
               must='second blob 9 ', abbrev=abbrev)
    opened_row('opened-read' + tag, repo('opened-read' + tag, pack, idx), middle, must='first blob', abbrev=abbrev)
# A fetch's closure walk types each object the repository held from its pack
# entry header, one step per region. Typing through a reader whose packs are
# not loaded must answer each kind (a base, an offset delta, a reference delta)
# without loading them: a load inside the step's region would leave the reader
# holding indexes the region frees, and the next object would be typed from them.
def kinds_row(name, r, bodies):
    names = [oid('blob', b).hex() for b in bodies]
    p = subprocess.run([str(CLIENT), '--kinds', str(r), *names], capture_output=True, timeout=60)
    expected = 'before loaded=false\n' + ''.join(f'{n} blob loaded=false\n' for n in names)
    good = p.returncode == 0 and p.stdout.decode(errors='replace') == expected and not p.stderr
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout=p.stdout.decode(errors='replace'), expected=expected, stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, p.stdout[:400], 'expected', expected, p.stderr[:300], flush=True)
kinds_row('kinds-unloaded-reader', repo('kinds-unloaded', pack, idx), [base, middle, last, base])
# Opening a pack index costs one positional read for each MiB of it (the
# runtime's read returns at most a MiB), copies none of it a byte at a time,
# and orders its offsets in work that grows with its entries, not with a fixed
# table: the session's own counters, printed through the probe (--open-counts).
# The large index holds 60,000 objects (1.68 MB): its name table crosses the
# first MiB boundary, and the object whose name straddles it must read back.
# The many-pack repository holds 20 packs of 50 objects, the shape a pull's
# repository has (44 packs of about 1,600): there a sort's fixed cost is paid
# on every index the command opens.
def open_counts_row(name, r, idx_lens, objects):
    p = subprocess.run([str(CLIENT), '--open-counts', str(r)], capture_output=True, timeout=120)
    out = p.stdout.decode(errors='replace')
    m = re.fullmatch(r'loaded=true opens=(\d+) reads=(\d+) pushed=(\d+) sorted=(\d+)\n', out)
    # Opening retains the fixed header/fanout and 20-byte pack checksum, not
    # the whole index. Normal complete positional reads require no joining.
    reads = 2 * len(idx_lens)
    pushed = 0
    # Per index: two lists set up and copied out, then up to three passes of at
    # most 257 counters zeroed and summed and every key counted and moved.
    sort = sum(3 * n + 257 + 3 * (514 + 2 * n) for n in objects)
    good = (p.returncode == 0 and not p.stderr and m is not None and int(m.group(1)) == len(idx_lens)
            and int(m.group(2)) <= reads and int(m.group(3)) <= pushed and int(m.group(4)) <= sort)
    bound = f'opens={len(idx_lens)} reads<={reads} pushed<={pushed} sorted<={sort}'
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout=out, bound=bound, stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, out.strip(), 'bound', bound, p.stderr[:300], flush=True)
open_counts_row('open-counts-small', repo('open-counts-small', pack, idx), [len(idx)], [3])
many = [b'object %d\n' % i for i in range(60000)]
pack_many, idx_many, records_many = make([(3, b, b, b'') for b in many])
by_name = {oid('blob', b): b for b in many}
r_many = repo('open-counts-large', pack_many, idx_many)
open_counts_row('open-counts-large', r_many, [len(idx_many)], [60000])
straddle = next(i for i in range(len(records_many)) if (1032 + 20 * i) // 1048576 != (1032 + 20 * i + 19) // 1048576)
check('open-counts-straddling-name', r_many, by_name[records_many[straddle][0]])
r_packs = repo('open-counts-many-packs', pack, idx)
(r_packs/'objects'/'pack'/'pack-fixture.pack').unlink(); (r_packs/'objects'/'pack'/'pack-fixture.idx').unlink()
packs_idx = []
for k in range(20):
    pk, ik, _ = make([(3, b, b, b'') for b in (b'pack %d object %d\n' % (k, i) for i in range(50))])
    (r_packs/'objects'/'pack'/f'pack-m{k:02d}.pack').write_bytes(pk); (r_packs/'objects'/'pack'/f'pack-m{k:02d}.idx').write_bytes(ik)
    packs_idx.append(len(ik))
open_counts_row('open-counts-many-packs', r_packs, packs_idx, [50] * 20)
# An index whose size changes while verify-pack inspects its pack is refused by name. The inspection reads names
# through the one index descriptor it holds and checks the index's size once, at its end, so the change is made
# inside it: verify-pack is stopped until it holds the pack open (the index is loaded by then), the index grows by 20
# bytes, and it is continued. Descriptors are read from outside: /proc fd links on Linux, lsof's names on macOS.
def open_names(pid):
    fds = pathlib.Path(f'/proc/{pid}/fd')
    if fds.is_dir():
        names = []
        for fd in fds.iterdir():
            try: names.append(os.readlink(fd))
            except OSError: pass
        return names
    q = subprocess.run(['lsof', '-n', '-P', '-p', str(pid), '-Fn'], capture_output=True, text=True, timeout=60)
    return [line[1:] for line in q.stdout.splitlines() if line.startswith('n')]
def index_changed_row(name, r):
    idx_path = r/'objects'/'pack'/'pack-fixture.idx'; pack_path = idx_path.with_suffix('.pack')
    den = ROOT/'target'/A.tier/'den'; out_path = OUT/(name + '.stdout'); err_path = OUT/(name + '.stderr')
    with open(out_path, 'wb') as o, open(err_path, 'wb') as e:
        pid = os.posix_spawn(str(den), [str(den), 'verify-pack', str(idx_path)], dict(os.environ), file_actions=[
            (os.POSIX_SPAWN_OPEN, 0, os.devnull, os.O_RDONLY, 0), (os.POSIX_SPAWN_DUP2, o.fileno(), 1),
            (os.POSIX_SPAWN_DUP2, e.fileno(), 2)])
    held, stops, status = False, 0, None
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        os.kill(pid, signal.SIGSTOP)
        _, status = os.waitpid(pid, os.WUNTRACED)
        if not os.WIFSTOPPED(status): break
        stops += 1
        if str(pack_path.resolve()) in [os.path.realpath(n) for n in open_names(pid)]:
            held = True; break
        os.kill(pid, signal.SIGCONT); time.sleep(0.002)
    else:
        os.kill(pid, signal.SIGKILL); os.kill(pid, signal.SIGCONT); _, status = os.waitpid(pid, 0)
    if held:
        with open(idx_path, 'ab') as f: f.write(b'\0' * 20)
        os.kill(pid, signal.SIGCONT)
        _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status) if status is not None and not os.WIFSTOPPED(status) else None
    out, err = out_path.read_bytes(), err_path.read_bytes()
    good = held and code not in (0, None) and b'pack index changed' in err and not out
    rows.append(dict(name=name, ok=good, held=held, stops=stops, code=code, stdout_sha256=hashlib.sha256(out).hexdigest(),
                     stderr=err.decode(errors='replace')))
    print(f'READING {name} held_inside={held} stops={stops} exit={code} stderr={err.decode(errors="replace").strip()[:120]!r}',
          flush=True)
    if not good: print(name, held, stops, code, out[:200], err[:300], flush=True)
index_changed_row('index-changed-during-inspection', repo('index-changed', pack_many, idx_many))
# verify-pack's inspection takes each entry's type, size and base from the header its own read of that entry parsed a
# moment earlier, at the same offset, instead of reading and parsing it again. Its answers for these headers are the
# ones the inspection gave with its own parse: an object of 16,777,216 bytes is accepted and one byte more refused
# (the inspection's object-size limit, applied again to a reused header), unknown types and a missing reference base
# are refused, and delta chains are held to 64 links. A header with redundant continuation bytes is accepted, as a
# read accepts it.
def padded_pack(entries):
    """entries: (type, body, raw, reference, pad), pad redundant zero continuation bytes after the size."""
    data = bytearray(b'PACK' + u32(2) + u32(len(entries))); records = []; offsets = []
    for t, body, raw, reference, pad in entries:
        pos = len(data); offsets.append(pos)
        if t == 6: reference = ofs(pos - offsets[reference])
        head = bytearray(header(t, len(raw)))
        for _ in range(pad): head[-1] |= 128; head.append(0)
        encoded = bytes(head) + reference + zlib.compress(raw)
        data.extend(encoded); records.append((oid('blob', body), zlib.crc32(encoded), pos))
    packed = bytes(data) + sha(data)
    records.sort(); fan = b''.join(u32(sum(x[0][0] <= n for x in records)) for n in range(256))
    index = (b'\xfftOc' + u32(2) + fan + b''.join(x[0] for x in records) + b''.join(u32(x[1]) for x in records)
             + b''.join(u32(x[2]) for x in records) + packed[-20:])
    return packed, index + sha(index)
def verify_ok(name, r):
    p = subprocess.run([str(ROOT/'target'/A.tier/'den'), 'verify-pack', str(r/'objects'/'pack'/'pack-fixture.idx')], capture_output=True, timeout=120)
    good = p.returncode == 0 and not p.stdout and not p.stderr
    rows.append(dict(name=name, ok=good, code=p.returncode, stdout_sha256=hashlib.sha256(p.stdout).hexdigest(), stderr=p.stderr.decode(errors='replace')))
    if not good: print(name, p.returncode, p.stdout[:200], p.stderr, flush=True)
tiny = b'tiny\n'; wide = b'abcdef' * 200; edited = wide[:500] + b'NEW' + wide[503:]
chains = {}
for depth in (64, 65):
    chains[depth] = [(3, b'0', b'0', b'', 0)] + [(6, str(n).encode(), insert(str(n - 1).encode(), str(n).encode()), n - 1, 0)
                                                for n in range(1, depth + 1)]
for name, entries, expected in [
        ('header-pad3', [(3, tiny, tiny, b'', 3)], None),
        ('header-pad4', [(3, tiny, tiny, b'', 4)], None),
        ('header-delta-pad3', [(3, wide, wide, b'', 0), (6, edited, insert(wide, edited), 0, 3)], None),
        ('header-base-pad3', [(3, wide, wide, b'', 3), (6, edited, insert(wide, edited), 0, 0)], None),
        ('header-size-16777216', [(3, bytes(16777216), bytes(16777216), b'', 0)], None),
        ('header-size-16777217', [(3, bytes(16777217), bytes(16777217), b'', 0)],
         'limit: a pack object larger than 16777216 bytes'),
        ('header-type-0', [(0, tiny, tiny, b'', 0)], 'pack object type'),
        ('header-type-5', [(5, tiny, tiny, b'', 0)], 'pack object type'),
        ('header-ref-thin', [(7, edited, insert(wide, edited), oid('blob', wide), 0)], 'thin pack REF_DELTA base'),
        ('header-chain-64', chains[64], None),
        ('header-chain-65', chains[65], 'limit: a delta chain deeper than 64')]:
    rr = repo(name, *padded_pack(entries))
    if expected is None: verify_ok(name, rr)
    else: verify(name, rr, expected)
    shutil.rmtree(rr)
(OUT/'results.json').write_text(json.dumps(rows,indent=2)+'\n')
print(f'pack structural: {sum(x["ok"] for x in rows)}/{len(rows)}; zero skips',flush=True)
raise SystemExit(not all(x['ok'] for x in rows))
