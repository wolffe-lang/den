#!/usr/bin/env python3
"""How many stored objects a command reads when it needs a tree for one path: that path's directories, not the whole tree.

  tree-work-staged    restore --staged, one file staged
  tree-work-checkout  checkout HEAD --, the same file edited and staged
  tree-work-source    restore --source=HEAD~
  tree-work-cached    diff --cached
  tree-work-head      diff HEAD
  tree-work-trees     diff HEAD~ HEAD
  tree-work-folder    restore --staged of a directory
  tree-work-pattern   diff --cached with a wildcard: read whole, and right

A copy of the source is built in which each object read writes a line. The same
commands run beside Git at 2,000 and at 12,000 files. All but the last read at
most 24 objects, and as many at both sizes; the directory holds one file at 2,000 and three
at 12,000, and each file's own object is read. The exit, both outputs, the index
entries and the two files must be Git's."""
import argparse
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RM = runpy.run_path(str(ROOT / 'tools/rm-work-test.py'), run_name='shared')
MARK, MOST = b'TREE-WORK\n', 24
ONE, TWO = RM['filename'](0), RM['filename'](1)
ROWS = {'staged': ['restore', '--staged', ONE], 'checkout': ['checkout', 'HEAD', '--', ONE], 'source': ['restore', '--source=HEAD~', TWO],
        'cached': ['diff', '--cached', '--', ONE], 'head': ['diff', 'HEAD', '--', ONE], 'trees': ['diff', 'HEAD~', 'HEAD', '--', TWO],
        'folder': ['restore', '--staged', str(Path(ONE).parent)], 'pattern': ['diff', '--cached', '--', ONE[:-1] + '[0-9]']}


def mark(destination):
    tree = Path(shutil.copytree(ROOT / 'src', destination))
    path = tree / 'object/store.lu'
    text, count = re.subn(r'(?m)^(pub fn read_(?:with|loaded|object|cached)\([^{}]*?\) -> [^{}]*?\{\n)', r'\1    eprint("TREE-WORK")\n', path.read_text())
    assert count == 4, ('object reads', count)
    path.write_text(text)
    return tree


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--wolf', type=Path)
    p.add_argument('--binary', type=Path, help='a marked den already built')
    p.add_argument('--mark', type=Path, help='only write the marked source here')
    a = p.parse_args()
    if a.mark:
        print('marked', mark(a.mark))
        return 0
    a.git = os.environ['DEN_GIT']
    a.work = ROOT / 'target/tree-work'
    if a.work.exists():
        shutil.rmtree(a.work)
    a.work.mkdir(parents=True)
    if not a.binary:
        a.binary = a.work / 'den-marked'
        subprocess.run([a.wolf.resolve(), 'build', '--deny-warnings', mark(a.work / 'src') / 'den.lu', '-o', a.binary], check=True, timeout=900)
    a.binary = a.binary.resolve()
    counts, wrong = {}, {}
    for n in (2000, 12000):
        repo = RM['seed'](a, n)
        git = lambda *words: RM['git'](a, repo, *words)
        (repo / TWO).write_text('second\n')
        git('commit', '-qam', 'second')
        git('repack', '-adq')
        (repo / ONE).write_text('edited\n')
        git('add', ONE)
        index = (repo / '.git/index').read_bytes()
        for name, words in ROWS.items():
            seen = []
            for program in (a.git, a.binary):
                (repo / '.git/index').write_bytes(index)
                (repo / ONE).write_text('edited\n')
                (repo / TWO).write_text('second\n')
                q = subprocess.run([program, *words], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
                reads = q.stderr.count(MARK)
                seen.append((q.returncode, q.stdout, q.stderr.replace(MARK, b''), git('ls-files', '-s'), (repo / ONE).read_bytes(), (repo / TWO).read_bytes()))
            counts[name, n] = reads
            wrong[name] = wrong.get(name, False) or seen[0] != seen[1]
        shutil.rmtree(repo)
    failures = 0
    for name in ROWS:
        small, large = counts[name, 2000], counts[name, 12000]
        ok = not wrong[name] and (name == 'pattern' or 0 < large <= MOST and (small == large or name == 'folder'))
        failures += not ok
        print('PASS' if ok else 'FAIL', f'tree-work-{name}', f'2,000 files: {small} objects; 12,000: {large}', '; differs from Git' if wrong[name] else '', flush=True)
    print(f'tree-work: {len(ROWS)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
