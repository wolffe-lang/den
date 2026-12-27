#!/usr/bin/env python3
"""Peak memory of `rm` as it removes more of the same repository (den#472).

`rm` rebuilt the whole index once for each path, so its peak grew with files
times paths: 1.5 GB to remove 1,500 files. It must change the index once.

  rm-slope-N    N files: removing 128 of them may not peak more than 2 MiB
                above removing 32
  rm-every      `rm -r .` of 1,024 files against `rm` of one: at most 8 MiB more
  rm-cached     `rm -r --cached .`, the same bound

Each command runs beside Git in a fresh copy of one repository. The exit, both
outputs, the index entries, the tree they make and the files left must be Git's.
Peaks are read through minimal-parent.c, so each is the program's own."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SLOPE_KIB = 2048
EVERY_KIB = 8192


def filename(i):
    return f'd{i // 100:03}/f{i:05}'


def git(a, repo, *args):
    p = subprocess.run([a.git, *args], cwd=repo, capture_output=True, timeout=180)
    assert p.returncode == 0, (args, p.stderr[-300:])
    return p.stdout


def seed(a, n):
    repo = a.work / f'seed-{n}'
    if repo.exists():
        return repo
    for i in range(n):
        path = repo / filename(i)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'file {i}\n')
    git(a, repo, 'init', '-q', '-b', 'main')
    git(a, repo, 'add', '.')
    git(a, repo, 'commit', '-qm', 'base')
    return repo


def take(a, n, program, words):
    """One command in a fresh copy: its peak in KiB, and everything it left."""
    repo, report = a.work / 'copy', a.work / 'usage'
    shutil.copytree(seed(a, n), repo)
    git(a, repo, 'update-index', '-q', '--refresh')
    report.unlink(missing_ok=True)
    p = subprocess.run([a.parent, '--timeout', '120', report, program, 'rm', *words], cwd=repo,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    assert p.returncode == 0, ('minimal parent', p.returncode, p.stderr[-300:])
    status, peak = report.read_text().split()[:2]
    left = sorted(str(x.relative_to(repo)) for x in repo.rglob('*') if '.git' not in x.relative_to(repo).parts)
    seen = dict(status=status, stdout=p.stdout, stderr=p.stderr, entries=git(a, repo, 'ls-files', '-s'),
                tree=git(a, repo, 'write-tree'), files=left, lock=(repo / '.git/index.lock').exists())
    shutil.rmtree(repo)
    return int(peak), seen


def peak(a, n, words):
    theirs, want = take(a, n, a.git, words)
    ours, got = take(a, n, a.den, words)
    assert want['status'] == '0', ('Git', want['stderr'][-300:])
    assert got == want, ('differs from Git', [k for k in want if got[k] != want[k]], got['stderr'][-300:])
    return ours, theirs


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', default='release')
    p.add_argument('--den')
    a = p.parse_args()
    a.git = os.environ['DEN_GIT']
    a.den = str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    paths = lambda k: [filename(i) for i in range(k)]
    rows = [(f'rm-slope-{n}', n, paths(32), paths(128), SLOPE_KIB) for n in (512, 1024, 2048)]
    rows += [('rm-every', 1024, paths(1), ['-r', '.'], EVERY_KIB),
             ('rm-cached', 1024, ['--cached', *paths(1)], ['-r', '--cached', '.'], EVERY_KIB)]
    failures = 0
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as work:
        a.work = Path(work)
        a.parent = a.work / 'minimal-parent'
        subprocess.run(['cc', '-O2', '-o', a.parent, ROOT / 'tools/minimal-parent.c'], check=True)
        for name, n, few, many, bound in rows:
            try:
                low, git_low = peak(a, n, few)
                high, git_high = peak(a, n, many)
                ok = high - low <= bound
                text = (f'den {low} to {high} KiB, {high - low} more, bound {bound}; '
                        f'Git {git_low} to {git_high} KiB')
            except (AssertionError, subprocess.SubprocessError) as exc:
                ok, text = False, repr(exc)[:400]
            failures += not ok
            print('PASS' if ok else 'FAIL', name, text, flush=True)
    print(f'rm-scale: {len(rows)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
