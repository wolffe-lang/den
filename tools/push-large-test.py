#!/usr/bin/env python3
"""A large push over HTTP and TLS leaves from the finished pack file (den#516).

den reads the pack as it sends it, so its size has no bound and does not show in
the memory of the push. Before a push of more than 1 MiB it sends an empty one,
as Git does: a server that wants credentials asks for them then, and a kept
connection that the server closed while the pack was made is replaced then. The
push itself is sent once.

Beside the pinned Git, over plain HTTP and TLS, on the release tier (or named by
--only: unoptimised, den takes minutes to make a pack of this size, and nothing
that these rows look at depends on the tier):
  push-large-<plain|tls>-over    a pack of more than 140,000,000 bytes: the same
                                 requests, the remote's ref moved, fsck clean, and
                                 den's peak memory above its own for the same push
                                 over file:// by less than a quarter of the pack
Beside Git, over plain HTTP:
  push-large-asked-large         401 to the first POST, a pack of 3 MB: the empty
                                 push is refused, and the pack is sent once
  push-large-asked-small         401 to the first POST, a small pack: sent again
  push-large-idle                the connection is closed after the ref listing:
                                 the empty push goes out on a new one
Ended with a named failure, no ref moved, the push sent once:
  push-large-refused             413 and a closed connection after 1 MiB of 3 MB
  push-large-stuck               413 after 1 MiB of 32 MB, and the server reads no
                                 more: den's write waits DEN_STALL_SECONDS and
                                 fails, and the answer that is there is named
  push-large-cut                 the connection is closed after 1 MiB, no answer

Loopback only. Run through tools/env with the pinned Git.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import random
import runpy
import shutil
import socket
import ssl
import subprocess
import threading

R = Path(__file__).resolve().parent.parent
http_git = runpy.run_path(str(R / 'tools/http-git-test.py'), run_name='http_git')
OPENSSL_PINS, GIT_SHA256 = http_git['OPENSSL_PINS'], http_git['GIT_SHA256']
OPENSSL = next(iter(OPENSSL_PINS))
MIB = 1 << 20
# The large pack, in files of 8,000,000 bytes. A push that held it would peak
# higher by all of it; one push to the next, the same peak differs by some MiB.
FILES, FILE = 18, 8000000
TOKEN = 'fixture-token'
# A fresh, small parent for each measured run: a child's peak memory starts at
# its parent's.
LAUNCH = '''
import json, os, sys
pid = os.fork()
if pid == 0:
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    os.execvp(sys.argv[2], sys.argv[2:])
_, status, use = os.wait4(pid, 0)
peak = use.ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
open(sys.argv[1], 'w').write(json.dumps([os.waitstatus_to_exitcode(status), peak]))
'''


class Gateway(threading.Thread):
    """git-http-backend behind kept connections, a thread for each: a client may
    open a second one and leave the first idle. Bodies go through a file, so one
    of any size fits. asked names each request and what became of it."""

    def __init__(self, git, env, root, cue, context):
        super().__init__(daemon=True)
        self.git, self.env, self.root, self.cue, self.context = git, env, root, cue, context
        self.asked, self.connections, self.errors, self.done = [], 0, [], False
        self.stop = threading.Event()
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.start()

    def run(self):
        peers = []
        while not self.stop.is_set():
            try:
                peer, _ = self.listener.accept()
            except TimeoutError:
                continue
            self.connections += 1
            peers.append(threading.Thread(target=self.connection, args=(peer, self.connections), daemon=True))
            peers[-1].start()
        self.listener.close()
        for thread in peers:
            thread.join(timeout=120)
            if thread.is_alive():
                self.errors.append('a connection did not end')

    def connection(self, peer, number):
        peer.settimeout(900)  # den makes its pack while the connection is idle
        try:
            if self.context:
                peer = self.context.wrap_socket(peer, server_side=True)
            with peer, peer.makefile('rb', buffering=MIB) as stream:
                while self.serve(peer, stream, self.root / ('body%d' % number)):
                    pass
        except ConnectionError:
            pass
        except Exception as exc:
            self.errors.append(type(exc).__name__ + ': ' + str(exc))
        finally:
            peer.close()

    def close(self):
        self.stop.set()
        self.join(timeout=130)
        assert not self.is_alive(), 'the gateway did not stop'

    def body(self, headers, stream, out, limit):
        """The body into out, at most limit bytes of it; whether it is whole."""
        chunked, count = headers.get('transfer-encoding') == 'chunked', 0
        left = 0 if chunked else int(headers.get('content-length', 0))
        while True:
            if chunked and left == 0:
                left = int(stream.readline(), 16)
                if left == 0:
                    stream.readline()
                    return count, True
            if left == 0:
                return count, True
            if count >= limit:
                return count, False
            data = stream.read(min(left, 65536))
            if not data:
                return count, False
            out.write(data)
            count, left = count + len(data), left - len(data)
            if chunked and left == 0:
                stream.readline()

    def serve(self, peer, stream, stored):
        """One request, its body kept in stored; False when the connection ends."""
        line = stream.readline().decode().split()
        if not line:
            return False
        headers = {}
        while True:
            field = stream.readline().decode().strip()
            if not field:
                break
            name, _, value = field.partition(':')
            headers[name.lower()] = value.strip()
        method, (path, _, query) = line[0], line[1].partition('?')
        if headers.get('expect'):
            peer.sendall(b'HTTP/1.1 100 Continue\r\n\r\n')
        early = self.cue in ('refused', 'stuck', 'cut')
        with open(stored, 'wb') as out:
            count, whole = self.body(headers, stream, out, MIB if early else 1 << 62)
        name = 'info' if method == 'GET' else 'probe' if whole and count == 4 else 'push'
        if not whole:
            self.asked.append(name + ' stopped')
            if self.cue in ('refused', 'stuck'):
                peer.sendall(b'HTTP/1.1 413 Payload Too Large\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                # What is still on its way is read, or a reset would take the answer with it.
                if self.cue == 'stuck':
                    self.stop.wait(60)
                    return False
                peer.shutdown(socket.SHUT_WR)
                while stream.read(65536):
                    pass
            return False
        if self.cue.startswith('asked') and method == 'POST':
            want = 'Basic ' + base64.b64encode(b'x-access-token:' + TOKEN.encode()).decode()
            if headers.get('authorization') != want:
                self.asked.append(name + ' 401')
                peer.sendall(b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic realm="fixture"\r\n'
                             b'Content-Length: 0\r\n\r\n')
                return True
        self.asked.append(name)
        env = dict(self.env, GIT_PROJECT_ROOT=str(self.root), GIT_HTTP_EXPORT_ALL='1', REQUEST_METHOD=method,
                   PATH_INFO=path, QUERY_STRING=query, CONTENT_TYPE=headers.get('content-type', ''),
                   CONTENT_LENGTH=str(count), REMOTE_ADDR='127.0.0.1', REMOTE_USER='fixture')
        with open(stored, 'rb') as body:
            reply = subprocess.run([self.git, 'http-backend'], env=env, stdin=body, capture_output=True, timeout=600)
        head, _, content = reply.stdout.partition(b'\r\n\r\n')
        fields = [f for f in head.split(b'\r\n') if not f.lower().startswith((b'status:', b'content-length:'))]
        assert reply.returncode == 0 and b'status:' not in head.lower(), reply.stderr[-300:]
        peer.sendall(b'HTTP/1.1 200 OK\r\n' + b'\r\n'.join(fields) + b'\r\nContent-Length: %d\r\n\r\n' % len(content) + content)
        if self.cue == 'idle' and not self.done:
            self.done = True
            return False
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--only', default='', help='comma-separated row names without their prefix')
    args = parser.parse_args()
    git = str(Path(os.environ['DEN_GIT']).resolve())
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    for path, digest in OPENSSL_PINS.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest, 'pinned TLS oracle digest'
    den = str(R / 'target' / args.tier / 'den')
    if not Path(den).is_file():
        raise SystemExit('FAIL push-large-input: build target/' + args.tier + '/den first')
    out, pki = (R / 'target' / kind / ('push-large-' + args.tier) for kind in ('runs', 'pki'))
    for path in (out, pki):
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True)
    env = dict(os.environ, TMPDIR=str(out))
    only = set(filter(None, args.only.split(',')))

    def run(*argv, cwd=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, timeout=300)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode().strip()

    openssl = lambda *argv: run(OPENSSL, *argv)
    openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '2',
            '-subj', '/CN=Large push fixture root', '-addext', 'basicConstraints=critical,CA:TRUE',
            '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-keyout', pki / 'ca.key', '-out', pki / 'ca.pem')
    openssl('x509', '-in', pki / 'ca.pem', '-outform', 'DER', '-out', pki / 'ca.der')
    (pki / 'leaf.cnf').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n'
                                  'extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n')
    openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
            '-keyout', pki / 'leaf.key', '-out', pki / 'leaf.csr')
    openssl('x509', '-req', '-in', pki / 'leaf.csr', '-CA', pki / 'ca.pem', '-CAkey', pki / 'ca.key',
            '-CAcreateserial', '-days', '1', '-sha256', '-extfile', pki / 'leaf.cnf', '-out', pki / 'leaf.pem')
    env.update(GIT_SSL_CAINFO=str(pki / 'ca.pem'), DEN_TLS_ROOTS=str(pki / 'ca.der'), DEN_HTTP_TOKEN=TOKEN)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(pki / 'leaf.pem', pki / 'leaf.key')

    # small: a line; large: 3 MB; more: 32 MB, past what sockets hold; over: more than
    # 140,000,000 bytes. None compresses.
    work, root, r = out / 'work', out / 'srv', random.Random(516)
    run(git, 'init', '-q', '-b', 'small', work)
    for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false'), ('core.compression', '0')):
        run(git, 'config', key, value, cwd=work)

    def commit(name, count, size):
        for n in range(count):
            (work / ('%s%d' % (name, n))).write_bytes(r.randbytes(size))
        run(git, 'add', '.', cwd=work)
        run(git, 'commit', '-q', '-m', name, cwd=work)

    commit('small', 1, 40)
    run(git, 'checkout', '-q', '-b', 'large', cwd=work)
    commit('large', 1, 3000000)
    run(git, 'checkout', '-q', '-b', 'more', 'small', cwd=work)
    commit('more', 4, 8000000)
    run(git, 'checkout', '-q', '-b', 'over', 'small', cwd=work)
    commit('over', FILES, FILE)

    def push(tool, way, branch, cue=''):
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir()
        remote = root / 'remote.git'
        run(git, 'init', '-q', '--bare', '-b', 'main', remote)
        for key, value in (('http.receivepack', 'true'), ('gc.auto', '0'), ('receive.autogc', 'false')):
            run(git, 'config', key, value, cwd=remote)
        gateway = None if way == 'file' else Gateway(git, env, root, cue, context if way == 'tls' else None)
        url = remote.as_uri() if way == 'file' else '%s:%d/remote.git' % (
            'https://localhost' if way == 'tls' else 'http://127.0.0.1', gateway.port)
        argv = [den, 'push'] if tool == 'den' else [
            git, '-c', 'credential.helper=!f() { echo username=x-access-token; echo password=%s; }; f' % TOKEN, 'push']
        try:
            q = subprocess.run(['python3', '-I', '-c', LAUNCH, str(root / 'peak'), *argv, url, branch + ':refs/heads/new'],
                               cwd=work, env=dict(env, DEN_STALL_SECONDS='3') if cue == 'stuck' else env, stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
            assert q.returncode == 0, q.stderr
            code, peak = json.loads((root / 'peak').read_text())
        finally:
            if gateway:
                gateway.close()
        assert not gateway or not gateway.errors, gateway.errors
        there = run(git, 'for-each-ref', '--format=%(refname) %(objectname)', cwd=remote)
        if there:
            run(git, 'fsck', '--full', cwd=remote)
        return dict(exit=code, peak=peak, stderr=q.stderr.decode(errors='replace')[-300:], refs=there,
                    asked=gateway.asked if gateway else [], connections=gateway.connections if gateway else 0)

    failures, ran = [], 0

    def verdict(row, problems, g, d):
        nonlocal ran
        ran += 1
        shown = {name: {k: got[k] for k in ('exit', 'peak', 'asked', 'connections')} for name, got in (('git', g), ('den', d))}
        shown['den']['stderr'] = d['stderr'][-160:]
        if row.endswith('-over'):
            shown['den']['peak_over_file'] = f['peak']
        print(('FAIL ' if problems else 'PASS ') + 'push-large-' + row + (' ' + '; '.join(problems) if problems else '') +
              ' ' + json.dumps(shown, sort_keys=True), flush=True)
        if problems:
            failures.append(row)

    wanted = lambda row: not only or row in only
    f = None
    for way in ('plain', 'tls'):
        if way + '-over' in only or not only and args.tier == 'release':
            f = f or push('den', 'file', 'over')
            g, d = push('git', way, 'over'), push('den', way, 'over')
            problems = ['%s: git %r, den %r' % (k, g[k], d[k]) for k in ('exit', 'refs', 'asked') if g[k] != d[k]]
            if g['exit'] or f['exit']:
                problems.append('Git exit %d, den over file:// exit %d' % (g['exit'], f['exit']))
            if d['peak'] > f['peak'] + FILES * FILE // 4:
                problems.append('a peak of %d MiB, over file:// %d' % (d['peak'] // MIB, f['peak'] // MIB))
            verdict(way + '-over', problems, g, d)
    for row, branch in (('asked-large', 'large'), ('asked-small', 'small'), ('idle', 'large')):
        if wanted(row):
            g, d = push('git', 'plain', branch, row), push('den', 'plain', branch, row)
            problems = ['%s: git %r, den %r' % (k, g[k], d[k]) for k in ('exit', 'refs', 'asked') if g[k] != d[k]]
            if d['exit'] or g['exit']:
                problems.append('Git exit %d, den exit %d: %r' % (g['exit'], d['exit'], d['stderr']))
            verdict(row, problems, g, d)
    for row, branch, name in (('refused', 'large', 'HTTP status 413'), ('stuck', 'more', 'HTTP status 413'),
                              ('cut', 'large', 'den: wire: ')):
        if wanted(row):
            g, d = push('git', 'plain', branch, row), push('den', 'plain', branch, row)
            problems = [] if d['exit'] and name in d['stderr'] else ['exit %d, %r, not %r' % (d['exit'], d['stderr'], name)]
            if d['refs'] or [a for a in d['asked'] if a.startswith('push')] != ['push stopped']:
                problems.append('refs %r, requests %r' % (d['refs'], d['asked']))
            verdict(row, problems, g, d)
    shutil.rmtree(pki)
    shutil.rmtree(work)
    shutil.rmtree(root)
    if failures:
        raise SystemExit('FAIL push-large: %d of %d rows: %s' % (len(failures), ran, ', '.join(failures)))
    print('push-large: %s %d rows; zero skips%s' % (
        args.tier, ran, '' if only or args.tier == 'release' else '; the two of 144 MB run on the release tier'))


if __name__ == '__main__':
    main()
