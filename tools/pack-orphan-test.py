#!/usr/bin/env python3
"""Ordinary reads while one pack has no index; strict misses and inventory."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib


# Independent, one-entry pack v2 and idx v2 from gitformat-pack.
def digest(b):
    return hashlib.sha1(b).digest()


def u32(n):
    return struct.pack('>I', n)


def frame(body):
    return b'blob %d\0' % len(body) + body


def pair(body):
    assert 0 < len(body) < 16
    oid = digest(frame(body))
    record = bytes([0x30 | len(body)]) + zlib.compress(body)
    pack = b'PACK' + u32(2) + u32(1) + record
    fanout = b''.join(u32(i >= oid[0]) for i in range(256))
    idx = b'\xfftOc' + u32(2) + fanout + oid + u32(zlib.crc32(record)) + u32(12) + digest(pack)
    return 'pack-' + digest(pack).hex(), pack + digest(pack), idx + digest(idx)


def matrix(root, client, git):
    healthy, loose, isolated = b'tracked\n', b'loose\n', b'new\n'
    packed, local, missing = [digest(frame(b)).hex() for b in (healthy, loose, isolated)]
    assert len({s[:12] for s in (packed, local, missing)}) == 3
    folder = root / 'objects/pack'
    folder.mkdir(parents=True)
    (root / 'refs').mkdir()
    (root / 'HEAD').write_text('ref: refs/heads/main\n')
    (root / 'config').write_text('[core]\nrepositoryformatversion = 0\nbare = true\n')
    fanout = root / 'objects' / local[:2]
    fanout.mkdir()
    (fanout / local[2:]).write_bytes(zlib.compress(frame(loose)))
    stem, data, table = pair(healthy)
    (folder / (stem + '.pack')).write_bytes(data)
    (folder / (stem + '.idx')).write_bytes(table)
    stem, data, table = pair(isolated)
    pack, idx, keep = [folder / (stem + suffix) for suffix in ('.pack', '.idx', '.keep')]
    pack.write_bytes(data)
    outcomes = []

    def check(name, args, expected=b'', error=None):
        r = subprocess.run([client, *args], capture_output=True, timeout=30)
        ok = (r.stdout == expected and r.returncode == int(error is not None)
              and (error in r.stderr if error else not r.stderr))
        print(('PASS ' if ok else 'FAIL ') + name, flush=True)
        if not ok:
            print('  got', r.returncode, r.stdout[:400], r.stderr[:400], flush=True)
        outcomes.append(ok)

    def oracle(oid, expected):
        r = subprocess.run([git, '--git-dir', root, 'cat-file', 'blob', oid], capture_output=True, timeout=30)
        if expected is None:
            assert r.returncode != 0 and not r.stdout, r
        else:
            assert r.returncode == 0 and not r.stderr and r.stdout == expected, r

    for oid, body in ((packed, healthy), (local, loose), (missing, None)):
        oracle(oid, body)
        oracle(oid[:12], body)
    header = f'blob {len(healthy)} {packed}\n'.encode()
    local_bytes = f'blob {len(loose)} {local}\n'.encode() + loose
    check('orphan-packed', [root, packed, '1000'], header + healthy)
    check('orphan-packed-prefix', [root, packed[:12], '1000'], header + healthy)
    check('orphan-loose-prefix', [root, local[:12], '1000'], local_bytes)
    check('orphan-session', ['--session', root, packed, '1000'], b'first ' + header)
    check('orphan-opened', ['--opened', root, packed[:12], '1000'], b'first ' + header)
    keep.write_bytes(b'hold this pack\n')
    oracle(packed, healthy)
    check('orphan-guarded', [root, packed, '1000'], header + healthy)
    keep.unlink()
    guard = b'Unsupported(pack missing index)\n'
    check('orphan-apis', ['--orphan', root, packed, missing],
          b'1 blob true 8 8 8\n' + b'probe ' + guard + b'find ' + guard + b'inventory ' + guard)
    check('orphan-loose', [root, local, '1000'], local_bytes)
    check('orphan-miss', [root, missing, '1000'], error=b'pack missing index')
    pack.unlink()
    idx.write_bytes(table)
    check('orphan-index-only', [root, missing, '1000'], error=b'pack missing companion')
    source = root / 'index-source'
    idx.rename(source)
    pack.mkdir()
    check('orphan-not-file', [root, packed, '1000'], error=b'pack missing index')
    pack.rmdir()
    incoming = root / 'pack-source'
    incoming.write_bytes(data)
    check('orphan-arrival', ['--opened', root, packed[:12], '1000', pack, incoming],
          b'first ' + header + b'second ' + header)
    check('orphan-restored', ['--opened', root, missing, '1000', idx, source],
          b'first error ' + guard + f'second blob {len(isolated)} {missing}\n'.encode())
    oracle(missing, isolated)
    assert len(outcomes) == 13
    print(f'orphan: {len(outcomes)} rows, {outcomes.count(False)} failures; zero skips')
    return int(not all(outcomes))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--client', required=True)
    p.add_argument('--git', required=True)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / 'target') as folder:
        raise SystemExit(matrix(Path(folder), a.client, a.git))
