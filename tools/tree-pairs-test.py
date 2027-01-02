#!/usr/bin/env python3
"""A comparison of two commits reads the directories that differ, and no other (den#501).

Git prints `diff A B`, `show`, `log --stat` and the show of a merge with every unchanged directory's tree object gone.

  pairs-unread-N    those commands, at two sizes, with the unchanged directories deleted: Git's bytes and its exit
  pairs-reads       what `log --stat` of 100 commits over 2,000 files reads of the pack beyond plain `log`, a commit
  pairs-memory      what one more commit of it adds to the peak memory beyond plain `log`
  pairs-shapes-*    every way two trees can differ, each display and path selection as Git prints it
  pairs-faults-*    a changed directory that is missing or is no directory: refused in the words of before den#501

None of these rows judges time. Run through tools/env with the pinned Git.
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GUARD = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
# At most, for each commit of the log: reads of the pack, and bytes of peak memory.
READS, MEMORY = 11, 16384


def commit(mark, files, parents=(), gone=(), ref='main'):
    """A fast-import commit. files: path -> (mode, bytes), or (160000, a commit's name)."""
    out = [b'commit refs/heads/%s\nmark :%d\ncommitter A <a@example.invalid> %d +0000\ndata 2\nc\n' % (
        ref.encode(), mark, 1700000000 + 60 * mark)]
    out += [b'%s :%d\n' % (b'merge' if n else b'from', p) for n, p in enumerate(parents)]
    out += [b'D %s\n' % p.encode() for p in gone]
    for path, (mode, data) in files.items():
        if mode == '160000':
            out.append(b'M 160000 %s %s\n' % (data.encode(), path.encode()))
        else:
            out.append(b'M %s inline %s\ndata %d\n%s\n' % (mode.encode(), path.encode(), len(data), data))
    return b''.join(out) + b'\n'


def text(*words):
    return '100644', b''.join(b'%s\n' % str(w).encode() for w in words)


class Pairs:
    def __init__(self, den, base):
        self.git, self.den, self.base = os.environ['DEN_GIT'], den, base
        self.env, self.failed = dict(os.environ, LC_ALL='C', TZ='UTC0'), []
        mac = sys.platform == 'darwin'
        self.preload = 'DYLD_INSERT_LIBRARIES' if mac else 'LD_PRELOAD'
        self.library, self.parent = base / 'read-census.so', base / 'minimal-parent'
        shared = ['-dynamiclib'] if mac else ['-shared', '-fPIC']
        self.run('cc', '-O2', *shared, '-o', self.library, ROOT / 'tools/read-census.c', *([] if mac else ['-ldl']))
        self.run('cc', '-O2', '-o', self.parent, ROOT / 'tools/minimal-parent.c')

    def run(self, *argv, cwd=None, data=None):
        q = subprocess.run([str(a) for a in argv], cwd=cwd, env=self.env, input=data, capture_output=True, timeout=600)
        assert q.returncode == 0, (argv, q.stderr.decode(errors='replace')[-500:])
        return q.stdout.decode(errors='replace').strip()

    def g(self, repo, *argv, data=None):
        return self.run(*GUARD(self.git, *argv), cwd=repo, data=data)

    def row(self, name, ok, shown):
        print('PASS' if ok else 'FAIL', name, shown, flush=True)
        if not ok:
            self.failed.append(name)

    def imported(self, name, stream, loose=True):
        repo = self.base / name
        self.run(*GUARD(self.git, 'init', '-q', '-b', 'main', repo))
        keep = 'fastimport.unpackLimit=%d' % (10 ** 6 if loose else 0)
        self.g(repo, '-c', keep, 'fast-import', '--quiet', data=stream)
        return repo

    def both(self, repo, words):
        """Git's (exit, output) and den's, and den's error text."""
        a = subprocess.run(GUARD(self.git, *words), cwd=repo, env=self.env, capture_output=True, timeout=300)
        b = subprocess.run([self.den, *words], cwd=repo, env=self.env, capture_output=True, timeout=300)
        return (a.returncode, a.stdout), (b.returncode, b.stdout), b.stderr.decode(errors='replace').strip()

    def remove(self, repo, name):
        (repo / '.git/objects' / name[:2] / name[2:]).unlink()

    # -- the rows ---------------------------------------------------------
    def unread(self, directories):
        """Ten files to a directory; only the first three directories ever change."""
        files = {'d%03d/f%d' % (d, f): text(d, f) for d in range(directories) for f in range(10)}
        stream = (commit(1, files) + commit(2, {'d000/f1': text('two')}, [1]) + commit(3, {'d001/f2': text('three')}, [2])
                  + commit(4, {'d002/f3': text('side'), 'd001/f4': text('side')}, [2], ref='side')
                  + commit(5, {'d002/f3': text('side'), 'd001/f4': text('side'), 'd001/f2': text('merged')}, [3, 4]))
        repo = self.imported('unread-%d' % directories, stream)
        for line in self.g(repo, 'ls-tree', 'main').splitlines():
            _, kind, rest = line.split(' ', 2)
            name, path = rest.split('\t')
            if path not in ('d000', 'd001', 'd002'):
                assert kind == 'tree'
                self.remove(repo, name)
        wrong = []
        cases = ('show HEAD~', 'diff HEAD~2 HEAD', 'log --stat -n 2 HEAD~', 'log -p -n 2 HEAD~', 'show HEAD', 'show -c HEAD',
                 'diff -R HEAD~2 HEAD', 'diff -C HEAD~2 HEAD', 'diff HEAD~2 HEAD -- :!d001/f2', 'diff HEAD~2 HEAD -- d004')
        for words in cases:
            a, b, said = self.both(repo, words.split())
            assert a[0] == 0, (words, a)
            if a != b:
                wrong.append('%s: %s' % (words, said[:60] or 'other bytes'))
        self.row('pairs-unread-%d' % directories, not wrong, '%d of %d differ %s' % (len(wrong), len(cases), wrong[:2]))

    def long(self):
        """2,000 files, 100 to a directory, and 101 commits that each change one of them; whole in one pack."""
        files = {'d%d/f%d' % (n // 100, n): text(n) for n in range(2000)}
        stream = [commit(1, files)]
        for c in range(2, 103):
            n = c * 7919 % 2000
            stream.append(commit(c, {'d%d/f%d' % (n // 100, n): text('c', c)}, [c - 1]))
        repo = self.imported('long', b''.join(stream), loose=False)
        self.g(repo, 'repack', '-adfq', '--window=0', '--depth=0')
        a, b, said = self.both(repo, ['log', '--stat', '-n', '100'])
        assert a == b, said
        reads = [self.reads(repo, ['log', *stat, '-n', '100']) for stat in ([], ['--stat'])]
        each = (reads[1] - reads[0]) / 100
        self.row('pairs-reads', each <= READS, 'pack reads a commit=%.1f at most %d (%d and %d)' % (each, READS, *reads))
        peaks = [self.peak(repo, ['log', *stat, '-n', str(n)]) for stat in ([], ['--stat']) for n in (10, 100)]
        each = (peaks[3] - peaks[2] - peaks[1] + peaks[0]) * 1024 / 90
        self.row('pairs-memory', each <= MEMORY,
                 'bytes a commit=%.0f at most %d (peaks %s KiB)' % (each, MEMORY, peaks))

    def reads(self, repo, words):
        log = self.base / 'reads'
        log.unlink(missing_ok=True)
        env = dict(self.env, DEN_READ_LOG=str(log), **{self.preload: str(self.library)})
        q = subprocess.run([self.den, *words], cwd=repo, env=env, capture_output=True, timeout=300)
        lines = log.read_text().splitlines() if log.exists() else []
        assert q.returncode == 0 and len(lines) == 1, ('the read census was not loaded, or not once', q.returncode, lines)
        return int(lines[0].split()[4])

    def peak(self, repo, words):
        """The least peak resident memory of three runs, in KiB."""
        report, out = self.base / 'report', []
        for _ in range(3):
            self.run(self.parent, report, self.den, *words, cwd=repo)
            out.append(int(report.read_text().split()[1]))
        return min(out)

    def shapes(self):
        lines = list(range(60))
        before = {'same/x': text('same'), 'same/deep/y': text('same'), 'edit/f': text(1, 2, 3), 'edit/keep': text('k'),
                  'mode/f': text('mode'), 'link/f': text('target'), 'gone/f': text('gone'), 'gone/deep/g': text('gone'),
                  'dir-file/one': text('one'), 'dir-file/two': text('two'), 'file-dir': text('file'),
                  # A directory sorts as if its name ended in a slash: between a.b and a0.
                  'a/x': text('ax'), 'a.b': text('ab'), 'a0': text('a0'), 'b': text('b'), 'b.b': text('bb'), 'b0': text('b0'),
                  'old/f': text('f', *lines), 'old/g': text('g', *lines), 'copy/from': text('copy', *lines),
                  'sub': ('160000', '1' * 40), 'sub-same': ('160000', '3' * 40)}
        after = {'edit/f': text(1, 'two', 3), 'edit/new': text('new'), 'mode/f': ('100755', b'mode\n'),
                 'link/f': ('120000', b'target'), 'dir-file': text('now a file'), 'file-dir/f': text('file'),
                 'a': text('a file now'), 'a.b': text('ab2'), 'a0': text('a02'), 'b/x': text('b'), 'b.b': text('bb2'),
                 'b0': text('b02'), 'new/f': text('f', *lines), 'new/g': text('g', *lines, 'more'),
                 'copy/from': text('copy', *lines, 'x'), 'copy/to': text('copy', *lines), 'sub': ('160000', '2' * 40),
                 'made/deep/er/f': text('made')}
        gone = ['gone', 'dir-file', 'file-dir', 'a', 'b', 'old', 'link/f']
        stream = (commit(1, before) + commit(2, after, [1], gone) + commit(3, {'edit/f': text(1, 2, 'side'), 'edit/side': text('s'),
                                                                              'mode/f': text('other')}, [1], ref='side')
                  + commit(4, {'edit/f': text(1, 'two', 'side'), 'edit/side': text('s'), 'mode/f': ('100755', b'both\n'),
                               'made/deep/er/f': text('merged')}, [2, 3]))
        repo = self.imported('shapes', stream)
        displays = ([], ['--name-status'], ['--stat'], ['--numstat'], ['-R'], ['-M'], ['-C'], ['--no-renames', '--name-status'],
                    ['-R', '-C', '--name-status'], ['--name-status', '--ignore-submodules=all'])
        paths = ([], ['edit'], ['a'], ['a/x'], ['b'], [':!edit'], [':!a', ':!made/deep'], ['*.b'], ['dir-file'], ['file-dir/f'],
                 ['gone/deep', 'made'], ['same'], [':(icase)EDIT/F'], ['sub'])
        groups = {
            'diff': [['diff', *d, 'HEAD~2', 'HEAD~', '--', *p] for d in displays for p in paths],
            'trees': [['diff', *d, 'HEAD~2^{tree}', 'HEAD~^{tree}'] for d in displays] + [['diff', 'HEAD', 'HEAD']],
            'show': [['show', *d, c] for d in ([], ['--stat']) for c in ('HEAD~', 'HEAD~2', 'side')],
            'log': [['log', *d, 'HEAD'] for d in (['--stat'], ['-p'], ['-p', '--reverse'], ['-p', '--first-parent'])],
            'merge': [['show', 'HEAD'], ['show', '-c', 'HEAD'], ['show', '--cc', 'HEAD'], ['show', '--first-parent', 'HEAD'],
                      ['show', '--first-parent', '--stat', 'HEAD']],
        }
        for group, cases in groups.items():
            wrong = []
            for words in cases:
                a, b, said = self.both(repo, words)
                assert a[0] == 0, (words, a)
                if a != b:
                    wrong.append('%s: exit %d %s' % (' '.join(words), b[0], said[:80]))
            self.row('pairs-shapes-' + group, not wrong, '%d of %d differ %s' % (len(wrong), len(cases), wrong[:3]))

    def faults(self):
        files = {'d/deep/f': text('one'), 'd/g': text('g'), 'e/f': text('e')}
        stream = commit(1, files) + commit(2, {'d/deep/f': text('two')}, [1])
        for name, commits, path in (('old', 'HEAD~', 'd'), ('new', 'HEAD', 'd'), ('old-deep', 'HEAD~', 'd/deep'),
                                    ('new-deep', 'HEAD', 'd/deep')):
            repo = self.imported('fault-' + name, stream)
            self.remove(repo, self.g(repo, 'rev-parse', commits + ':' + path))
            self.fault(name, repo, ['HEAD~', 'HEAD'], 'fatal: not_found')
        repo = self.imported('fault-kind', stream)
        blob, was = self.g(repo, 'rev-parse', 'HEAD:d/g'), self.g(repo, 'rev-parse', 'HEAD^{tree}')

        def tree(name, mode='40000'):
            return self.g(repo, 'hash-object', '-w', '--literally', '-t', 'tree', '--stdin',
                          data=b'%s d\0' % mode.encode() + bytes.fromhex(name))
        self.fault('kind', repo, [was, tree(blob)], 'fatal: invalid_tree')
        self.fault('kind-reverse', repo, [tree(blob), was], 'fatal: invalid_tree')
        inside = self.g(repo, 'hash-object', '-w', '--literally', '-t', 'tree', '--stdin',
                        data=b'100644 .git\0' + bytes.fromhex(blob))
        self.fault('git-name', repo, [was, tree(inside)], 'fatal: invalid_tree')

    def fault(self, name, repo, ends, words):
        wrong = []
        for argv in (['diff', *ends], ['diff', '-R', *ends], ['diff', '--stat', *ends]):
            _, b, said = self.both(repo, argv)
            if b != (128, b'') or said != words:
                wrong.append('%s: exit %d %r' % (argv[1], b[0], said[:60]))
        self.row('pairs-faults-' + name, not wrong, '%s %s' % (words, wrong))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=['native', 'release'], required=True)
    args = parser.parse_args()
    den = ROOT / 'target' / args.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL pairs-input: build target/%s/den first' % args.tier)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        pairs = Pairs(str(den), Path(tmp).resolve())
        pairs.shapes()
        pairs.faults()
        pairs.unread(12)
        pairs.unread(120)
        pairs.long()
    print('tree-pairs: %d failures; zero skips' % len(pairs.failed), flush=True)
    return int(bool(pairs.failed))


if __name__ == '__main__':
    raise SystemExit(main())
