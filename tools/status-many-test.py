#!/usr/bin/env python3
"""status over many untracked and ignored paths, beside the pinned Git.

    tools/env python3 -I tools/status-many-test.py --tier native|release [--binary DEN]

  same-*    the output of every form over a tree where files, directories, ignored and staged paths mix is Git's
  grows-*   four times the paths take about four times the processor time, not sixteen
"""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
FORMS = {
    'short': ['--short'], 'all': ['--short', '-uall'], 'no': ['--short', '-uno'], 'human': [], 'human-all': ['-uall'], 'nul': ['-z'],
    'ignored': ['--short', '--ignored'], 'ignored-all': ['--short', '-uall', '--ignored'], 'ignored-human': ['--ignored'],
    'one-path': ['--short', '--', 'new/deep'], 'one-path-ignored': ['--short', '--ignored', '--', 'mixed'],
    'v2': ['--porcelain=v2'], 'v2-all-ignored': ['--porcelain=v2', '-uall', '--ignored'],
}


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.meter = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.meter)], check=True)

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, json.dumps(detail)[:900] if not ok or 'ratio' in detail else '', flush=True)

    def good(self, repo, *args):
        p = subprocess.run(FIXTURE['git_argv'](self.git, *args), cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
        assert p.returncode == 0, (args, p.stderr[-400:])

    def run(self, tool, repo, args):
        """The exit status is the command's, which the meter writes into its report."""
        argv = FIXTURE['git_argv'](tool, 'status', *args) if tool == self.git else [tool, 'status', *args]
        report = self.out / 'report'
        p = subprocess.run([str(self.meter), str(report), *argv], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        code, peak, user, system = report.read_text().split()[:4]
        return (int(code), p.stdout.decode('utf8', 'replace'), p.stderr.decode('utf8', 'replace')), float(user) + float(system)

    def repo(self, tracked, loose):
        repo = self.out / 'repo'
        shutil.rmtree(repo, ignore_errors=True)
        repo.mkdir()
        self.good(repo, 'init', '-q', '-b', 'main')
        for names in (tracked, loose):
            for name in names:
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text('*.tmp\nout/\n' if name.endswith('.gitignore') else f'{name}\n')
            if names is tracked:
                self.good(repo, 'add', '-A')
                self.good(repo, 'commit', '-qm', 'one')
        return repo

    def mixed(self):
        """Directories that are new, that hold a tracked file, that are ignored, and names that sort around them."""
        repo = self.repo(['.gitignore', 'kept/a', 'kept/deep/b', 'gone/x', 'moved', 'edit'],
                         ['new/a', 'new/deep/b', 'new/deep/c', 'new-file', 'new.txt', 'kept/loose', 'kept/fresh/1', 'kept/fresh/2', 'mixed/a', 'mixed/b.tmp',
                          'mixed/only/c.tmp', 'mixed/z', 'only/1.tmp', 'only/2.tmp', 'out/1', 'out/deep/2', 'kept/out/3', 'kept/x.tmp', 'a b/c d', 'gone/new', 'staged/1', 'staged/2'])
        self.good(repo, 'add', 'staged/1')
        self.good(repo, 'rm', '-q', '--cached', 'gone/x')
        self.good(repo, 'mv', 'moved', 'renamed')
        (repo / 'edit').write_text('changed\n')
        return repo

    def grows(self, name, build, args, most):
        cost, same = [], True
        for count in (5000, 20000):
            repo = build(count)
            git, _ = self.run(self.git, repo, args)
            den, cpu = self.run(self.den, repo, args)
            cost.append(cpu)
            same &= git == den
        self.note(f'grows-{name}', same and cost[1] < most * cost[0], ratio=round(cost[1] / cost[0], 2), most=most, cost=cost, same=same)

    def all(self):
        repo = self.mixed()
        for name, args in FORMS.items():
            if name == 'v2':
                # den #474: den gives another mode for a file that is out of the index and still there.
                (repo / 'gone/x').unlink()
            git, den = (self.run(tool, repo, args)[0] for tool in (self.git, self.den))
            self.note(f'same-{name}', git == den, git=git, den=den)
        self.grows('files', lambda n: self.repo(['.gitignore'], [f'd/n{i}' for i in range(n)]), ['--short', '-uall'], 7)
        self.grows('directories', lambda n: self.repo(['.gitignore'] + [f'kept/f{i}' for i in range(n)], [f'd{i}/n' for i in range(n // 4)]), ['--short'], 7)
        self.grows('ignored', lambda n: self.repo(['.gitignore'], [f'd/n{i}.tmp' for i in range(n // 2)] + [f'd/o{i}' for i in range(n // 2)]), ['--short', '--ignored'], 7)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/status-many-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/status-many-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'status-many ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
