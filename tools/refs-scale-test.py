#!/usr/bin/env python3
"""References past every count den once stopped at, against the pinned Git.

    tools/env python3 -I tools/refs-scale-test.py --tier native|release [--binary DEN]

Listing, reading, making and removing references are run in copies of one
repository by den and by Git: exit status, output, the refs left behind and
the bytes of packed-refs must be the same. The counts lie on both sides of the
earlier ceilings (4,096 names in a listing, 4,096 loose entries, 100,000
records and 16,777,216 bytes of packed-refs, 10,000 names in a transaction).

  tag-*       `tag` and `tag -d` over packed tags
  loose-*     `tag` over loose tags, one of them hiding a packed one
  read-*      `rev-parse` of the first, last, a middle and an absent name
  order-*     a file without the word `sorted`, its records out of order
  refuse-*    a name above or below another; a damaged file, which a lookup
              elsewhere in it does not notice, as Git's does not
  decorate-*, clone-*, serve-*, atomic-*
              the same refs shown by log, cloned, listed for Git's own client,
              and pushed by it in one transaction; `repack` over them
  dangling-*  a symbolic ref whose target is gone
  lookup-*    the bytes a lookup of one name reads, at two sizes (Linux)
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
FULL = b'# pack-refs with: peeled fully-peeled sorted \n'
LIMIT = 16777216


def run(tool, args, repo, **more):
    argv = FIXTURE['fixture_argv']([str(tool), *map(str, args)], os.environ['DEN_GIT'])
    p = subprocess.run(argv, cwd=repo, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=600, **more)
    return p.returncode, p.stdout, p.stderr


def good(git, args, repo):
    status, out, err = run(git, args, repo)
    assert status == 0, (args, err)
    return out


def records(ids, count, width=7, kind='tags/t'):
    """count records in name order: every third an annotated tag with its peeled line."""
    commit, tag = ids
    lines = []
    for i in range(count):
        name = f'refs/{kind}{i:0{width}}'
        lines.append(f'{tag} {name}\n^{commit}\n' if i % 3 == 0 else f'{commit} {name}\n')
    return ''.join(lines).encode()


def state(repo):
    refs = {}
    for path in sorted((repo / '.git/refs').rglob('*')):
        if path.is_file():
            refs[str(path.relative_to(repo / '.git'))] = path.read_bytes().hex()
    packed = repo / '.git/packed-refs'
    return dict(loose=refs, packed=hashlib.sha256(packed.read_bytes()).hexdigest() if packed.exists() else None,
                locks=[str(p.relative_to(repo)) for p in (repo / '.git').rglob('*.lock')])


class Rows:
    def __init__(self, den, git, out):
        self.den, self.git, self.out, self.rows = den, git, out, []
        self.seed = out / 'seed'
        self.seed.mkdir(parents=True)
        good(git, ['init', '-q'], self.seed)
        (self.seed / 'a').write_bytes(b'a\n')
        good(git, ['add', 'a'], self.seed)
        good(git, ['commit', '-qm', 'one'], self.seed)
        good(git, ['tag', '-am', 'note', 'note'], self.seed)
        self.ids = [good(git, ['rev-parse', name], self.seed).decode().strip() for name in ('HEAD', 'note')]
        good(git, ['tag', '-d', 'note'], self.seed)

    def repo(self, packed=None, loose=()):
        work = self.out / 'work'
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(self.seed, work)
        if packed is not None:
            (work / '.git/packed-refs').write_bytes(packed)
        for name, target in loose:
            path = work / '.git' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(target + '\n')
        return work

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, json.dumps(detail)[:600] if not ok or 'kib' in detail else '', flush=True)

    def same(self, name, args, packed=None, loose=(), words=True):
        """The same status, output and state; words=False leaves out the words of a refusal."""
        seen = []
        for tool in (self.git, self.den):
            repo = self.repo(packed, loose)
            before = state(repo)
            status, out, err = run(tool, args, repo)
            seen.append(dict(status=status, out=hashlib.sha256(out).hexdigest(), bytes=len(out),
                             err=err.decode('utf8', 'replace')[:300] if words else bool(err), state=state(repo),
                             moved=state(repo) != before))
        self.note(name, seen[0] == seen[1], git=seen[0] if seen[0] != seen[1] else None,
                  den=seen[1] if seen[0] != seen[1] else None)

    def refuse(self, name, args, packed):
        """den refuses, and leaves everything as it was. Git's answer is recorded, not required."""
        repo = self.repo(packed)
        before = state(repo)
        status, _, err = run(self.den, args, repo)
        text = err.decode('utf8', 'replace')
        self.note(name, status != 0 and text != '' and 'limit' not in text and state(repo) == before,
                  status=status, err=text[:300], unchanged=state(repo) == before)

    def peak(self, name, args, packed, small, kib):
        """What the refs of packed add to den's peak over those of small: KiB, the least of three runs of each.

        A peak counts the pages of den's own file that are mapped in, and a native den has a larger file than an
        optimized one. Those are in both runs, and the file is evicted before each (den#192)."""
        parent, report = self.out / 'minimal-parent', self.out / 'report'
        if not parent.exists():
            subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(parent)], check=True)
        peaks, states = [], []
        for refs in (small, packed):
            held = []
            for _ in range(3):
                subprocess.run([str(parent), '--evict', str(report), self.den, *args], cwd=self.repo(refs), stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=900)
                status, size = report.read_text().split()[:2]
                states.append(status)
                held.append(int(size))
            peaks.append(min(held))
        added = peaks[1] - peaks[0]
        self.note(name, set(states) == {'0'} and added < kib, status=max(states), kib=peaks[1], small_kib=peaks[0], added=added, below=kib)

    def refs_of(self, repo):
        return good(self.git, ['for-each-ref', '--format=%(refname) %(objectname)'], repo)

    def between(self):
        """Two repositories: den clones, serves and receives what Git would."""
        packed = FULL + records(self.ids, 5000)
        self.peak('decorate-5000-memory', ['log', '--oneline', '--decorate'], packed, FULL + records(self.ids, 3), 3072)
        self.same('decorate-5000', ['log', '--oneline', '--decorate'], packed)
        source = self.repo(packed)
        status, _, err = run(self.den, ['repack', '-a', '-n', '-q'], source)
        self.note('repack-5000', status == 0 and err == b'' and self.refs_of(source).count(b'\n') == 5001,
                  status=status, err=err.decode()[:300])
        source = self.repo(packed)
        for label, url in (('path', source), ('file', source.as_uri())):
            target = self.out / 'clone'
            status, _, err = run(self.den, ['clone', '-q', '--bare', url, target], self.out)
            self.note(f'clone-5000-{label}', status == 0 and self.refs_of(target) == self.refs_of(source),
                      status=status, err=err.decode()[:300])
            shutil.rmtree(target, ignore_errors=True)
        listed = [run(self.git, ['ls-remote', *extra, source.as_uri()], self.out)
                  for extra in ([], [f'--upload-pack={self.den} upload-pack'])]
        self.note('serve-5000', listed[0][0] == 0 and listed[0][:2] == listed[1][:2], status=listed[1][0],
                  err=listed[1][2].decode()[:300])
        target = self.out / 'target.git'

        def push(kind, names, want, before=b''):
            shutil.rmtree(target, ignore_errors=True)
            FIXTURE['create_receiver'](self.git, target)
            good(self.git, ['config', 'core.logallrefupdates', 'false'], target)
            good(self.git, ['push', '-q', target.as_uri(), 'HEAD:refs/heads/main'], source)
            # Git has received; den's receiver refuses this key.
            good(self.git, ['config', '--unset', 'receive.autogc'], target)
            (target / 'packed-refs').write_bytes(FULL + before)
            old = self.refs_of(target)
            status, _, err = run(self.git, ['push', '-q', '--atomic', f'--receive-pack={self.den} receive-pack',
                                            target.as_uri(), *names], source)
            new = self.refs_of(target)
            made = new.count(b'\n') - old.count(b'\n')
            left = [p.name for p in target.rglob('*.lock')] + [p.name for p in target.glob('den-*')]
            # A refusal must be the transaction's, for both names.
            said = err.count(b'(atomic transaction failed)') == (0 if want[0] else 2)
            self.note(f'atomic-{kind}', (status == 0, made) == want and said and not left and (made != 0 or new == old),
                      status=status, made=made, left=left, err=err.decode()[-300:])
        commit = self.ids[0]
        (source / '.git/packed-refs').write_bytes(FULL + ''.join(f'{commit} refs/t/{i:05}\n' for i in range(10001)).encode())
        push('10001', ['refs/t/*:refs/t/*'], (True, 10001))
        many = ''.join(f'{commit} refs/x/{i:05}\n' for i in range(12000)).encode()
        push('beside-12000', ['refs/t/0000*:refs/t/0000*'], (True, 10), many)
        push('below-one-of-12000', ['HEAD:refs/t/new', 'HEAD:refs/x/00500/y'], (False, 0), many)
        push('above-one-of-12000', ['HEAD:refs/t/new', 'HEAD:refs/x'], (False, 0), many)
        push('two-that-clash', ['HEAD:refs/t/new', 'HEAD:refs/t/new/er'], (False, 0), many)
        shutil.rmtree(target, ignore_errors=True)

    def ordered_after(self, name, args, packed):
        """A header that lies about the order: every ref that was not named is still there."""
        repo = self.repo(packed)
        status, _, err = run(self.den, args, repo)
        kept = sorted(line.split(b' ')[1] for line in packed.splitlines() if line[:1] not in (b'#', b'^'))
        gone = b'refs/tags/' + args[-1].encode()
        now = [line.split(b' ')[1] for line in (repo / '.git/packed-refs').read_bytes().splitlines() if line[:1] not in (b'#', b'^')]
        self.note(name, status == 0 and now == [n for n in kept if n != gone], status=status, err=err.decode()[:300], left=len(now))

    def lookups(self):
        """The bytes of packed-refs one name costs, counted by the system calls that read it."""
        cost = []
        for count in (4000, 128000):
            repo = self.repo(FULL + records(self.ids, count))
            trace = self.out / f'trace-{count}'
            status, _, err = run('strace', ['-f', '-y', '-e', 'trace=read,pread64,readv', '-o', trace, self.den,
                                            'rev-parse', f'refs/tags/t{count // 2 + 1:07}'], repo)
            if status != 0:
                return self.note('lookup-grows-by-halves', False, records=count, status=status, err=err.decode()[:300])
            total = calls = 0
            for line in trace.read_text().splitlines():
                m = re.search(r'\(\d+<[^>]*/packed-refs>.*= (\d+)$', line)
                if m:
                    calls += 1
                    total += int(m[1])
            cost.append(dict(records=count, size=(repo / '.git/packed-refs').stat().st_size, calls=calls, bytes=total))
        small, large = cost
        # Thirty-two times the records are five more halvings of at most two windows each, for each
        # of the names a revision may stand for.
        self.note('lookup-grows-by-halves', 0 < large['bytes'] <= small['bytes'] + 6 * 5 * 2 * 4096, cost=cost)

    def dangling(self):
        """origin/HEAD names a branch that is gone: Git leaves the ref out of what it lists and goes on."""
        base = self.out / 'dangling'
        cases = [('fetch', ['fetch']), ('fetch-prune', ['fetch', '--prune']), ('pull', ['pull']),
                 ('decorate', ['log', '--oneline', '--decorate']), ('branch-all', ['branch', '-a']),
                 ('branch-remote', ['branch', '-r']), ('clone', ['clone', '-q', '.', '../copy'])]
        # These two would leave the ref behind if they passed it by, and fsck reports it: den refuses.
        held = [('remote-rename', ['remote', 'rename', 'origin', 'other']),
                ('remote-remove', ['remote', 'remove', 'origin']), ('fsck', ['fsck'])]
        def make():
            shutil.rmtree(base, ignore_errors=True)
            base.mkdir()
            shutil.copytree(self.seed, base / 'origin')
            good(self.git, ['clone', '-q', 'origin', 'work'], base)
            work = base / 'work'
            (work / '.git/packed-refs').unlink(missing_ok=True)
            head = work / '.git/refs/remotes/origin/HEAD'
            head.parent.mkdir(parents=True, exist_ok=True)
            for path in head.parent.iterdir():
                path.unlink()
            head.write_text('ref: refs/remotes/origin/gone\n')
            return work
        for name, args in cases:
            seen = []
            for tool in (self.git, self.den):
                work = make()
                status, out, err = run(tool, args, work)
                copy = self.refs_of(base / 'copy').decode() if (base / 'copy/.git').exists() else ''
                seen.append([status, out.decode(), err.decode(), state(work), copy])
            self.note(f'dangling-{name}', seen[0] == seen[1] and seen[0][0] == 0, git=seen[0], den=seen[1])
        for name, args in held:
            work = make()
            before, config = state(work), (work / '.git/config').read_bytes()
            status, _, err = run(self.den, args, work)
            self.note(f'dangling-{name}', status != 0 and err != b'' and state(work) == before and
                      (work / '.git/config').read_bytes() == config, status=status, err=err.decode())

    def all(self):
        ids = self.ids
        commit, tag = ids
        for count in (4096, 4097, 100001):
            packed = FULL + records(ids, count)
            self.same(f'tag-list-{count}', ['tag'], packed)
        packed = FULL + records(ids, 100001)
        for label, name in (('first', 't0000000'), ('second', 't0000001'), ('middle', 't0050000'), ('last', 't0100000')):
            self.same(f'read-{label}-100001', ['rev-parse', f'refs/tags/{name}'], packed)
        self.same('read-absent-100001', ['rev-parse', '--verify', '-q', 'refs/tags/t00500005'], packed)
        for label, name in (('first', 't0000000'), ('peeled', 't0050001'), ('last', 't0100000')):
            self.same(f'tag-delete-{label}-100001', ['tag', '-d', name], packed)
        self.same('tag-make-100001', ['tag', 'zz'], packed)
        self.same('branch-make-100001', ['branch', 'topic'], packed)
        # Names long enough that the file passes the earlier byte count with few records.
        wide = FULL + b''.join(f'{commit} refs/tags/{i:05}{"n" * 180}\n'.encode() for i in range(76000))
        assert len(wide) > LIMIT, len(wide)
        self.same('tag-delete-16-mib', ['tag', '-d', '00042' + 'n' * 180], wide)
        self.same('tag-list-16-mib', ['tag'], wide)
        self.peak('tag-list-memory', ['tag'], FULL + records(ids, 100001), FULL + records(ids, 3), 12800)
        # A deletion writes while it reads: some 40 MB of packed-refs, and den holds a few windows of it.
        self.peak('tag-delete-memory', ['tag', '-d', 't0200000'], FULL + records(ids, 400001), FULL + f'{commit} refs/tags/t0200000\n'.encode(), 1024)
        self.peak('decorate-memory-100000', ['log', '--oneline', '--decorate'], FULL + records(ids, 100000), FULL + records(ids, 3), 40960)
        long = 'd/' * 300 + 'end'
        self.same('read-long-name', ['rev-parse', f'refs/tags/{long}'],
                  FULL + records(ids, 9, kind='tags/a') + f'{commit} refs/tags/{long}\n'.encode() + records(ids, 9))
        loose = [(f'refs/tags/l{i:05}', commit) for i in range(4200)] + [('refs/tags/t0000003', commit)]
        self.same('loose-list-4200', ['tag'], FULL + records(ids, 10), loose)
        self.same('loose-read-hides', ['rev-parse', 'refs/tags/t0000003'], FULL + records(ids, 10), loose[-1:])
        lines = [f'{commit} refs/tags/o{i:05}\n' for i in range(5000)]
        # Git gives the file it writes a fully-peeled header, which den writes only over one that had it.
        mixed = '# pack-refs with: peeled fully-peeled \n' + ''.join(lines[2500:] + lines[:2500])
        for label, name in (('low', 'o00001'), ('high', 'o04999'), ('absent', 'o05')):
            self.same(f'order-read-{label}', ['rev-parse', '--verify', '-q', f'refs/tags/{name}'], mixed.encode())
        self.same('order-list', ['tag'], mixed.encode())
        self.same('order-delete', ['tag', '-d', 'o00001'], mixed.encode())
        near = FULL + b''.join(f'{commit} refs/heads/{n}\n'.encode() for n in ('m', 'm-x', 'm.x', 'm/a', 'm0', 'n/b'))
        apart = near.replace(f'{commit} refs/heads/m\n'.encode(), b'')
        self.same('refuse-below', ['branch', 'm'], apart, words=False)
        self.same('refuse-above', ['branch', 'm0/x'], apart, words=False)
        self.same('allow-beside', ['branch', 'm-'], apart)
        self.refuse('refuse-no-newline', ['rev-parse', 'refs/tags/t0000001'], FULL + records(ids, 5000)[:-1])
        damaged = FULL + records(ids, 5000).replace(b'refs/tags/t0002500\n', b'refs/tags/t0002 00\n')
        # A lookup in a sorted file passes the damage by, as Git's does. fsck does not.
        self.same('read-past-damage', ['rev-parse', 'refs/tags/t0000001'], damaged)
        self.same('read-absent-past-damage', ['rev-parse', '--verify', '-q', 'refs/tags/t00000015'], damaged)
        self.refuse('refuse-damaged-fsck', ['fsck', '--full'], damaged)
        self.refuse('refuse-damaged-list', ['tag'], damaged)
        self.refuse('refuse-damaged-delete', ['tag', '-d', 't0000001'], damaged)
        # The deletion of a loose ref only asks whether packed-refs has the name too.
        self.same('loose-delete-past-damage', ['tag', '-d', 'aa'], damaged, [('refs/tags/aa', commit)])
        self.same('loose-delete', ['tag', '-d', 'aa'], packed, [('refs/tags/aa', commit)])
        # Names in order under ids in capitals: Git's file has them in lowercase.
        upper = FULL + b''.join(f'{commit.upper()} refs/tags/u{i:05}\n'.encode() for i in range(3000))
        self.same('tag-delete-capitals', ['tag', '-d', 'u00007'], upper)
        # Out of order only after the first windows, under a header that says sorted.
        late = [f'{commit} refs/tags/w{i:05}\n' for i in range(9000)]
        late[7000], late[7001] = late[7001], late[7000]
        self.ordered_after('tag-delete-late-disorder', ['tag', '-d', 'w00003'], FULL + ''.join(late).encode())
        twice = FULL + records(ids, 5000) + f'{commit} refs/tags/t0004999\n'.encode()
        self.refuse('refuse-repeated-list', ['tag'], twice)
        self.refuse('refuse-repeated-delete', ['tag', '-d', 't0000001'], twice)
        self.dangling()
        self.between()
        if platform.system() == 'Linux' and shutil.which('strace'):
            self.lookups()
        else:
            print('SKIP lookup-grows-by-halves reason=needs-strace')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    den = Path(a.binary or ROOT / f'target/{a.tier}/den').resolve()
    out = ROOT / f'target/refs-scale-{a.tier}'
    shutil.rmtree(out, ignore_errors=True)
    rows = Rows(den, os.environ['DEN_GIT'], out)
    rows.all()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/refs-scale-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'refs-scale ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
