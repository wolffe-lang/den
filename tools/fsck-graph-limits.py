#!/usr/bin/env python3
"""Exercise the old object and link ceilings separately and check past them.

Small cases use the Git format documentation to create known graphs, not a
count of paths as a proxy for object count. The history is written by Git.
The only differences allowed between generated input and final state are
access times; even a failure may not write the checked repository.
"""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
PACK = runpy.run_path(str(ROOT / 'tools/fsck-pack-work.py'))
git, init, require = PACK['git'], PACK['init'], PACK['require']
MISSING = bytes.fromhex('11' * 20)
ARGS = ['fsck', '--full', '--no-progress']


def sha(data):
    return hashlib.sha1(data).digest()


def word(n):
    return struct.pack('>I', n)


def canonical(kind, body):
    return kind + b' ' + str(len(body)).encode() + b'\0' + body


def write_pair(folder, objects):
    # No deltas: the first visit to a member is in physical order. Verify
    # that order as well as the separate name order in the resulting index.
    payload = bytearray(b'PACK' + word(2) + word(len(objects)))
    records = []
    for kind, body in objects:
        tag = {b'commit': 1, b'tree': 2, b'blob': 3}[kind]
        size = len(body)
        header = bytearray([(tag << 4) | (size & 15)])
        size >>= 4
        while size:
            header[-1] |= 128
            header.append(size & 127)
            size >>= 7
        entry = header + zlib.compress(body)
        records.append((sha(canonical(kind, body)), zlib.crc32(entry), len(payload)))
        payload.extend(entry)
    checksum = sha(payload)
    pack = folder / ('pack-' + checksum.hex() + '.pack')
    pack.write_bytes(payload + checksum)
    counts = Counter(oid[0] for oid, _, _ in records)
    fanout = bytearray()
    n = 0
    for i in range(256):
        n += counts[i]
        fanout.extend(word(n))
    records.sort()
    index = (b'\xfftOc' + word(2) + fanout + b''.join(oid for oid, _, _ in records) +
             b''.join(word(crc) for _, crc, _ in records) +
             b''.join(word(offset) for _, _, offset in records) + checksum)
    pack.with_suffix('.idx').write_bytes(index + sha(index))
    return pack.with_suffix('.idx')


def graph(n, links=0, damage=''):
    objects = [(b'blob', f'value {i}\n'.encode()) for i in range(n - 2)]
    blobs = [sha(canonical(kind, body)) for kind, body in objects]
    targets = blobs * (links - 1) if links else blobs
    if damage == 'link':
        targets[-1] = MISSING
        require(len(targets) == 100001 and all(k == blobs[0] for k in targets[:-1]) and
                MISSING != blobs[0], 'wrong late edge')
    tree = b''.join(b'100644 ' + f'f{i:06d}'.encode() + b'\0' + target for i, target in enumerate(targets))
    tree_id = sha(canonical(b'tree', tree))
    author = b'A U Thor' if damage == 'object' else b'A <a@example.invalid>'
    commit = (b'tree ' + tree_id.hex().encode() + b'\nauthor ' + author + b' 1700000000 +0000\n'
              b'committer A <a@example.invalid> 1700000000 +0000\n\nlate\n')
    objects += [(b'tree', tree), (b'commit', commit)]
    require(len(objects) == n and len(targets) + 1 == (links or n - 1), 'bad graph shape')
    require(max(len(v) for _, v in objects) < 16777216 and sum(len(v) for _, v in objects) < 134217728,
            'payload guard would mask graph check')
    return objects, tree_id


def arrange(repo, storage, n, links, damage):
    init(repo)
    objects, tree = graph(n, links, damage)
    ids = [sha(canonical(k, b)) for k, b in objects]
    require(len(set(ids)) == n, 'duplicate object')
    directory = repo / '.git/objects'
    split = {'packed': 0, 'loose': n, 'mixed': n // 2}[storage]
    for (kind, body), oid in zip(objects[:split], ids):
        name = oid.hex()
        bucket = directory / name[:2]
        bucket.mkdir(exist_ok=True)
        (bucket / name[2:]).write_bytes(zlib.compress(canonical(kind, body)))
    if split < n:
        path = write_pair(directory / 'pack', objects[split:])
        actual = {}
        for line in git(repo, 'verify-pack', '-v', path).splitlines():
            cols = line.split()
            if len(cols) >= 5 and len(cols[0]) == 40:
                actual[int(cols[4])] = bytes.fromhex(cols[0].decode())
        require([actual[k] for k in sorted(actual)] == ids[split:], 'physical validation order')
        if damage == 'object':
            raw = path.read_bytes()
            names = [raw[1032 + 20 * i:1052 + 20 * i] for i in range(n)]
            require(names == sorted(ids) and names.index(ids[-1]) + 1 == 31666 and len(actual) == 50002,
                    'the malformed commit must be late in both orders')
    git(repo, 'update-ref', 'refs/heads/main', ids[-1].hex())
    stats = dict(row.split(': ', 1) for row in git(repo, 'count-objects', '-v').decode().splitlines())
    require((int(stats['count']), int(stats['in-pack'])) == (split, n - split), stats)
    return {'objects': n, 'links': links or n - 1, 'loose': split,
            'head': ids[-1].hex(), 'tree': tree.hex(), 'damage': damage}


def history(repo, shared):
    init(repo)
    PACK['history'](repo, 50000, shared)
    objects = 2806 if shared else 50758
    ids = git(repo, 'rev-list', '--objects', '--all', '--no-object-names').splitlines()
    require(len(ids) == len(set(ids)) == objects and len(git(repo, 'rev-list', 'HEAD').splitlines()) == 65,
            'history object or commit count')
    require(git(repo, 'ls-tree', '-rz', 'HEAD').count(b'\0') == 50000, 'wrong history path count')
    # Initial leaves and 64 edited leaves, 65 root trees, 65 tree pointers and 64 parents.
    return {'objects': objects, 'links': 50000 + 64 * 100 + 65 * 500 + 65 + 64,
            'loose': 0, 'damage': '', 'head': git(repo, 'rev-parse', 'HEAD').decode().strip()}


def capture(repo, tool):
    p = subprocess.run([tool, *ARGS], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=240)
    require(p.returncode >= 0, ('signal', tool, p.returncode))
    return dict(status=p.returncode, stdout=p.stdout.hex(), stderr=p.stderr.hex())


def compare(name, repo, shape, den, results):
    require(name not in results, ('duplicate', name))
    before = PACK['snapshot'](repo)
    reference = capture(repo, os.environ['DEN_GIT'])
    require(PACK['snapshot'](repo) == before, 'oracle changed input')
    stderr = bytes.fromhex(reference['stderr'])
    stdout = bytes.fromhex(reference['stdout'])
    if shape['damage'] == 'object':
        require(reference['status'] and b'missingEmail' in stderr and shape['head'].encode() in stderr,
                ('missing late identity problem', reference))
    elif shape['damage'] == 'link':
        # Both the old refusal and Git exit 2 here. Require the tree first,
        # then the target and its missing-object line, all on stdout.
        tree = b'be433e1702a44a5158f712d5b4aafbe7392f2514'
        target = MISSING.hex().encode()
        expected = (b'broken link from    tree ' + tree + b'\n              to    blob ' +
                    target + b'\nmissing blob ' + target + b'\n')
        require(shape['tree'].encode() == tree and reference['status'] == 2 and
                stdout == expected and not stderr, ('late link diagnostic order', reference))
    else:
        require(reference['status'] == 0 and not stdout and not stderr, ('bad healthy fixture', reference))
    actual = capture(repo, den)
    require(PACK['snapshot'](repo) == before, ('den changed input', name))
    good = actual == reference
    if shape['damage'] == 'link':
        print('DIAGNOSTIC fsck-c2-late-link tree-then-target-then-missing '
              f"stdout={int(bytes.fromhex(actual['stdout']) == expected)} "
              f"stderr-empty={int(not actual['stderr'])} status={actual['status']}", flush=True)
    results[name] = dict(ok=good, git=reference, den=actual, shape=shape)
    print('PASS' if good else 'FAIL', name, flush=True)
    print(f"GRAPH {name} objects={shape['objects']} links={shape['links']} loose={shape['loose']} "
          f"git={reference['status']} den={actual['status']}", flush=True)
    if not good:
        print('  stdout/err:', bytes.fromhex(actual['stdout'])[:200], bytes.fromhex(actual['stderr'])[:200], flush=True)


def run(root, den, report):
    results = {}
    try:
        for storage in ('packed', 'loose', 'mixed'):
            for n in (9999, 10000, 10001):
                name = f'fsck-c2-objects-{storage}-{n}'
                d = root / name
                compare(name, d, arrange(d, storage, n, 0, ''), den, results)
        for n in (99999, 100000, 100001):
            name = f'fsck-c2-links-{n}'
            d = root / name
            compare(name, d, arrange(d, 'packed', 3, n, ''), den, results)
        for label, n, links, damage in (('valid', 50002, 0, ''), ('object', 50002, 0, 'object'),
                                        ('link', 3, 100002, 'link')):
            name = 'fsck-c2-late-' + label
            d = root / name
            compare(name, d, arrange(d, 'packed', n, links, damage), den, results)
        for shared in (True, False):
            name = 'fsck-shared-50k' if shared else 'fsck-original-50k'
            d = root / name
            shape = history(d, shared)
            index = d / '.git/index'
            require(not index.exists(), 'expected an index-free fixture')
            compare(name, d, shape, den, results)
            git(d, 'read-tree', 'HEAD')
            require(index.read_bytes()[:12] == b'DIRC' + word(2) + word(50000), 'missing 50k index')
            compare(name + '-index', d, shape, den, results)
    finally:
        report.write_text(json.dumps(results, sort_keys=True, indent=2) + '\n')
    require(len(results) == 19, 'wrong row count')
    failed = sum(not row['ok'] for row in results.values())
    print(f'fsck-graph-limits: 19 rows, {failed} failures; zero skips', flush=True)
    return int(bool(failed))


def main():
    require(hashlib.sha256(Path(os.environ['DEN_GIT']).read_bytes()).hexdigest() == PACK['GIT_SHA'], 'Git digest')
    out = ROOT / 'target/runs'
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        return run(Path(tmp), ROOT / 'target/release/den', out / 'fsck-graph-limits.json')


if __name__ == '__main__':
    raise SystemExit(main())
