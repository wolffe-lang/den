#!/usr/bin/env python3
"""Peak memory of `mv` as it moves more of the same repository.

`mv` rebuilt the whole index twice for each file it moved. It must change it once.

  mv-slope-N   N files: moving a directory of 100 may not peak more than 2 MiB above moving one file
  mv-every     moving every directory of 1,024 files into a new one: at most 8 MiB above moving one file
  mv-force     `mv -f` over a tracked file; mv-into, two files into a directory; mv-back, a directory moved
               and moved back; mv-child and mv-parent, a file and its own directory, which Git refuses
               before it moves anything: the results alone

Each command runs beside Git in a fresh copy of one repository. The exit, both outputs, the index
entries, the tree they make and the files left must be Git's, and every entry's stat must be fresh.
Peaks are read through minimal-parent.c, so each is the program's own."""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RM = runpy.run_path(str(ROOT / 'tools/rm-scale-test.py'), run_name='shared')
SLOPE_KIB, EVERY_KIB = 2048, 8192


def take(a, n, program, commands):
    """The commands one after another in a fresh copy: the last one's peak in KiB, and everything they left."""
    repo, report, seen = a.work / 'copy', a.work / 'usage', []
    shutil.rmtree(repo, ignore_errors=True)
    shutil.copytree(RM['seed'](a, n), repo)
    RM['git'](a, repo, 'update-index', '-q', '--refresh')
    (repo / 'all').mkdir()
    for words in commands:
        report.unlink(missing_ok=True)
        p = subprocess.run([a.parent, '--timeout', '120', report, program, 'mv', *words], cwd=repo,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
        assert p.returncode == 0, ('minimal parent', p.returncode, p.stderr[-300:])
        status, peak = report.read_text().split()[:2]
        seen.append((status, p.stdout, p.stderr))
    left = sorted((str(x.relative_to(repo)), x.read_bytes()) for x in repo.rglob('*') if '.git' not in x.relative_to(repo).parts and x.is_file())
    stale = subprocess.run([a.git, 'diff-files', '--name-only'], cwd=repo, capture_output=True, timeout=180).stdout
    out = dict(commands=seen, entries=RM['git'](a, repo, 'ls-files', '-s', '-t'), tree=RM['git'](a, repo, 'write-tree'),
               files=left, stale=stale, lock=(repo / '.git/index.lock').exists())
    shutil.rmtree(repo)
    return int(peak), out


def peak(a, n, *commands):
    theirs, want = take(a, n, a.git, commands)
    ours, got = take(a, n, a.den, commands)
    assert got == want, ('differs from Git', [k for k in want if got[k] != want[k]], [c[2][-200:] for c in got['commands']])
    return ours, theirs


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', default='release')
    p.add_argument('--den')
    a = p.parse_args()
    a.git = os.environ['DEN_GIT']
    a.den = str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    one, name = ['d000/f00000', 'moved'], RM['filename']
    rows = [(f'mv-slope-{n}', n, ['d000', 'moved'], SLOPE_KIB) for n in (512, 1024, 2048)]
    rows += [('mv-every', 1024, [f'd{i:03}' for i in range(11)] + ['all'], EVERY_KIB)]
    same = {'mv-force': [['-f', name(0), name(1)]], 'mv-into': [[name(5), name(205), 'all']],
            'mv-back': [['d000', 'moved'], ['moved', 'd000']], 'mv-child': [[name(0), 'd000', 'all']],
            'mv-parent': [['-k', 'd000', name(0), 'all']]}
    failures = 0
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as work:
        a.work = Path(work)
        a.parent = a.work / 'minimal-parent'
        subprocess.run(['cc', '-O2', '-o', a.parent, ROOT / 'tools/minimal-parent.c'], check=True)
        for name, n, many, bound in rows + [(k, 512, v, None) for k, v in same.items()]:
            try:
                if bound is None:
                    peak(a, n, *many)
                    ok, text = True, 'as Git'
                else:
                    low, git_low = peak(a, n, one)
                    high, git_high = peak(a, n, many)
                    ok = high - low <= bound and low > 0
                    text = f'den {low} to {high} KiB, {high - low} more, bound {bound}; Git {git_low} to {git_high} KiB'
            except (AssertionError, subprocess.SubprocessError) as exc:
                ok, text = False, repr(exc)[:400]
            failures += not ok
            print('PASS' if ok else 'FAIL', name, text, flush=True)
    print(f'mv-scale: {len(rows) + len(same)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
