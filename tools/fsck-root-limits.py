#!/usr/bin/env python3
"""Check fsck's ref, reflog and index readers at and past their earlier limits.

Every fixture is generated here, byte by byte, from the Git format
documentation: objects in a pack written without deltas, loose and packed
refs, reflogs and index files. The pinned Git is the oracle. On each Git row
den must match Git's exit status, stdout and stderr, and neither program may
change the repository. Two rows check den's own named refusal instead, where
den refuses input past the old limits (a malformed index entry or reflog
record) and the refusal must survive. The keep rows check that commands other
than fsck keep their existing limits and messages. The readers row checks that
the fsck-only readers (pub fn fsck_* in src/refs, src/index and src/stashlog)
are called from src/packcmd/fsck.lu and nowhere else.

  index   250,000 entries in v2, in v3 with one extended entry, with a cache
          tree, with a zero and with a wrong trailer, with a malformed entry
          past byte 16,777,216, and without an index; v4 indexes of 16,777,215,
          16,777,216 and 16,777,217 bytes. The last entry alone holds one blob.
  graph   250,000 small blobs in 2,500 directories, without and with an index.
  reflog  9,999, 10,000 and 10,001 distinct roots (and the last without
          reflogs), records, invalid endpoints and file bytes around
          16,777,216; a malformed last record; one invalid endpoint.
  refs    4,095, 4,096 and 4,097 packed names and loose entries; 99,999,
          100,000 and 100,001 packed records; packed-refs around 16,777,216
          bytes; 9,999, 10,000 and 10,001 distinct ref roots; 4,097 branches
          with reflogs; a loose ref over a packed one; a loose symbolic ref
          to a packed branch beside 100,001 packed records.
  keep    repack and stash list keep their reflog-root, stash log and index
          limits and messages. repack over 4,097 names finishes.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACK = runpy.run_path(str(ROOT / 'tools/fsck-pack-work.py'))
GRAPH = runpy.run_path(str(ROOT / 'tools/fsck-graph-limits.py'))
require, snapshot = PACK['require'], PACK['snapshot']
sha, canonical, word, write_pair = GRAPH['sha'], GRAPH['canonical'], GRAPH['word'], GRAPH['write_pair']
ARGS = ['fsck', '--full', '--no-progress']
ZERO = bytes(20)
MISSING = bytes.fromhex('11' * 20)
IDENT = b'Fixture <fixture@example.invalid> 1700000000 +0000'
LIMIT = 16777216
GIT_BAD_TRAILER = b'error: bad index file sha1 signature\nfatal: index file corrupt\n'


def refusal(reason, suffix=' (M4, vc13)'):
    return dict(status=2, stdout='', stderr=f'den: not yet implemented: {reason}{suffix}\n'.encode().hex())


# Objects, refs, reflogs.

def blob(data):
    return (b'blob', data)


def oid(obj):
    return sha(canonical(*obj))


def tree(entries):
    return (b'tree', b''.join(mode + b' ' + name + b'\0' + target for mode, name, target in entries))


def commit(tree_id, parents=(), message=b'fixture\n'):
    head = b'tree ' + tree_id.hex().encode() + b'\n'
    head += b''.join(b'parent ' + p.hex().encode() + b'\n' for p in parents)
    return (b'commit', head + b'author ' + IDENT + b'\ncommitter ' + IDENT + b'\n\n' + message)


def init(repo):
    gitdir = repo / '.git'
    for folder in ('objects/pack', 'objects/info', 'refs/heads', 'refs/tags'):
        (gitdir / folder).mkdir(parents=True)
    (gitdir / 'HEAD').write_bytes(b'ref: refs/heads/main\n')
    (gitdir / 'config').write_bytes(b'[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n'
                                    b'\tlogallrefupdates = true\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n')
    return gitdir


def store(repo, objects):
    ids = [oid(o) for o in objects]
    require(len(set(ids)) == len(ids), 'duplicate object in fixture')
    require(max(len(body) for _, body in objects) < LIMIT and sum(len(b) for _, b in objects) < 134217728,
            'a payload guard would mask the reader under test')
    write_pair(repo / '.git/objects/pack', objects)
    return ids


def write_ref(repo, name, target):
    path = repo / '.git' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(target.hex().encode() + b'\n')


def write_packed(repo, records):
    names = [name for name, _ in records]
    require(names == sorted(names) and len(set(names)) == len(names), 'packed records out of order')
    data = b'# pack-refs with: peeled fully-peeled sorted \n'
    data += b''.join(target.hex().encode() + b' ' + name.encode() + b'\n' for name, target in records)
    (repo / '.git/packed-refs').write_bytes(data)
    return len(data)


def log_line(old, new, message=b'fixture'):
    return old.hex().encode() + b' ' + new.hex().encode() + b' ' + IDENT + b'\t' + message + b'\n'


def write_log(repo, name, lines):
    path = repo / '.git/logs' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    data = b''.join(lines)
    path.write_bytes(data)
    return len(data)


def small(repo, extra=(), held=True):
    """A blob in the commit's tree, the tree, its commit (named by main) and, when held, a blob B that only
    the row's last root will hold."""
    init(repo)
    a, b = blob(b'kept\n'), blob(b'held by one root\n')
    t = tree([(b'100644', b'kept', oid(a))])
    c = commit(oid(t))
    store(repo, [a, t, c, *([b] if held else []), *extra])
    write_ref(repo, 'refs/heads/main', oid(c))
    return dict(A=oid(a), B=oid(b), T=oid(t), C=oid(c))


# Index files (gitformat-index: header, entries, extensions, trailing checksum).

def varint(n):
    out = [n & 127]
    n >>= 7
    while n:
        n -= 1
        out.append(128 | (n & 127))
        n >>= 7
    return bytes(reversed(out))


def common(a, b):
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return n


def entry(version, path, target, previous=b'', extended=0):
    flags = min(len(path), 0xfff) | (0x4000 if extended else 0)
    body = bytes(24) + word(0o100644) + bytes(12) + target + struct.pack('>H', flags)
    if extended:
        body += struct.pack('>H', extended)
    if version == 4:
        shared = common(previous, path)
        return body + varint(len(previous) - shared) + path[shared:] + b'\0'
    body += path + b'\0'
    return body + bytes((-len(body)) % 8)


def finish(version, count, entries, extensions=b'', trailer='sha'):
    data = b'DIRC' + word(version) + word(count) + bytes(entries) + extensions
    if trailer == 'zero':
        return data + ZERO
    digest = sha(data)
    if trailer == 'wrong':
        digest = digest[:19] + bytes([digest[19] ^ 1])
    return data + digest


def flat_index(n, regular, last, version=2, extended_first=False, extensions=b'', trailer='sha'):
    out = bytearray()
    for i in range(n):
        out += entry(version, f'f{i:06d}'.encode(), last if i + 1 == n else regular,
                     extended=0x4000 if extended_first and i == 0 else 0)
    return finish(version, n, out, extensions, trailer)


def v4_exact(size, regular, last):
    """A v4 index of exactly size bytes whose final, longest name alone holds last."""
    out, previous, n = bytearray(), b'', 0
    while True:
        path = f'f{n:07d}'.encode()
        item = entry(4, path, regular, previous)
        if 12 + len(out) + len(item) + 20 + 70 > size:
            break
        out += item
        previous, n = path, n + 1
    room = size - 12 - len(out) - 20
    extra = room - 64
    require(6 <= extra <= 200, ('v4 arithmetic', room))
    out += entry(4, previous + b'z' * extra, last, previous)
    data = finish(4, n + 1, out)
    require(len(data) == size, ('v4 size', len(data), size))
    return data, n + 1


def malformed(data, at):
    """Damage entry at's name-length flags in a fixed-width v2 index; re-sign it."""
    raw = bytearray(data[:-20])
    flags = 12 + at * 72 + 60
    require(struct.unpack('>H', raw[flags:flags + 2])[0] == 7, 'unexpected entry layout')
    raw[flags:flags + 2] = struct.pack('>H', 6)
    return bytes(raw) + sha(bytes(raw))


# Fixtures. Each returns a row: arguments, how den is judged, what Git must
# report on the healthy fixtures, and the shape printed beside the verdict.

def index_row(repo, variant):
    ids = small(repo)
    n = 250000
    git_expect = dict(status=0, stdout=b'', stderr=b'')
    if variant == 'free':
        git_expect = dict(status=0, stdout=b'dangling blob ' + ids['B'].hex().encode() + b'\n', stderr=b'')
        return dict(args=ARGS, judge='git', git=git_expect, shape=dict(index_bytes=0, objects=4))
    if variant == 'tree':
        shutil.rmtree(repo)
        init(repo)
        a, b = blob(b'kept\n'), blob(b'held by one root\n')
        names = [f'f{i:06d}'.encode() for i in range(n)]
        whole = tree([(b'100644', name, oid(b) if i + 1 == n else oid(a)) for i, name in enumerate(names)])
        c = commit(oid(whole))
        store(repo, [a, b, whole, c])
        write_ref(repo, 'refs/heads/main', oid(c))
        cache = b'TREE' + word(len(b'\0' + f'{n} 0\n'.encode() + oid(whole)))
        cache += b'\0' + f'{n} 0\n'.encode() + oid(whole)
        data = flat_index(n, oid(a), oid(b), extensions=cache)
    elif variant in ('v2', 'zero', 'wrong'):
        data = flat_index(n, ids['A'], ids['B'], trailer={'v2': 'sha', 'zero': 'zero', 'wrong': 'wrong'}[variant])
        if variant == 'wrong':
            git_expect = dict(status=128, stdout=b'', stderr=GIT_BAD_TRAILER)
    elif variant == 'v3':
        data = flat_index(n, ids['A'], ids['B'], version=3, extended_first=True)
    elif variant == 'late':
        data = malformed(flat_index(n, ids['A'], ids['B']), 249000)
        require(12 + 249000 * 72 > LIMIT, 'malformed entry not past the old limit')
    else:
        data, n = v4_exact(int(variant), ids['A'], ids['B'])
    (repo / '.git/index').write_bytes(data)
    shape = dict(index_bytes=len(data), entries=n, objects=4)
    if variant == 'v2':
        require(len(data) == 18000032, 'v2 index size')
    if variant == 'late':
        return dict(args=ARGS, judge='refuse', den=refusal('fsck index diagnostics'), shape=shape)
    return dict(args=ARGS, judge='git', git=git_expect, shape=shape)


def graph_row(repo, indexed):
    init(repo)
    objects, leaves, paths = [], [], []
    for d in range(2500):
        items = []
        for j in range(100):
            i = d * 100 + j
            item = blob(f'small {i}\n'.encode())
            objects.append(item)
            items.append((b'100644', f'{i:06d}'.encode(), oid(item)))
            paths.append((f'd{d:04d}/{i:06d}'.encode(), oid(item)))
        leaf = tree(items)
        objects.append(leaf)
        leaves.append((b'40000', f'd{d:04d}'.encode(), oid(leaf)))
    root = tree(leaves)
    top = commit(oid(root))
    objects += [root, top]
    store(repo, objects)
    write_ref(repo, 'refs/heads/main', oid(top))
    size = 0
    if indexed:
        out = bytearray()
        for path, target in paths:
            out += entry(2, path, target)
        data = finish(2, len(paths), out)
        (repo / '.git/index').write_bytes(data)
        size = len(data)
        require(size > LIMIT, 'graph index under the old limit')
    shape = dict(objects=len(objects), links=250000 + 2500 + 1, index_bytes=size)
    require(shape['objects'] == 252502, 'graph object count')
    return dict(args=ARGS, judge='git', git=dict(status=0, stdout=b'', stderr=b''), shape=shape)


def history(repo, m):
    """m commits in one line of history plus one side commit, all on one tree."""
    init(repo)
    a = blob(b'kept\n')
    t = tree([(b'100644', b'kept', oid(a))])
    chain, parents = [], ()
    for k in range(m):
        c = commit(oid(t), parents, f'step {k}\n'.encode())
        chain.append(c)
        parents = (oid(c),)
    side = commit(oid(t), (), b'side\n')
    store(repo, [a, t, *chain, side])
    ids = [oid(c) for c in chain]
    write_ref(repo, 'refs/heads/main', ids[-1])
    return ids, oid(side)


def log_row(repo, kind, n):
    healthy = dict(status=0, stdout=b'', stderr=b'')
    if kind == 'roots':
        ids, side = history(repo, n - 1)
        lines = [log_line(ZERO, ids[0])] + [log_line(ids[k - 1], ids[k]) for k in range(1, len(ids))]
        lines.append(log_line(side, ids[-1]))
        size = write_log(repo, 'refs/heads/main', lines)
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(roots=n, records=len(lines), log_bytes=size))
    if kind == 'noreflogs':
        row = log_row(repo, 'roots', n)
        side = bytes.fromhex(re.search(rb'^([0-9a-f]{40}) ', (repo / '.git/logs/refs/heads/main').read_bytes().splitlines()[-1]).group(1).decode())
        row.update(args=ARGS + ['--no-reflogs'],
                   git=dict(status=0, stdout=b'dangling commit ' + side.hex().encode() + b'\n', stderr=b''))
        return row
    if kind in ('records', 'late'):
        ids, side = history(repo, 2)
        lines = [log_line(ids[0], ids[1])] * (n - 1) + [log_line(side, ids[1])]
        if kind == 'late':
            lines[-1] = b'malformed record\n'
        size = write_log(repo, 'refs/heads/main', lines)
        require(size < LIMIT, 'record count row crosses the byte limit')
        shape = dict(records=n, log_bytes=size)
        if kind == 'late':
            return dict(args=ARGS, judge='refuse', den=refusal('fsck reflog diagnostics'), shape=shape)
        return dict(args=ARGS, judge='git', git=healthy, shape=shape)
    if kind == 'bytes':
        ids, side = history(repo, 2)
        head = [log_line(ZERO, ids[0]), log_line(ids[0], ids[1])]
        fixed = sum(map(len, head)) + len(log_line(side, ids[1], b''))
        lines = head + [log_line(side, ids[1], b'x' * (n - fixed))]
        size = write_log(repo, 'refs/heads/main', lines)
        require(size == n, ('log size', size, n))
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(records=3, log_bytes=size))
    # invalid endpoints: one message per record; Git's lines were never compared at this scale.
    ids, _ = history(repo, 1)
    size = write_log(repo, 'refs/heads/main', [log_line(ZERO, MISSING)] * n)
    return dict(args=ARGS, judge='git', git=None, shape=dict(invalid=n, log_bytes=size))


def tag_name(i, pad=0):
    return f'refs/tags/t{i:06d}' + ('-' + 'x' * pad if pad else '')


def ref_row(repo, kind, n):
    healthy = dict(status=0, stdout=b'', stderr=b'')
    if kind == 'roots':
        # main, then one tag per distinct blob; the last tag alone holds B.
        values = [blob(f'root {i}\n'.encode()) for i in range(n - 2)]
        ids = small(repo, values)
        targets = [oid(v) for v in values] + [ids['B']]
        records = [('refs/heads/main', ids['C'])] + [(tag_name(i), t) for i, t in enumerate(targets)]
        (repo / '.git/refs/heads/main').unlink()
        size = write_packed(repo, records)
        write_log(repo, 'refs/heads/main', [log_line(ZERO, ids['C'])])
        require(len({t for _, t in records}) == n, 'distinct ref roots')
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(roots=n, names=len(records), packed_bytes=size))
    ids = small(repo, held=kind not in ('branches', 'override'))
    if kind in ('packed', 'records', 'symbolic'):
        records = [('refs/heads/main', ids['C'])] + [(tag_name(i), ids['A']) for i in range(n - 1)]
        records[-1] = (records[-1][0], ids['B'])
        (repo / '.git/refs/heads/main').unlink()
        size = write_packed(repo, records)
        if kind == 'symbolic':
            # A loose symbolic ref resolves through packed-refs: its target exists only there.
            (repo / '.git/refs/heads/alias').write_bytes(b'ref: refs/heads/main\n')
            # Git's handling of a symbolic ref here was never observed: den must equal it, whatever it is.
            return dict(args=ARGS, judge='git', git=None, shape=dict(names=n, packed_bytes=size, symbolic=1))
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(names=n, packed_bytes=size))
    if kind == 'loose':
        # n counts every directory entry under refs: heads, tags, main and the tags.
        tags = n - 3
        for i in range(tags):
            write_ref(repo, tag_name(i), ids['B'] if i + 1 == tags else ids['A'])
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(entries=n, names=tags + 1))
    if kind == 'bytes':
        # 100,000 records (the parser's own count limit, not past it), names padded to reach n bytes.
        count = 99999
        fixed = len(b'# pack-refs with: peeled fully-peeled sorted \n') + 42 + len('refs/heads/main')
        base = 42 + len(tag_name(0))
        q, r = divmod(n - fixed, count)
        pads = [q - base - 1 + (1 if i < r else 0) for i in range(count)]
        require(min(pads) > 0 and max(pads) + base < 4096, 'tag name length')
        records = [('refs/heads/main', ids['C'])] + [(tag_name(i, p), ids['A']) for i, p in enumerate(pads)]
        records[-1] = (records[-1][0], ids['B'])
        (repo / '.git/refs/heads/main').unlink()
        size = write_packed(repo, records)
        require(size == n and len(records) == 100000, ('packed size', size, n))
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(names=len(records), packed_bytes=size))
    if kind == 'branches':
        for i in range(n - 1):
            write_ref(repo, f'refs/heads/b{i:05d}', ids['C'])
            write_log(repo, f'refs/heads/b{i:05d}', [log_line(ZERO, ids['C'])])
        write_log(repo, 'refs/heads/main', [log_line(ZERO, ids['C'])])
        return dict(args=ARGS, judge='git', git=healthy, shape=dict(names=n, logs=n))
    # override: the packed value would be a blob under refs/heads.
    write_packed(repo, [('refs/heads/main', ids['A'])])
    return dict(args=ARGS, judge='git', git=healthy, shape=dict(names=1, packed=1, loose=1))


def keep_row(repo, kind):
    ids = small(repo)
    if kind == 'reflog-roots':
        fake = [sha(f'root {k}'.encode()) for k in range(10001)]
        write_log(repo, 'refs/heads/main', [log_line(ZERO, f) for f in fake])
        return dict(args=['repack', '-a', '-n'], judge='keep', den=refusal('fsck root count limit'),
                    shape=dict(roots=10002))
    if kind == 'refs-packed':
        records = [('refs/heads/main', ids['C'])] + [(tag_name(i), ids['A']) for i in range(4096)]
        (repo / '.git/refs/heads/main').unlink()
        write_packed(repo, records)
        return dict(args=['repack', '-a', '-n', '-q'], judge='done', shape=dict(names=4097))
    if kind == 'refs-loose':
        for i in range(4094):
            write_ref(repo, tag_name(i), ids['A'])
        return dict(args=['repack', '-a', '-n', '-q'], judge='done', shape=dict(entries=4097, names=4095))
    if kind in ('stash-records', 'stash-bytes'):
        write_ref(repo, 'refs/stash', ids['C'])
        if kind == 'stash-records':
            lines = [log_line(ZERO, ids['C'])] * 100001
            reason = 'stash reflog limit'
        else:
            fixed = len(log_line(ZERO, ids['C'])) + len(log_line(ids['C'], ids['C'], b''))
            lines = [log_line(ZERO, ids['C']), log_line(ids['C'], ids['C'], b'x' * (LIMIT + 1 - fixed))]
            reason = 'limit: a file larger than 16777216 bytes'
        size = write_log(repo, 'refs/stash', lines)
        return dict(args=['stash', 'list'], judge='keep', den=refusal(reason, ''),
                    shape=dict(records=len(lines), log_bytes=size))
    data = flat_index(250000, ids['A'], ids['B'])
    (repo / '.git/index').write_bytes(data)
    return dict(args=['repack', '-a', '-n'], judge='keep', den=refusal('repack index validation'),
                shape=dict(index_bytes=len(data)))


ROWS = [('fsck-c2b-index-' + v, lambda r, v=v: index_row(r, v))
        for v in ('v2', 'free', 'v3', 'tree', 'zero', 'wrong', 'late', '16777215', '16777216', '16777217')]
ROWS += [('fsck-c2b-graph-250k', lambda r: graph_row(r, False)),
         ('fsck-c2b-graph-250k-index', lambda r: graph_row(r, True))]
ROWS += [(f'fsck-c2b-log-{kind}-{n}', lambda r, kind=kind, n=n: log_row(r, kind, n))
         for kind, sizes in (('roots', (9999, 10000, 10001)), ('noreflogs', (10001,)),
                             ('records', (99999, 100000, 100001)), ('bytes', (16777215, 16777216, 16777217)),
                             ('late', (100001,)), ('invalid', (1, 9999, 10000, 10001)))
         for n in sizes]
ROWS += [(f'fsck-c2b-ref-{kind}-{n}', lambda r, kind=kind, n=n: ref_row(r, kind, n))
         for kind, sizes in (('packed', (4095, 4096, 4097)), ('loose', (4095, 4096, 4097)),
                             ('records', (99999, 100000, 100001)), ('bytes', (16777215, 16777216, 16777217)),
                             ('roots', (9999, 10000, 10001)), ('branches', (4097,)), ('override', (1,)),
                             ('symbolic', (100001,)))
         for n in sizes]
ROWS += [('keep-' + kind, lambda r, kind=kind: keep_row(r, kind))
         for kind in ('reflog-roots', 'refs-packed', 'refs-loose', 'stash-records', 'stash-bytes', 'index-read')]


def capture(repo, tool, args):
    p = subprocess.run([str(tool), *args], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
    require(p.returncode >= 0, ('signal', tool, p.returncode))
    return dict(status=p.returncode, stdout=p.stdout.hex(), stderr=p.stderr.hex())


def readers(root):
    """fsck-only readers: every pub fn fsck_* in refs, index and stashlog, called from fsck alone."""
    defined, outside = [], []
    for package in ('refs', 'index', 'stashlog'):
        for path in sorted((root / 'src' / package).glob('*.lu')):
            defined += [(package, m.group(1)) for m in re.finditer(r'^pub fn (fsck_\w+)\(', path.read_text(), re.M)]
    allowed = root / 'src/packcmd/fsck.lu'
    calls = 0
    for path in sorted((root / 'src').rglob('*.lu')):
        text = path.read_text()
        package = path.parent.name
        current = ''
        for line in text.splitlines():
            m = re.match(r'(?:pub )?fn (\w+)\(', line)
            if m:
                current = m.group(1)
            for pkg, name in defined:
                qualified = len(re.findall(r'\b' + pkg + r'\.' + name + r'\(', line))
                local = len(re.findall(r'(?<![\w.])' + name + r'\(', line)) if package == pkg else 0
                if m and m.group(1) == name:
                    local -= 1
                if qualified:
                    calls += qualified
                    if path != allowed:
                        outside.append((str(path.relative_to(root)), pkg + '.' + name))
                if local > 0 and not current.startswith('fsck_'):
                    outside.append((str(path.relative_to(root)), current + ' calls ' + name))
    return dict(defined=len(defined), calls=calls, outside=outside)


def judge(name, row, repo, den, results):
    require(name not in results, ('duplicate', name))
    before = snapshot(repo)
    reference = None
    if row['judge'] == 'done':
        # A command that writes: den finishes in silence, and Git finds every ref and object after it.
        actual = capture(repo, den, row['args'])
        names = capture(repo, os.environ['DEN_GIT'], ['for-each-ref', '--format=x'])
        whole = capture(repo, os.environ['DEN_GIT'], ARGS)
        good = (actual == dict(status=0, stdout='', stderr='') and whole['status'] == 0 and
                bytes.fromhex(names['stdout']).count(b'x') == row['shape']['names'])
        results[name] = dict(ok=good, judge='done', den=actual, git=whole, shape=row['shape'])
        print('PASS' if good else 'FAIL', name, flush=True)
        return
    if row['judge'] != 'keep':
        reference = capture(repo, os.environ['DEN_GIT'], row['args'])
        require(snapshot(repo) == before, ('Git changed the fixture', name))
        expect = row.get('git')
        if expect is not None:
            got = (reference['status'], bytes.fromhex(reference['stdout']), bytes.fromhex(reference['stderr']))
            require(got == (expect['status'], expect['stdout'], expect['stderr']), ('unexpected Git result', name, reference))
    actual = capture(repo, den, row['args'])
    unchanged = snapshot(repo) == before
    want = reference if row['judge'] == 'git' else row['den']
    good = unchanged and actual == want
    results[name] = dict(ok=good, unchanged=unchanged, judge=row['judge'], git=reference, den=actual, want=want,
                         shape=row['shape'])
    print('PASS' if good else 'FAIL', name, flush=True)
    detail = ' '.join(f'{k}={v}' for k, v in sorted(row['shape'].items()))
    print(f"ROOTS {name} {detail} git={reference['status'] if reference else '-'} den={actual['status']} "
          f"unchanged={int(unchanged)}", flush=True)
    if not good:
        print('  den stdout/stderr:', bytes.fromhex(actual['stdout'])[:200], bytes.fromhex(actual['stderr'])[:300],
              flush=True)


def run(root, den, report, only=None):
    results = {}
    try:
        for name, build in ROWS:
            if only and name not in only:
                continue
            repo = root / name
            try:
                judge(name, build(repo), repo, den, results)
            except Exception as e:
                results[name] = dict(ok=False, error=repr(e)[:2000])
                print('FAIL', name, flush=True)
                print('ERROR', name, repr(e)[:600], flush=True)
            shutil.rmtree(repo, ignore_errors=True)
        found = readers(ROOT)
        good = not found['outside']
        results['fsck-c2b-readers'] = dict(ok=good, **found)
        print('PASS' if good else 'FAIL', 'fsck-c2b-readers', flush=True)
        print(f"READERS fsck-only definitions={found['defined']} qualified-calls={found['calls']} "
              f"outside={len(found['outside'])}", flush=True)
    finally:
        report.write_text(json.dumps(results, sort_keys=True, indent=2) + '\n')
    total = len(ROWS) + 1 if not only else len(results)
    require(len(results) == total, ('wrong row count', len(results), total))
    failed = sum(not row['ok'] for row in results.values())
    print(f'fsck-root-limits: {total} rows, {failed} failures; zero skips', flush=True)
    return int(bool(failed))


def main():
    require(hashlib.sha256(Path(os.environ['DEN_GIT']).read_bytes()).hexdigest() == PACK['GIT_SHA'], 'Git digest')
    out = ROOT / 'target/runs'
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        return run(Path(tmp), ROOT / 'target/release/den', out / 'fsck-root-limits.json')


if __name__ == '__main__':
    raise SystemExit(main())
