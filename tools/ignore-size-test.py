#!/usr/bin/env python3
"""Large ignore files, and many paths asked at once, beside the pinned Git.

    tools/env python3 -I tools/ignore-size-test.py --tier native|release [--binary DEN] [--only WORD]

Git leaves out a .gitignore of 104,857,600 bytes or more with a warning, and is fatal for info/exclude or
core.excludesFile of that size. Every smaller file is read, whatever the length of its lines.

  CASE-PLACE-COMMAND   exit, output, warnings and what was staged are Git's
  stdin-*              check-ignore --stdin answers any number of paths
  memory-*             bytes for each further path, rule or directory
  once-*               processor time shows that an ignore file is read once, not for each path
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

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
RULE = '*.b\n'
TOP = 104857600
PLACES = {'root': '.gitignore', 'below': 'd/.gitignore', 'info': '.git/info/exclude', 'global': '.git/rules'}
COMMANDS = {'status': ['status', '--short', '-uall'], 'add': ['add', '.'], 'check': ['check-ignore', '-v', 'a.b', 'd/a.b', 'a.c']}


def padded(size, last=RULE):
    """Comment lines up to size bytes; the rule stands last, so that only a reader of the whole file knows it."""
    line = '# ' + 'c' * 1021 + '\n'
    room = size - len(last)
    whole = line * (room // 1024)
    rest = room - len(whole)
    return whole + ('#' * (rest - 1) + '\n' if rest else '') + last


def rules(count):
    return ''.join(f'*.y{i:07d}\n' for i in range(count)) + RULE


def cases():
    yield 'long-line', 'x' * 100000 + '\n' + RULE, tuple(PLACES)
    yield 'long-rule', '!' + 'x' * 100000 + '\n' + '*' * 50000 + '.b\n', ('root',)
    yield 'mib-16', padded(16777216), ('root',)
    yield 'mib-16-and-1', padded(16777217), tuple(PLACES)
    yield 'size-17-mb', padded(17000000), tuple(PLACES)
    yield 'rules-40000', rules(40000), tuple(PLACES)
    yield 'under-the-top', padded(TOP - 1), ('root', 'global')
    yield 'at-the-top', padded(TOP), tuple(PLACES)


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.meter = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.meter)], check=True)

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, '' if ok else json.dumps(detail)[:600], flush=True)

    def good(self, repo, *args):
        p = subprocess.run(FIXTURE['git_argv'](self.git, *args), cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
        assert p.returncode == 0, (args, p.stderr[-400:])
        return p.stdout

    def repo(self, place='root', text=RULE):
        repo = self.out / 'repo'
        shutil.rmtree(repo, ignore_errors=True)
        (repo / 'd').mkdir(parents=True)
        self.good(repo, 'init', '-q', '-b', 'main')
        if place == 'global':
            self.good(repo, 'config', 'core.excludesFile', PLACES[place])
        for name in ('a.b', 'a.c', 'd/a.b', 'd/a.c'):
            (repo / name).write_text('x\n')
        (repo / PLACES[place]).parent.mkdir(exist_ok=True)
        (repo / PLACES[place]).write_text(text)
        return repo

    def run(self, tool, repo, args, data=b''):
        """The exit status is the command's, which the meter writes into its report."""
        argv = FIXTURE['git_argv'](tool, *args) if tool == self.git else [tool, *args]
        report = self.out / 'report'
        p = subprocess.run([str(self.meter), str(report), *argv], cwd=repo, input=data, capture_output=True, timeout=600)
        status, peak, user, system = report.read_text().split()[:4]
        seen = dict(exit=int(status), out=hashlib.sha256(p.stdout).hexdigest()[:12], text=p.stdout[:120].decode('utf8', 'replace'),
                    err=p.stderr.decode('utf8', 'replace')[:300])
        return seen, int(peak), float(user) + float(system)

    def same(self, name, repo, args, data=b''):
        seen = []
        for tool in (self.git, self.den):
            got = self.run(tool, repo, args, data)[0]
            got['staged'] = self.good(repo, 'ls-files', '-s').decode()[:400]
            (repo / '.git/index').unlink(missing_ok=True)
            seen.append(got)
        self.note(name, seen[0] == seen[1], git=seen[0], den=seen[1])

    def grown(self, name, few, many, count, most):
        """Bytes of peak memory for each of count more things, den's beside Git's."""
        cost = []
        for tool in (self.git, self.den):
            peaks = []
            for setup, args, data in (few, many):
                seen, peak, _ = self.run(tool, setup(), args, data)
                assert tool == self.den or seen['exit'] in (0, 1), seen
                peaks.append(peak if seen['exit'] in (0, 1) else 1 << 30)
            cost.append((peaks[1] - peaks[0]) * 1024 / count)
        self.note(f'memory-{name}', cost[1] < most, git=cost[0], den=cost[1], most=most)
        print(f'HELD memory-{name} den_bytes={cost[1]:.1f} below={most} git_bytes={cost[0]:.1f}', flush=True)

    def once(self, name, setup, args, data, size, most):
        """The same paths with a small file and with a large one, den's processor time."""
        cost = []
        for text in (RULE, padded(size)):
            seen, _, cpu = self.run(self.den, setup(text), args, data)
            assert seen['exit'] in (0, 1), seen
            cost.append(cpu)
        self.note(f'once-{name}', cost[1] < most * cost[0], cost=cost, ratio=round(cost[1] / cost[0], 2), most=most)

    def many(self, text):
        repo = self.repo(text=text)
        for i in range(1000):
            (repo / f'd/n{i}').write_text(f'{i}\n')
        return repo

    def nested(self, count):
        repo = self.repo(text=rules(2000))
        for i in range(count):
            (repo / f'n{i}').mkdir()
            (repo / f'n{i}/.gitignore').write_text('/own\n')
            (repo / f'n{i}/f').write_text('x\n')
        return repo

    def all(self, only):
        for case, text, places in cases():
            for place in places:
                if only and only not in f'{case}-{place}':
                    continue
                repo = self.repo(place, text)
                for name, args in COMMANDS.items():
                    self.same(f'{case}-{place}-{name}', repo, args)
        if only and only not in 'stdin memory once':
            return
        path = b'some/long/path/to/a/file.c\n'
        repo = self.repo()
        for name, count in (('few', 3), ('1-mb', 37000), ('17-mb', 630000)):
            data = path * count + b'a.b\n' + b'd/a.b\n'
            self.same(f'stdin-{name}', repo, ['check-ignore', '--stdin'], data)
            self.same(f'stdin-{name}-nul', repo, ['check-ignore', '-v', '-n', '--stdin', '-z'] if count < 9 else ['check-ignore', '--stdin', '-z'], data.replace(b'\n', b'\0'))
        self.same('stdin-none', repo, ['check-ignore', '--stdin'])
        self.same('stdin-last-without-end', repo, ['check-ignore', '--stdin'], b'a.c\na.b')
        self.same('stdin-quiet-many', repo, ['check-ignore', '-q', '--stdin'], b'a.c\na.b\n')
        self.same('stdin-quiet-none', repo, ['check-ignore', '-q', '--stdin'], b'a.c\nd/a.c\n')
        self.same('stdin-long-path', repo, ['check-ignore', '--stdin'], b'x/' * 300 + b'a.b\na.b\n')
        ask = ['check-ignore', '--stdin']
        self.grown('path', (self.repo, ask, path * 10000), (self.repo, ask, path * 40000), 30000, 8)
        status = COMMANDS['status']
        self.grown('rule', (lambda: self.repo(text=rules(1)), status, b''), (lambda: self.repo(text=rules(40000)), status, b''), 40000, 620)
        self.grown('directory', (lambda: self.nested(50), status, b''), (lambda: self.nested(150), status, b''), 100, 13000)
        self.once('check', lambda text: self.repo(text=text), ask, path * 2000, 200000, 3)
        self.once('add', self.many, ['add', '.'], b'', 1000000, 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    ap.add_argument('--only')
    a = ap.parse_args()
    out = ROOT / f'target/ignore-size-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all(a.only)
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/ignore-size-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'ignore-size ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
