#!/usr/bin/env python3
"""What add and commit hold for each file of the index, beside the pinned Git.

One command is run in a tree of 2,000 files and in one of 22,000, one file changed in each. What the peak of its
memory grows by between the two is what the command holds for the 20,000 more, whatever it needs to start. den holds
at most twice what Git holds, for each of the commands below, and leaves the same index and commit.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORACLE = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
SIZES = (2000, 22000)
CASES = {'add': ('add', '.'), 'add-one': ('add', 'd0001/f000200'),
         'commit': ('commit', '-m', 'changed'), 'commit-quiet': ('commit', '-q', '-m', 'changed')}


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--tier', default='native')
    a = args.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == ORACLE, 'pinned Git digest'
    git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
    den = ROOT / 'target' / a.tier / 'den'
    env = dict(os.environ, GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000')

    def g(repo, *words):
        return subprocess.run(git_argv(git, *words), cwd=repo, env=env, capture_output=True, timeout=120, check=True).stdout

    bad = 0
    with tempfile.TemporaryDirectory(prefix='index-held-', dir=ROOT / 'target') as temp:
        work = Path(temp)
        parent, report = work / 'minimal-parent', work / 'report'
        subprocess.run(['cc', '-O2', '-o', parent, ROOT / 'tools/minimal-parent.c'], check=True)
        peaks, left = {}, {}
        for size in SIZES:
            base = work / f'base-{size}'
            base.mkdir()
            g(base, 'init', '-q', '-b', 'main')
            for n in range(size):
                path = base / f'd{n // 200:04}/f{n:06}'
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b'file %06d\n' % n)
                os.utime(path, (1577836800, 1577836800))
            g(base, 'add', '.')
            g(base, 'commit', '-qm', 'base')
            # As a repository is found after a while: its objects packed.
            g(base, 'repack', '-adq')
            for case, words in CASES.items():
                for tool in ('git', 'den'):
                    repo = work / 'repo'
                    shutil.copytree(base, repo)
                    g(repo, 'update-index', '-q', '--refresh')
                    (repo / 'd0001/f000200').write_bytes(b'changed, and longer\n')
                    if case.startswith('commit'):
                        g(repo, 'add', '.')
                    argv = git_argv(git, *words) if tool == 'git' else [str(den), *words]
                    got = subprocess.run([parent, report, *argv], cwd=repo, env=env, capture_output=True, timeout=120)
                    status, peak, *_ = report.read_text().split()
                    peaks[case, tool, size] = int(peak)
                    left[case, tool, size] = (status, got.stdout, got.stderr, g(repo, 'ls-files', '--stage'), g(repo, 'rev-parse', 'HEAD'))
                    shutil.rmtree(repo)
            shutil.rmtree(base)
    more = SIZES[1] - SIZES[0]
    for case in CASES:
        held = {tool: 1024 * (peaks[case, tool, SIZES[1]] - peaks[case, tool, SIZES[0]]) / more for tool in ('git', 'den')}
        same = all(left[case, 'den', size] == left[case, 'git', size] for size in SIZES)
        ok = same and held['den'] <= 2 * held['git']
        print(f'{"PASS" if ok else "FAIL"} index-held-{case} den-bytes={held["den"]:.0f} git-bytes={held["git"]:.0f} '
              f'peak-kib={peaks[case, "den", SIZES[1]]} git-peak-kib={peaks[case, "git", SIZES[1]]} parity={int(same)}', flush=True)
        bad += not ok
    return int(bad > 0)


if __name__ == '__main__':
    raise SystemExit(main())
