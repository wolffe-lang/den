#!/usr/bin/env python3
"""A server that closes a kept-alive connection between two requests.

A server may close an idle connection at any time. When a request goes out on
a connection that has carried an answer before, and not one byte of its answer
comes, den connects once more and asks again, as Git does. The server is the
gateway of tools/http-git-test.py, which keeps its connections here; each cue
says when it closes one. The number of connections and of requests is counted
for den and the pinned Git.

As Git, and as many connections and requests as Git:
  http-reconnect-<plain|tls>-first     closed after the advertisement
  http-reconnect-<plain|tls>-second    closed after the ref listing
  http-reconnect-plain-asked           closed after the fetch request was read
  http-reconnect-plain-reset           the same, by a reset
  http-reconnect-plain-kept            never closed: one connection

Ended with a named failure, no destination left:
  http-reconnect-plain-twice           the new connection is closed too: two
                                       connections, never a third
  http-reconnect-plain-new             the first connection is closed before
                                       any answer: one connection
  http-reconnect-plain-byte            closed after the first byte of the
                                       answer: one connection
  http-reconnect-tls-byte              closed after the first byte of the TLS
                                       record that brings it: one connection

  http-reconnect-push                  a push whose connection is closed after
                                       the push request was read: the request
                                       arrives once, the push fails and the
                                       remote's branch stays

The TLS rows run the pinned OpenSSL's s_server behind a relay that counts
records and closes. Loopback only. Run through tools/env with the pinned Git.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import struct
import subprocess
import threading

R = Path(__file__).resolve().parent.parent
http_git = runpy.run_path(str(R / 'tools/http-git-test.py'), run_name='http_git')
Server, Reader, Stopped = http_git['Server'], http_git['Reader'], http_git['Stopped']
OPENSSL_PINS, GIT_SHA256 = http_git['OPENSSL_PINS'], http_git['GIT_SHA256']
OPENSSL = next(iter(OPENSSL_PINS))
SAME = ('plain-first', 'plain-second', 'plain-asked', 'plain-reset', 'plain-kept', 'tls-first', 'tls-second')
# Row, what den says last, the connections it may make.
ENDED = (('plain-twice', 2), ('plain-new', 1), ('plain-byte', 1), ('tls-byte', 1))
CLOSED = 'den: wire: truncated'


def named(body, method, target):
    if method == 'GET':
        return 'info'
    if target.endswith('receive-pack'):
        return 'push'
    return 'refs' if b'command=ls-refs' in body else 'fetch'


class Keeping(Server):
    """The gateway with kept connections, closed by cue. asked names every
    request that arrived, in order."""

    def __init__(self, root, git, env, mode, pki, cue):
        self.cue, self.asked, self.connections, self.done = cue, [], 0, False
        super().__init__(root, git, env, mode, pki, '', lambda data: None)

    def kept(self, request):
        return self.response(request).replace(b'\r\nConnection: close\r\n', b'\r\n', 1)

    def answer(self, peer, request):
        """False when the connection is to be closed."""
        method, target, _, body = request
        name, cue = named(body, method, target), self.cue
        self.asked.append(name)
        if cue == 'new':
            return False
        if cue in ('asked', 'reset', 'push', 'byte') and name in ('fetch', 'push') and not self.done:
            self.done = True
            if cue == 'reset':
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            if cue == 'byte':
                peer.sendall(b'H')
            return False
        if cue == 'twice' and name == 'fetch':
            return False
        peer.sendall(self.kept(request))
        return not (cue == 'first' and name == 'info' or cue == 'second' and name == 'refs')

    def plain_loop(self):
        while not self.stop.is_set():
            try:
                peer, _ = self.listener.accept()
            except OSError:
                continue
            self.connections += 1
            with peer:
                reader = Reader(peer, self.stop)
                try:
                    while self.answer(peer, self.request(reader)):
                        pass
                except (EOFError, OSError, Stopped):
                    pass
                except Exception as exc:
                    self.errors.append(type(exc).__name__ + ': ' + str(exc))
                finally:
                    reader.close()

    def tls_loop(self):
        reader = Reader(self.process.stdout, self.stop)
        try:
            while not self.stop.is_set():
                request = self.request(reader)
                self.asked.append(named(request[3], request[0], request[1]))
                self.process.stdin.write(self.kept(request))
                self.process.stdin.flush()
        except (EOFError, Stopped):
            pass
        except Exception as exc:
            if not self.stop.is_set():
                self.errors.append(type(exc).__name__ + ': ' + str(exc))
        finally:
            reader.close()


class Relay:
    """TCP in front of the TLS terminator. It closes the first connection as
    the client's next request arrives, before the terminator sees it: a client
    that waits for its answer has nothing else to say, so a client's data after
    the server's is its next request."""

    def __init__(self, port, cue):
        self.target, self.cue = port, cue
        self.stop = threading.Event()
        self.connections, self.errors = 0, []
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.listener.settimeout(0.2)
        self.url = 'https://localhost:%d/remote.git' % self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.loop, name='http-reconnect-relay')
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            try:
                peer, _ = self.listener.accept()
            except socket.timeout:
                continue
            self.connections += 1
            with peer, socket.create_connection(('127.0.0.1', self.target)) as server:
                try:
                    self.serve(peer, server, self.connections == 1)
                except OSError:
                    pass

    def serve(self, peer, server, first):
        # The client's turns: its hello, its Finished with the advertisement's
        # request, the listing's request, the fetch request.
        limit = {'first': 3, 'second': 4, 'byte': 4}[self.cue] if first else 0
        turns, last = 0, None
        peer.settimeout(0.02)
        server.settimeout(0.02)
        while not self.stop.is_set():
            for source, sink in ((peer, server), (server, peer)):
                try:
                    data = source.recv(65536)
                except socket.timeout:
                    continue
                if not data:
                    return
                if source is peer and last is not peer:
                    turns += 1
                last = source
                if limit and turns == limit:
                    if self.cue == 'byte':
                        peer.sendall(b'\x17')  # The first byte of an application record.
                        peer.shutdown(socket.SHUT_WR)
                        while not self.stop.is_set():  # Unread bytes would turn the close into a reset.
                            try:
                                if not peer.recv(65536):
                                    return
                            except socket.timeout:
                                pass
                    return
                sink.sendall(data)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=5)
        self.listener.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    args = parser.parse_args()
    git = str(Path(os.environ['DEN_GIT']).resolve())
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    for path, digest in OPENSSL_PINS.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest, 'pinned TLS oracle digest'
    den = R / 'target' / args.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL http-reconnect-input: build target/' + args.tier + '/den first')
    out, pki = (R / 'target' / kind / ('http-reconnect-' + args.tier) for kind in ('runs', 'pki'))
    for path in (out, pki):
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True)
    env = dict(os.environ)

    def run(*argv, cwd=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, timeout=120)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode()

    srv = out / 'srv'
    work = srv / 'work'
    run(git, 'init', '-q', '-b', 'main', work)
    for name in ('one', 'two'):
        (work / name).write_text(name + '\n')
        run(git, 'add', name, cwd=work)
        run(git, '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', 'commit', '-q', '-m', name, cwd=work)
    remote = srv / 'remote.git'
    run(git, 'clone', '-q', '--bare', work, remote)
    run(git, 'config', 'http.receivepack', 'true', cwd=remote)
    tip = run(git, 'rev-parse', 'main', cwd=remote)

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
    env.update(GIT_SSL_CAINFO=str(pki / 'ca.pem'), DEN_TLS_ROOTS=str(pki / 'ca.der'), DEN_STALL_SECONDS='10')

    def against(row, tool, argv, cwd):
        """One command against a fresh server; argv is made from its URL."""
        transport, _, cue = row.partition('-') if row != 'push' else ('plain', '', 'push')
        server = Keeping(srv, git, env, transport, pki, cue)
        relay = Relay(server.port, cue) if transport == 'tls' else None
        try:
            q = subprocess.run([str(a) for a in [tool, *argv(relay.url if relay else server.url)]], cwd=cwd, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        finally:
            if relay:
                relay.close()
            server.close()
        assert not server.errors, (row, server.errors)
        return dict(exit=q.returncode, stdout=q.stdout.decode(), stderr=q.stderr.decode(errors='replace'),
                    connections=(relay or server).connections, asked=server.asked)

    def cloned(row, name, tool):
        where = out / (row + '-' + name)
        where.mkdir()
        got = against(row, tool, lambda url: ['clone', '-q', url, 'dest'], where)
        dest = where / 'dest'
        got['left'] = dest.exists()
        got['state'] = '' if got['exit'] else run(
            git, 'for-each-ref', '--format=%(refname) %(objectname)', cwd=dest) + run(
            git, 'fsck', '--full', cwd=dest) + run(git, 'status', '--porcelain', cwd=dest)
        return got

    failures = []

    def verdict(row, problems, evidence):
        print(('PASS ' if not problems else 'FAIL ') + 'http-reconnect-' + row +
              ('' if not problems else ' ' + '; '.join(problems)) + ' ' + json.dumps(evidence, sort_keys=True), flush=True)
        if problems:
            failures.append(row)

    def shown(got):
        return {key: got[key] for key in ('exit', 'connections', 'asked')}

    for row in SAME:
        g, d = cloned(row, 'git', git), cloned(row, 'den', den)
        problems = ['%s: git %r, den %r' % (key, g[key], d[key])
                    for key in ('exit', 'stdout', 'stderr', 'state', 'connections', 'asked') if g[key] != d[key]]
        if d['exit']:
            problems.append('den did not clone')
        if (d['connections'] == 1) != (row == 'plain-kept'):
            problems.append('%d connections: the row did not do what it says' % d['connections'])
        verdict(row, problems, dict(git=shown(g), den=shown(d)))
    for row, connections in ENDED:
        g, d = cloned(row, 'git', git), cloned(row, 'den', den)
        problems = []
        if d['exit'] != 2 or d['stderr'].strip() != CLOSED or d['stdout']:
            problems.append('exit %d, %r, not 2, %r' % (d['exit'], d['stderr'], CLOSED))
        if d['connections'] != connections:
            problems.append('%d connections, not %d' % (d['connections'], connections))
        if d['left']:
            problems.append('the destination was left behind')
        verdict(row, problems, dict(git=shown(g), den=shown(d)))

    # The pushed branch is new, so a push that arrived would show.
    seen = {}
    for name, tool in (('git', git), ('den', den)):
        where = out / ('push-' + name)
        run(git, 'clone', '-q', remote, where)
        (where / 'three').write_text('three\n')
        run(git, 'add', 'three', cwd=where)
        run(git, '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', 'commit', '-q', '-m', 'three', cwd=where)
        seen[name] = against('push', tool, lambda url: ['push', url, 'HEAD:refs/heads/' + name], where)
        seen[name]['arrived'] = run(git, 'for-each-ref', '--format=%(refname)', 'refs/heads/' + name, cwd=remote).strip()
    d = seen['den']
    problems = []
    if d['asked'].count('push') != 1:
        problems.append('the push arrived %d times' % d['asked'].count('push'))
    if d['exit'] == 0:
        problems.append('den says that it pushed')
    if d['arrived'] or run(git, 'rev-parse', 'main', cwd=remote) != tip:
        problems.append('the remote changed')
    verdict('push', problems, {name: shown(got) for name, got in seen.items()})
    shutil.rmtree(pki)
    if failures:
        raise SystemExit('FAIL http-reconnect: ' + ', '.join(failures))
    print('http-reconnect: %s %d rows; zero skips' % (args.tier, len(SAME) + len(ENDED) + 1), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit('FAIL http-reconnect-harness: ' + str(exc))
