#!/usr/bin/env python3
"""Count a bare clone's receive work, separately from its correctness (den#567).

Prediction: reading installed objects after indexing repeats every non-blob
inflate, reopens the pack per lookup and rereads its index. On a history 16
times longer, only the number of input windows should grow, not the opens.
The five malformed inputs must refuse without a destination change, even on
an implementation which still does the repeated work. --count also checks
that a refusal does not publish a temporary before cleaning up the directory.

The peer is a fixed protocol-v2 transcript over loopback; no installed service,
clock threshold, account or external network. Input formats: gitformat-pack(5),
gitprotocol-v2(5), gitprotocol-http(5). Use --count on Linux with strace and
Valgrind Callgrind, against an unstripped binary; no inference from wall time.
--memory works anywhere: a clone's peak may grow with the objects received, by what is kept of each.
"""
import argparse
from collections import Counter
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import threading
import zlib


def pkt(data):
    return b'%04x' % (len(data) + 4) + data


def entry(code, data, base=b''):
    first = (code << 4) | (len(data) & 15)
    size = len(data) >> 4
    header = bytearray()
    while size:
        header.append(first | 128)
        first = size & 127
        size >>= 7
    header.append(first)
    return bytes(header) + base + zlib.compress(data)


def pack(entries):
    body = b'PACK' + struct.pack('>II', 2, len(entries)) + b''.join(entries)
    return body + sha1(body).digest()


def variable(n):
    out = bytearray()
    while n >= 128:
        out.append(128 | (n & 127))
        n >>= 7
    out.append(n)
    return bytes(out)


def fixture(n, base_size=1, tree_case=None, many=0, deltas=True):
    entries, names = [], []

    def add(kind, body, encoded=None):
        name = sha1(kind + b' %d\0' % len(body) + body).digest()
        names.append(name)
        entries.append(encoded or entry((b'', b'commit', b'tree', b'blob').index(kind), body))
        return name

    tree_data = b''
    for i in range(many or 1):
        data = bytes([i if many else ord('x')]) * base_size
        base = add(b'blob', data)
        prefix = b'%03d-' % i if many else b''
        tree_data += b'100644 ' + prefix + b'a\0' + base
        if deltas:
            # Copy the first byte, insert 'y'. Both blobs reachable.
            code = variable(base_size) + variable(2) + b'\x90\x01\x01y'
            child = add(b'blob', data[:1] + b'y', entry(7, code, base))
            tree_data += b'100644 ' + prefix + b'b\0' + child
    if tree_case == 'unreached':
        add(b'tree', b'bad')
    elif tree_case == 'reached':
        tree_data = b'bad'
    elif tree_case == 'type':
        # The id is present but a directory entry cannot point to a blob.
        tree_data = b'40000 a\0' + base + b'100644 b\0' + base
    elif tree_case in ('resolved', 'resolved-missing'):
        # The only path to one blob is through a resolved tree's inserted link.
        old = b'100644 a\0' + base
        prior = add(b'tree', old)
        if tree_case == 'resolved-missing':
            tree_data = tree_data[:-20] + bytes(range(20))
        patch = variable(len(old)) + variable(len(tree_data)) + bytes([0x90, len(old), len(tree_data)-len(old)]) + tree_data[len(old):]
        encoded = entry(7, patch, prior)
    tree = add(b'tree', tree_data, encoded if tree_case in ('resolved', 'resolved-missing') else None)
    identity = b'Fixture <fixture@example.invalid> 1700000000 +0000\n'
    parent = b''
    for i in range(n):
        tip = add(b'commit', b'tree ' + tree.hex().encode() + b'\n' + parent + b'author ' + identity +
                  b'committer ' + identity + b'\ncommit %d\n' % i)
        parent = b'parent ' + tip.hex().encode() + b'\n'
    return entries, names


def broken(entries):
    last = entries[-1]
    yield 'damage', pack(entries[:-1] + [last[:-1] + bytes([last[-1] ^ 1])]), b'Unsupported(pack zlib checksum)'
    yield 'missing', pack(entries[:2] + entries[3:]), b'not_found'
    # A valid stream and trailer, but a body with the wrong advertised identity.
    yield 'wrong-name', pack(entries[:-1] + [entry(3, b'not the advertised tip')]), b'not_found'
    yield 'absent-base', pack(entries[1:]), b'Unsupported(pack delta base missing)'
    yield 'short', pack(entries)[:30], b'Unsupported(pack truncated)'


def clone(binary, root, payload, names, prefix=(), error=None):
    tip = names[-1].hex().encode()
    replies = [pkt(b'version 2\n') + pkt(b'ls-refs=unborn\n') + pkt(b'fetch=shallow\n') +
               pkt(b'object-format=sha1\n') + b'0000',
               pkt(tip + b' HEAD symref-target:refs/heads/main\n') + pkt(tip + b' refs/heads/main\n') + b'0000',
               pkt(b'packfile\n') + b''.join(pkt(b'\x01' + payload[i:i+60000]) for i in range(0, len(payload), 60000)) + b'0000']
    requests = []

    class Peer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.connection.settimeout(4)
            n = len(requests)
            size = int(self.headers.get('Content-Length', '0'))
            if n >= len(replies) or not 0 <= size <= 65536:
                return self.send_error(400)
            requests.append((self.command, self.path, self.headers.get('Git-Protocol'), self.rfile.read(size)))
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-git-upload-pack-' + ('result' if n else 'advertisement'))
            self.send_header('Content-Length', str(len(replies[n])))
            self.end_headers()
            self.wfile.write(replies[n])

        do_POST = do_GET

    target = root / 'result'
    target.mkdir(parents=True)
    before = target.stat().st_ino
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith('_proxy') and not k.startswith(('DEN_', 'GIT_'))}
    env.update(SHELL='/bin/sh', HOME=str(root), XDG_CONFIG_HOME=str(root), GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL='/dev/null', LC_ALL='C', TZ='UTC')
    with HTTPServer(('127.0.0.1', 0), Peer) as peer:
        job = threading.Thread(target=peer.serve_forever, args=(.02,))
        job.start()
        try:
            url = 'http://127.0.0.1:%d/repo' % peer.server_port
            result = subprocess.run([*prefix, binary, 'clone', '-q', '--bare', url, target], cwd=root,
                                    env=env, capture_output=True, timeout=180)
        finally:
            peer.shutdown()
            job.join()
    assert [r[:3] for r in requests] == [('GET', '/repo/info/refs?service=git-upload-pack', 'version=2'),
                                        ('POST', '/repo/git-upload-pack', 'version=2'),
                                        ('POST', '/repo/git-upload-pack', 'version=2')], (requests, result.stderr)
    assert b'command=ls-refs' in requests[1][3] and b'command=fetch' in requests[2][3] and b'want ' + tip in requests[2][3]
    assert not result.stdout and target.stat().st_ino == before
    if error:
        assert result.returncode == 2 and result.stderr == b'den: wire: ' + error + b'\n', (root, result)
        assert not list(target.iterdir()), (root, list(target.iterdir()))
        return
    assert result.returncode == 0 and not result.stderr, result
    assert (target/'HEAD').read_bytes() == b'ref: refs/heads/main\n'
    assert [line for line in (target/'packed-refs').read_bytes().splitlines() if not line.startswith(b'#')] == [tip + b' refs/heads/main']
    directory = target/'objects/pack'
    stem = 'pack-' + payload[-20:].hex()
    assert sorted(p.name for p in directory.iterdir()) == [stem + ext for ext in ('.idx', '.pack', '.rev')]
    assert (directory/(stem + '.pack')).read_bytes() == payload
    idx = (directory/(stem + '.idx')).read_bytes()
    assert idx[1032:1032 + 20*len(names)] == b''.join(sorted(names))
    assert idx[-40:-20] == payload[-20:] and sha1(idx[:-20]).digest() == idx[-20:]


# A program's peak starts at that of the process it was started from, so a small
# one starts it, and starts one that needs nothing to see how much that is.
PEAK = """import os, sys
def run(argv):
    child = os.posix_spawn(argv[0], argv, os.environ)
    _, status, used = os.wait4(child, 0)
    return os.waitstatus_to_exitcode(status), used.ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
_, floor = run(['/bin/sh', '-c', ':'])
code, peak = run(sys.argv[2:])
open(sys.argv[1], 'w').write('%d %d' % (peak, floor))
sys.exit(code)
"""


def peak_growth(binary, out):
    """Bytes of peak memory for each object more, between two histories."""
    peaks = []
    for n in (40000, 80000):
        entries, names = fixture(n)
        clone(binary, out/f'peak-{n}', pack(entries), names, [sys.executable, '-I', '-S', '-c', PEAK, out/'peak'])
        peak, floor = map(int, (out/'peak').read_text().split())
        assert peak > floor, ('the starter is larger than the clone', n, peak, floor)
        peaks.append(peak)
    return (peaks[1] - peaks[0]) // 40000, peaks


# One stream enters the inflater once, by whichever of these its reader calls and
# the compiler leaves standing: a call from one of them to another is not a second.
INFLATE = re.compile(r'_+Wzlib\.inflate_(resume|into_buf)(_with|_inner)?\$')


def inflate_edges(profile):
    """The calls into the inflater, and the instructions spent under them."""
    calls = cost = 0
    inside = entered = edge = False
    for line in profile.read_text().splitlines():
        if line.startswith('fn='):
            inside = bool(INFLATE.match(line[3:]))
        elif line.startswith('cfn='):
            entered = not inside and bool(INFLATE.match(line[4:]))
        elif line.startswith('calls='):
            edge = entered
            if edge:
                calls += int(line.split()[0][6:])
        elif edge:
            cost += int(line.split()[1])
            edge = entered = False
    assert calls and cost, 'no call into the inflater by a name this knows'
    return calls, cost


def inflations(profile):
    return inflate_edges(profile)[0]


def counts(trace):
    work = Counter()
    for line in trace.read_text().splitlines():
        if '/objects/pack/' not in line and not re.search('/objects/[0-9a-f]{2}/', line):
            continue
        if 'openat(' in line:
            if '/tmp_pack_den_' in line or '.pack"' in line:
                work['pack_opens'] += 1
            if re.search('/objects/[0-9a-f]{2}/', line):
                work['loose_probes'] += 1
        if 'pread64(' in line or ' read(' in line:
            work['reads'] += 1
        if re.search(r'\brename(at2?)?\(', line) and re.search(r'pack-[0-9a-f]{40}\.(pack|idx|rev)"', line):
            work['published'] += 1
    return work


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('den', type=Path)
    ap.add_argument('--count', action='store_true', help='Linux strace and Callgrind work gate')
    ap.add_argument('--release', action='store_true', help='the binary is a release build: hold its instructions too')
    ap.add_argument('--memory', action='store_true', help='hold the peak memory each object adds')
    args = ap.parse_args()
    binary = args.den.resolve(strict=True)
    errors = []
    with tempfile.TemporaryDirectory(prefix='received-work-') as temp:
        out = Path(temp).resolve()
        entries, names = fixture(8)
        trace = out/'calls'
        prefix = ['strace', '-f', '-qq', '-y', '-s', '0', '-e', 'trace=openat,pread64,read,rename,renameat,renameat2', '-o', trace, '--']
        clone(binary, out/'good', pack(entries), names)
        print('PASS received-control complete object names, pack, refs and HEAD', flush=True)
        for tag, payload, error in broken(entries):
            clone(binary, out/tag, payload, names, prefix if args.count else (), error)
            print('PASS received-' + tag, error.decode(), 'unchanged', flush=True)
            if args.count and counts(trace)['published']:
                errors.append('published-' + tag)
        for tag, error in [('unreached', None), ('resolved', None), ('resolved-missing', b'not_found'),
                           ('reached', b'Unsupported(fsck malformed tree diagnostics)'), ('type', b'invalid')]:
            entries, names = fixture(2, tree_case=tag)
            clone(binary, out/tag, pack(entries), names, prefix if args.count else (), error)
            if args.count and error and counts(trace)['published']:
                errors.append('published-' + tag)
            print('PASS received-tree-' + tag, 'refused' if error else 'intact', flush=True)
        # The first 64 KiB of whole blobs can be retained as potential bases.
        # The next byte must mean one reconstruction, never a refused clone.
        for size in (65535, 65536, 65537):
            entries, names = fixture(1, size)
            profile = out/'profile'
            flags = ['valgrind', '-q', '--tool=callgrind', '--compress-strings=no',
                     f'--callgrind-out-file={profile}', '--'] if args.count else ()
            clone(binary, out/f'base-{size}', pack(entries), names, flags)
            print(f'PASS received-base-{size} intact', flush=True)
            if args.count:
                used = inflations(profile)
                wanted = len(entries) + int(size > 65536)
                ok = used == wanted
                print('PASS' if ok else 'FAIL', f'received-base-work-{size} observed={used} expected={wanted}', flush=True)
                if not ok:
                    errors.append(f'base-{size}')
        # A large blob with no dependants is not read again. A base over
        # budget is reconstructed once for all its children in this walk.
        # Five 16 KiB bases exercise cumulative occupancy, not a size filter.
        for tag, size, count, deltas, extra in [('plain', 65537, 32, False, 0),
                                                  ('base', 65537, 32, True, 32),
                                                  ('filled', 16384, 5, True, 1)]:
            entries, names = fixture(1, size, many=count, deltas=deltas)
            profile = out/'profile'
            flags = ['valgrind', '-q', '--tool=callgrind', '--compress-strings=no',
                     f'--callgrind-out-file={profile}', '--'] if args.count else ()
            clone(binary, out/f'many-{tag}', pack(entries), names, flags)
            print(f'PASS received-many-{tag} intact', flush=True)
            if args.count:
                used = inflations(profile)
                wanted = len(entries) + extra
                ok = used == wanted
                print('PASS' if ok else 'FAIL', f'received-many-work-{tag} observed={used} objects={len(entries)} extra={used-len(entries)}', flush=True)
                if not ok:
                    errors.append(f'many-{tag}')
        if args.count:
            for n in (128, 2048):
                entries, names = fixture(n)
                payload = pack(entries)
                clone(binary, out/f'trace-{n}', payload, names, prefix)
                work = counts(trace)
                assert work['published'] == 3 and work['pack_opens'] and work['reads'], work
                profile = out/'profile'
                clone(binary, out/f'count-{n}', payload, names, ['valgrind', '-q', '--tool=callgrind',
                      '--compress-strings=no', f'--callgrind-out-file={profile}', '--'])
                work['inflations'] = inflations(profile)
                # One exclusive create. Negotiation may check the advertised tip twice.
                # Allow index checksum, offset and paired validation windows, plus
                # bounded metadata. The budget scales with bytes, not object count.
                budget = dict(pack_opens=1, loose_probes=2, inflations=len(entries),
                              reads=16 + (len(payload)+65535)//65536 + 5*((1072+28*len(entries)+65535)//65536))
                for key, limit in budget.items():
                    actual = work[key]
                    ok = actual == limit if key == 'inflations' else actual <= limit
                    row = f'received-{key}-{n}'
                    print('PASS' if ok else 'FAIL', row, f'observed={actual} budget={limit} objects={len(entries)} bytes={len(payload)}', flush=True)
                    if not ok:
                        errors.append(row)
                if args.release:
                    # A commit's stream is some 150 bytes. Read bit by bit it
                    # took 99,000 instructions; most of what is left builds
                    # the code tables its header describes.
                    each = inflate_edges(profile)[1] // len(entries)
                    ok = each <= 50000
                    row = f'received-inflate-instructions-{n}'
                    print('PASS' if ok else 'FAIL', row, f'observed={each} budget=50000 objects={len(entries)}', flush=True)
                    if not ok:
                        errors.append(row)
        if args.memory:
            each, peaks = peak_growth(binary, out)
            ok = each <= 420
            print('PASS' if ok else 'FAIL', f'received-memory-an-object observed={each} budget=420 peaks={peaks[0]},{peaks[1]}', flush=True)
            if not ok:
                errors.append('memory')
    for name in errors:
        if name.startswith('published-'):
            print('FAIL received-' + name, 'published before closure')
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
