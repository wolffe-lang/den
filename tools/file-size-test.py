#!/usr/bin/env python3
"""Configuration, messages and reflogs past the sizes den once stopped at, against the pinned Git.

    tools/env python3 -I tools/file-size-test.py --tier native|release [--binary DEN]

Each command runs in a copy of one repository by Git and by den. Exit status and
output are the same, and so are the files and objects left behind.

  config-*   a configuration of 1.1 MB, in 11,000 values and in one
  message-*  a message of 17 MB given to commit, amend, tag and merge
  log-*      100,002 records in the reflogs of HEAD and of the stash
  loose-*    an object that is stored small and is large, whole and damaged
  memory-*   den's peak resident memory follows the size of the file
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
ZERO = '0' * 40
WORDS = dict(id='bad_oid', checksum='checksum', short='truncated', trailing='trailing')


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.parent = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.parent)], check=True)
        self.seed = self.repo('seed')

    def run(self, tool, args, repo, data=None):
        report = self.out / 'report'
        p = subprocess.run([str(self.parent), str(report), *FIXTURE['fixture_argv']([tool, *map(str, args)], self.git)], cwd=repo, input=data or b'',
                           capture_output=True, timeout=900)
        status, peak = report.read_text().split()[:2]
        return int(status), p.stdout, p.stderr, int(peak)

    def good(self, repo, *args, data=None):
        status, out, err, _ = self.run(self.git, args, repo, data)
        assert status == 0, (args, err)
        return out

    def repo(self, name):
        repo = self.out / name
        repo.mkdir()
        self.good(repo, 'init', '-q')
        (repo / 'a').write_text('a\n')
        self.good(repo, 'add', 'a')
        self.good(repo, 'commit', '-qm', 'one')
        self.good(repo, 'branch', 'side')
        (repo / 'b').write_text('b\n')
        self.good(repo, 'add', 'b')
        self.good(repo, 'commit', '-qm', 'two')
        return repo

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, '' if ok else json.dumps(detail)[:600], flush=True)

    def state(self, repo):
        config = hashlib.sha256((repo / '.git/config').read_bytes()).hexdigest()
        return [config, self.good(repo, 'for-each-ref', '--format=%(refname) %(objectname)').decode()[:400],
                self.good(repo, 'rev-parse', 'HEAD').decode(), self.good(repo, 'status', '--porcelain').decode()]

    def same(self, name, args, change=None, data=None, below=None):
        seen = []
        for tool in (self.git, self.den):
            repo = self.out / 'copy'
            shutil.rmtree(repo, ignore_errors=True)
            shutil.copytree(self.seed, repo)
            if change:
                change(repo)
            status, out, err, peak = self.run(tool, args, repo, data)
            seen.append([status, hashlib.sha256(out).hexdigest(), self.state(repo), err.decode()[:300], peak])
        ok = seen[0][:3] == seen[1][:3] and (below is None or seen[1][4] < below)
        if below is not None:
            print(f'HELD {name} den_kib={seen[1][4]} below={below} git_kib={seen[0][4]}', flush=True)
        self.note(name, ok, git=seen[0], den=seen[1])

    def merges(self):
        """The bytes a merge leaves in MERGE_MSG and in its commit, for short messages of every ending."""
        def sides(message, clash):
            def make(repo):
                (repo / '.git/m').write_bytes(message)
                for branch, text in (('other', 'b\n'), ('main', 'c\n')):
                    self.good(repo, 'checkout', '-q', *(['-b'] if branch == 'other' else []), branch)
                    (repo / ('a' if clash else branch)).write_text(text)
                    self.good(repo, 'add', '-A')
                    self.good(repo, 'commit', '-qm', branch)
            return make
        kinds = dict(line=b'one\n', open=b'one\n\ntwo  ', blank=b'\n\none\n\n\n\ntwo\n\n', empty=b'', spaces=b'  \n\n', latin=b'caf\xe9\n')
        forms = [('file', ['-F', '.git/m']), ('file-then-m', ['-F', '.git/m', '-m', 'more']), ('m-then-file', ['-m', 'more', '-F', '.git/m']),
                 ('file-then-file', ['-F', '.git/m', '-F', '.git/m']), ('m-then-m', ['-m', 'more', '-m', 'text'])]
        cases = [(f'{kind}-{how}', message, how == 'clash', ['merge', '-q', *extra, '-F', '.git/m', 'other'])
                 for kind, message in kinds.items()
                 for how, extra in (('commit', []), ('clash', []), ('stopped', ['--no-commit']), ('squash', ['--squash']))]
        cases += [(f'{name}-{how}', b'one\n', how == 'clash', ['merge', '-q', *args, 'other']) for name, args in forms[1:] for how in ('commit', 'clash')]
        # commit reads what the stopped merge left, and cleans it then.
        cases += [(f'{kind}-finished', kinds[kind], False, ['merge', '-q', '--no-commit', '-F', '.git/m', 'other']) for kind in ('line', 'open', 'blank')]
        for name, message, clash, args in cases:
            how = name.split('-')[-1]
            seen = []
            for tool in (self.git, self.den):
                repo = self.out / 'copy'
                shutil.rmtree(repo, ignore_errors=True)
                shutil.copytree(self.seed, repo)
                sides(message, clash)(repo)
                status, out, err, _ = self.run(tool, args, repo)
                if how == 'finished':
                    status, out, err, _ = self.run(tool, ['commit', '-q', '--no-edit'], repo)
                files = {n: (repo / '.git' / n).read_bytes().hex() if (repo / '.git' / n).exists() else None
                         for n in ('MERGE_MSG', 'MERGE_MODE', 'MERGE_HEAD', 'SQUASH_MSG')}
                seen.append([status, files, self.good(repo, 'cat-file', 'commit', 'HEAD').decode('latin1')])
                seen[-1].append(err.decode('utf8', 'replace')[:200])
            if name.startswith('latin'):
                # Git repairs such a message. den refuses it before it changes anything.
                ok = seen[1][0] == 128 and not any(seen[1][1].values()) and seen[1][3] == 'fatal: utf8\n'
            else:
                ok = seen[0][:3] == seen[1][:3]
            self.note(f'merge-{name}', ok, git=seen[0], den=seen[1])

    def loose(self):
        """17 MB in some 20 KB. A damaged one is refused in the words den has for a small one."""
        body = b'one line, again and again\n' * 680000
        raw = b'blob %d\0' % len(body) + body
        oid = hashlib.sha1(raw).hexdigest()
        whole = zlib.compress(raw, 9)
        assert len(whole) < 65536 and len(body) > 1 << 24

        def stored(data, name=oid):
            def put(repo):
                path = repo / '.git/objects' / name[:2] / name[2:]
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            return put
        self.same('loose-whole', ['cat-file', '-p', oid], stored(whole))
        self.same('memory-loose', ['cat-file', '-p', oid], stored(whole), below=self.short + len(body) * 5 // 2048)
        other = 'ab' * 20
        long, short = (b'blob %d\0' % (len(body) + n) + body for n in (1, -1))
        for name, data, at in (
                ('id', whole, other), ('checksum', whole[:-1] + bytes([whole[-1] ^ 1]), oid), ('short', whole[:-400], oid),
                ('trailing', whole + b'x', oid), ('size-over', zlib.compress(long, 9), hashlib.sha1(long).hexdigest()),
                ('size-under', zlib.compress(short, 9), hashlib.sha1(short).hexdigest())):
            repo = self.out / 'copy'
            shutil.rmtree(repo, ignore_errors=True)
            shutil.copytree(self.seed, repo)
            stored(data, at)(repo)
            status, out, err, _ = self.run(self.den, ['cat-file', '-p', at], repo)
            want = f'fatal: corrupt loose object {at}: {WORDS.get(name, "bad_size")}\n'
            self.note(f'loose-{name}', (status, out, err.decode()) == (128, b'', want), status=status, bytes=len(out), err=err.decode()[:300], want=want)

    def all(self):
        def values(repo):
            with (repo / '.git/config').open('a') as f:
                f.write('[x]\n' + ''.join(f'\tk{i} = {"v" * 90}\n' for i in range(11000)) + '[user]\n\tname = Last\n')

        def one(repo):
            with (repo / '.git/config').open('a') as f:
                f.write('[x]\n\ty = ' + 'v' * 1100000 + '\n')
        self.same('config-status', ['status'], values)
        self.same('config-get', ['config', '--get', 'x.k10999'], values)
        self.same('config-set', ['config', 'x.k5', 'other'], values)
        self.same('config-add', ['config', '--add', 'y.z', 'new'], values)
        self.same('config-unset', ['config', '--unset', 'x.k5'], values)
        self.same('config-one-value', ['config', '--get', 'x.y'], one)
        self.same('config-set-one-value', ['config', 'x.y', 'w' * 120000], one)
        self.same('config-remote', ['remote', 'add', 'origin', 'https://example.invalid/r'], values)
        self.same('memory-config', ['config', '--get', 'x.k5'], values, below=49152)
        # A bound is counted in copies of the message over what a short one takes, half a copy above today's.
        self.same('message-short', ['commit', '-q', '--allow-empty', '-F', '-'], data=b'subject\n')
        short = self.short = self.rows[-1]['den'][4]
        text = ('subject\n\n' + 'a line of the body of this message\n' * 500000).encode()
        assert len(text) > 16777216

        def file(repo):
            (repo / '.git/m').write_bytes(text)
        self.same('message-file', ['commit', '-q', '--allow-empty', '-F', '.git/m'], file)
        # Past the 64 MiB at which a commit just written was read back.
        self.same('message-70-mb', ['commit', '-q', '--allow-empty', '-F', '-'], data=text * 4 + b'the end\n')
        self.same('message-stdin', ['commit', '-q', '--allow-empty', '-F', '-'], data=text)
        self.same('message-tag', ['tag', '-a', '-F', '.git/m', 'v1'], file)
        self.same('message-merge', ['merge', '-q', '--no-ff', '-F', '.git/m', 'other'],
                  lambda r: (file(r), self.good(r, 'checkout', '-q', '-b', 'other'), self.good(r, 'commit', '-q', '--allow-empty', '-m', 'o'),
                             self.good(r, 'checkout', '-q', 'main')), below=short + len(text) * 47 // 10240)
        self.same('message-amend', ['commit', '-q', '--amend', '--no-edit', '--allow-empty'],
                  lambda r: (file(r), self.good(r, 'commit', '-q', '--allow-empty', '-F', '.git/m')),
                  below=short + len(text) * 55 // 10240)
        self.merges()
        self.same('memory-message', ['commit', '-q', '--allow-empty', '-F', '.git/m'], file,
                  below=short + len(text) * 47 // 10240)
        # Lines that differ are stored in more than 64 KiB, and read back in one buffer: no copy of the message beside it.
        lines = (hashlib.sha256(str(i).encode()).hexdigest()[:16] for i in range(470000))
        mixed = ('subject\n\n' + ''.join(f'line {x} of the message\n' for x in lines)).encode()
        self.same('memory-message-mixed', ['commit', '-q', '--allow-empty', '-F', '.git/m'],
                  lambda r: (r / '.git/m').write_bytes(mixed), below=short + len(mixed) * 57 // 10240)
        head, first = (self.good(self.seed, 'rev-parse', n).decode().strip() for n in ('HEAD', 'side'))
        who = 'Fixture <fixture@example.invalid> 1700000000 +0000'

        def logs(repo):
            lines = [f'{ZERO} {first} {who}\tfirst\n'] + [f'{first} {head} {who}\tnote {i}\n' for i in range(100001)]
            for name in ('HEAD', 'refs/heads/main', 'refs/stash'):
                (repo / '.git/logs' / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / '.git/logs' / name).write_text(''.join(lines))
            (repo / '.git/refs/stash').write_text(head + '\n')
        for label, name in (('low', 'HEAD@{3}'), ('past', 'HEAD@{10001}'), ('oldest', 'HEAD@{100001}'), ('branch', 'main@{50000}')):
            self.same(f'log-{label}', ['rev-parse', name], logs)
        self.same('log-stash-list', ['stash', 'list'], logs)
        self.loose()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/file-size-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/file-size-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'file-size ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
