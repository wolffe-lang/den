#!/usr/bin/env python3
"""How many objects a push, and a fetch den serves, read to send what lies in a pack (den#532).

A marked copy of den says what every public reader of its object store returns
(the marker of tools/treediff-work-test.py). The repository has forty versions
of one file among thirty others, in one pack.

  push-work-packed   a push: each commit, tree and tag read once, no file; each
                     of the two tips once more, when its ref is resolved
  push-work-serve    the same for a fetch by the pinned Git; the tag and its
                     commit once more in each of the two listings of the refs
  push-work-new      twenty commits more, loose: their files are read once, to be
                     made, and each path's newest packed version once, as a base
  push-work-next     one commit more, fetched by the pinned Git, which has the rest,
                     from a repository of 61 commits in one pack: the trees of the
                     new commit and of the one before it, no file. Of the 61 commits it
                     reads those that Git names as its own, once each, the new one
                     twice, and the tag and its commit in each of three requests

The counts of the marked den are of its own process. Run through tools/env.
"""
import argparse
import collections
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess

R = Path(__file__).resolve().parent.parent


class Test:
    def __init__(self, args):
        self.git = os.environ['DEN_GIT']
        runpy.run_path(str(R / 'tools/work-oracle.py'))['require_git'](self.git)
        self.out = R / 'target/runs' / ('push-work-' + args.tier)
        shutil.rmtree(self.out, ignore_errors=True)
        (self.out / 'tmp').mkdir(parents=True)
        self.env = dict(os.environ, TMPDIR=str(self.out / 'tmp'), GIT_PROTOCOL='version=2')
        source = runpy.run_path(str(R / 'tools/treediff-work-test.py'), run_name='marks')['mark'](self.out / 'src')
        self.den = self.out / 'den'
        flag = ['--release'] if args.tier == 'release' else []
        subprocess.run([args.wolf, 'build', *flag, str(source / 'den.lu'), '-o', str(self.den)], check=True, cwd=R)
        self.failed = 0

    def run(self, *argv, cwd=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=self.env, capture_output=True, timeout=300)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-300:])
        return q.stdout.decode(errors='replace').strip()

    def commit(self, n):
        lines = [b'line %d of the file\n' % k for k in range(200)]
        lines[n] = b'version %d\n' % n
        (self.work / 'dir/versions').write_bytes(b''.join(lines))
        self.run(self.git, 'add', '.', cwd=self.work)
        self.run(self.git, 'commit', '-q', '-m', 'version %d' % n, cwd=self.work)

    def kinds(self, *range_):
        names = self.run(self.git, 'rev-list', '--objects', '--no-object-names', *range_, cwd=self.work)
        q = subprocess.run([self.git, 'cat-file', '--batch-check=%(objecttype)'], input=names.encode() + b'\n',
                           cwd=self.work, env=self.env, capture_output=True, check=True)
        return collections.Counter(q.stdout.decode().split())

    def judge(self, row, argv, cwd, want, keep=False):
        remote = self.out / 'remote.git'
        if not keep:
            shutil.rmtree(remote, ignore_errors=True)
            self.run(self.git, 'init', '-q', '--bare', '-b', 'main', remote)
        trace = self.out / 'packets'
        trace.unlink(missing_ok=True)
        q = subprocess.run([str(a) for a in argv], cwd=remote if cwd is None else cwd, env=dict(self.env, GIT_TRACE_PACKET=str(trace)),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
        read = collections.Counter(re.findall(r'(?m)^TREEDIFF-OBJ kind=(\S+)', q.stderr.decode(errors='replace')))
        named = set(re.findall(r'fetch> have (\w+)', trace.read_text())) if trace.exists() else set()
        want = want + collections.Counter(commit=len(named))
        problems = ['exit %d: %s' % (q.returncode, q.stderr.decode(errors='replace')[-200:])] if q.returncode else []
        if not problems:
            self.run(self.git, 'fsck', '--full', '--strict', cwd=remote)
        problems += ['%d %ss read, not %d' % (read[k], k, want[k]) for k in ('commit', 'tree', 'tag', 'blob') if read[k] != want[k]]
        print(('FAIL ' if problems else 'PASS ') + 'push-work-' + row + ' ' + '; '.join(problems) + ' ' + str(dict(read, named=len(named))), flush=True)
        self.failed += bool(problems)

    def rows(self):
        self.work = self.out / 'work'
        self.run(self.git, 'init', '-q', '-b', 'main', self.work)
        for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')):
            self.run(self.git, 'config', key, value, cwd=self.work)
        (self.work / 'dir').mkdir()
        for n in range(30):
            (self.work / ('dir/other%d' % n)).write_bytes(b'other %d\n' % n)
        for n in range(40):
            self.commit(n)
        self.run(self.git, 'tag', '-a', '-m', 'tag', 'v1', cwd=self.work)
        self.run(self.git, 'repack', '-adq', cwd=self.work)
        remote, serve = (self.out / 'remote.git').as_uri(), self.out / 'serve'
        serve.write_text('#!/bin/sh\nexec "%s" upload-pack "$@"\n' % self.den)
        serve.chmod(0o755)
        push = [self.den, 'push', '-q', remote, 'main:refs/heads/main', 'v1:refs/tags/v1']
        graph = self.kinds('v1')
        assert graph['tag'] == 1 and graph['blob'] == 70, graph
        graph['blob'] = 0
        tips = collections.Counter(commit=1, tag=1)
        self.judge('packed', push, self.work, graph + tips)
        self.judge('serve', [self.git, 'fetch', '-q', '--upload-pack=' + str(serve), self.work.as_uri(),
                             'main:refs/heads/main', 'v1:refs/tags/v1'], None, graph + tips + tips)
        for n in range(40, 60):
            self.commit(n)
        new = self.kinds('main', '^v1')
        # A loose commit or tree is read for its links and again to be made; its path's newest packed one once.
        want = self.kinds('main', 'v1') + tips + collections.Counter(commit=new['commit'], tree=new['tree'] + 2)
        want['blob'] = new['blob'] + 1
        self.judge('new', push, self.work, want)
        self.commit(60)
        self.run(self.git, 'repack', '-adq', cwd=self.work)
        self.judge('next', [self.git, 'fetch', '-q', '--upload-pack=' + str(serve), self.work.as_uri(),
                            'main:refs/heads/main'], None, collections.Counter(commit=2 + 3, tag=3, tree=4), keep=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', default=str(R / '.wolf-bin/wolf'))
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    test = Test(parser.parse_args())
    test.rows()
    if test.failed:
        raise SystemExit('FAIL push-work: %d of 4 rows' % test.failed)
    print('push-work: 4 rows; zero skips')


if __name__ == '__main__':
    main()
