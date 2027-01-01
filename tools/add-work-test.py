#!/usr/bin/env python3
"""add reads a changed file once and an unchanged one not at all, and holds no body longer than its own turn.

Each row runs the pinned Git and a den with counters in a disposable copy of its source on two copies of one
repository. The counts are taken at two sizes, and what is held is what one more file costs:

  add-unchanged  no read for each file the index already describes
  add-changed    one read and one hash for each changed file; one set of match tables for them all, and no
                 repository opened again
  add-bodies     peak memory does not follow the bytes added: many files of 1 MiB against two of them
  commit-summary-lines
                 commit counts the lines of a change in the middle of a long file without splitting the rest
  add-crlf-clean an unchanged file with CR-LF under a text attribute is left alone, as Git leaves it
  add-denied-*   a file that cannot be read ends the command as in Git: the same words, the index untouched, and
                 the objects of the files before it in the store
  add-crlf-new   den cannot convert a changed file with CR-LF: it says so, and leaves the index as it was
"""
import argparse
from collections import Counter
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORACLE = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
PREFIX = b'ADD-WORK '
OLD = 1577836800  # 2020-01-01: no file is as young as its index
MIB = 1 << 20


def mark(destination):
    # Only the disposable source copy contains instrumentation calls.
    tree = shutil.copytree(ROOT / 'src', destination)
    for file, signature, event in (
            ('worktree/scan.lu', '\nfn read_into(', 'read'),
            ('worktree/scan.lu', '\nfn hash_file(', 'read'),
            ('object/raw.lu', '\npub fn identify(', 'hash'),
            ('object/raw.lu', '\npub fn identify_framed(', 'hash'),
            ('zlib/deflate.lu', '\npub fn make_tables(', 'tables'),
            ('difftext/lines.lu', '\nfn spans(', 'split {to - from}'),
            ('repository/repository.lu', '\npub fn open(', 'open')):
        path = tree / file
        text = path.read_text()
        assert text.count(signature) == 1, (file, signature)
        at = text.index(' {\n', text.index(signature)) + 3
        path.write_text(text[:at] + f'    eprint("{PREFIX.decode()}{event}")\n' + text[at:])


def drop():
    # root reads what no mode allows: both tools run as an ordinary user there.
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


class Rows:
    def __init__(self, work, den, parent, git_command):
        self.work, self.den, self.parent, self.git_command = work, den, parent, git_command
        self.bad = self.made = 0

    def g(self, repo, *words):
        got = subprocess.run(self.git_command(*words), cwd=repo, capture_output=True, timeout=60)
        assert got.returncode == 0, (words, got.stderr)
        return got.stdout

    def say(self, name, ok, *words):
        print('PASS' if ok else 'FAIL', name, *words, flush=True)
        self.bad += not ok

    def pair(self, base, change):
        """Two copies of what base leaves committed, each with change made to it: one for each tool."""
        self.made += 1
        place = self.work / f'row-{self.made}'
        seed = place / 'seed'
        seed.mkdir(parents=True)
        self.g(seed, 'init', '-q', '-b', 'main')
        base(seed)
        repos = []
        for tool in ('git', 'den'):
            repo = shutil.copytree(seed, place / tool, symlinks=True)
            for path in repo.rglob('*'):
                if '.git' not in path.relative_to(repo).parts:
                    os.utime(path, (OLD, OLD))
            self.g(repo, 'update-index', '-q', '--refresh')
            change(repo)
            repos.append(repo)
        shutil.rmtree(seed)
        return repos

    def commit(self, repo):
        self.g(repo, 'add', '--', '.')
        self.g(repo, 'commit', '-qm', 'base')

    def run(self, argv, repo, ordinary=False):
        extra = {}
        if ordinary and os.geteuid() == 0:
            for path in [repo, *repo.rglob('*')]:
                os.lchown(path, 65534, 65534)
            extra = dict(preexec_fn=drop)
        got = subprocess.run(argv, cwd=repo, capture_output=True, timeout=120, **extra)
        if extra:
            for path in [repo, *repo.rglob('*')]:
                os.lchown(path, 0, 0)
        counts, other = Counter(), []
        for line in got.stderr.splitlines(keepends=True):
            if line.startswith(PREFIX):
                counts[line[len(PREFIX):].decode().strip()] += 1
            else:
                other.append(line)
        return (got.returncode, got.stdout, b''.join(other)), counts

    def left(self, repo):
        """What a command leaves: the staged entries, the names of the loose objects, and no lock."""
        objects = repo / '.git/objects'
        names = sorted(str(p.relative_to(objects)) for p in objects.glob('??/*'))
        return self.g(repo, 'ls-files', '--stage', '-z'), names, (repo / '.git/index.lock').exists()

    def both(self, base, change, *words, ordinary=False):
        ours, theirs = self.pair(base, change)[::-1]
        expected = self.run(self.git_command(*words), theirs, ordinary)[0]
        result, counts = self.run([self.den, *words], ours, ordinary)
        same = result == expected and self.left(ours) == self.left(theirs)
        return same, counts, result, expected

    def work_rows(self):
        def tree(still, moving):
            def base(repo):
                (repo / 'd').mkdir()
                for n in range(still):
                    (repo / f'd/still-{n:03}').write_bytes(b'still %d\n' % n)
                for n in range(moving):
                    (repo / f'd/moving-{n:03}').write_bytes(b'before %d\n' % n)
                self.commit(repo)

            def change(repo):
                for n in range(moving):
                    (repo / f'd/moving-{n:03}').write_bytes(b'after, and longer %d\n' % n)
            return base, change

        for name, sizes, wanted in (
                ('add-unchanged', ((10, 2), (110, 2)), dict(read=0, hash=0, tables=0, open=0)),
                ('add-changed', ((10, 2), (10, 102)), dict(read=1, hash=1, tables=0, open=0))):
            (same0, low, *_), (same1, high, *_) = (self.both(*tree(*size), 'add', '.') for size in sizes)
            each = {key: (high[key] - low[key]) / 100 for key in wanted}
            self.say(name, same0 and same1 and each == wanted and high['tables'] == 1,
                     *(f'{key}={each[key]:g}' for key in wanted), f'tables-in-all={high["tables"]}', f'parity={int(same0 and same1)}')

    def bodies_row(self):
        def files(count):
            def base(repo):
                (repo / 'kept').write_bytes(b'kept\n')
                self.commit(repo)

            def change(repo):
                for n in range(count):
                    # Bytes that do not compress: what is held shows whole.
                    data = b''.join(hashlib.sha256(b'%d %d' % (n, k)).digest() for k in range(MIB // 32))
                    (repo / f'body-{n:02}').write_bytes(data)
            return base, change

        peaks, same = [], True
        for count in (2, 26):
            theirs, ours = self.pair(*files(count))
            assert self.run(self.git_command('add', '.'), theirs)[0][0] == 0
            report = self.work / 'peak'
            result, _ = self.run([self.parent, report, self.den, 'add', '.'], ours)
            status, peak, *_ = report.read_text().split()
            same = same and result == (0, b'', b'') and status == '0' and self.left(ours) == self.left(theirs)
            peaks.append(int(peak))
        grown = peaks[1] - peaks[0]
        self.say('add-bodies', same and grown < 4096, f'two-kib={peaks[0]} many-kib={peaks[1]} grown-kib={grown} parity={int(same)}')

    def summary_row(self):
        body = [b'line %d\n' % n for n in range(9000)]

        def base(repo):
            (repo / 'long').write_bytes(b''.join(body))
            self.commit(repo)

        def change(repo):
            (repo / 'long').write_bytes(b''.join(body[:4000] + [b'another line\n'] + body[4001:]))
            self.g(repo, 'add', 'long')
        same, counts, result, expected = self.both(base, change, 'commit', '-m', 'one line')
        split = sum(int(key.split()[1]) * n for key, n in counts.items() if key.startswith('split'))
        self.say('commit-summary-lines', same and 0 < split < 200, f'bytes={2 * len(b"".join(body))} split={split} parity={int(same)}',
                 *([] if same else [result, expected]))

    def crlf_rows(self):
        def base(repo):
            (repo / 'crlf.txt').write_bytes(b'one\r\ntwo\r\n')
            (repo / 'plain').write_bytes(b'before\n')
            self.commit(repo)

        def attributes(repo):
            # Set once the index describes crlf.txt: a refresh under the rule would find the file changed.
            (repo / '.gitattributes').write_bytes(b'*.txt text\n')
            self.g(repo, 'add', '.gitattributes')
            self.g(repo, 'commit', '-qm', 'attributes')

        def clean(repo):
            attributes(repo)
            (repo / 'plain').write_bytes(b'after, longer\n')

        same, _, result, expected = self.both(base, clean, 'add', '.')
        self.say('add-crlf-clean', same, f'parity={int(same)}', *([] if same else [result, expected]))

        def change(repo):
            attributes(repo)
            (repo / 'crlf.txt').write_bytes(b'one\r\ntwo\r\nthree\r\n')
        ours = self.pair(base, change)[1]
        index = ours / '.git/index'
        before = index.read_bytes()
        result, _ = self.run([self.den, 'add', '.'], ours)
        ok = result[0] == 2 and b'crlf.txt' in result[2] and index.read_bytes() == before and not self.left(ours)[2]
        self.say('add-crlf-new', ok, f'exit={result[0]} index-unchanged={int(index.read_bytes() == before)}', *([] if ok else [result]))

    def denied_rows(self):
        def base(repo):
            for name in 'amz':
                (repo / name).write_bytes(b'before %s\n' % name.encode())
            self.commit(repo)

        def tracked(repo):
            for name in 'amz':
                (repo / name).write_bytes(b'after, longer %s\n' % name.encode())
            (repo / 'new').write_bytes(b'new\n')
            (repo / 'm').chmod(0)

        def untracked(repo):
            for name in ('n1', 'n2', 'n3'):
                (repo / name).write_bytes(b'new %s\n' % name.encode())
            (repo / 'n2').chmod(0)

        for name, change, words, status in (
                ('tracked', tracked, ('add', '.'), 128), ('untracked', untracked, ('add', '.'), 128),
                ('verbose', tracked, ('add', '-v', '.'), 128), ('dry-run', tracked, ('add', '-n', '.'), 128),
                ('unselected', tracked, ('add', 'a'), 0), ('intent', untracked, ('add', '-N', '.'), 0)):
            same, _, result, expected = self.both(base, change, *words, ordinary=True)
            assert expected[0] == status, (name, expected)
            self.say('add-denied-' + name, same, f'exit={result[0]} parity={int(same)}', *([] if same else [result, expected]))


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--wolf', required=True)
    a = args.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == ORACLE, 'pinned Git digest'
    git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
    os.environ.update(GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000')
    target = ROOT / 'target'
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='add-work-', dir=target) as temp:
        work = Path(temp)
        work.chmod(0o755)
        src, den, parent = work / 'src', work / 'den', work / 'minimal-parent'
        mark(src)
        subprocess.run([a.wolf, 'build', '--error-limit=0', '--deny-warnings', src / 'den.lu', '-o', den], cwd=ROOT, check=True)
        subprocess.run(['cc', '-O2', '-o', parent, ROOT / 'tools/minimal-parent.c'], check=True)
        rows = Rows(work, den, parent, lambda *words: git_argv(git, *words))
        rows.work_rows()
        rows.bodies_row()
        rows.summary_row()
        rows.crlf_rows()
        rows.denied_rows()
    print(f'add-work: {rows.bad} rows differ' if rows.bad else 'PASS add-work: every row', flush=True)
    return int(rows.bad > 0)


if __name__ == '__main__':
    raise SystemExit(main())
