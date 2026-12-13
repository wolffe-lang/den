"""Pack identity: the packs repack -a -d -n -q and pack-objects write are exactly the files recorded, on fixtures
the oracle builds deterministically with fast-import. For encoded entries a recorded pack name and index digest hold across hosts. For reused
entries compare with the fixture Git actually wrote. A change that must not move a byte, such as the encoder
keeping its zlib match tables between calls, is held to this table. A change that moves bytes on purpose records a
new table with --record and says so.
"""
import argparse, hashlib, os, pathlib, shutil, subprocess
R = pathlib.Path(__file__).resolve().parent.parent
G = str(next((R/'target/oracle').glob('*/root/opt/git/bin/git')))
assert hashlib.sha256(pathlib.Path(G).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
os.environ['GIT_EXEC_PATH'] = str(pathlib.Path(G).parent.parent/'libexec/git-core')
a = argparse.ArgumentParser()
a.add_argument('--tier', default='native')
a.add_argument('--run', default='final')
a.add_argument('--record', action='store_true')
args = a.parse_args()
D = R/'target'/args.tier/'den'
root = R/'target'/('identity-'+args.tier+'-'+args.run)
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)
COMMITTER = 'Den Tester <den@example.invalid>'

# Recorded with --record from den at 1bacbecf (native, macOS arm64), before the encoder kept its tables:
# (fixture, form) -> (pack name, sha256 of the .idx). SOURCE: a one-pack repository whose every object is selected
# and nothing loose keeps its own pack, so the repack's result is the fixture's source pack and index.
SOURCE = ('source', 'source')
# PARTIAL: a one-pack repository whose deepest links are encoded (past depth 50) and the rest copied: the copied
# bytes are the ones the fixture's own Git wrote, so no name is recorded; repack-reuse-test.py holds what is copied.
PARTIAL = ('partial', 'partial')
MERGED = ('merged', 'merged')
TABLE = {
    ('s454', 'repack'): SOURCE,
    ('s7k', 'repack'): MERGED,
    ('large', 'repack'): SOURCE,
    ('tiny', 'repack'): SOURCE,
    ('chain-60', 'repack'): PARTIAL,
    ('chain-60', 'pack-objects-ref'): ('a4fa30633d2d9cec790a7cc8ffe96faa7aea5fdc', 'a34c1117accf5e55e95e33b4a9662e0653afa64dc0f921768d52d75a6f43b6d0'),
    ('chain-60', 'pack-objects-ofs'): ('bfb0e72e3656f09916a2603e5787497469e463e9', 'cad2b7bc93d8f299fdb34778aca3b2c35ad851cdf5c7c51655ade94701eba681'),
    ('chain-60', 'pack-objects-none'): ('74629d6d142b54c113c3dbad62e827bf25596c1b', '7efada786008652678c226ee6dfadbf8a49c033a2b6ca64ce451a5751c24c49d'),
    ('thin-fixed', 'repack'): MERGED,
    ('thin-fixed', 'pack-objects-ref'): ('d4452aaef116b8b0af28f96932114bff12de6d7e', '2d03e6a6b3b38e8ca0ab4a1e6bbc8263f2cc83972962830587a292edca95f87a'),
    ('thin-fixed', 'pack-objects-ofs'): ('9484c685d6dba4b564ad7384b902cc8dce56d638', '6e6aefe014f7f2d067f7fa6e9c88338a2eebab974e25b86033737caf605ecf8b'),
    ('thin-fixed', 'pack-objects-none'): ('92213236ebc1fb6f686b8540fe26b20970b5068d', '087154a6ddf6f2ebe174e19560b8acede39b60bc4e4bf9da579ecb9742640845'),
}


def git(p, *cmd, data=None):
    q = subprocess.run([G, *map(str, cmd)], cwd=p, input=data, capture_output=True)
    assert q.returncode == 0, (cmd, q.stdout[-300:], q.stderr[-300:])
    return q.stdout


def fast_import(p, stream, *options):
    git(p, 'fast-import', '--quiet', *options, data=bytes(stream))


def commit(stream, n, message, parent):
    stream.extend(f'commit refs/heads/main\nmark :{n + 1}\ncommitter {COMMITTER} {1700000000 + n} +0000\n'
                  f'data {len(message)}\n{message}'.encode())
    if parent:
        stream.extend(f'from :{n}\n'.encode())


def blob(stream, path, data):
    stream.extend(f'M 100644 inline {path}\ndata {len(data)}\n'.encode() + data + b'\n')


def pseudorandom(seed, size):
    data, counter = bytearray(), 0
    while len(data) < size:
        data.extend(hashlib.sha256(seed + counter.to_bytes(8, 'big')).digest())
        counter += 1
    return bytes(data[:size])


def init(name):
    p = root/(name+'-source')
    git(root, 'init', '-q', '-b', 'main', '--template=', p)
    return p


def s454():
    # tools/status-fixture.py's tracked files: 453 incompressible files and a .gitignore, one commit, one pack.
    p, s = init('s454'), bytearray()
    commit(s, 0, 'deterministic status fixture\n', False)
    blob(s, '.gitignore', b'/build/\n')
    for n in range(453):
        size = 18_960_000 // 453 + (n < 18_960_000 % 453)
        blob(s, 'src/d%02d/f%03d.bin' % (n // 30, n), pseudorandom(('file-%d' % n).encode(), size))
    fast_import(p, s)
    return p


def s7k():
    # tools/pull-scale-test.py's stream at 3,000 files for 70 commits, its objects spread over 44 packs as its
    # reshape spreads them: 7,761 objects.
    p, s = init('s7k'), bytearray()
    paths = [f'd{i % 1000:03}/s{(i // 1000) % 4}/f{i:05}.txt' for i in range(3000)]
    for c in range(70):
        changed = paths if c == 0 else [paths[(c * 7 + k * 131) % len(paths)] for k in range(3)]
        commit(s, c, f'change {c}\n', c > 0)
        for path in changed:
            blob(s, path, (f'{path} revision {c}\n' + 'line of text\n' * 20).encode())
    fast_import(p, s)
    old = list((p/'.git/objects/pack').glob('pack-*'))
    names = [line.split()[0] for line in git(p, 'rev-list', '--objects', '--all').decode().splitlines()]
    step = (len(names) + 43) // 44
    for start in range(0, len(names), step):
        git(p, 'pack-objects', '-q', '.git/objects/pack/pack', data=('\n'.join(names[start:start + step]) + '\n').encode())
    for f in old:
        f.unlink()
    return p


def large():
    # tools/progress-test.py's large shape: 1,500 incompressible 16 KiB blobs in one commit.
    p, s = init('large'), bytearray()
    commit(s, 0, 'large\n', False)
    for n in range(1500):
        blob(s, f'd{n // 100:02d}/f{n:04d}', b''.join(hashlib.sha256(f'large {n}:{k}'.encode()).digest() for k in range(512)))
    fast_import(p, s)
    return p


def tiny():
    # tools/progress-test.py's tiny shape: 9,000 unique 32-byte blobs in one commit.
    p, s = init('tiny'), bytearray()
    commit(s, 0, 'tiny\n', False)
    for n in range(9000):
        blob(s, f'd{n // 100:02d}/f{n:04d}', hashlib.sha256(f'tiny {n}'.encode()).hexdigest().encode()[:31] + b'\n')
    fast_import(p, s)
    return p


def edited(versions):
    # One file of 80 lines, one more line edited in each version.
    s, lines = bytearray(), [f'line {k:03d} of a file whose lines are edited one per version\n' for k in range(80)]
    for v in range(versions):
        lines[v] = f'edited in version {v:03d}\n'
        commit(s, v, f'v{v:02d}\n', v > 0)
        blob(s, 'f', ''.join(lines).encode())
    return s


def chain60():
    # fast-import deltas each version against the one before: one OFS chain exactly 60 deep.
    p = init('chain-60')
    fast_import(p, edited(61), '--depth=60')
    return p


def grown(versions):
    s, text = bytearray(), b''
    for v in range(versions):
        text += f'line {v:03d} of a file that grows by one line per version\n'.encode()
        commit(s, v, f'v{v:02d}\n', v > 0)
        blob(s, 'f', text)
    return s


def thin_fixed():
    # The first 60 versions in one pack, then the last 10 as a thin pack completed by index-pack --fix-thin:
    # REF deltas, a base appended after its delta, and objects held in both packs.
    origin, p = init('thin-origin'), init('thin-fixed')
    fast_import(origin, grown(70))
    fast_import(p, grown(60))
    thin = git(origin, 'pack-objects', '--thin', '--stdout', '--revs', '-q', data=b'main\n^main~10\n')
    git(p, 'index-pack', '--fix-thin', '--stdin', data=thin)
    git(p, 'update-ref', 'refs/heads/main', git(origin, 'rev-parse', 'main').decode().strip())
    return p


def objects(p):
    return git(p, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)')


def idx_digest(p, name):
    return hashlib.sha256((p/'.git/objects/pack'/('pack-'+name+'.idx')).read_bytes()).hexdigest()


def merged(source, parts):
    # Construct the expected pack from Git's physical listings. The disjoint
    # packs concatenate; in thin-fixed choose each name once, shortest chain
    # first. Only the OFS base distance may change. Git builds the expected idx.
    rows = []
    for part in parts:
        data = part.read_bytes()
        for line in git(source, 'verify-pack', '-v', part).decode().splitlines():
            f = line.split()
            if len(f) < 5 or len(f[0]) != 40:
                continue
            at, size = int(f[4]), int(f[3])
            rows.append((f[0], f[6] if len(f) > 5 else None, data[at:at + size]))
    names = {n for n, _, _ in rows}
    if len(names) < len(rows):
        chosen = {}
        for depth in range(51):
            prior = set(chosen)
            for n, base, entry in rows:
                if base is None or base in prior:
                    chosen.setdefault(n, (n, base, entry))
            if len(chosen) == len(names):
                break
        rows = list(chosen.values())
    assert len(rows) == len(names), 'fixture: not all entries can be copied'
    out = bytearray(b'PACK\0\0\0\2' + len(rows).to_bytes(4, 'big'))
    offsets = {}
    for n, base, entry in rows:
        offsets[n] = len(out)
        if entry[0] >> 4 & 7 == 6:
            pos = 1
            while entry[pos-1] & 128:
                pos += 1
            end = pos + 1
            while entry[end-1] & 128:
                end += 1
            distance = len(out) - offsets[base]
            encoded = [distance & 127]
            while distance >= 128:
                distance = (distance >> 7) - 1
                encoded.insert(0, 128 | (distance & 127))
            entry = entry[:pos] + bytes(encoded) + entry[end:]
        out.extend(entry)
    digest = hashlib.sha1(out).digest()
    expected = root/(source.name+'-expected.pack')
    expected.write_bytes(out + digest)
    git(source, 'index-pack', '--index-version=2', expected)
    return digest.hex(), hashlib.sha256(expected.with_suffix('.idx').read_bytes()).hexdigest()


failed, recorded, seen = [], [], 0
for name, build in (('s454', s454), ('s7k', s7k), ('large', large), ('tiny', tiny), ('chain-60', chain60),
                    ('thin-fixed', thin_fixed)):
    source = build()
    before = objects(source)
    own = sorted((source/'.git/objects/pack').glob('*.pack'))
    combined = merged(source, own) if TABLE[name, 'repack'] == MERGED else None
    own = (own[0].name[len('pack-'):-len('.pack')], idx_digest(source, own[0].name[len('pack-'):-len('.pack')])) if len(own) == 1 else None
    forms = [('repack', ['repack', '-a', '-d', '-n', '-q'])]
    if name in ('chain-60', 'thin-fixed'):
        forms += [('pack-objects-ref', ['pack-objects', '-q', '.git/objects/pack/pack']),
                  ('pack-objects-ofs', ['pack-objects', '-q', '--delta-base-offset', '.git/objects/pack/pack']),
                  ('pack-objects-none', ['pack-objects', '-q', '--window=0', '.git/objects/pack/pack'])]
    for form, argv in forms:
        p = root/(name+'-'+form)
        shutil.copytree(source, p, symlinks=True)
        packs = set((p/'.git/objects/pack').glob('*.pack'))
        data = git(p, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)') if form != 'repack' else None
        q = subprocess.run([str(D), *argv], cwd=p, input=data, capture_output=True)
        seen += 1
        try:
            if form == 'repack':
                assert (q.returncode, q.stdout, q.stderr) == (0, b'', b''), (q.returncode, q.stdout[-300:], q.stderr[-300:])
                written = list((p/'.git/objects/pack').glob('*.pack'))
                assert len(written) == 1, ('packs after the repack', written)
                pack = written[0].name[len('pack-'):-len('.pack')]
            else:
                assert q.returncode == 0 and q.stderr == b'', (q.returncode, q.stderr[-300:])
                pack = q.stdout.decode().strip()
                assert len(pack) == 40 and (p/'.git/objects/pack'/('pack-'+pack+'.pack')).exists(), ('printed name', pack)
            digest = idx_digest(p, pack)
            assert objects(p) == before, 'the object set changed'
            f = subprocess.run([G, 'fsck', '--full', '--no-progress'], cwd=p, capture_output=True)
            assert f.returncode == 0, ('git fsck --full', f.stdout[-300:], f.stderr[-300:])
            print(f'IDENTITY {name} {form} pack={pack} idx_sha256={digest[:16]} objects={len(before.splitlines())}', flush=True)
            recorded.append(f"    ({name!r}, {form!r}): ({pack!r}, {digest!r}),")
            if not args.record:
                want = own if TABLE.get((name, form)) == SOURCE else TABLE.get((name, form))
                if want == MERGED:
                    want = combined
                if want != PARTIAL:
                    assert want == (pack, digest), ('not the expected pack', want)
        except AssertionError as exc:
            print('FAIL repack-pack-identity', name, form, str(exc)[:1500], flush=True)
            failed.append((name, form))
        shutil.rmtree(p)
    shutil.rmtree(source)
if args.record:
    print('TABLE = {\n' + '\n'.join(recorded) + '\n}')
assert not failed, failed
assert args.record or len(TABLE) == seen, ('the table has forms no fixture wrote', len(TABLE), seen)
print('PASS repack-pack-identity', seen, 'forms', 'recorded' if args.record else 'match the recorded packs', flush=True)
