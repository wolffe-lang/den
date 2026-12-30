#!/usr/bin/env python3
"""A push sends what the remote lacks, and never less (den#522).

A remote names its refs before a push. What they reach is there already, so
the push leaves it out, as Git's does. Every row runs the pinned Git and den
from the same bytes and compares the exit status, the remote's refs and the
objects it received; `git fsck --full` must find nothing missing there. The
remote keeps each pack it is sent (receive.unpackLimit=1) and its pre-receive
hook writes down that pack's size and object names. Git runs with --no-thin:
den's packs hold their own delta bases.

Over file, ssh, http and https:
  push-missing-one-*       one commit on one the remote has
  push-missing-forced-*    a commit in place of the remote's
  push-missing-two-*       two refs in one push
  push-missing-tag-*       an annotated tag of a commit the remote has
  push-missing-same-*      a new branch at a commit the remote has: no object
  push-missing-lacking-*   the remote also has a branch that is not here
  push-missing-empty-*     a remote without refs: everything
  push-missing-delete-*    a branch deleted: no pack
  push-missing-offset-*    twelve versions of a file, to a server that offers
                           ofs-delta: deltas come, each by its base's offset
  push-missing-by-name-*   the same to one that does not offer it: deltas come,
                           each by its base's name, none by offset

Over file:
  push-missing-merge       a merge of a branch older than the remote's
  push-missing-revert      a file put back as it was before
  push-missing-borrowed    a remote whose objects are another repository's:
                           its .have lines count
  push-missing-shallow     a shallow remote: its refs do not say that their
                           history is there, so everything is sent
  push-missing-shallow-older  a commit from before its history: Git trusts the
                           refs there, sends too little and is refused; den's
                           push succeeds
  push-missing-no-parent   from a shallow clone
  push-missing-no-blob     a file the remote has is missing here
  push-missing-no-tree     the remote's newest tree is missing here: what it
                           shares with the new commit is sent again
  push-missing-graphs      24 generated histories with merges, several refs and
                           dates in no order

A fetch by the pinned Git from den, over file:
  push-missing-served      the same 24 histories, the other way: who fetches has three
                           branches and a commit of its own. All it lacks comes, and
                           at most a tenth more objects than from Git
  push-missing-served-hole a file of an old commit is missing at den's side, and the
                           client has it: the new commit is served all the same

Over http:
  push-missing-lie         the server names a commit that it does not have: the
                           push fails by name, is sent once, and no ref moves

Run through tools/env. Loopback only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import runpy
import shutil
import subprocess

R = Path(__file__).resolve().parent.parent
http_git = runpy.run_path(str(R / 'tools/http-git-test.py'), run_name='http_git')
Server, OPENSSL_PINS, GIT_SHA256 = http_git['Server'], http_git['OPENSSL_PINS'], http_git['GIT_SHA256']
OPENSSL = next(iter(OPENSSL_PINS))
SSH = runpy.run_path(str(R / 'tools/wire-gaps-test.py'), run_name='wire_gaps')['SSH_STANDIN']
TRANSPORTS = ('file', 'ssh', 'http', 'https')
HOOK = '''#!/bin/sh
cat > /dev/null
for pack in "$GIT_QUARANTINE_PATH"/pack/*.pack; do
    [ -f "$pack" ] || continue
    echo "pack $(wc -c < "$pack")"
    '%s' show-index < "${pack%%.pack}.idx"
done > received
'''


class Lying(Server):
    """The gateway, with one more ref in the advertisement of a push."""
    claimed = ''

    def response(self, request):
        reply = super().response(request)
        if request[0] == 'GET':
            line = (self.claimed + ' refs/heads/claimed\n').encode()
            head, _, body = reply.partition(b'\r\n\r\n')
            assert body.endswith(b'0000')
            body = body[:-4] + b'%04x' % (len(line) + 4) + line + b'0000'
            fields = [f for f in head.split(b'\r\n') if not f.lower().startswith(b'content-length')]
            reply = b'\r\n'.join(fields + [b'Content-Length: %d' % len(body)]) + b'\r\n\r\n' + body
        return reply


class Rows:
    def __init__(self, args):
        self.git = str(Path(os.environ['DEN_GIT']).resolve())
        assert hashlib.sha256(Path(self.git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
        for path, digest in OPENSSL_PINS.items():
            assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest, 'pinned TLS oracle digest'
        self.den = str(R / 'target' / args.tier / 'den')
        if not Path(self.den).is_file():
            raise SystemExit('FAIL push-missing-input: build target/' + args.tier + '/den first')
        self.only = set(filter(None, args.only.split(',')))
        self.out, self.pki = (R / 'target' / kind / ('push-missing-' + args.tier) for kind in ('runs', 'pki'))
        for path in (self.out, self.pki):
            if path.exists():
                shutil.rmtree(path)
            path.mkdir(parents=True)
        (self.out / 'bin').mkdir()
        (self.out / 'bin/ssh').write_text(SSH)
        (self.out / 'bin/ssh').chmod(0o755)
        self.env = dict(os.environ, GIT_SSH_VARIANT='ssh')
        self.env['PATH'] = str(self.out / 'bin') + os.pathsep + self.env['PATH']
        self.clock, self.failed, self.passed = 1700000000, [], 0
        self.certificates()

    def certificates(self):
        pki = self.pki
        openssl = lambda *argv: self.run(OPENSSL, *argv)
        openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '2',
                '-subj', '/CN=Push fixture root', '-addext', 'basicConstraints=critical,CA:TRUE',
                '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-keyout', pki / 'ca.key', '-out', pki / 'ca.pem')
        openssl('x509', '-in', pki / 'ca.pem', '-outform', 'DER', '-out', pki / 'ca.der')
        (pki / 'leaf.cnf').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n'
                                      'extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n')
        openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
                '-keyout', pki / 'leaf.key', '-out', pki / 'leaf.csr')
        openssl('x509', '-req', '-in', pki / 'leaf.csr', '-CA', pki / 'ca.pem', '-CAkey', pki / 'ca.key',
                '-CAcreateserial', '-days', '1', '-sha256', '-extfile', pki / 'leaf.cnf', '-out', pki / 'leaf.pem')
        self.env.update(GIT_SSL_CAINFO=str(pki / 'ca.pem'), DEN_TLS_ROOTS=str(pki / 'ca.der'))

    def run(self, *argv, cwd=None, data=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=self.env, input=data, capture_output=True, timeout=120)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode(errors='replace').strip()

    # -- fixtures -------------------------------------------------------
    def place(self, name):
        path = self.out / name
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir()
        return path

    def commit(self, work, message, **files):
        """One commit, a minute after the last: the file NAME of each keyword."""
        for name, data in files.items():
            (work / name).write_bytes(data)
            self.run(self.git, 'add', name, cwd=work)
        self.clock += 60
        self.env['GIT_AUTHOR_DATE'] = self.env['GIT_COMMITTER_DATE'] = '%d +0000' % self.clock
        self.run(self.git, 'commit', '-q', '-m', message, cwd=work)
        return self.run(self.git, 'rev-parse', 'HEAD', cwd=work)

    def repository(self, where):
        """work with two commits, one of 300,000 bytes that do not compress,
        and remote.git, which has its main."""
        work, remote = where / 'work', where / 'remote.git'
        self.run(self.git, 'init', '-q', '-b', 'main', work)
        for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')):
            self.run(self.git, 'config', key, value, cwd=work)
        self.commit(work, 'one', big=random.Random(1).randbytes(300000), text=b'one\n')
        self.commit(work, 'two', text=b'two\n')
        self.run(self.git, 'init', '-q', '--bare', '-b', 'main', remote)
        self.run(self.git, 'push', '-q', remote, 'main', cwd=work)
        return work, remote

    def receiving(self, remote):
        hooks = remote / 'hooks'
        hooks.mkdir(exist_ok=True)
        (hooks / 'pre-receive').write_text(HOOK % self.git)
        (hooks / 'pre-receive').chmod(0o755)
        for key, value in (('core.hooksPath', hooks), ('receive.unpackLimit', '1'), ('http.receivepack', 'true'),
                           ('gc.auto', '0'), ('maintenance.auto', 'false'), ('receive.autogc', 'false')):
            self.run(self.git, 'config', key, value, cwd=remote)

    # -- one push -------------------------------------------------------
    def push(self, tool, where, transport, specs, claimed=''):
        """Push from where/work to where/remote.git; both are put back after."""
        saved = where.with_name(where.name + '-saved')
        shutil.copytree(where, saved, symlinks=True)
        remote, server = where / 'remote.git', None
        url = remote.as_uri() if transport == 'file' else 'ssh://localhost' + str(remote)
        if transport in ('http', 'https'):
            kind = Lying if claimed else Server
            server = kind(where, self.git, self.env, 'tls' if transport == 'https' else 'plain', self.pki, '',
                          lambda data: None)
            server.claimed = claimed
            url = server.url
        argv = [self.git, 'push', '--no-thin'] if tool == 'git' else [self.den, 'push']
        try:
            q = subprocess.run([*argv, url, *specs], cwd=where / 'work', env=self.env, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=120)
        finally:
            if server:
                server.close()
        assert not server or not server.errors, server.errors
        got = dict(exit=q.returncode, stderr=q.stderr.decode(errors='replace')[-400:], pack=0, sent=set())
        if (remote / 'received').exists():
            for line in (remote / 'received').read_text().splitlines():
                fields = line.split()
                if fields[0] == 'pack':
                    got['pack'] += int(fields[1])
                else:
                    got['sent'].add(fields[1])
        got['forms'] = self.forms(remote)
        got['refs'] = self.run(self.git, 'for-each-ref', '--format=%(refname) %(objectname)', cwd=remote)
        fsck = subprocess.run([self.git, 'fsck', '--full'], cwd=remote, env=self.env, capture_output=True, timeout=120)
        lines = (fsck.stdout + fsck.stderr).decode(errors='replace').splitlines()
        got['fsck'] = [line for line in lines if not line.startswith(('dangling ', 'notice: '))]
        if fsck.returncode:
            got['fsck'].append('exit %d' % fsck.returncode)
        if server:
            asked = [r for r in server.requests if r['method'] == 'POST' and r['bytes'] > 4]
            got['posts'], got['body'] = len(asked), sum(r['bytes'] for r in asked)
        shutil.rmtree(where)
        saved.rename(where)
        return got

    def forms(self, remote):
        """The remote's packed entries by form, from each one's first byte (gitformat-pack(5))."""
        count = dict(whole=0, offset=0, name=0)
        for index in (remote / 'objects/pack').glob('*.idx'):
            pack = index.with_suffix('.pack').read_bytes()
            for line in self.run(self.git, 'show-index', data=index.read_bytes()).splitlines():
                code = pack[int(line.split()[0])] >> 4 & 7
                count['offset' if code == 6 else 'name' if code == 7 else 'whole'] += 1
        return count

    def verdict(self, row, problems, evidence):
        print(('FAIL ' if problems else 'PASS ') + 'push-missing-' + row +
              (' ' + '; '.join(problems) if problems else '') + ' ' + json.dumps(evidence, sort_keys=True), flush=True)
        if problems:
            self.failed.append(row)
        else:
            self.passed += 1

    def shown(self, got):
        return {key: len(got[key]) if key == 'sent' else got[key] for key in ('exit', 'pack', 'sent', 'body', 'posts', 'forms')
                if key in got}

    def beside(self, row, where, transport, specs, count=None, more=0):
        """The same push by both; den may send at most more objects that Git
        leaves out. That it sent enough is for the remote and its fsck to say."""
        g, d = self.push('git', where, transport, specs), self.push('den', where, transport, specs)
        problems = ['Git itself: exit %d %s' % (g['exit'], g['stderr'])] if g['exit'] or g['fsck'] else []
        problems += ['%s: git %r, den %r' % (key, g[key], d[key]) for key in ('exit', 'refs', 'fsck') if g[key] != d[key]]
        if d['exit']:
            problems.append('den said %r' % d['stderr'])
        elif len(d['sent'] - g['sent']) > more:
            problems.append('%d objects more than Git, %d bytes for its %d' % (
                len(d['sent'] - g['sent']), d['pack'], g['pack']))
        elif more == 0 and d['pack'] > g['pack'] + g['pack'] // 10 + 256:
            problems.append('a pack of %d bytes for Git\'s %d' % (d['pack'], g['pack']))
        if count is not None and not d['exit'] and len(d['sent']) != count:
            problems.append('%d objects sent, not %d' % (len(d['sent']), count))
        self.verdict(row, problems, dict(git=self.shown(g), den=self.shown(d)))

    # -- rows -----------------------------------------------------------
    def wanted(self, row):
        return not self.only or row in self.only

    def common(self):
        where = self.place('common')
        work, remote = self.repository(where)
        base = self.run(self.git, 'rev-parse', 'main', cwd=work)
        self.receiving(remote)
        self.run(self.git, 'branch', 'gone', base, cwd=remote)
        self.run(self.git, 'tag', '-a', '-m', 'tag', 'v1', base, cwd=work)
        self.commit(work, 'three', small=b'small\n')
        self.run(self.git, 'checkout', '-q', '-b', 'side', base, cwd=work)
        self.commit(work, 'side', other=b'other\n')
        self.run(self.git, 'checkout', '-q', '-b', 'again', 'main~2', cwd=work)
        self.commit(work, 'again', text=b'again\n')
        lacking = self.place('lacking')
        shutil.copytree(where, lacking, dirs_exist_ok=True, symlinks=True)
        self.receiving(lacking / 'remote.git')
        other = lacking / 'other'
        self.run(self.git, 'clone', '-q', lacking / 'remote.git', other)
        self.commit(other, 'elsewhere', elsewhere=b'elsewhere\n')
        self.run(self.git, 'push', '-q', 'origin', 'HEAD:refs/heads/elsewhere', cwd=other)
        (lacking / 'remote.git/received').unlink()
        shutil.rmtree(other)
        empty = self.place('empty')
        shutil.copytree(work, empty / 'work', symlinks=True)
        self.run(self.git, 'init', '-q', '--bare', '-b', 'main', empty / 'remote.git')
        self.receiving(empty / 'remote.git')
        for transport in TRANSPORTS:
            for name, root, specs, count in (
                    ('one', where, ['main:refs/heads/main'], 3),
                    ('forced', where, ['+again:refs/heads/main'], 3),
                    ('two', where, ['main:refs/heads/main', 'side:refs/heads/side'], 6),
                    ('tag', where, ['v1:refs/tags/v1'], 1),
                    ('same', where, [base + ':refs/heads/same'], 0),
                    ('lacking', lacking, ['main:refs/heads/main'], 3),
                    ('empty', empty, ['main:refs/heads/main'], 10),
                    ('delete', where, [':refs/heads/gone'], 0)):
                if self.wanted(name):
                    self.beside(name + '-' + transport, root, transport, specs, count)

    def deltas(self):
        """What a push may send as a delta is the server's to say. Git leaves ofs-delta
        out of its offer where repack.useDeltaBaseOffset is false (seen, not documented)."""
        r = random.Random(532)
        text = [b'%06d a line of the file\n' % r.randrange(10 ** 6) for _ in range(800)]
        for name, offered in (('offset', 'true'), ('by-name', 'false')):
            if not self.wanted(name):
                continue
            where = self.place(name)
            work, remote = self.repository(where)
            for n in range(12):
                text[r.randrange(len(text))] = b'version %d\n' % n
                self.commit(work, 'version', versions=b''.join(text))
            self.receiving(remote)
            self.run(self.git, 'config', 'repack.useDeltaBaseOffset', offered, cwd=remote)
            offer = self.run(self.git, 'receive-pack', '--http-backend-info-refs', remote)
            assert ('ofs-delta' in offer) == (offered == 'true'), 'the server\'s offer'
            good, bad = ('offset', 'name') if offered == 'true' else ('name', 'offset')
            for transport in TRANSPORTS:
                g, d = (self.push(tool, where, transport, ['main:refs/heads/main']) for tool in ('git', 'den'))
                problems = []
                for tool, got in (('git', g), ('den', d)):
                    if got['exit'] or got['fsck']:
                        problems.append('%s: exit %d %s %s' % (tool, got['exit'], got['stderr'], got['fsck']))
                    elif got['forms'][bad] or not got['forms'][good]:
                        problems.append('%s sent %d deltas by offset and %d by name' % (
                            tool, got['forms']['offset'], got['forms']['name']))
                if g['refs'] != d['refs'] or g['sent'] != d['sent']:
                    problems.append('other refs or objects than Git\'s')
                self.verdict(name + '-' + transport, problems, dict(git=self.shown(g), den=self.shown(d)))

    def merge(self):
        where = self.place('merge')
        work, remote = self.repository(where)
        self.run(self.git, 'checkout', '-q', '-b', 'old', 'main~1', cwd=work)
        self.commit(work, 'old', old=b'old\n')
        self.run(self.git, 'checkout', '-q', 'main', cwd=work)
        for n in range(5):
            self.commit(work, 'later', later=b'%d\n' % n)
        self.run(self.git, 'push', '-q', remote, 'main', cwd=work)
        self.run(self.git, 'merge', '-q', '-m', 'merge', 'old', cwd=work)
        self.receiving(remote)
        self.beside('merge', where, 'file', ['main:refs/heads/main'], 5)

    def revert(self):
        where = self.place('revert')
        work, remote = self.repository(where)
        self.commit(work, 'back', text=b'one\n')
        self.receiving(remote)
        self.beside('revert', where, 'file', ['main:refs/heads/main'], None, 1)

    def borrowed(self):
        where = self.place('borrowed')
        work, remote = self.repository(where)
        remote.rename(where / 'lender.git')
        self.run(self.git, 'clone', '-q', '--bare', '--shared', where / 'lender.git', remote)
        self.run(self.git, 'update-ref', '-d', 'refs/heads/main', cwd=remote)
        self.receiving(remote)
        self.commit(work, 'three', small=b'small\n')
        self.beside('borrowed', where, 'file', ['main:refs/heads/main'], 3)

    def shallow(self):
        where = self.place('shallow')
        work, remote = self.repository(where)
        shutil.rmtree(remote)
        self.run(self.git, 'clone', '-q', '--bare', '--depth', '1', work.as_uri(), remote)
        self.receiving(remote)
        self.commit(work, 'three', small=b'small\n')
        self.beside('shallow', where, 'file', ['main:refs/heads/main'], 10, 10)
        older = ' '.join(('refs/heads/older', self.run(self.git, 'rev-parse', 'main~2', cwd=work)))
        g, d = (self.push(tool, where, 'file', ['main~2:refs/heads/older']) for tool in ('git', 'den'))
        problems = []
        if g['exit'] != 1 or 'missing necessary objects' not in g['stderr'] or older in g['refs']:
            problems.append('Git was not refused: exit %d %r' % (g['exit'], g['stderr']))
        if d['exit'] or older not in d['refs'] or d['fsck']:
            problems.append('den: exit %d %r, refs %r, fsck %r' % (d['exit'], d['stderr'][-200:], d['refs'], d['fsck']))
        self.verdict('shallow-older', problems, dict(git=self.shown(g), den=self.shown(d)))

    def damaged(self):
        where = self.place('no-parent')
        work, remote = self.repository(where)
        shutil.rmtree(work)
        self.run(self.git, 'clone', '-q', '--depth', '1', remote.as_uri(), work)
        self.commit(work, 'three', small=b'small\n')
        self.receiving(remote)
        if self.wanted('no-parent'):
            self.beside('no-parent', where, 'file', ['main:refs/heads/main'], 3)
        for row, spec, count, more in (('no-blob', 'main~1:big', 3, 0), ('no-tree', 'main~1^{tree}', 4, 1)):
            where = self.place(row)
            work, remote = self.repository(where)
            self.commit(work, 'three', shared=b'shared\n')
            self.run(self.git, 'push', '-q', remote, 'main', cwd=work)
            self.commit(work, 'four', small=b'small\n')
            lost = self.run(self.git, 'rev-parse', spec, cwd=work)
            (work / '.git/objects' / lost[:2] / lost[2:]).unlink()
            self.receiving(remote)
            if self.wanted(row):
                self.beside(row, where, 'file', ['main:refs/heads/main'], None if more else count, 10 if more else 0)

    def history(self, r):
        """Thirty commits with merges and dates in no order, a branch at each, for fast-import."""
        stream = []
        for n in range(1, 31):
            parents = sorted(r.sample(range(max(1, n - 8), n), min(n - 1, r.choice((1, 1, 1, 2)))))
            if n > 1 and r.random() < 0.05:
                parents = []
            stream.append('commit refs/heads/c%d\nmark :%d\ncommitter T <t@example.invalid> %d +0000\ndata 1\nm\n' % (
                n, n, 1700000000 + r.choice((n * 60, n * 60, r.randrange(-90000, 90000)))))
            stream += ['%s :%d\n' % (word, p) for word, p in zip(('from', 'merge'), parents)]
            for _ in range(r.randrange(1, 4)):
                data = '%d\n' % r.randrange(12)
                stream.append('M 100644 inline %s/%s\ndata %d\n%s\n' % (
                    r.choice('ab'), r.choice('xyz'), len(data), data))
        return ''.join(stream).encode()

    def graphs(self):
        problems, totals = [], dict(git=0, den=0, needed=0, all=0)
        for seed in range(24):
            r, where = random.Random(seed), self.place('graph')
            work, remote = where / 'work', where / 'remote.git'
            self.run(self.git, 'init', '-q', '-b', 'main', work)
            self.run(self.git, 'init', '-q', '--bare', '-b', 'main', remote)
            self.run(self.git, 'fast-import', '--quiet', cwd=work, data=self.history(r))
            have, push = r.sample(range(1, 31), 3), r.sample(range(1, 31), 2)
            self.run(self.git, 'push', '-q', remote, *('c%d:refs/heads/h%d' % (n, n) for n in have), cwd=work)
            self.receiving(remote)
            specs = ['c%d:refs/heads/p%d' % (n, n) for n in push]
            there = set(self.run(self.git, 'rev-list', '--objects', '--all', cwd=remote).split('\n'))
            needed = {line.split()[0] for line in self.run(
                self.git, 'rev-list', '--objects', *('c%d' % n for n in push), cwd=work).split('\n')}
            totals['all'] += len(needed)
            needed -= {line.split()[0] for line in there}
            g, d = self.push('git', where, 'file', specs), self.push('den', where, 'file', specs)
            for key in ('exit', 'refs', 'fsck'):
                if g[key] != d[key]:
                    problems.append('graph %d %s: git %r, den %r %s' % (seed, key, g[key], d[key], d['stderr']))
            if needed - d['sent']:
                problems.append('graph %d: %d objects the remote lacks not sent' % (seed, len(needed - d['sent'])))
            totals['git'] += len(g['sent'])
            totals['den'] += len(d['sent'])
            totals['needed'] += len(needed)
        if totals['den'] > totals['git'] * 1.1:
            problems.append('%(den)d objects for Git\'s %(git)d, of %(needed)d the remotes lack' % totals)
        self.verdict('graphs', problems[:6], totals)

    def serving(self):
        serve = self.out / 'bin/den-upload'
        serve.write_text('#!/bin/sh\nexec "%s" upload-pack "$@"\n' % self.den)
        serve.chmod(0o755)
        return serve

    def hole(self):
        where = self.place('hole')
        work, client = self.repository(where)
        self.commit(work, 'three', small=b'small\n')
        lost = self.run(self.git, 'rev-parse', 'main~1:big', cwd=work)
        (work / '.git/objects' / lost[:2] / lost[2:]).unlink()
        q = subprocess.run([self.git, '-c', 'protocol.version=2', 'fetch', '-q', '--upload-pack=' + str(self.serving()), work.as_uri(),
                            'main:refs/heads/new'], cwd=client, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        problems = ['exit %d %s' % (q.returncode, q.stderr.decode(errors='replace')[-200:])] if q.returncode else []
        if not problems:
            self.run(self.git, 'fsck', '--full', cwd=client)
            if self.run(self.git, 'rev-parse', 'new', cwd=client) != self.run(self.git, 'rev-parse', 'main', cwd=work):
                problems.append('another commit arrived')
        self.verdict('served-hole', problems, {})

    def served(self):
        """The graphs' histories: a client that has three branches fetches two others from den."""
        problems, totals, tmp = [], dict(den=0, git=0, needed=0, all=0), self.out / 'serving'
        serve = self.serving()
        tmp.mkdir()
        for seed in range(24):
            r, where = random.Random(seed), self.place('served')
            work, client = where / 'work', where / 'client'
            self.run(self.git, 'init', '-q', '-b', 'main', work)
            self.run(self.git, 'init', '-q', '-b', 'main', client)
            self.run(self.git, 'fast-import', '--quiet', cwd=work, data=self.history(r))
            have, wanted = r.sample(range(1, 31), 3), r.sample(range(1, 31), 2)
            self.run(self.git, 'config', 'fetch.unpackLimit', '1', cwd=client)
            for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')):
                self.run(self.git, 'config', key, value, cwd=client)
            self.run(self.git, 'fetch', '-q', work, *('c%d:refs/heads/h%d' % (n, n) for n in have), cwd=client)
            self.run(self.git, 'checkout', '-q', 'h%d' % have[0], cwd=client)
            self.commit(client, 'own', own=b'%d\n' % seed)
            before = set((client / '.git/objects/pack').glob('*.idx'))
            there = {line.split()[0] for line in self.run(
                self.git, 'rev-list', '--objects', '--all', cwd=client).split('\n')}
            reached = {line.split()[0] for line in self.run(
                self.git, 'rev-list', '--objects', *('c%d' % n for n in wanted), cwd=work).split('\n')}
            # Git's own, by fetch-pack, which asks for no thin pack: den sends none.
            twin = where / 'twin'
            shutil.copytree(client, twin)
            self.run(self.git, '-c', 'protocol.version=2', 'fetch-pack', '-q', '-k', '--no-progress', work.as_uri(),
                     *('refs/heads/c%d' % n for n in wanted), cwd=twin)
            git = sum(len(self.run(self.git, 'show-index', data=index.read_bytes()).splitlines())
                      for index in (twin / '.git/objects/pack').glob('*.idx') if client / index.relative_to(twin) not in before)
            # Git keeps such a pack by a file only its owner may read, which the gate's evidence may not hold.
            for keep in (twin / '.git/objects/pack').glob('*.keep'):
                keep.unlink()
            q = subprocess.run([self.git, '-c', 'protocol.version=2', 'fetch', '-q', '--upload-pack=' + str(serve), work.as_uri(),
                                *('c%d:refs/heads/p%d' % (n, n) for n in wanted)], cwd=client,
                               env=dict(self.env, TMPDIR=str(tmp)), stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
            sent = set()
            for index in set((client / '.git/objects/pack').glob('*.idx')) - before:
                sent |= {line.split()[1] for line in self.run(self.git, 'show-index', data=index.read_bytes()).splitlines()}
            if q.returncode:
                problems.append('graph %d: exit %d %s' % (seed, q.returncode, q.stderr.decode(errors='replace')[-200:]))
                continue
            for n in wanted:
                if self.run(self.git, 'rev-parse', 'p%d' % n, cwd=client) != self.run(self.git, 'rev-parse', 'c%d' % n, cwd=work):
                    problems.append('graph %d: another commit at p%d' % (seed, n))
            self.run(self.git, 'fsck', '--full', cwd=client)
            if reached - there - sent:
                problems.append('graph %d: %d objects lacked and not sent' % (seed, len(reached - there - sent)))
            totals['all'] += len(reached)
            totals['needed'] += len(reached - there)
            totals['den'] += len(sent)
            totals['git'] += git
        if totals['den'] > totals['git'] * 1.1:
            problems.append('%(den)d objects for Git\'s %(git)d, of %(needed)d the clients lack' % totals)
        if list(tmp.iterdir()):
            problems.append('left behind: %s' % [p.name for p in tmp.iterdir()][:3])
        self.verdict('served', problems[:6], totals)
        self.hole()

    def lie(self):
        where = self.place('lie')
        work, remote = self.repository(where)
        claimed = self.commit(work, 'three', small=b'small\n')
        self.commit(work, 'four', last=b'last\n')
        self.receiving(remote)
        problems, evidence = [], {}
        before = self.run(self.git, 'for-each-ref', '--format=%(refname) %(objectname)', cwd=remote)
        for tool in ('git', 'den'):
            got = self.push(tool, where, 'http', ['main:refs/heads/main'], claimed)
            evidence[tool] = dict(self.shown(got), stderr=got['stderr'])
            if got['exit'] == 0 or not got['stderr'].strip():
                problems.append('%s: exit %d and %r, not a named failure' % (tool, got['exit'], got['stderr']))
            if got['refs'] != before or got['fsck']:
                problems.append('%s: the remote changed: %r %r' % (tool, got['refs'], got['fsck']))
            if got['posts'] != 1:
                problems.append('%s: %d pushes, not one' % (tool, got['posts']))
        self.verdict('lie', problems, evidence)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--only', default='', help='comma-separated row names, without prefix and transport')
    rows = Rows(parser.parse_args())
    rows.common()
    rows.deltas()
    for name in ('merge', 'revert', 'borrowed', 'shallow', 'damaged', 'graphs', 'served', 'lie'):
        if name == 'damaged' or rows.wanted(name):
            getattr(rows, name)()
    shutil.rmtree(rows.pki)
    if rows.failed:
        raise SystemExit('FAIL push-missing: %d of %d rows: %s' % (
            len(rows.failed), len(rows.failed) + rows.passed, ', '.join(rows.failed)))
    print('push-missing: %d rows; zero skips' % rows.passed)


if __name__ == '__main__':
    main()
