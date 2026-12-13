"""Reuse across packs, den beside the pinned Git on repositories the oracle builds.

- repack-reuse-faithful: on each fixture and each form (-a -n -q, -a -d -n -q, -a -d -k -n -q), den's exit, stdout and
  stderr equal Git's; the object bytes and each pack's membership equal Git's; Git's fsck --full and verify-pack -v
  pass on den's result, and den's verify-pack -v listing of its new pack is Git's; den's new pack is at most 1.5 times
  Git's. Representation, read by this test's own parser of gitformat-pack(5) (checked against Git's verify-pack -v on
  every pack it reads): on these disjoint packs every entry that qualifies (selected, not also held loose, depth at
  most 50, and stored whole or a delta whose base qualifies) is copied: a whole entry or a REF delta byte for byte, an OFS delta with its type, size and compressed
  stream unchanged and its distance naming its base's new offset; no entry is deeper than 50. The ofs-moved fixture writes loose one entry that sits between a copied OFS delta and its base, so
  the copied delta's distance must change.
- repack-reuse-mixed-git: a one-pack repository of REF deltas with loose versions beside it: den's pack mixes REF
  (copied) and OFS (encoded) entries, and the pinned Git's verify-pack -v, fsck --full and a clone over file:// all
  accept it; the clone holds every object byte for byte.
Usage: repack-reuse-test.py [--tier T] [--run NAME]"""
import argparse, hashlib, os, pathlib, shutil, struct, subprocess, sys, zlib
R = pathlib.Path(__file__).resolve().parent.parent
G = str(next((R/'target/oracle').glob('*/root/opt/git/bin/git')))
assert hashlib.sha256(pathlib.Path(G).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
os.environ['GIT_EXEC_PATH'] = str(pathlib.Path(G).parent.parent/'libexec/git-core')
a = argparse.ArgumentParser()
a.add_argument('--tier', default='native')
a.add_argument('--run', default='final')
args = a.parse_args()
D = R/'target'/args.tier/'den'
root = R/'target'/('reuse-'+args.tier+'-'+args.run)
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)
COMMITTER = 'Den Tester <den@example.invalid>'
SETUP = ['-c', 'gc.auto=0', '-c', 'maintenance.auto=false', '-c', 'pack.writeReverseIndex=false',
         '-c', 'user.name=Den Tester', '-c', 'user.email=den@example.invalid']
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_AUTHOR_DATE='1700000000 +0000',
           GIT_COMMITTER_DATE='1700000000 +0000', TZ='UTC', LC_ALL='C')
FORMS = {'a-n': ['-a', '-n', '-q'], 'a-d-n': ['-a', '-d', '-n', '-q'], 'a-d-k-n': ['-a', '-d', '-k', '-n', '-q']}
failures = []


def git(p, *cmd, data=None, ok=True):
    q = subprocess.run([G, *SETUP, *map(str, cmd)], cwd=p, input=data, capture_output=True, env=ENV)
    assert not ok or q.returncode == 0, (cmd, q.stdout[-300:], q.stderr[-300:])
    return q.stdout if ok else q


def commit(stream, n, message, parent):
    stream.extend(f'commit refs/heads/main\nmark :{n + 1}\ncommitter {COMMITTER} {1700000000 + n} +0000\n'
                  f'data {len(message)}\n{message}'.encode())
    if parent:
        stream.extend(f'from :{n}\n'.encode())


def blob(stream, path, data):
    stream.extend(f'M 100644 inline {path}\ndata {len(data)}\n'.encode() + data + b'\n')


def init(name):
    p = root/('fx-'+name)
    git(root, 'init', '-q', '-b', 'main', '--template=', p)
    return p


def text_history(versions, files):
    s, lines = bytearray(), {f: [f'{f} line {k:03d} of a text file edited over time\n' for k in range(60)] for f in range(files)}
    for v in range(versions):
        lines[v % files][(v * 7) % 60] = f'{v % files} edited in version {v:03d}\n'
        commit(s, v, f'v{v:03d}\n', v > 0)
        for g in range(files):
            blob(s, f'f{g:02d}.txt', ''.join(lines[g]).encode())
    return s


def fx_whole():
    p, s = init('whole'), bytearray()
    commit(s, 0, 'whole\n', False)
    for n in range(40):
        blob(s, f'b{n:02d}', b''.join(hashlib.sha256(f'whole {n}:{k}'.encode()).digest() for k in range(64)))
    git(p, '-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', data=bytes(s + b'\ndone\n'))
    return p


def fx_ofs():
    p = init('ofs')
    git(p, '-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', data=bytes(text_history(60, 6)))
    git(p, 'repack', '-a', '-d', '-f', '-q')
    return p


def fx_ref():
    p = init('ref')
    git(p, '-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', data=bytes(text_history(60, 6)))
    git(p, '-c', 'repack.useDeltaBaseOffset=false', 'repack', '-a', '-d', '-f', '-q')
    return p


def fx_chain60():
    p, s = init('chain-60'), bytearray()
    lines = [f'line {k:03d} of a file whose lines are edited one per version\n' for k in range(80)]
    for v in range(61):
        lines[v] = f'edited in version {v:03d}\n'
        commit(s, v, f'v{v:02d}\n', v > 0)
        blob(s, 'f', ''.join(lines).encode())
    git(p, '-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', '--depth=60', data=bytes(s))
    return p


def fx_base_unselected():
    # A larger version reachable only from a dropped branch is the base of the reachable smaller one, in one pack.
    p, s = init('base-unselected'), bytearray()
    big = ''.join(f'line {k:03d} of the larger version of this file\n' for k in range(200)).encode()
    commit(s, 0, 'small\n', False)
    blob(s, 'f', big[:len(big) // 2])
    s.extend(b'commit refs/heads/dropped\nmark :9\ncommitter ' + COMMITTER.encode() + b' 1700000001 +0000\ndata 4\nbig\n')
    s.extend(b'from :1\n')
    blob(s, 'f', big)
    git(p, '-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', data=bytes(s))
    names = git(p, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)')
    # --no-reuse-delta: fast-import stored the larger version as a delta of the smaller; search afresh.
    made = git(p, 'pack-objects', '-q', '--no-reuse-delta', '--delta-base-offset', '.git/objects/pack/pack',
               data=names).decode().strip()
    git(p, 'update-ref', '-d', 'refs/heads/dropped')
    for old in (p/'.git/objects/pack').glob('pack-*'):
        if old.name.split('.')[0] != 'pack-' + made:
            old.unlink()
    git(p, 'prune-packed')
    (idx,) = packs(p)
    e = entries(idx)
    blobs = git(p, 'rev-parse', 'main:f').decode().strip()
    assert e[blobs]['kind'] in (6, 7) and git(p, 'cat-file', '-t', e[blobs]['base_name'], ok=False).returncode == 0, (
        'fixture: the reachable version is not a delta of another object', e[blobs]['kind'])
    reach = git(p, 'rev-list', '--objects', '--all').decode()
    assert e[blobs]['base_name'] not in reach, 'fixture: the base is reachable'
    return p


def fx_mixed():
    p = fx_ref()
    q = root/'fx-mixed'
    shutil.move(str(p), str(q))
    git(q, 'checkout', '-q', 'main', '--', '.')
    for k in range(24):
        f = q/f'f{k % 6:02d}.txt'
        f.write_bytes(f.read_bytes() + f'loose edit {k:02d} of this file\n'.encode())
        git(q, 'add', f.name)
        git(q, 'commit', '-q', '-m', f'loose {k}')
    return q


def fx_two_packs():
    p = fx_ofs()
    q = root/'fx-two-packs'
    shutil.move(str(p), str(q))
    git(q, 'checkout', '-q', 'main', '--', '.')
    (q/'f00.txt').write_bytes((q/'f00.txt').read_bytes() + b'one more line\n')
    git(q, 'add', 'f00.txt')
    git(q, 'commit', '-q', '-m', 'one more')
    git(q, 'repack', '-d', '-q')
    return q


def identity():
    # Git writes this commit before its empty tree. Store each alone, with the
    # commit in the lexically first pack, so both writers choose the same order.
    p = init('identity')
    tree = git(p, 'mktree', data=b'')
    prefix = '.git/objects/pack/pack'
    second = git(p, 'pack-objects', '-q', prefix, data=tree)
    for n in range(100):
        tip = git(p, 'commit-tree', tree.strip().decode(), '-m', f'empty {n}')
        first = git(p, 'pack-objects', '-q', prefix, data=tip)
        if first < second:
            break
        unused = tip.strip().decode()
        (p/'.git/objects'/unused[:2]/unused[2:]).unlink()
        for path in (p/'.git/objects/pack').glob('pack-' + first.strip().decode() + '.*'):
            path.unlink()
    assert first < second, 'fixture: no commit before the tree'
    git(p, 'update-ref', 'refs/heads/main', tip.strip().decode())
    git(p, 'prune-packed')
    assert len(packs(p)) == 2 and not loose(p), 'fixture: need two packs and nothing loose'
    _, idx = check('identity', 'a-d-n', p)
    gp = root/'git-identity-a-d-n'
    (gi,) = packs(gp)
    for suffix in ('.pack', '.idx'):
        assert idx.with_suffix(suffix).read_bytes() == gi.with_suffix(suffix).read_bytes(), ('not Git bytes', suffix)


def census():
    # The probe runs repack -a -d -k. A new loose-only blob is a positive
    # control: even with all 188 entries copied, one object must be encoded.
    source = root/'fx-two-packs'
    assert len(packs(source)) == 2 and not loose(source), 'fixture: expected two packs'
    src = {n: e for idx in packs(source) for n, e in entries(idx).items()}
    assert len(src) == 188, 'fixture: expected 188 distinct objects'
    for case in ('packed', 'loose', 'overlap'):
        extra = int(case == 'loose')
        p = root/f'census-{case}'
        shutil.copytree(source, p)
        if extra:
            git(p, 'hash-object', '-w', '--stdin', data=b'not packed yet')
        if case == 'overlap':
            # Give the middle of an OFS chain a whole copy in a third pack.
            # Its child must still be copied, now against the other pack's base.
            children = [n for n, e in src.items() if e['kind'] == 6 and e['depth'] >= 2]
            assert children, 'fixture: need a chain at least two deep'
            child = children[0]
            base = src[child]['base_name']
            name = git(p, 'pack-objects', '-q', '--window=0', '--no-reuse-object', '.git/objects/pack/pack',
                       data=(base + '\n').encode()).strip().decode()
            third = entries(p/'.git/objects/pack'/f'pack-{name}.idx')
            assert len(packs(p)) == 3 and len(third) == 1 and third[base]['depth'] == 0
        q = subprocess.run([D.with_name('housekeeping-client'), p/'.git', 'repack', 'reuse-census'],
                           cwd=p, capture_output=True, env=ENV)
        assert (q.returncode, q.stdout, q.stderr) == (0, f'compressed {extra}\n'.encode(), b''), (
            'expected 188 copies and recompressed', extra, q.returncode, q.stdout, q.stderr[-300:])
        (idx,) = packs(p)
        out = entries(idx)
        assert len(out) == 188 + extra and src.keys() <= out.keys()
        if case == 'overlap':
            assert out[base]['whole'] == third[base]['whole'], 'did not choose the whole base'
            assert out[child]['base_name'] == base and out[child]['kind'] == 6 and out[child]['depth'] == 1
            assert out[child]['stream'] == src[child]['stream'], 'recompressed the child of a duplicate'
            parser_matches_git(p, idx)
        git(p, 'fsck', '--full', '--no-progress')
        print(f'READING repack-reuse-census {case} copied=188 compressed={extra}', flush=True)


def fx_ofs_moved():
    # The ofs pack with one entry that sits between a copied OFS delta and its base also written loose: that entry is
    # encoded after the copied ones, so the delta's distance to its base changes in the new pack.
    p = fx_ofs()
    q = root/'fx-ofs-moved'
    shutil.move(str(p), str(q))
    (idx,) = packs(q)
    e = entries(idx)
    by_offset = sorted(e.items(), key=lambda kv: kv[1]['offset'])
    pick = None
    for name, d in by_offset:
        if d['kind'] != 6:
            continue
        chain, x = set(), d
        while x['kind'] in (6, 7):
            chain.add(x['base_name'])
            x = e[x['base_name']]
        between = [n for n, y in by_offset if e[d['base_name']]['offset'] < y['offset'] < d['offset'] and n not in chain]
        if between:
            pick = (name, between[0])
            break
    assert pick, 'fixture: no OFS delta with another entry between it and its base'
    delta, moved = pick
    kind = git(q, 'cat-file', '-t', moved).strip()
    body = git(q, 'cat-file', kind.decode(), moved)
    raw = kind + b' ' + str(len(body)).encode() + b'\0' + body
    assert hashlib.sha1(raw).hexdigest() == moved, 'fixture: the loose copy'
    path = q/'.git/objects'/moved[:2]/moved[2:]
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(zlib.compress(raw))
    print(f'READING repack-reuse-faithful ofs-moved delta={delta} moved={moved} base={e[delta]["base_name"]}', flush=True)
    return q


def fx_den_twice():
    p = fx_ofs()
    q = root/'fx-den-twice'
    shutil.move(str(p), str(q))
    r = subprocess.run([str(D), 'repack', '-a', '-d', '-n', '-q'], cwd=q, capture_output=True, env=ENV)
    assert (r.returncode, r.stdout, r.stderr) == (0, b'', b''), ('den-twice: the first den repack', r.returncode, r.stderr[-300:])
    return q


# A pack read by gitformat-pack(5): each entry's offset, stored bytes, kind, size, base (REF name or OFS offset).
def idx_entries(idx):
    b = idx.read_bytes()
    assert b[:8] == b'\xfftOc\x00\x00\x00\x02', idx
    n = struct.unpack_from('>I', b, 8 + 255 * 4)[0]
    at = 8 + 256 * 4
    names = [b[at + 20 * i:at + 20 * i + 20].hex() for i in range(n)]
    offs = list(struct.unpack_from('>%dI' % n, b, at + 24 * n))
    assert all(o < 0x80000000 for o in offs), 'large offsets'
    return dict(zip(names, offs))


def entries(idx):
    data = idx.with_suffix('.pack').read_bytes()
    by_name = idx_entries(idx)
    order = sorted(by_name.items(), key=lambda kv: kv[1])
    ends = [o for _, o in order[1:]] + [len(data) - 20]
    out, at = {}, {}
    for (name, off), end in zip(order, ends):
        c = data[off]
        kind, size, shift, i = (c >> 4) & 7, c & 15, 4, off + 1
        while c & 0x80:
            c = data[i]
            size |= (c & 0x7f) << shift
            shift += 7
            i += 1
        base = None
        if kind == 6:
            c = data[i]
            dist = c & 0x7f
            i += 1
            while c & 0x80:
                c = data[i]
                dist = ((dist + 1) << 7) | (c & 0x7f)
                i += 1
            base = off - dist
        elif kind == 7:
            base = data[i:i + 20].hex()
            i += 20
        out[name] = dict(offset=off, stored=end - off, kind=kind, size=size, base=base, header=data[off:i],
                         stream=data[i:end], whole=data[off:end])
        at[off] = name
    for name, e in out.items():
        e['base_name'] = at.get(e['base']) if e['kind'] == 6 else e['base']
    for name, e in out.items():
        d, x = 0, e
        while x['kind'] in (6, 7):
            d += 1
            x = out[x['base_name']]
        e['depth'] = d
    return out


def parser_matches_git(p, idx):
    listed = {}
    for line in git(p, 'verify-pack', '-v', idx).decode().splitlines():
        f = line.split()
        if len(f) >= 5 and len(f[0]) == 40:
            listed[f[0]] = (int(f[3]), int(f[4]), int(f[5]) if len(f) > 5 else 0, f[6] if len(f) > 6 else None)
    mine = {n: (e['stored'], e['offset'], e['depth'], e['base_name'] if e['kind'] in (6, 7) else None) for n, e in entries(idx).items()}
    assert listed == mine, ('the test parser disagrees with Git verify-pack -v', idx.name)


def packs(p):
    return sorted((p/'.git/objects/pack').glob('*.idx'))


def loose(p):
    return {d.name + f.name for d in (p/'.git/objects').iterdir() if len(d.name) == 2 for f in d.iterdir()}


def check(name, form, source):
    dp, gp = root/f'den-{name}-{form}', root/f'git-{name}-{form}'
    shutil.copytree(source, dp, symlinks=True)
    shutil.copytree(source, gp, symlinks=True)
    src_packs = packs(source)
    src = {n: e for idx in src_packs for n, e in entries(idx).items()}
    held_loose = loose(source)
    dq = subprocess.run([str(D), 'repack', *FORMS[form]], cwd=dp, capture_output=True, env=ENV)
    gq = subprocess.run([G, *SETUP, 'repack', *FORMS[form]], cwd=gp, capture_output=True, env=ENV)
    assert (dq.returncode, dq.stdout, dq.stderr) == (gq.returncode, gq.stdout, gq.stderr), (
        'exit, stdout or stderr differ from Git', dq.returncode, dq.stderr[-300:], gq.returncode, gq.stderr[-300:])
    ids = git(gp, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)')
    assert git(dp, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)') == ids, 'the object set differs from Git'
    assert git(dp, 'cat-file', '--batch', data=ids) == git(gp, 'cat-file', '--batch', data=ids), 'object bytes differ from Git'
    # Without -d the old packs stay beside the new one, and whether the new pack is a separate file depends on its
    # layout (Git keeps a pack it rewrites byte for byte); with -d each pack's membership must be Git's.
    member = lambda p: sorted(sorted(entries(i)) for i in packs(p))
    if '-d' in FORMS[form]:
        assert member(dp) == member(gp), ('pack membership differs from Git', len(packs(dp)), len(packs(gp)))
    git(dp, 'fsck', '--full', '--no-progress')
    new = [i for i in packs(dp) if i.name not in {x.name for x in src_packs}] or [i for i in packs(dp) if len(src_packs) == 1]
    assert len(new) == 1, ('den\'s new pack', [i.name for i in packs(dp)])
    idx = new[0]
    for i in packs(dp):
        parser_matches_git(dp, i)
    for i in src_packs:
        parser_matches_git(source, i)
    gv = git(dp, 'verify-pack', '-v', idx)
    dv = subprocess.run([str(D), 'verify-pack', '-v', str(idx)], cwd=dp, capture_output=True, env=ENV)
    assert (dv.returncode, dv.stdout, dv.stderr) == (0, gv, b''), ('den verify-pack -v is not Git\'s', dv.returncode, dv.stderr[-300:])
    gnew = [i for i in packs(gp) if i.name not in {x.name for x in src_packs}] or packs(gp)
    dsize, gsize = idx.with_suffix('.pack').stat().st_size, max(i.with_suffix('.pack').stat().st_size for i in gnew)
    print(f'READING repack-reuse-faithful {name} {form} den_bytes={dsize} git_bytes={gsize}', flush=True)
    assert dsize <= 1.5 * gsize, ('den\'s pack is over 1.5 times Git\'s', dsize, gsize)
    out = entries(idx)
    assert all(e['depth'] <= 50 for e in out.values()), 'an entry deeper than 50'
    copied = 0
    # An entry qualifies when it is selected (in the new pack), not also held loose, at depth 50 or less, and
    # stored whole or a delta whose base qualifies: a delta of a base that is encoded is encoded too.
    def qualifies(n):
        s = src.get(n)
        if s is None or n in held_loose or n not in out or s['depth'] > 50:
            return False
        return s['kind'] not in (6, 7) or qualifies(s['base_name'])
    for n, e in out.items():
        if not qualifies(n):
            continue
        s = src[n]
        copied += 1
        if s['kind'] == 6:
            assert e['kind'] == 6 and e['size'] == s['size'] and e['stream'] == s['stream'] and e['base_name'] == s['base_name'], (
                'an OFS delta not copied', n)
        else:
            assert e['whole'] == s['whole'], ('an entry not copied byte for byte', n, s['kind'], e['kind'])
    for n, e in out.items():
        s = src.get(n)
        if s is not None and s['kind'] in (6, 7) and s['base_name'] not in out:
            assert e['whole'] != s['whole'], ('a delta copied without its base', n)
    if name == 'two-packs':
        assert (len(src_packs), copied, len(out)) == (2, 188, 188), ('two packs should copy every entry', copied, len(out))
        assert any(e['kind'] == 6 for e in out.values()), 'fixture: no OFS delta'
    print(f'READING repack-reuse-faithful {name} {form} copied={copied} entries={len(out)} source_packs={len(src_packs)}', flush=True)
    return dp, idx


def mixed_git(source):
    dp, idx = check('mixed-git', 'a-d-n', source)
    kinds = {e['kind'] for e in entries(idx).values()}
    assert 6 in kinds and 7 in kinds, ('den\'s pack does not mix REF and OFS entries', sorted(kinds))
    git(dp, 'verify-pack', '-v', idx)
    git(dp, 'fsck', '--full', '--no-progress')
    clone = root/'mixed-git-clone'
    git(root, 'clone', '-q', '--no-local', 'file://' + str(dp), clone)
    git(clone, 'fsck', '--full', '--no-progress')
    ids = git(dp, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)')
    reach = git(dp, 'rev-list', '--objects', '--all')
    names = b''.join(x.split(b' ')[0] + b'\n' for x in reach.splitlines())
    assert git(clone, 'cat-file', '--batch', data=names) == git(dp, 'cat-file', '--batch', data=names), 'the clone\'s objects differ'
    print(f'PASS repack-reuse-mixed-git REF and OFS in one pack; Git verify-pack, fsck and clone accept it ({len(ids.splitlines())} objects)', flush=True)


FIXTURES = [('whole', fx_whole, FORMS), ('ofs', fx_ofs, FORMS), ('ref', fx_ref, FORMS), ('chain-60', fx_chain60, FORMS),
            ('base-unselected', fx_base_unselected, ['a-n', 'a-d-k-n']), ('mixed', fx_mixed, FORMS),
            ('ofs-moved', fx_ofs_moved, FORMS), ('two-packs', fx_two_packs, FORMS), ('den-twice', fx_den_twice, FORMS)]
for name, build, forms in FIXTURES:
    try:
        source = build()
        for form in forms:
            check(name, form, source)
        print(f'PASS repack-reuse-faithful {name} {" ".join(forms)}', flush=True)
    except (AssertionError, subprocess.SubprocessError, OSError, KeyError) as exc:
        print('FAIL repack-reuse-faithful', name, str(exc)[:1500], flush=True)
        failures.append('repack-reuse-faithful ' + name)
for row, run in [('repack-reuse-identity', identity), ('repack-reuse-census', census)]:
    try:
        run()
        print('PASS', row, flush=True)
    except (AssertionError, subprocess.SubprocessError, OSError, KeyError, ValueError) as exc:
        print('FAIL', row, str(exc)[:1500], flush=True)
        failures.append(row)
try:
    mixed_git(fx_mixed() if not (root/'fx-mixed').exists() else root/'fx-mixed')
except (AssertionError, subprocess.SubprocessError, OSError, KeyError) as exc:
    print('FAIL repack-reuse-mixed-git', str(exc)[:1500], flush=True)
    failures.append('repack-reuse-mixed-git')
print(f'reuse: {len(failures)} failures', flush=True)
sys.exit(1 if failures else 0)
