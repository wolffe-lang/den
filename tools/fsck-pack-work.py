#!/usr/bin/env python3
"""One complete fsck: each physical pair opened once, each member inflated once.

The unmodified command supplies the verdict. A second, marked test build
reports parses, inflations, verified identities and logical consumption.
Count successful opens through libc on the unmodified command. Never infer
which entries were checked from a pack's header count or from object ids alone.
"""
import argparse
from collections import Counter
import hashlib
import os
from pathlib import Path
import re
import resource
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
ARGS = ['fsck', '--full', '--no-progress']
GIT_SHA = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
LAYOUTS = ('one', 'eight', 'sixty-five', 'ofs', 'ref', 'shadow', 'duplicate', 'graph', 'identity', 'history')


def require(ok, why):
    if not ok:
        raise ValueError(why)


def mark(dest):
    shutil.copytree(ROOT / 'src', dest)

    def insert(file, function, anchor, lines):
        p = dest / file
        text = p.read_text()
        signature = 'fn ' + function + '('
        require(text.count(signature) == 1, signature)
        a = text.index(' {\n', text.index(signature)) + 3
        b = text.index('\n}', a)
        where = a
        if anchor:
            require(text[a:b].count(anchor) == 1, (function, anchor))
            where = text.index(anchor, a, b)
        p.write_text(text[:where] + lines + text[where:])

    insert('pack/index.lu', 'parse_index', None, '    eprint("CHECK parse {path}")\n')
    insert('pack/read.lu', 'unpack', '    let used = pos + consumed',
           '    eprint("CHECK inflate {index.path} {offset}")\n')
    insert('pack/read.lu', 'unpack', '    cache_keep(mut cache, pack_no, offset, result)\n    if depth == 0 {',
           '    eprint("CHECK verified {index.path} {offset}")\n')
    insert('packcmd/fsck.lu', 'identity_diagnostic', None, '    eprint("CHECK semantic {name}")\n')
    insert('pack/read.lu', 'verify', None,
           '    if (env_get("DEN_TEST_PACK_STOP") else "") == "yes" {\n'
           '        fs_write_chunk(1, "before checksum\\n".bytes()) else |_| { return io }\n'
           '        let ack = fs_read_chunk(0, 1) else |_| { return io }\n'
           '        if ack.len != 1 || ack[0] != 89 as byte { return io }\n'
           '    }\n')


def git(repo, *argv, data=b''):
    p = subprocess.run([os.environ['DEN_GIT'], *argv], cwd=repo, input=data, capture_output=True, timeout=120)
    require(p.returncode == 0, (argv, p.stderr[:250]))
    return p.stdout


def init(repo):
    repo.mkdir()
    git(repo, 'init', '-q', '--template=', '--object-format=sha1', '-b', 'main')
    for k, v in [('gc.auto', '0'), ('maintenance.auto', 'false'), ('index.version', '2')]:
        git(repo, 'config', k, v)


def history(repo, files=2048, shared=False):
    # 65 revisions, 100 paths per directory, one file touched per revision.
    stream = bytearray()
    for rev in range(65):
        subject = f'step-{rev:03d}'.encode()
        stream.extend(f'commit refs/heads/main\ncommitter Fixture <fixture@example.invalid> {1700000000 + rev} +0000\ndata {len(subject)}\n'.encode() + subject + b'\n')
        for i in range(files) if rev == 0 else [files - 1]:
            flavor = 'base' if not rev else f'history-{rev:03d}'
            number = i % 2048 if not rev and shared else i
            body = f'fixture file {number:06d}\nline before\nvalue: {flavor}\nline after\nend file {number:06d}\n'.encode()
            path = f'd{i // 100:05d}/f{i:06d}.txt'
            stream.extend(f'M 100644 inline {path}\ndata {len(body)}\n'.encode() + body + b'\n')
        stream.extend(b'\n')
    git(repo, 'fast-import', '--quiet', data=bytes(stream) + b'done\n')
    git(repo, 'repack', '-adq', '--window=0', '--no-write-bitmap-index')


def write_pack(repo, ids, layout):
    depth = '10' if layout in ('ofs', 'ref') else '0'
    opt = ['--delta-base-offset'] if layout == 'ofs' else []
    git(repo, '-c', 'pack.threads=1', '-c', 'pack.writeReverseIndex=false', 'pack-objects', '-q',
        '--no-reuse-object', '--no-reuse-delta', '--window=' + depth, '--depth=' + depth, *opt,
        '.git/objects/pack/pack', data=b''.join(k + b'\n' for k in ids))


def fixture(repo, layout):
    init(repo)
    count = {'eight': 8, 'sixty-five': 65, 'duplicate': 2}.get(layout, 1)
    if layout == 'history':
        history(repo)
    else:
        source = repo.parent / (layout + '-source')
        init(source)
        names = [f'f{i:03}' for i in range(96)]
        for i, name in enumerate(names):
            (source / name).write_bytes(b'packed file 0123456789 xyz\n' * 144 + f'{i:08}\n'.encode())
        blobs = git(source, 'hash-object', '-w', '--stdin-paths',
                    data=('\n'.join(names) + '\n').encode()).splitlines()
        tree = git(source, 'mktree', data=b''.join(b'100644 blob ' + oid + b'\t' + name.encode() + b'\n'
                                                  for oid, name in zip(blobs, names))).strip()
        author = b'A U Thor' if layout == 'identity' else b'A <a@example.invalid>'
        commit = (b'tree ' + tree + b'\nauthor ' + author + b' 1700000000 +0000\n'
                  b'committer A <a@example.invalid> 1700000000 +0000\n\nroot\n')
        tip = git(source, 'hash-object', '--literally', '-w', '-t', 'commit', '--stdin', data=commit).strip()
        ids = [tip, tree, *blobs]
        require(len(ids) == len(set(ids)) == 98, 'unexpected graph')
        branch = 1 if layout == 'duplicate' else count
        for part in range(branch):
            write_pack(source, ids[part::branch], layout)
        if layout == 'duplicate':
            write_pack(source, ids[::3], layout)
        for p in (source / '.git/objects/pack').glob('*.idx'):
            for path in (p, p.with_suffix('.pack')):
                shutil.copyfile(path, repo / '.git/objects/pack' / path.name)
        git(repo, 'update-ref', 'refs/heads/main', tip.decode())
    git(repo, 'prune-packed', '-q')
    if layout == 'graph':
        git(repo, 'commit-graph', 'write', '--reachable', '--no-progress')
    if layout == 'shadow':
        oid = git(repo, 'rev-parse', 'HEAD:f000').strip().decode()
        body = git(repo, 'cat-file', 'blob', oid)
        dest = repo / '.git/objects' / oid[:2] / oid[2:]
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(zlib.compress(f'blob {len(body)}\0'.encode() + body))
    index = repo / '.git/objects/pack'
    require(len(list(index.glob('*.idx'))) == count, ('pack count', layout))
    return members(repo, layout)


def members(repo, layout):
    """Independent small v2 index parser, checked against verify-pack."""
    slots, kinds = {}, set()
    for path in sorted((repo / '.git/objects/pack').glob('*.idx')):
        data = path.read_bytes()
        packed = path.with_suffix('.pack').read_bytes()
        require(data[:8] == b'\xfftOc\0\0\0\2' and hashlib.sha1(data[:-20]).digest() == data[-20:] and
                hashlib.sha1(packed[:-20]).digest() == data[-40:-20] == packed[-20:], 'pair checksums')
        count = int.from_bytes(data[1028:1032], 'big')
        require(len(data) == 1072 + 28 * count and count > 0, 'fixture index width')
        actual = {}
        for slot in range(count):
            name = data[1032 + slot * 20:1052 + slot * 20].hex()
            offset, = struct.unpack_from('>I', data, 1032 + count * 24 + slot * 4)
            require(12 <= offset < len(packed) - 20 and offset not in actual, 'physical slot')
            kinds.add((packed[offset] >> 4) & 7)
            actual[offset] = name
            slots[path.name, offset] = name
        listed = {}
        for line in git(repo, 'verify-pack', '-v', path).decode().splitlines():
            cols = line.split()
            if len(cols) >= 5 and re.fullmatch('[0-9a-f]{40}', cols[0]):
                listed[int(cols[4])] = cols[0]
        require(actual == listed, (layout, 'offset mismatch'))
    expected = 2327 if layout == 'history' else 98
    require(len(set(slots.values())) == expected and len(slots) == expected + (33 if layout == 'duplicate' else 0),
            (layout, 'wrong physical or logical count'))
    if layout == 'ofs':
        require(6 in kinds and 7 not in kinds, 'missing offset delta')
    elif layout == 'ref':
        require(7 in kinds and 6 not in kinds, 'missing reference delta')
    elif layout != 'history':
        require(kinds == {1, 2, 3}, (layout, 'unexpected delta'))
    return slots


def snapshot(repo):
    witness = []
    for path in sorted(repo.rglob('*')):
        st = path.lstat()
        require(not path.is_symlink(), 'unexpected symlink')
        data = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ''
        witness.append((str(path.relative_to(repo)), st.st_ino, st.st_mode, st.st_mtime_ns, data))
    return witness


def limit_fds():
    resource.setrlimit(resource.RLIMIT_NOFILE, (48, 48))


def run(exe, repo, **options):
    p = subprocess.run([exe, *ARGS], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=120, **options)
    require(p.returncode >= 0, (repo.name, 'signal', p.returncode))
    return p.returncode, p.stdout, p.stderr


def measured(stderr, slots, observer):
    diagnostics = []
    opens, parses, inflated, verified, consumed = (Counter() for _ in range(5))
    files = {name for name, _ in slots}
    if observer:
        require(stderr.startswith(b'census\n'), 'missing open observer')
        stderr = stderr[7:]
    for line in stderr.splitlines(keepends=True):
        if observer and line.startswith(b'open '):
            require(line.endswith(b'\n'), 'truncated open')
            opens[line[5:-1].decode()] += 1
        elif not observer and line.startswith(b'CHECK '):
            require(line.endswith(b'\n'), 'truncated member mark')
            op, item = line[6:-1].decode().split(' ', 1)
            if op == 'semantic':
                consumed[item] += 1
            elif op == 'parse':
                parses[Path(item).name] += 1
            else:
                path, offset = item.rsplit(' ', 1)
                require(op in ('inflate', 'verified'), ('unknown member mark', op))
                (inflated if op == 'inflate' else verified)[Path(path).name, int(offset)] += 1
        else:
            diagnostics.append(line)
    if observer:
        require(opens.keys() == files | {name[:-4] + '.pack' for name in files}, 'missing or unknown pair')
    else:
        require(parses.keys() == files and inflated.keys() == verified.keys() == slots.keys(),
                'incomplete parse, inflate or identity coverage')
        require(consumed == Counter(set(slots.values())), 'logical object omitted or repeated')
    return opens, parses, inflated, verified, b''.join(diagnostics)


def comparison(root, repo, label, slots, den):
    start = snapshot(repo)
    status, out, err = run(os.environ['DEN_GIT'], repo)
    if label.startswith('identity'):
        require(status and b'missingEmail' in err, ('identity fixture not exercised', status, err))
    else:
        require((status, out, err) == (0, b'', b''), ('fixture refused', label, status, err[:250]))
    require(snapshot(repo) == start, 'oracle mutated repository')
    low = dict(preexec_fn=limit_fds) if label.startswith('sixty-five') else {}
    require(run(den, repo, **low) == (status, out, err), (label, 'stock answer'))
    require(snapshot(repo) == start, 'stock mutated repository')
    environment = dict(os.environ, LD_PRELOAD=str(root / 'opens.so'))
    rc, stdout, stderr = run(den, repo, env=environment, **low)
    opens, _, _, _, rest = measured(stderr, slots, True)
    require((rc, stdout, rest) == (status, out, err) and snapshot(repo) == start, 'observed answer')
    rc, stdout, stderr = run(root / 'marked-den', repo, **low)
    _, parses, inflated, verified, rest = measured(stderr, slots, False)
    require((rc, stdout, rest) == (status, out, err) and snapshot(repo) == start, 'marked answer')
    indexes = sum(n for name, n in opens.items() if name.endswith('.idx'))
    packs = sum(opens.values()) - indexes
    print(f'FSCK {label} pairs={len(parses)} physical={len(slots)} logical={len(set(slots.values()))} '
          f'idx={indexes} pack={packs} parses={sum(parses.values())} inflates={sum(inflated.values())} '
          f'verified={sum(verified.values())} exit={status}', flush=True)
    return (all(n == 1 for n in opens.values()) and all(n == 1 for n in parses.values()),
            all(n == 1 for n in inflated.values()) and all(n == 1 for n in verified.values()))


def refused(answer, reason):
    code, out, err = answer
    expected = f'den: not yet implemented: {reason} (M4, vc13)\n'.encode()
    require((code, out, err) == (2, b'', expected), (reason, code, out[:150], err[:150]))


def flip(path, at, resign=False):
    data = bytearray(path.read_bytes())
    data[at] ^= 1
    if resign:
        data[-20:] = hashlib.sha1(data[:-20]).digest()
    path.chmod(0o644)
    path.write_bytes(data)


def corrupt_crc(index, oid):
    raw = index.read_bytes()
    count = int.from_bytes(raw[1028:1032], 'big')
    slot, = [j for j in range(count) if raw[1032 + 20 * j:1052 + 20 * j].hex() == oid]
    flip(index, 1032 + 20 * count + 4 * slot, True)


def damage(root, den, case, label, reason):
    repo = shutil.copytree(root / case, root / ('damage-' + label))
    pairs = [p for p in (repo / '.git/objects/pack').iterdir() if p.suffix == '.idx']
    index = pairs[0]
    pack = index.with_suffix('.pack')
    if label == 'index-checksum':
        flip(index, -1)
    elif label in ('pack-checksum', 'identity-checksum'):
        flip(pack, -21)
    elif label == 'binding':
        flip(index, -40, True)
    elif label == 'missing-pack':
        pack.unlink()
    elif label == 'missing-index':
        index.unlink()
    elif label == 'truncated':
        index.chmod(0o644)
        index.write_bytes(index.read_bytes()[:100])
    elif label == 'wrong-name':
        raw = bytearray(index.read_bytes())
        count = int.from_bytes(raw[1028:1032], 'big')
        raw[1051] ^= 1
        require(raw[1032:1052] < raw[1052:1072] and count > 1, 'changed index sort')
        raw[-20:] = hashlib.sha1(raw[:-20]).digest()
        index.chmod(0o644)
        index.write_bytes(raw)
    elif label == 'offset':
        raw = bytearray(index.read_bytes())
        pos = 1032 + 24 * int.from_bytes(raw[1028:1032], 'big')
        raw[pos:pos + 4] = bytes(4)
        raw[-20:] = hashlib.sha1(raw[:-20]).digest()
        index.chmod(0o644)
        index.write_bytes(raw)
    elif label in ('duplicate', 'shadow', 'ordered'):
        oid = git(repo, 'rev-parse', 'HEAD:f000').strip().decode()
        if label == 'ordered':
            # First pair has a bad member, second fails whole-pack verification.
            # Inventory errors must still precede member errors across packs.
            raw = index.read_bytes()
            oid = raw[1032:1052].hex()
            flip(pairs[1].with_suffix('.pack'), -21)
        if label == 'duplicate':
            # The subset pack duplicates HEAD; its healthy copy cannot mask damage.
            oid = git(repo, 'rev-parse', 'HEAD').strip().decode()
            index = min(pairs, key=lambda f: f.stat().st_size)
        corrupt_crc(index, oid)
    elif label in ('ofs-base', 'ref-base'):
        refs = [x.split()[6] for x in git(repo, 'verify-pack', '-v', index).decode().splitlines()
                if len(x.split()) == 7 and re.fullmatch('[0-9a-f]{40}', x.split()[0])]
        require(refs, 'expected a base')
        corrupt_crc(index, refs[0])
    elif label == 'denied':
        index.chmod(0)
    else:
        raise ValueError(label)
    if label == 'denied':
        child = dict(user=65534, group=65534, extra_groups=[]) if os.geteuid() == 0 else {}
        try:
            require(run(den, repo, **child) == (128, b'', b'fatal: den: denied\n'), 'denied open')
        finally:
            index.chmod(0o644)
    else:
        before = snapshot(repo)
        refused(run(den, repo), reason)
        require(snapshot(repo) == before, ('changed damaged repository', label))


def changed(root):
    repo = shutil.copytree(root / 'one', root / 'changing')
    pack, = (repo / '.git/objects/pack').glob('*.pack')
    child = subprocess.Popen([root / 'marked-den', *ARGS], cwd=repo, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=dict(os.environ, DEN_TEST_PACK_STOP='yes'))
    try:
        require(select.select([child.stdout], [], [], 30)[0] and child.stdout.readline() == b'before checksum\n',
                'missing checksum pause')
        flip(pack, -21)
        before = snapshot(repo)
    finally:
        out, err = child.communicate(b'Y', timeout=60)
    require(err.count(b'CHECK parse ') == 1, 'expected one index parse before damage')
    refused((child.returncode, out, b''.join(x for x in err.splitlines(True) if not x.startswith(b'CHECK '))),
            'pack checksum')
    require(snapshot(repo) == before, 'changed repository after failed verification')


DAMAGE = (
    ('one', 'index-checksum', 'pack index checksum'), ('one', 'pack-checksum', 'pack checksum'),
    ('one', 'binding', 'pack index binding'), ('one', 'missing-pack', 'pack missing companion'),
    ('one', 'missing-index', 'pack missing index'), ('one', 'truncated', 'pack index truncated'),
    ('one', 'offset', 'pack index offsets'), ('one', 'wrong-name', 'pack object identity'),
    ('duplicate', 'duplicate', 'pack entry CRC'), ('shadow', 'shadow', 'pack entry CRC'),
    ('eight', 'ordered', 'pack checksum'), ('identity', 'identity-checksum', 'pack checksum'),
    ('ofs', 'ofs-base', 'pack entry CRC'), ('ref', 'ref-base', 'pack entry CRC'),
    ('one', 'denied', 'denied'),
)


def width(root, den):
    repo = shutil.copytree(root / 'one', root / 'width')
    packs = repo / '.git/objects/pack'
    for n in range(8192 - len(list(packs.iterdir()))):
        (packs / f'pack-{n:040x}.rev').touch(exist_ok=False)
    require(len(list(packs.iterdir())) == 8192, 'width boundary')
    require(run(den, repo) == (0, b'', b''), 'refusal below the listing guard')
    (packs / 'pack-extra.rev').touch(exist_ok=False)
    refused(run(den, repo), 'limit: more than 8192 entries in objects/pack')


def controls():
    # Demonstrate that partial traces cannot claim less work.
    oid = '1' * 40
    slots = {('pack-one.idx', 12): oid}
    trace = (b'CHECK parse pack-one.idx\nCHECK inflate pack-one.idx 12\n'
             b'CHECK verified pack-one.idx 12\nCHECK semantic ' + oid.encode() + b'\n')
    measured(trace, slots, False)
    opens = b'census\nopen pack-one.idx\nopen pack-one.pack\n'
    measured(opens, slots, True)
    for sample, observer in ((opens[7:], True), (opens.split(b'open pack-one.pack')[0], True),
                             (trace.split(b'\n', 1)[1], False), (trace.replace(b' 12', b' 13'), False),
                             (trace.replace(b'CHECK verified', b'CHECK inflate'), False), (trace + trace, False)):
        try:
            measured(sample, slots, observer)
        except ValueError:
            continue
        raise ValueError('accepted incomplete or duplicated measurement')


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--mark', type=Path)
    mode.add_argument('--wolf', type=Path)
    args = p.parse_args()
    controls()
    if args.mark:
        mark(args.mark)
        return 0
    den = ROOT / 'target/release/den'
    require(hashlib.sha256(Path(os.environ['DEN_GIT']).read_bytes()).hexdigest() == GIT_SHA, 'Git digest')
    rows = {}

    def row(name, ok=True):
        require(name not in rows, ('duplicate row', name))
        rows[name] = ok
        print('PASS' if ok else 'FAIL', name, flush=True)

    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        root = Path(tmp)
        root.chmod(0o755)
        mark(root / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', 'src/den.lu', '-o', 'marked-den'],
                       cwd=root, check=True)
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        ROOT / 'tools/pack-one-shot.c', '-ldl', '-o', root / 'opens.so'], check=True)
        calibration = ('import errno, os\nfds=[]\ntry:\n'
                       '    for i in range(60): fds.append(os.open(os.devnull, os.O_RDONLY))\n'
                       'except OSError as e: assert e.errno==errno.EMFILE and 0<len(fds)<48\n'
                       'else: raise AssertionError("descriptor limit ineffective")\n')
        subprocess.run([sys.executable, '-I', '-c', calibration], check=True, preexec_fn=limit_fds, timeout=30)
        results = []
        for name in LAYOUTS:
            repo = root / name
            slots = fixture(repo, name)
            results.append(comparison(root, repo, name, slots, den))
            if name in ('one', 'history'):
                git(repo, 'read-tree', 'HEAD')
                require((repo / '.git/index').read_bytes()[:8] == b'DIRC\0\0\0\2', 'missing v2 index')
                results.append(comparison(root, repo, name + '-index', slots, den))
        require(len(results) == 12, 'incomplete commands')
        row('fsck-pack-state')
        row('fsck-single-pair', all(q[0] for q in results))
        row('fsck-no-double-decode', all(q[1] for q in results))
        for case, label, reason in DAMAGE:
            damage(root, den, case, label, reason)
            row('fsck-pack-' + label)
        changed(root)
        row('fsck-pack-during-verification')
        width(root, den)
        row('fsck-pack-listing-boundary')
    require(len(rows) == 20, 'wrong number of rows')
    failures = sum(not v for v in rows.values())
    print(f'fsck-pack-work: {len(rows)} rows, {failures} failures; zero skips', flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
