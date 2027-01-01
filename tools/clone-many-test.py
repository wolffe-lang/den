#!/usr/bin/env python3
"""A clone of a local path over a store of any number of files, by den and by the pinned Git.

    tools/env python3 -I tools/clone-many-test.py --tier native|release [--binary DEN] [--only WORD]

  files-100001   more loose objects than den once copied: the clone holds every file, with its bytes, as Git's copy does
  files-growth   the peak for 40,000 files is less than a MiB over the peak for 4,000
  tagged-large   a tag on a file of 17 MB: the clone has the tag, and the file is not read to learn its type
  tagged-deep    a tag of a tag of a commit: each tool's clone lists the same refs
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


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.meter = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.meter)], check=True)
        os.environ.update(GIT_AUTHOR_DATE='2026-03-01T00:00:00Z', GIT_COMMITTER_DATE='2026-03-01T00:00:00Z')

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, json.dumps(detail)[:900], flush=True)

    def good(self, repo, *args, data=b''):
        p = subprocess.run(FIXTURE['git_argv'](self.git, *args), cwd=repo, input=data, capture_output=True, timeout=900)
        assert p.returncode == 0, (args[:4], p.stderr[-300:])
        return p.stdout

    def source(self, loose=0):
        """One commit, and that many loose objects beside its own."""
        repo = self.out / 'source'
        shutil.rmtree(repo, ignore_errors=True)
        repo.mkdir()
        self.good(repo, 'init', '-q', '-b', 'main')
        self.good(repo, 'commit', '-q', '--allow-empty', '-m', 'one')
        store = repo / '.git/objects'
        for i in range(loose):
            body = b'%d\n' % i
            raw = b'blob %d\0' % len(body) + body
            name = hashlib.sha1(raw).hexdigest()
            (store / name[:2]).mkdir(exist_ok=True)
            (store / name[:2] / name[2:]).write_bytes(zlib.compress(raw, 1))
        return repo

    def clone(self, tool, repo):
        """exit, error text, the peak in KiB, and the copy"""
        to = self.out / 'copy'
        shutil.rmtree(to, ignore_errors=True)
        args = ['clone', '-q', str(repo), str(to)]
        if tool == self.git:
            args.insert(1, '--no-hardlinks')
        argv = FIXTURE['git_argv'](tool, *args) if tool == self.git else [tool, *args]
        report = self.out / 'report'
        p = subprocess.run([str(self.meter), str(report), *argv], stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        words = report.read_text().split()
        return int(words[0]), p.stderr.decode()[-300:], int(words[1]), to

    def held(self, repo):
        """Every file of the store, by name, size and digest, as one digest."""
        store, all_of, count = repo / '.git/objects', hashlib.sha256(), 0
        for path in sorted(p for p in store.rglob('*') if p.is_file()):
            data, count = path.read_bytes(), count + 1
            all_of.update(f'{path.relative_to(store)} {len(data)} {hashlib.sha1(data).hexdigest()}\n'.encode())
        return [count, all_of.hexdigest()]

    def refs(self, repo):
        return self.good(repo, 'for-each-ref', '--format=%(refname) %(objectname) %(objecttype)').decode().split('\n')

    def many(self):
        repo = self.source(100001)
        want = self.held(repo)
        seen = []
        for tool in (self.git, self.den):
            status, err, kib, to = self.clone(tool, repo)
            seen.append(dict(exit=status, err=err, kib=kib, same=to.exists() and self.held(to) == want))
        self.note('files-100001', all(s['exit'] == 0 and s['same'] for s in seen), files=want[0], git=seen[0], den=seen[1])
        shutil.rmtree(self.out / 'copy', ignore_errors=True)
        shutil.rmtree(repo)

    def growth(self):
        peaks = []
        for count in (4000, 40000):
            status, err, kib, _ = self.clone(self.den, self.source(count))
            peaks.append([count, status, err, kib])
        self.note('files-growth', all(p[1] == 0 for p in peaks) and peaks[1][3] - peaks[0][3] < 1024, peaks=peaks)

    def tagged(self, name, repo):
        seen = []
        for tool in (self.git, self.den):
            status, err, kib, to = self.clone(tool, repo)
            seen.append(dict(exit=status, err=err, kib=kib, refs=self.refs(to) if status == 0 else None))
        bounded = name != 'tagged-large' or seen[1]['kib'] < 16384
        self.note(name, seen[0]['exit'] == seen[1]['exit'] == 0 and seen[0]['refs'] == seen[1]['refs'] and bounded, git=seen[0], den=seen[1])

    def large(self):
        repo = self.source()
        data = hashlib.shake_256(b'large').digest(17 << 20)
        name = self.good(repo, 'hash-object', '-w', '--stdin', data=data).decode().strip()
        self.good(repo, 'tag', 'large', name)
        self.tagged('tagged-large', repo)

    def deep(self):
        repo = self.source()
        self.good(repo, 'tag', '-a', '-m', 'first', 'first')
        self.good(repo, 'tag', '-a', '-m', 'second', 'second', 'first')
        self.tagged('tagged-deep', repo)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', required=True)
    parser.add_argument('--binary')
    parser.add_argument('--only', default='')
    a = parser.parse_args()
    rows = Rows(Path(a.binary or ROOT / 'target' / a.tier / 'den').resolve(), ROOT / 'target/runs' / f'clone-many-{a.tier}')
    for name, row in (('files-100001', rows.many), ('files-growth', rows.growth), ('tagged-large', rows.large), ('tagged-deep', rows.deep)):
        if a.only in name:
            row()
    shutil.rmtree(rows.out)
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / 'target' / f'clone-many-{a.tier}.json').write_text(json.dumps(rows.rows, indent=1) + '\n')
    print(f'clone-many ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}', flush=True)
    return 1 if failed or not rows.rows else 0


if __name__ == '__main__':
    sys.exit(main())
