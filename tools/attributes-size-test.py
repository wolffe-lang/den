#!/usr/bin/env python3
"""Long attribute files, and long lines in them, beside the pinned Git.

    tools/env python3 -I tools/attributes-size-test.py --tier native|release [--binary DEN] [--only WORD]

Git reads an attributes file of less than 104,857,600 bytes, whatever is in it, and leaves a larger one out with a
warning. A line of 2,048 bytes or more is left out with a warning, unless it is a comment. Nothing is refused.

  CASE-COMMAND   exit, output, files and the set of warnings are Git's
  memory-*       the peak of a command, in copies of the attributes file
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
RULE = '*.b -diff\n'
TOP = 104857600
COMMANDS = {
    'add': ['add', 'n.b', 'n.x'], 'status': ['status', '--short'], 'diff': ['diff'], 'stat': ['diff', '--stat'],
    'show': ['show', 'other'], 'log': ['log', '-p', '-1', 'other'], 'commit': ['commit', '-qam', 'z'], 'checkout': ['checkout', '-q', 'other'],
    'switch': ['switch', '-q', 'other'], 'restore': ['restore', 'f.b'], 'staged': ['restore', '--staged', '.'], 'reset': ['reset', '-q', '--hard'],
    'stash': ['stash', '-q'], 'merge': ['merge', '-q', '-m', 'm', 'third'], 'revert': ['revert', '--no-edit', 'HEAD'],
    'pick': ['cherry-pick', 'third'], 'cached': ['diff', '--cached'], 'mixed': ['reset', '-q'], 'rm': ['rm', '-q', 'd/f.b'], 'file': ['checkout', '--', 'f.b'], 'one': ['diff', '--', 'f.b'],
    'ls': ['ls-files'], 'oneline': ['log', '--oneline'],
}
CHANGED = ('add', 'status', 'diff', 'stat', 'commit', 'restore', 'stash', 'reset', 'mixed', 'file', 'one')
FEW = ('add', 'status', 'diff', 'checkout', 'merge')


def long_line(size, start='*.x '):
    return start + 'a' * (size - len(start))


def padded(size, last=RULE):
    """Comment lines up to size bytes; the rule stands last, so that only a reader of the whole file knows it."""
    line = '# ' + 'c' * 1021 + '\n'
    room = size - len(last)
    whole = line * (room // 1024)
    rest = room - len(whole)
    return whole + ('#' * (rest - 1) + '\n' if rest else '') + last


def cases():
    # Not here: mv, for which Git reads attributes and may warn. den's mv reads none.
    top, every = '.gitattributes', tuple(COMMANDS)
    yield 'line-2047', {top: long_line(2047) + '\n' + RULE}, every
    yield 'line-2048', {top: long_line(2048) + '\n' + RULE}, every
    yield 'line-2047-crlf', {top: long_line(2047) + '\r\n' + RULE}, FEW
    yield 'line-2048-bom', {top: '\ufeff' + long_line(2045) + '\n' + RULE}, FEW
    yield 'line-2048-blank', {top: ' ' * 2048 + '\n' + RULE}, FEW
    yield 'line-2048-indented-comment', {top: '  #' + 'c' * 2100 + '\n' + RULE}, FEW
    yield 'line-2048-indented', {top: '  ' + long_line(2046) + '\n' + RULE}, FEW
    yield 'line-with-nul', {top: '*.x a\0' + 'b' * 3000 + '\n' + RULE}, FEW
    yield 'long-rule-left-out', {top: '*.b -diff' + ' ' * 2048 + '\n'}, every
    yield 'long-macro-left-out', {top: '[attr]' + 'm' * 2100 + ' -diff\n' + RULE}, FEW
    yield 'comment', {top: '#' + 'c' * 3000 + '\n' + RULE}, every
    yield 'last-line', {top: RULE + long_line(4000)}, every
    yield 'three-long', {top: long_line(3000) + '\n' + RULE + long_line(2048) + '\n\n' + long_line(9000) + '\n'}, every
    yield 'below', {'d/.gitattributes': long_line(2048) + '\n' + RULE}, every
    yield 'both', {top: long_line(2048) + '\n' + RULE, 'd/.gitattributes': RULE + long_line(2050) + '\n'}, every
    yield 'info', {'.git/info/attributes': long_line(2048) + '\n' + RULE}, every
    # commit -a takes the file out of the index first, and Git then has no attributes to read: den reads them and warns.
    yield 'index-only', {top: long_line(2048) + '\n' + RULE, 'absent': top}, tuple(x for x in every if x not in ('merge', 'commit'))
    yield 'rules-1-mib', {top: ''.join(f'*.y{i:07d} -diff\n' for i in range(70000)) + RULE}, FEW
    yield 'mib-and-1', {top: padded(1048577)}, every
    yield 'size-17-mb', {top: padded(17000000)}, every
    yield 'rules-4-mb', {top: ''.join(f'*.y{i:07d} -diff\n' for i in range(250000)) + RULE}, FEW
    yield 'two-17-mb', {top: padded(9000000), 'd/.gitattributes': padded(8500000)}, FEW
    yield 'info-17-mb', {'.git/info/attributes': padded(17000000)}, FEW
    yield 'under-the-top', {top: padded(TOP - 1)}, FEW
    yield 'at-the-top', {top: padded(TOP)}, FEW
    yield 'index-at-the-top', {top: padded(TOP), 'absent': top}, FEW[:4]
    yield 'grown-past-the-top', {top: RULE, 'grown': top}, ('add', 'status', 'checkout', 'one')
    yield 'below-at-the-top', {'d/.gitattributes': padded(TOP)}, FEW
    yield 'info-at-the-top', {'.git/info/attributes': padded(TOP)}, FEW


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        stamp = '2026-01-01T00:00:00Z'
        os.environ.update(GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp, GIT_EDITOR='true', GIT_PAGER='cat')
        self.meter = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.meter)], check=True)

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, '' if ok else json.dumps(detail)[:600], flush=True)

    def good(self, repo, *args):
        p = subprocess.run(FIXTURE['git_argv'](self.git, *args), cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
        assert p.returncode == 0, (args, p.stderr[-400:])
        return p.stdout

    def seed(self, files):
        repo = self.out / 'seed'
        shutil.rmtree(repo, ignore_errors=True)
        (repo / 'd').mkdir(parents=True)
        self.good(repo, 'init', '-q', '-b', 'main')
        for name, text in files.items():
            if name not in ('absent', 'grown'):
                (repo / name).parent.mkdir(exist_ok=True)
                (repo / name).write_text(text, newline='')
        for name in ('f.b', 'f.x', 'd/f.b', 'd/g.x'):
            (repo / name).write_text('one\n')
        self.good(repo, 'add', '-A')
        self.good(repo, 'commit', '-qm', 'one')
        for branch in ('other', 'third'):
            self.good(repo, 'checkout', '-q', '-b', branch, 'main')
            (repo / 'd/f.b').write_text(branch + '\n')
            (repo / 'd/g.x').write_text(branch + '\n')
            self.good(repo, 'commit', '-qam', branch)
        self.good(repo, 'checkout', '-q', 'main')
        (repo / 'f.x').write_text('main\n')
        self.good(repo, 'commit', '-qam', 'main')
        if 'absent' in files:
            (repo / files['absent']).unlink()
        if 'grown' in files:
            (repo / files['grown']).write_text(padded(TOP, '*.b diff\n'))
        return repo

    def run(self, tool, seed, name):
        repo = self.out / 'run'
        shutil.rmtree(repo, ignore_errors=True)
        shutil.copytree(seed, repo, symlinks=True)
        if name in CHANGED:
            for path in ('f.b', 'f.x', 'd/f.b'):
                (repo / path).write_text('two\n')
        if name == 'add':
            (repo / 'n.b').write_text('n\n')
            (repo / 'n.x').write_text('n\n')
        if name in ('staged', 'cached'):
            (repo / 'f.b').write_text('two\n')
            (repo / 'd/g.x').write_text('two\n')
            self.good(repo, 'add', 'f.b', 'd/g.x')
        argv = FIXTURE['git_argv'](tool, *COMMANDS[name]) if tool == self.git else [tool, *COMMANDS[name]]
        report = self.out / 'report'
        p = subprocess.run([str(self.meter), str(report), *argv], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
        said = p.stderr.decode('utf8', 'replace').splitlines()
        files = {str(f.relative_to(repo)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(repo.rglob('*'))
                 if f.is_file() and '.git' not in f.relative_to(repo).parts}
        report = report.read_text().split()
        seen = dict(exit=int(report[0]), out=hashlib.sha256(p.stdout).hexdigest()[:12], text=p.stdout[:160].decode('utf8', 'replace'), files=files,
                    warned=sorted({x for x in said if x.startswith('warning:')}), said=[x for x in said if not x.startswith('warning:')][:3],
                    staged=self.good(repo, 'ls-files', '-s').decode(), head=self.good(repo, 'rev-parse', 'HEAD^{tree}').decode())
        times = max([said.count(x) for x in set(said) if x.startswith('warning:')] or [0])
        return seen, times, int(report[1])

    def memory(self, size, seed, git_kib, name, copies):
        """Under the given copies of the file above the same command with a file of one rule."""
        seen, _, large = self.run(self.den, seed, name)
        base = self.base[name]
        most = base + int(copies * size / 1024)
        self.note(f'memory-{name}', seen['exit'] == 0 and large < most, den=large, below=most, git=git_kib, copies=round((large - base) * 1024 / size, 2))
        print(f'HELD memory-{name} den_kib={large} below={most} git_kib={git_kib} copies={(large - base) * 1024 / size:.2f}', flush=True)

    def all(self, only):
        for case, files, commands in cases():
            if only and only not in case:
                continue
            seed = self.seed(files)
            for name in commands:
                git, _, kib = self.run(self.git, seed, name)
                den, times, _ = self.run(self.den, seed, name)
                off = {k: (git[k], den[k]) for k in git if k not in ('text', 'said') and git[k] != den[k]}
                self.note(f'{case}-{name}', not off and times <= 1, off=off, times=times, said=den['said'])
                if case == 'size-17-mb' and name in ('add', 'status', 'diff', 'checkout'):
                    self.held = getattr(self, 'held', {})
                    self.held[name] = kib
            if case == 'size-17-mb':
                small = self.out / 'large'
                shutil.rmtree(small, ignore_errors=True)
                seed.rename(small)
                self.base = {}
                tiny = self.seed({'.gitattributes': RULE})
                for name in self.held:
                    self.base[name] = self.run(self.den, tiny, name)[2]
                for name, kib in self.held.items():
                    self.memory(17000000, small, kib, name, 1.5 if name == 'checkout' else 0.5)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    ap.add_argument('--only')
    a = ap.parse_args()
    out = ROOT / f'target/attributes-size-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all(a.only)
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/attributes-size-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'attributes-size ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
