#!/usr/bin/env python3
"""A commit and a tag with a message past 16 MiB, pushed, fetched, cloned and served, den with the pinned Git both ways.

    tools/env python3 -I tools/long-commit-wire-test.py --tier native|release [--binary DEN]

Each row names the client and the server: den-git is den pushing to, or fetching from, Git's own service. The
receiving repository must hold the same refs as after Git with Git, and pass Git's fsck. A commit changes a file,
so that a thin pack is sent where one may be. HELD prints what each den process took beside its bound.

  push-*, fetch-*, clone-*   17 MB of lines that differ, and 70 MB of one line repeated
  tag-*                      an annotated tag with such a message
  after-*                    a commit on top of the long one, sent alone
  old-tip-*                  the long one is what the other side has: it is not asked for
  refuse-*                   an object past the one bound that is left says so
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
LIMIT = 536870912


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.meter, self.serial = out / 'minimal-parent', 0
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.meter)], check=True)

    def good(self, repo, *args, data=b''):
        p = subprocess.run(FIXTURE['git_argv'](self.git, *map(str, args)), cwd=repo, input=data, capture_output=True, timeout=900)
        assert p.returncode == 0, (args, p.stderr[-400:])
        return p.stdout.decode('utf8', 'replace').strip()

    def call(self, client, server, verb, args, repo):
        """One command, its service run by `server`; the peaks of both programs in KiB."""
        mine, theirs = self.out / 'client.report', self.out / 'server.report'
        theirs.unlink(missing_ok=True)
        kind = 'receive-pack' if verb == 'push' else 'upload-pack'
        words = [str(self.meter), str(theirs), *FIXTURE['fixture_argv']([server], self.git), kind]
        # den takes one program for the service, where Git takes a command.
        service = self.out / 'service'
        service.write_text(f'#!/bin/sh\nexec {shlex.join(words)} "$@"\n')
        service.chmod(0o755)
        option = [f'--{kind}={service}']
        argv = FIXTURE['fixture_argv']([client, verb, '-q', *option, *map(str, args)], self.git)
        p = subprocess.run([str(self.meter), str(mine), *argv], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        peaks = [int(x.read_text().split()[1]) if x.exists() and x.read_text() else -1 for x in (mine, theirs)]
        return int(mine.read_text().split()[0]), p.stderr.decode('utf8', 'replace'), peaks

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, '' if ok else json.dumps(detail)[:600], flush=True)

    def refs(self, repo):
        return self.good(repo, 'for-each-ref', '--format=%(refname) %(objectname)')

    def bare(self, source, *names):
        """An owned receiver that has the named refs of source."""
        self.serial += 1
        path = self.out / f'bare{self.serial}'
        FIXTURE['create_receiver'](self.git, path)
        if names:
            self.good(source, 'push', '-q', path.as_uri(), *names)
        # Git has received; den's receiver refuses this key.
        self.good(path, 'config', '--unset', 'receive.autogc')
        return path

    def pairs(self):
        return (('git-git', self.git, self.git), ('den-git', self.den, self.git), ('git-den', self.git, self.den), ('den-den', self.den, self.den))

    def each(self, name, act, size):
        """act(client, server) gives status, words, peaks and the repository that received."""
        want = None
        for label, client, server in self.pairs():
            status, err, peaks, got = act(client, server)
            have = self.refs(got) if status == 0 else ''
            sound = status == 0 and subprocess.run(FIXTURE['git_argv'](self.git, 'fsck', '--full'), cwd=got, capture_output=True).returncode == 0
            if label == 'git-git':
                want, plain = have, peaks
                assert status == 0 and sound, err
                continue
            within = True
            bounds = dict(zip(('den-git-client', 'git-den-server', 'den-den-client', 'den-den-server'), COPIES[name]))
            for side, tool, peak, git_peak in zip(('client', 'server'), (client, server), peaks, plain):
                if tool == self.den and status == 0:
                    below = 8192 + int(bounds[f'{label}-{side}'] * size / 1024)
                    within &= 0 < peak < below
                    print(f'HELD {name}-{label}-{side} den_kib={peak} below={below} git_kib={git_peak} copies={(peak - 8192) * 1024 / size:.2f}', flush=True)
            self.note(f'{name}-{label}', status == 0 and have == want and sound and within, status=status, err=err[-300:], refs=have == want, sound=sound,
                      peaks=peaks, within=within)
            shutil.rmtree(got, ignore_errors=True)

    def work(self, name, message, tag=None):
        repo = self.out / name
        repo.mkdir()
        self.good(repo, 'init', '-q', '-b', 'main')
        lines = [f'line {i} of a file that the long commit changes' for i in range(400)]
        (repo / 'a').write_text('\n'.join(lines))
        self.good(repo, 'add', 'a')
        self.good(repo, 'commit', '-qm', 'base')
        self.good(repo, 'branch', 'base')
        lines[200] = 'changed'
        (repo / 'a').write_text('\n'.join(lines))
        self.good(repo, 'commit', '-qa', '-F', '-', data=message)
        self.good(repo, 'branch', 'long')
        if tag:
            self.good(repo, 'tag', '-a', '-F', '-', 'v1', 'base', data=tag)
        lines[300] = 'changed again'
        (repo / 'a').write_text('\n'.join(lines))
        self.good(repo, 'commit', '-qam', 'after')
        return repo

    def transfers(self, name, repo, size):
        def push(specs, have):
            def act(client, server):
                target = self.bare(repo, *have)
                return *self.call(client, server, 'push', [target.as_uri(), *specs], repo), target
            return act

        def fetch(specs, have):
            def act(client, server):
                source, target = self.bare(repo, *[s.split(':')[0] for s in specs], *have), self.bare(repo, *have)
                result = self.call(client, server, 'fetch', [source.as_uri(), *specs], target)
                shutil.rmtree(source)
                return *result, target
            return act

        def clone(client, server):
            source, target = self.bare(repo, 'refs/heads/long:refs/heads/main'), self.out / 'clone'
            shutil.rmtree(target, ignore_errors=True)
            result = self.call(client, server, 'clone', ['--bare', source.as_uri(), target], self.out)
            shutil.rmtree(source)
            return *result, target
        base = ['refs/heads/base:refs/heads/base']
        self.each(f'push-{name}', push(['refs/heads/long:refs/heads/long'], base), size)
        self.each(f'fetch-{name}', fetch(['refs/heads/long:refs/heads/long'], base), size)
        self.each(f'clone-{name}', clone, size)
        if name == '17-mb':
            self.each('tag-push', push(['refs/tags/v1:refs/tags/v1'], base), size)
            self.each('tag-fetch', fetch(['refs/tags/v1:refs/tags/v1'], base), size)
            over = ['refs/heads/long:refs/heads/long']
            self.each('after-push', push(['refs/heads/main:refs/heads/long'], over), size)
            # The old tip is here, only long. den once said that it had to be fetched first.
            target = self.bare(repo, *over)
            status, err, _ = self.call(self.den, self.git, 'push', [target.as_uri(), 'refs/heads/main:refs/heads/long'], repo)
            self.note('old-tip-is-not-missing', status == 0 and 'fetch first' not in err and
                      self.good(target, 'rev-parse', 'refs/heads/long') == self.good(repo, 'rev-parse', 'main'), status=status, err=err[-300:])
            shutil.rmtree(target)
            self.each('after-fetch', fetch(['refs/heads/main:refs/heads/main'], over), size)

    def refused(self):
        """A file whose header claims a byte more than is taken; den stops at the claim."""
        repo = self.work('claims', b'short\n')
        raw = b'blob %d\0' % (LIMIT + 1) + b'x' * 64
        oid = hashlib.sha1(raw).hexdigest()
        path = repo / '.git/objects' / oid[:2] / oid[2:]
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(zlib.compress(raw))
        tree = self.good(repo, 'mktree', '--missing', data=f'100644 blob {oid}\tbig\n'.encode())
        commit = self.good(repo, 'commit-tree', tree, '-m', 'big')
        self.good(repo, 'update-ref', 'refs/heads/big', commit)
        target = self.bare(repo, 'refs/heads/base:refs/heads/base')
        before = self.refs(target)
        status, err, _ = self.call(self.den, self.git, 'push', [target.as_uri(), 'refs/heads/big:refs/heads/big'], repo)
        self.note('refuse-past-the-limit', status != 0 and f'larger than {LIMIT} bytes' in err and self.refs(target) == before, status=status, err=err[-300:])

    def all(self):
        mixed = ('subject\n\n' + ''.join(f'line {hashlib.sha256(str(i).encode()).hexdigest()[:16]} of the message\n' for i in range(470000))).encode()
        same = ('subject\n\n' + 'a line of the body of this message\n' * 2000000).encode()
        assert len(mixed) > 1 << 24 and len(same) > 1 << 26
        self.transfers('17-mb', self.work('mixed', mixed, mixed), len(mixed))
        self.transfers('70-mb', self.work('same', same), len(same))
        self.refused()


# The copies of the message that den may hold at once, over 8 MiB for the program itself: half a copy above what was
# counted when each was written. den's client to Git, den's server to Git's client, and den's both to each other, where
# the client's figure is the larger of the two.
COPIES = {
    'push-17-mb': (3.4, 7.3, 5.3, 5.3),
    'fetch-17-mb': (4.1, 3.5, 4.2, 3.4),
    'clone-17-mb': (4.1, 2.4, 4.1, 2.5),
    'tag-push': (2.4, 5.2, 5.2, 5.2),
    'tag-fetch': (4.2, 2.4, 4.3, 2.4),
    'after-push': (4.4, 2.4, 4.4, 1.4),
    'after-fetch': (1.8, 3.4, 3.4, 3.4),
    'push-70-mb': (3.5, 5.6, 3.5, 2.9),
    'fetch-70-mb': (2.8, 3.5, 3.5, 3.5),
    'clone-70-mb': (3.9, 2.5, 3.8, 2.5),
}
# den's server takes less on Linux for these two, where macOS's figure would let a copy more go by.
if sys.platform == 'linux':
    COPIES['push-17-mb'] = (3.4, 6.2, 5.3, 5.3)
    COPIES['push-70-mb'] = (3.5, 4.5, 3.5, 2.9)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/long-commit-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/long-commit-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'long-commit ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
