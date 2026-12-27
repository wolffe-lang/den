#!/usr/bin/env python3
"""What `status` and `diff` look at in the work tree when given one file, counted as rm-work-test counts.

  limit-work-status    status --porcelain, the file edited
  limit-work-all       the same with -uall
  limit-work-tracked   the same with -uno
  limit-work-clean     status, nothing edited
  limit-work-diff      diff, the file edited: its refresh step must not look at the rest either
  limit-work-quiet     diff --quiet, nothing edited
  limit-work-names     diff HEAD --name-status, the file edited

The counts must be the same at 2,000 and at 12,000 files: at most 20 stats and
opens for status, 40 for diff, which reads a changed file twice, and for status
one listing each of the file's three directories. The exit
and both outputs must be Git's."""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RM = runpy.run_path(str(ROOT / 'tools/rm-work-test.py'), run_name='shared')
LOOKS, LISTS = {'status': 20, 'diff': 40}, 3
ROWS = {'status': (['status', '--porcelain'], True), 'all': (['status', '--porcelain', '-uall'], True),
        'tracked': (['status', '--porcelain', '-uno'], True), 'clean': (['status', '--porcelain'], False),
        'diff': (['diff'], True), 'quiet': (['diff', '--quiet'], False), 'names': (['diff', 'HEAD', '--name-status'], True)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--wolf', type=Path)
    p.add_argument('--binary', type=Path, help='a marked den already built')
    p.add_argument('--mark', type=Path, help='only write the marked source here')
    a = p.parse_args()
    if a.mark:
        print('marked', RM['mark'](a.mark, ('worktree', 'diff')))
        return 0
    a.git = os.environ['DEN_GIT']
    a.work = ROOT / 'target/limit-work'
    if a.work.exists():
        shutil.rmtree(a.work)
    a.work.mkdir(parents=True)
    if not a.binary:
        a.binary = a.work / 'den-marked'
        source = RM['mark'](a.work / 'src', ('worktree', 'diff')) / 'den.lu'
        subprocess.run([a.wolf.resolve(), 'build', '--deny-warnings', source, '-o', a.binary], check=True, timeout=900)
    a.binary = a.binary.resolve()
    one, counts, wrong = RM['filename'](0), {}, {}
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='1')
    for n in (2000, 12000):
        repo = RM['seed'](a, n)
        index = (repo / '.git/index').read_bytes()
        for name, (words, edited) in ROWS.items():
            seen = []
            for program in (a.git, a.binary):
                (repo / '.git/index').write_bytes(index)
                (repo / one).write_text('edited\n' if edited else 'file 0\n')
                if not edited:
                    os.utime(repo / one, (1600000000, 1600000000))
                    RM['git'](a, repo, 'update-index', '-q', '--refresh')
                q = subprocess.run([program, *words, '--', one], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True,
                                   timeout=180, env=env)
                lines = q.stderr.splitlines(keepends=True)
                marks = [x[len(RM['PREFIX']):].strip().decode() for x in lines if x.startswith(RM['PREFIX'])]
                seen.append((q.returncode, q.stdout, b''.join(x for x in lines if not x.startswith(RM['PREFIX']))))
            counts[name, n] = {k: marks.count(k) for k in RM['CALLS'].values()}
            wrong[name] = wrong.get(name, False) or seen[0] != seen[1]
        shutil.rmtree(repo)
    failures = 0
    for name, (words, _) in ROWS.items():
        small, large = counts[name, 2000], counts[name, 12000]
        ok = not wrong[name] and small == large and 0 < large['stat'] + large['open'] <= LOOKS[words[0]]
        ok = ok and large['list'] <= (LISTS if words[0] == 'status' else 0)
        failures += not ok
        shown = lambda c: ' '.join(f'{k} {v}' for k, v in c.items())
        print('PASS' if ok else 'FAIL', f'limit-work-{name}', f'2,000 files: {shown(small)}; 12,000: {shown(large)}',
              '; differs from Git' if wrong[name] else '', flush=True)
    print(f'limit-work: {len(ROWS)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
