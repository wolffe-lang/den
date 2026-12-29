#!/usr/bin/env python3
"""A remote that sends an answer a byte at a time: den ends, unless the bytes are the pack's.

A read's own deadline starts again with every byte, so den once waited for
ever on a remote that sent a header or a progress packet one byte a second.
Now each unit of an answer that says nothing until it is whole must be whole
within DEN_STALL_SECONDS of its first byte. The server is the gateway of
tools/http-git-test.py; each cue slows one unit to a byte every GAP seconds:

  advertisement   a packet of the capability advertisement
  refs            a packet of the ref listing
  head            the fetch answer's header block
  packfile-line   the packet that opens the packfile section
  progress        one progress packet, half the pack sent
  chunk-line      the size line of an HTTP chunk, half the pack sent
  last-chunk      the size line of the chunk that ends the answer
  trailer         the trailer after it
  handshake       the server's part of the TLS handshake (a relay before the
                  pinned OpenSSL's s_server slows its bytes)
  empty-records   the remote sends half the pack, then only TLS records that
                  carry nothing (the relay adds ChangeCipherSpec records)

http-progress-<cue> wants exit 128 within BOUND and BOUND + SLACK seconds, the
named line last and no destination left. http-progress-default runs the
progress cue with DEN_STALL_SECONDS unset, for the real 30 seconds.

What must still work, each longer in all than the bound, den's clone the same
as the pinned Git's:

  http-progress-pack-drip   a pack packet that takes 4 x BOUND, a few bytes
                            at a time
  http-progress-pack-tiny   pack packets of one byte for as long
  http-progress-slow-units  a pause inside every packet of the advertisement
                            and the ref listing, none of them slow in itself

A run still going at STOP seconds is stopped by the row (its own child only)
and fails. Loopback only. Run through tools/env with the pinned Git.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import socket
import subprocess
import threading
import time

R = Path(__file__).resolve().parent.parent
BOUND = 5
SLACK = 10
STOP = 40
GAP = 1.0
http_git = runpy.run_path(str(R / 'tools/http-git-test.py'), run_name='http_git')
Server, Reader, Stopped = http_git['Server'], http_git['Reader'], http_git['Stopped']
OPENSSL_PINS, GIT_SHA256 = http_git['OPENSSL_PINS'], http_git['GIT_SHA256']
OPENSSL = next(iter(OPENSSL_PINS))
PLAIN = ('advertisement', 'refs', 'head', 'packfile-line', 'progress', 'chunk-line', 'last-chunk', 'trailer')
TLS = ('handshake', 'empty-records')
SLOW = ('pack-drip', 'pack-tiny', 'slow-units')
PART = 'fatal: the remote sent part of its answer and not the rest within DEN_STALL_SECONDS'
PART_30 = 'fatal: the remote sent part of its answer and not the rest for 30 seconds'
NOTHING = 'fatal: the remote sent nothing for DEN_STALL_SECONDS seconds'


def packets(content):
    """The pkt-lines of content, each with its length."""
    found, at = [], 0
    while at < len(content):
        size = max(4, int(content[at:at + 4], 16))
        found.append(content[at:at + size])
        at += size
    return found


def packet(data):
    return b'%04x' % (len(data) + 4) + data


class Slow(Server):
    """The gateway, with one unit of its answers slowed by cue."""

    def __init__(self, root, git, env, mode, pki, cue):
        self.cue = cue
        self.dripped = 0
        super().__init__(root, git, env, mode, pki, '', lambda data: None)

    def drip(self, send, data, gap=GAP, size=1):
        for at in range(0, len(data), size):
            if self.stop.wait(gap):
                raise Stopped()
            send(data[at:at + size])
            self.dripped += 1

    def play(self, send, request):
        method, _, _, body = request
        head, _, content = self.response(request).partition(b'\r\n\r\n')
        head += b'\r\n\r\n'
        cue = self.cue
        if method == 'GET' or b'command=ls-refs' in body:
            slowed = 'advertisement' if method == 'GET' else 'refs'
            send(head)
            if cue == slowed:
                self.drip(send, content)
            elif cue == 'slow-units':
                cuts, at = [0], 0
                for one in packets(content):
                    cuts.append(at + len(one) // 2)
                    at += len(one)
                for start, end in zip(cuts, cuts[1:] + [at]):  # A piece ends one packet and starts the next.
                    self.drip(send, content[start:end], 2 * BOUND / 5, end - start)
            else:
                send(content)
            return
        self.fetch(send, head, packets(content))

    def fetch(self, send, head, lines):
        cue = self.cue
        lengths = [line for line in head.split(b'\r\n') if not line.lower().startswith(b'content-length:')]
        head = b'\r\n'.join(lengths[:-2]) + b'\r\nTransfer-Encoding: chunked\r\n'

        def chunk(data):
            send(b'%x\r\n' % len(data) + data + b'\r\n')
        if cue == 'head':
            self.drip(send, head + b'X-Pad: ' + b'a' * 1000)
        send(head + b'\r\n')
        if cue == 'packfile-line':
            send(b'%x\r\n' % len(lines[0]))
            self.drip(send, lines[0])
            send(b'\r\n')
        else:
            chunk(lines[0])
        half = next(at for at in range(1, len(lines))
                    if sum(map(len, lines[:at])) >= sum(map(len, lines)) // 2 and lines[at][4:5] == b'\x01')
        for line in lines[1:half]:
            chunk(line)
        if cue == 'empty-records':
            while not self.stop.wait(0.2):
                pass
            raise Stopped()
        if cue == 'progress':
            slow = packet(b'\x02' + b'Compressing objects ' * 50)
            send(b'%x\r\n' % len(slow) + slow[:4])  # Its length whole: only what follows is slow.
            self.drip(send, slow[4:])
        if cue == 'chunk-line':
            self.drip(send, b'5;pad=' + b'a' * 1000)
        rest = lines[half:]
        if cue == 'pack-drip':
            slow = rest.pop(0)
            send(b'%x\r\n' % len(slow))
            self.drip(send, slow, 4 * BOUND / 40, -(-len(slow) // 40))
            send(b'\r\n')
        if cue == 'pack-tiny':
            slow = rest.pop(0)
            for at in range(5, 5 + 4 * BOUND):
                self.drip(send, b'6\r\n' + packet(b'\x01' + slow[at:at + 1]) + b'\r\n', GAP, 20)
            chunk(packet(b'\x01' + slow[5 + 4 * BOUND:]))
        for line in rest:
            chunk(line)
        if cue == 'last-chunk':
            self.drip(send, b'0;pad=' + b'a' * 1000)
        if cue == 'trailer':
            send(b'0\r\n')
            self.drip(send, b'X-Pad: ' + b'a' * 1000)
        send(b'0\r\n\r\n')

    def plain_loop(self):
        while not self.stop.is_set():
            try:
                peer, _ = self.listener.accept()
            except OSError:
                continue
            with peer:
                reader = Reader(peer, self.stop)
                try:
                    self.play(peer.sendall, self.request(reader))
                except (EOFError, OSError, Stopped):
                    pass
                except Exception as exc:
                    self.errors.append(type(exc).__name__ + ': ' + str(exc))
                finally:
                    reader.close()

    def tls_loop(self):
        reader = Reader(self.process.stdout, self.stop)

        def send(data):
            self.process.stdin.write(data)
            self.process.stdin.flush()
        try:
            while not self.stop.is_set():
                self.play(send, self.request(reader))
        except Stopped:
            pass
        except Exception as exc:
            if not self.stop.is_set():
                self.errors.append(type(exc).__name__ + ': ' + str(exc))
        finally:
            reader.close()


class Relay:
    """TCP in front of the TLS terminator; it reads record headers and no more."""

    def __init__(self, port, cue):
        self.target, self.cue = port, cue
        self.stop = threading.Event()
        self.added = 0
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.listener.settimeout(0.2)
        self.url = 'https://localhost:%d/remote.git' % self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.loop, name='http-progress-relay')
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            try:
                peer, _ = self.listener.accept()
            except socket.timeout:
                continue
            with peer, socket.create_connection(('127.0.0.1', self.target)) as server:
                up = threading.Thread(target=self.up, args=(peer, server))
                up.start()
                try:
                    self.down(server, peer)
                except OSError:
                    pass
                for one in (peer, server):
                    try:
                        one.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                up.join()

    @staticmethod
    def up(peer, server):
        try:
            while data := peer.recv(65536):
                server.sendall(data)
            server.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def down(self, server, peer):
        server.settimeout(GAP)
        passed = 0
        while not self.stop.is_set():
            try:
                data = server.recv(65536)
            except socket.timeout:
                # Half the pack has passed and the server is quiet, between two records.
                if self.cue == 'empty-records' and passed > 1000000:
                    peer.sendall(b'\x14\x03\x03\x00\x01\x01')
                    self.added += 1
                continue
            if not data:
                return
            passed += len(data)
            if self.cue != 'handshake':
                peer.sendall(data)
                continue
            for at in range(len(data)):
                if self.stop.wait(GAP):
                    return
                peer.sendall(data[at:at + 1])
                self.added += 1

    def close(self):
        self.stop.set()
        self.thread.join(timeout=5)
        self.listener.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--only', default='', help='comma-separated row names without their prefix')
    args = parser.parse_args()
    git = str(Path(os.environ['DEN_GIT']).resolve())
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    for path, digest in OPENSSL_PINS.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest, 'pinned TLS oracle digest'
    den = R / 'target' / args.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL http-progress-input: build target/' + args.tier + '/den first')
    every = PLAIN + TLS + ('default',) + SLOW
    only = [name for name in args.only.split(',') if name] or list(every)
    assert set(only) <= set(every), 'rows'
    out, pki = R / 'target/runs' / ('http-progress-' + args.tier), R / 'target/pki' / ('http-progress-' + args.tier)
    for path in (out, pki):
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True)
    env = {key: value for key, value in os.environ.items() if key != 'DEN_STALL_SECONDS'}

    def run(*argv, cwd=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, timeout=120)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode()

    # The served repository: two commits, one of 2 MiB that does not compress.
    srv = out / 'srv'
    work = srv / 'work'
    run(git, 'init', '-q', '-b', 'main', work)
    for name, data in (('blob.bin', b''.join(hashlib.sha256(b'%d' % i).digest() for i in range(65536))),
                       ('two.txt', b'two\n')):
        (work / name).write_bytes(data)
        run(git, 'add', name, cwd=work)
        run(git, '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', 'commit', '-q', '-m', name, cwd=work)
    run(git, 'clone', '-q', '--bare', work, srv / 'remote.git')
    shutil.rmtree(work)

    # The fixture's own disposable certificates; the keys stay out of target/runs.
    openssl = lambda *argv: run(OPENSSL, *argv)
    openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '2',
            '-subj', '/CN=Smart HTTP fixture root', '-addext', 'basicConstraints=critical,CA:TRUE',
            '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-keyout', pki / 'ca.key', '-out', pki / 'ca.pem')
    openssl('x509', '-in', pki / 'ca.pem', '-outform', 'DER', '-out', pki / 'ca.der')
    (pki / 'leaf.cnf').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n'
                                  'extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n')
    openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
            '-keyout', pki / 'leaf.key', '-out', pki / 'leaf.csr')
    openssl('x509', '-req', '-in', pki / 'leaf.csr', '-CA', pki / 'ca.pem', '-CAkey', pki / 'ca.key',
            '-CAcreateserial', '-days', '1', '-sha256', '-extfile', pki / 'leaf.cnf', '-out', pki / 'leaf.pem')

    def clone(tool, url, where, bound):
        extra = dict(GIT_SSL_CAINFO=str(pki / 'ca.pem'), DEN_TLS_ROOTS=str(pki / 'ca.der'))
        if bound:
            extra['DEN_STALL_SECONDS'] = str(bound)
        where.mkdir()
        started = time.monotonic()
        with open(where / 'stderr', 'wb') as err:
            child = subprocess.Popen([str(tool), 'clone', '-q', url, 'dest'], cwd=where, env={**env, **extra},
                                     stdin=subprocess.DEVNULL, stdout=err, stderr=err)
            try:
                child.wait(timeout=STOP)
                stopped = False
            except subprocess.TimeoutExpired:
                stopped = True
                child.send_signal(signal.SIGKILL)  # This row's own child only.
                child.wait()
        dest = where / 'dest'
        state = ''
        if child.returncode == 0:
            state = run(git, 'for-each-ref', '--format=%(refname) %(objectname)', cwd=dest) + \
                run(git, 'fsck', '--full', cwd=dest) + run(git, 'status', '--porcelain', cwd=dest)
        return dict(exit=child.returncode, stopped=stopped, elapsed=round(time.monotonic() - started, 1),
                    left=dest.exists(), state=state,
                    last=((where / 'stderr').read_text(errors='replace').strip().splitlines() or [''])[-1])

    failures = []
    for name in only:
        cue = 'progress' if name == 'default' else name
        runs, dripped, errors = {}, 0, []
        for tool, exe in (('git', git), ('den', den)) if name in SLOW else (('den', den),):
            server = Slow(srv, git, env, 'tls' if cue in TLS else 'plain', pki, cue)
            relay = Relay(server.port, cue) if cue in TLS else None
            try:
                runs[tool] = clone(exe, relay.url if relay else server.url, out / (name + '-' + tool),
                                   0 if name == 'default' else BOUND)
            finally:
                if relay:
                    relay.close()
                server.close()
            dripped, errors = relay.added if relay else server.dripped, errors + server.errors
        got, problems = runs['den'], []
        if got['stopped']:
            problems.append('den was still waiting at %d s' % STOP)
        if dripped < 3:
            problems.append('the server slowed only %d times' % dripped)
        if errors:
            problems.append('server: ' + '; '.join(errors[:3]))
        if name in SLOW:
            for key in ('exit', 'state'):
                if runs['git'][key] != got[key]:
                    problems.append('%s: git %r, den %r' % (key, runs['git'][key], got[key]))
            if got['exit'] or got['elapsed'] <= BOUND:
                problems.append('exit %d after %.1f s, not 0 after more than %d s: %s' % (
                    got['exit'], got['elapsed'], BOUND, got['last']))
        else:
            low = 30 if name == 'default' else BOUND
            want = PART_30 if name == 'default' else NOTHING if name == 'empty-records' else PART
            if got['exit'] != 128:
                problems.append('exit %d, not 128' % got['exit'])
            if got['last'] != want:
                problems.append('last line %r, not %r' % (got['last'], want))
            if not low <= got['elapsed'] <= low + SLACK:
                problems.append('ended at %.1f s, outside %d-%d s' % (got['elapsed'], low, low + SLACK))
            if got['left']:
                problems.append('the destination was left behind')
        print(('PASS ' if not problems else 'FAIL ') + 'http-progress-' + name +
              ('' if not problems else ' ' + '; '.join(problems)) + ' ' +
              json.dumps(dict(exit=got['exit'], elapsed=got['elapsed'], slowed=dripped, last=got['last'])), flush=True)
        if problems:
            failures.append(name)
    shutil.rmtree(pki)
    if failures:
        raise SystemExit('FAIL http-progress: ' + ', '.join(failures))
    print('http-progress: %s %d rows; zero skips' % (args.tier, len(only)), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit('FAIL http-progress-harness: ' + str(exc))
