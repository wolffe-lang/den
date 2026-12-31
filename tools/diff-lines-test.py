#!/usr/bin/env python3
"""Patches and merges of files with more than 2,000 differing lines, against the pinned Git.

    tools/env python3 -I tools/diff-lines-test.py --tier native|release [--binary DEN]

  exact-*    den's patch is Git's, byte for byte: the script has no choices
  script-*   files whose lines repeat or moved: `git apply` turns the old file into
             the new one with den's patch, which may hold at most a fifth more
             changed lines than Git's, and peaks below a stated size
  merge-*    a side with thousands of changed lines merges to Git's tree
  blame-*    a rewrite of thousands of lines is attributed as Git does it
"""
import argparse
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
WORDS = ['if x {', '}', '', '    return', 'else', '    call(a)', '    call(b)', 'end']


def numbered(count, word='line'):
    return [f'{word} {i}' for i in range(count)]


def shapes():
    """name, old lines, new lines, exact."""
    base = numbered(6000)
    yield 'every-other', base, [x + (' changed' if i % 2 else '') for i, x in enumerate(base)], True
    yield 'rewritten', base, numbered(6000, 'other'), True
    yield 'appended', base[:3], base[:3] + numbered(100000, 'more'), True
    yield 'emptied-to-one', numbered(50000), ['one'], True
    yield 'two-blocks', base, base[:2000] + numbered(3000, 'first') + base[2000:4000] + numbered(3000, 'second') + base[4000:], True
    yield 'at-2000', base, base[:1000] + numbered(1000, 'new') + base[2000:], True
    yield 'at-2001', base, base[:1000] + numbered(1001, 'new') + base[2000:], True
    rng = random.Random(20250701)
    yield 'block-moved', base, base[3000:] + base[:3000], False
    code = [rng.choice(WORDS) if i % 3 else f'name_{i}' for i in range(30000)]
    edited = [f'renamed_{i}' if i % 3 == 0 and rng.random() < .3 else x for i, x in enumerate(code) if rng.random() > .05]
    yield 'code', code, edited, False
    few = [rng.choice(WORDS) for _ in range(20000)]
    yield 'few-kinds', few, [rng.choice(WORDS) for _ in range(20000)], False
    yield 'few-kinds-grown', few, few[:7000] + [rng.choice(WORDS) for _ in range(9000)] + few[7000:], False
    mixed = base[:]
    rng.shuffle(mixed)
    yield 'shuffled', base, mixed, False
    yield 'one-line-many-times', ['same'] * 30000, ['same'] * 12000 + ['x'] + ['same'] * 9000, False


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.parent = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.parent)], check=True)

    def run(self, tool, args, repo):
        report = self.out / 'report'
        p = subprocess.run([str(self.parent), str(report), tool, *map(str, args)], cwd=repo, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=900)
        status, peak = report.read_text().split()[:2]
        return int(status), p.stdout, p.stderr, int(peak)

    def good(self, args, repo):
        status, out, err, _ = self.run(self.git, args, repo)
        assert status == 0, (args, err)
        return out

    def fresh(self, name):
        repo = self.out / name
        shutil.rmtree(repo, ignore_errors=True)
        repo.mkdir()
        self.good(['init', '-q'], repo)
        return repo

    def commit(self, repo, lines, message, name='f'):
        (repo / name).write_text(''.join(x + '\n' for x in lines))
        self.good(['add', name], repo)
        self.good(['commit', '-qm', message], repo)

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, json.dumps(detail)[:500], flush=True)

    def patch(self, name, old, new, exact):
        repo = self.fresh('patch')
        self.commit(repo, old, 'old')
        self.commit(repo, new, 'new')
        args = ['diff', 'HEAD~1', 'HEAD', '--', 'f']
        want, got = self.run(self.git, args, repo), self.run(self.den, args, repo)
        size = [len(re.findall(rb'^[-+](?![-+]{2} [ab/])', x[1], re.M)) for x in (want, got)]
        detail = dict(status=got[0], git_lines=size[0], den_lines=size[1], git_kib=want[3], den_kib=got[3],
                      err=got[2].decode()[:200])
        if exact:
            self.note(f'exact-{name}', got[:2] == want[:2], **detail)
            return
        self.good(['checkout', '-q', 'HEAD~1'], repo)
        (repo / 'p').write_bytes(got[1])
        applied = self.run(self.git, ['apply', 'p'], repo) if got[0] == 0 else (1,)
        whole = applied[0] == 0 and (repo / 'f').read_text() == ''.join(x + '\n' for x in new)
        self.note(f'script-{name}', whole and size[1] * 5 <= size[0] * 6 and got[3] < 65536, applies=whole, **detail)

    def merge(self, name, base, ours, theirs):
        trees = []
        for tool in (self.git, self.den):
            repo = self.fresh('merge')
            self.commit(repo, base, 'base')
            self.good(['branch', 'side'], repo)
            self.commit(repo, ours, 'ours')
            self.good(['checkout', '-q', 'side'], repo)
            self.commit(repo, theirs, 'theirs')
            self.good(['checkout', '-q', 'main'], repo)
            status, _, err, _ = self.run(tool, ['merge', '-q', '--no-edit', 'side'], repo)
            trees.append((status, self.good(['rev-parse', 'HEAD^{tree}'], repo), (repo / 'f').read_bytes()))
        self.note(f'merge-{name}', trees[0] == trees[1], status=trees[1][0], err=err.decode()[:200])

    def all(self):
        for shape in shapes():
            self.patch(*shape)
        base = numbered(6000)
        self.merge('changed-and-appended', base, ['first'] + base[1:], base[:3000] + numbered(3000, 'new'))
        self.merge('conflict', base, base[:3000] + numbered(3000, 'ours'), base[:3000] + numbered(3000, 'theirs'))
        repo = self.fresh('blame')
        self.commit(repo, base, 'old')
        self.commit(repo, [x + (' changed' if i % 2 else '') for i, x in enumerate(base)], 'new')
        want, got = (self.run(tool, ['blame', 'f'], repo) for tool in (self.git, self.den))
        self.note('blame-every-other', got[:2] == want[:2], status=got[0], err=got[2].decode()[:200])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/diff-lines-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/diff-lines-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'diff-lines ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
