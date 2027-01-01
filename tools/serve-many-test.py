#!/usr/bin/env python3
"""Serving a clone of many small objects reads each part of the pack's index about once (den#620).

The repository is one commit of 120,000 files of their own number, 1,000 to a directory, with every object whole in a
pack: 120,122 objects. Its names take more room than the index pages a reader keeps. den's upload-pack answers a request
written here, and tools/read-census.c counts what it reads of the index and of the pack from outside. None of these rows
judges time.

  serve-many-same         Git clones it from den: the same names, and `git fsck --full` finds nothing
  serve-many-index        at most two index reads for each 1,000 bytes of its names, CRCs and offsets
  serve-many-pack         at most one pack read for 50 objects
  serve-many-packs        the same objects spread over three packs: both bounds again
  serve-many-memory       over those three packs, what one more object adds to den's peak memory
  serve-few               one commit more, for a client that has the first: no more is read than before den#620
  serve-many-first-fault  a tree with two faults, either kind first: den names the one it meets first, and sends nothing

Run through tools/env with the pinned Git.
"""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GUARD = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
FILES = 120000
# Bytes of den's peak for one more object of these, over three packs: 558 at 50cbd2ac, and 319 since.
MEMORY = 400
# For serve-few: reads of the index, bytes of it, and reads of the pack. 849, 458,824 and 529 at 50cbd2ac; which pack is
# asked first, and so the first figure, follows the directory's order.
FEW = (1000, 1000000, 600)


def packet(text):
    return b'%04x' % (len(text) + 4) + text


def asked(wants, haves=()):
    """A protocol version 2 fetch that is done asking (gitprotocol-v2(5))."""
    lines = [b'ofs-delta\n'] + [b'want %s\n' % w.encode() for w in wants] + [b'have %s\n' % h.encode() for h in haves]
    return packet(b'command=fetch') + b'0001' + b''.join(map(packet, lines)) + packet(b'done\n') + b'0000'


def imported(count):
    out = []
    for n in range(count):
        body = b'%d\n' % n
        out.append(b'blob\nmark :%d\ndata %d\n%s\n' % (n + 1, len(body), body))
    out.append(b'commit refs/heads/main\ncommitter A <a@example.invalid> 1767225600 +0000\ndata 1\nx\n')
    out += [b'M 100644 :%d %d/%d\n' % (n + 1, n // 1000, n) for n in range(count)]
    return b''.join(out)


def pages(objects):
    """1,000-byte pages of an index's names (20 bytes), CRCs and offsets (4 each)."""
    return sum((objects * each + 999) // 1000 for each in (20, 4, 4))


class Serve:
    def __init__(self, den, base):
        self.git, self.den, self.base = os.environ['DEN_GIT'], den, base
        self.env = dict(os.environ, GIT_PROTOCOL='version=2', TMPDIR=str(base / 'tmp'))
        (base / 'tmp').mkdir()
        self.failed = []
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

    def g(self, *argv, cwd=None, data=None):
        return self.run(*GUARD(self.git, *argv), cwd=cwd, data=data)

    def row(self, name, ok, shown):
        print('PASS' if ok else 'FAIL', name, shown, flush=True)
        if not ok:
            self.failed.append(name)

    def bare(self, name):
        repo = self.base / name
        self.g('init', '-q', '--bare', '-b', 'main', repo)
        return repo

    def many(self, name, count):
        repo = self.bare(name)
        self.g('-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', cwd=repo, data=imported(count))
        return repo

    def spread(self, name, source, packs):
        """source's objects in several packs, each holding every packs-th name."""
        repo = self.bare(name)
        names = self.names(source)
        for k in range(packs):
            self.g('pack-objects', '-q', '--window=0', repo / 'objects/pack/pack', cwd=source,
                   data='\n'.join(names[k::packs] + ['']).encode())
        self.g('update-ref', 'refs/heads/main', self.g('rev-parse', 'main', cwd=source), cwd=repo)
        assert len(list((repo / 'objects/pack').glob('*.idx'))) == packs and self.names(repo) == names
        return repo

    def names(self, repo):
        return self.g('cat-file', '--batch-all-objects', '--batch-check=%(objectname)', cwd=repo).splitlines()

    def answer(self, repo, request, env=None, argv=()):
        return subprocess.run([*map(str, argv), self.den, 'upload-pack', str(repo)], input=request,
                              env=dict(self.env, **(env or {})), capture_output=True, timeout=600)

    def reads(self, repo, request):
        """den's reads of the index, the bytes they gave, and its reads of the pack, for its whole answer."""
        log = self.base / 'reads'
        log.unlink(missing_ok=True)
        q = self.answer(repo, request, {self.preload: str(self.library), 'DEN_READ_LOG': str(log)})
        assert q.returncode == 0 and b'PACK' in q.stdout[:2000], (q.returncode, q.stderr[-300:])
        lines = log.read_text().splitlines() if log.exists() else []
        assert len(lines) == 1, ('the read census was not loaded, or not once', lines)
        words = lines[0].split()
        return int(words[1]), int(words[2]), int(words[4])

    def peak(self, repo, request):
        """den's peak resident memory in KiB, the least of three runs."""
        report, out = self.base / 'report', []
        for _ in range(3):
            q = self.answer(repo, request, argv=[self.parent, report])
            words = report.read_text().split()
            assert q.returncode == 0 and words[0] == '0', (q.returncode, words, q.stderr[-300:])
            out.append(int(words[1]))
        return min(out)

    # -- the rows ---------------------------------------------------------
    def whole(self, repo, packs):
        """The repository's names, and its index and pack reads, each with the most allowed."""
        names, tip = self.names(repo), self.g('rev-parse', 'main', cwd=repo)
        index, _, pack = self.reads(repo, asked([tip]))
        return names, (index, 2 * packs * pages(len(names) // packs + 1)), (pack, len(names) // 50)

    def one_pack(self, repo):
        names, index, pack = self.whole(repo, 1)
        assert len(names) == FILES + FILES // 1000 + 2
        to = self.base / 'clone.git'
        said, same = [], False
        for argv, cwd in ((('clone', '-q', '--bare', '-u', '%s upload-pack' % self.den, repo.as_uri(), to), None),
                          (('fsck', '--full'), to)):
            words = [str(a) for a in GUARD(self.git, *argv)]
            q = subprocess.run(words, cwd=cwd, env=self.env, capture_output=True, timeout=600)
            lines = (q.stdout + q.stderr).decode(errors='replace').splitlines()
            said += [l for l in lines if not l.startswith('notice: ')]
            if q.returncode:
                said.append('%s: exit %d' % (argv[0], q.returncode))
                break
        else:
            same = self.names(to) == names
        self.row('serve-many-same', same and not said, 'objects=%d git: %s' % (len(names), said[:3] or 'clean'))
        self.row('serve-many-index', 0 < index[0] <= index[1], 'reads=%d at most %d' % index)
        self.row('serve-many-pack', 0 < pack[0] <= pack[1], 'reads=%d at most %d' % pack)

    def three_packs(self, repo):
        three = self.spread('three.git', repo, 3)
        _, index, pack = self.whole(three, 3)
        self.row('serve-many-packs', 0 < index[0] <= index[1] and 0 < pack[0] <= pack[1],
                 'index reads=%d at most %d, pack reads=%d at most %d' % (*index, *pack))
        half = self.spread('half-three.git', self.many('half.git', FILES // 2), 3)
        counts, peaks = [], []
        for r in (half, three):
            counts.append(len(self.names(r)))
            peaks.append(self.peak(r, asked([self.g('rev-parse', 'main', cwd=r)])))
        each = (peaks[1] - peaks[0]) * 1024 / (counts[1] - counts[0])
        self.row('serve-many-memory', 0 < each <= MEMORY,
                 'bytes for each object=%.0f at most %d (peaks %d and %d KiB)' % (each, MEMORY, *peaks))

    def few(self, repo):
        first = self.g('rev-parse', 'main', cwd=repo)
        self.g('-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet', cwd=repo, data=(
            b'commit refs/heads/main\ncommitter A <a@example.invalid> 1767225700 +0000\ndata 1\ny\n'
            b'from refs/heads/main^0\nM 100644 inline 7/7000\ndata 4\nnew\n\n'))
        got = self.reads(repo, asked([self.g('rev-parse', 'main', cwd=repo)], [first]))
        self.row('serve-few', all(0 < n <= most for n, most in zip(got, FEW)),
                 'index reads=%d bytes=%d, pack reads=%d; at most %d, %d and %d' % (*got, *FEW))

    def first_fault(self):
        repo = self.bare('faults.git')

        def write(kind, data):
            return self.g('hash-object', '-w', '--literally', '-t', kind, '--stdin', cwd=repo, data=data)
        blob, tree = write('blob', b'a file\n'), write('tree', b'')
        low, high = '0' * 39 + '1', 'f' * 40
        assert low < tree < high
        # Each: what two entries of one tree say they name, and do name; and the word den refuses with.
        cases = {
            'a tree called a file, then no such tree': ((('100644', tree), ('40000', high)), 'invalid'),
            'no such file, then a file called a tree': ((('100644', high), ('40000', blob)), 'not_found'),
            'a file called a tree, then no such file': ((('40000', blob), ('100644', low)), 'invalid'),
            'no such tree, then a tree called a file': ((('40000', high), ('100644', tree)), 'not_found'),
            'no such file, then a tree called a file': ((('100644', high), ('100644', tree)), 'not_found'),
            'a tree called a file, then no such file': ((('100644', tree), ('100644', low)), 'invalid'),
        }
        tips = {}
        for n, (title, (entries, _)) in enumerate(cases.items()):
            root = write('tree', b''.join(b'%s %c\0' % (mode.encode(), 97 + k) + bytes.fromhex(name)
                                          for k, (mode, name) in enumerate(entries)))
            tips[title] = write('commit', b'tree %s\nauthor A <a@example.invalid> %d +0000\n'
                                b'committer A <a@example.invalid> %d +0000\n\nx\n' % (root.encode(), n, n))
        names = self.names(repo)
        self.g('pack-objects', '-q', repo / 'objects/pack/pack', cwd=repo, data='\n'.join(names + ['']).encode())
        self.g('prune-packed', '-q', cwd=repo)
        for n, (title, (_, word)) in enumerate(cases.items()):
            (repo / 'refs/heads/main').write_text(tips[title] + '\n')
            q = self.answer(repo, asked([tips[title]]))
            said = q.stderr.decode(errors='replace').strip()
            self.row('serve-many-first-fault-%d' % (n + 1),
                     q.returncode != 0 and word in said and b'packfile' not in q.stdout,
                     '%s: exit=%d %r' % (title, q.returncode, said))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=['native', 'release'], required=True)
    args = parser.parse_args()
    den = ROOT / 'target' / args.tier / 'den'
    if not den.is_file():
        raise SystemExit('FAIL serve-many-input: build target/%s/den first' % args.tier)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        serve = Serve(str(den), Path(tmp).resolve())
        serve.first_fault()
        repo = serve.many('many.git', FILES)
        serve.one_pack(repo)
        serve.three_packs(repo)
        serve.few(repo)
    print('serve-many: %d failures; zero skips' % len(serve.failed), flush=True)
    return int(bool(serve.failed))


if __name__ == '__main__':
    raise SystemExit(main())
