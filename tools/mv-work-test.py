#!/usr/bin/env python3
"""What `mv` compares, counted: for each file it moves a search of the index, not a walk through it.

A copy of the source is built in which each comparison of two names in src/worktree and src/index
writes a line. The same `mv` runs beside Git:

  mv-work-files    250 files and then 500 of a repository of 1,000, into one directory
  mv-work-index    100 files of a repository of 1,000 and then of 4,000
  mv-work-<other>  sources that a search could miss or name in another order: names that sort between a
                   directory and what is in it, one file twice, two files of one name, a file and its own
                   directory, an unmerged file, a submodule, and refusals after a good source

What one file adds may not pass 200 comparisons, nor be more than a quarter larger in the second
command of a row than in the first. The exit, both outputs, the index and the files must be Git's."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MARK = b'MV-WORK\n'
EACH = 200
MARKED = {'worktree/model.lu': ('fn compare(a: List[byte], b: List[byte]) -> int {\n', 'fn under(path: List[byte], directory: List[byte]) -> bool {\n'),
          'index/index.lu': ('fn byte_compare(a: List[byte], b: List[byte]) -> int {\n',)}
# A directory `d`, and names that sort before, between and after `d` and `d/...`.
ORDER = 'mkdir d e d0 to; for f in d-x d.a d/a d/z/b d0/a e/a dd a; do mkdir -p $(dirname $f); echo $f > $f; done'
OTHERS = {'between': 'mv d to', 'beside': 'mv d-x d.a dd to', 'both': 'mv d d-x d0 to', 'twice': 'mv a a to', 'one-name': 'mv d/a e/a to',
          'one-name-skip': 'mv -k d/a e/a d-x to', 'child-first': 'mv d/a d to', 'child-last': 'mv d-x d d/a to', 'child-deep': 'mv d/z/b d.a d to',
          'child-skip': 'mv -k d d/a to', 'refused-last': 'mv a d-x none to', 'refused-skip': 'mv -k a none d-x to', 'renamed': 'mv d f',
          'into-itself': 'mv d d/z', 'unmerged': 'mv d-x u to', 'submodule-below': 'mv s to'}
# den's own refusals: Git completes the one and refuses the other as `conflicted`. Nothing may have changed.
KNOWN = {'submodule-below': (2, b'', b'den: not yet implemented: submodule move\n'),
         'unmerged': (1, b'', b'error: unresolved index entries are not supported by this operation\n')}


def mark(destination):
    tree = Path(shutil.copytree(ROOT / 'src', destination))
    for name, heads in MARKED.items():
        text = (tree / name).read_text()
        for head in heads:
            assert text.count(head) == 1, (name, head)
            text = text.replace(head, head + '    eprint("MV-WORK")\n')
        (tree / name).write_text(text)
    return tree


def run(cwd, *argv, check=True, **env):
    p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=300, env=dict(os.environ, **env))
    assert not check or p.returncode == 0, (argv[:4], p.stderr[-300:])
    return p


def filename(i):
    return f'd{i // 50:03}/f{i:05}'


def seed(a, name, script):
    repo = a.work / name
    repo.mkdir()
    run(repo, 'sh', '-ec', '"$G" init -q -b main; "$G" config gc.auto 0; "$G" config maintenance.auto false; "$G" config advice.addEmbeddedRepo false', G=a.git)
    script(repo)
    run(repo, 'sh', '-ec', '"$G" add .; "$G" commit -qm one', G=a.git)
    (repo / 'to').mkdir(exist_ok=True)
    return repo


def many(n):
    def write(repo):
        for i in range(n):
            path = repo / filename(i)
            path.parent.mkdir(exist_ok=True)
            path.write_text(f'file {i}\n')
    return write


def other(a):
    def write(repo):
        run(repo, 'sh', '-ec', ORDER)
        run(repo, 'sh', '-ec', 'mkdir -p s/m; echo s > s/a; cd s/m; "$G" init -q -b main; echo m > m; "$G" add .; "$G" commit -qm m', G=a.git)
    repo = seed(a, 'other', write)
    # `u` has three stages and a file on the disk.
    run(repo, 'sh', '-ec', 'i=$("$G" rev-parse :a); for n in 1 2 3; do printf "100644 %s %s\\tu\\n" $i $n; done | "$G" update-index --index-info; echo u > u', G=a.git)
    return repo


def take(a, repo, program, words):
    """The command in a fresh copy: how many marks it wrote, and everything it left."""
    copy = a.work / 'copy'
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(repo, copy, symlinks=True)
    run(copy, a.git, 'update-index', '-q', '--refresh', check=False)
    p = run(copy, program, *words, check=False)
    files = sorted((str(x.relative_to(copy)), x.read_bytes()) for x in copy.rglob('*') if x.is_file() and '.git' not in x.parts)
    return p.stderr.count(MARK), (p.returncode, p.stdout, p.stderr.replace(MARK, b''), run(copy, a.git, 'ls-files', '-s').stdout, files)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--wolf', type=Path)
    p.add_argument('--binary', type=Path, help='a marked den already built')
    p.add_argument('--mark', type=Path, help='only write the marked source here')
    a = p.parse_args()
    if a.mark:
        mark(a.mark)
        return 0
    a.git, a.work = os.environ['DEN_GIT'], ROOT / 'target/mv-work'
    if a.work.exists():
        shutil.rmtree(a.work)
    a.work.mkdir(parents=True)
    if not a.binary:
        a.binary = a.work / 'den-marked'
        subprocess.run([a.wolf.resolve(), 'build', '--deny-warnings', mark(a.work / 'src') / 'den.lu', '-o', a.binary], check=True, timeout=900)
    a.binary, failures, rows = str(a.binary.resolve()), 0, 0

    def told(name, good, text):
        nonlocal failures, rows
        rows, failures = rows + 1, failures + (not good)
        print('PASS' if good else 'FAIL', f'mv-work-{name}', text, flush=True)

    seeds = {n: seed(a, f'seed-{n}', many(n)) for n in (1000, 4000)}
    for name, cells in {'files': ((1000, 250), (1000, 500)), 'index': ((1000, 100), (4000, 100))}.items():
        adds, wrong = [], []
        for n, count in cells:
            least, _ = take(a, seeds[n], a.binary, ['mv', filename(0), 'to'])
            words = ['mv', *(filename(i * (n // count)) for i in range(count)), 'to']
            _, want = take(a, seeds[n], a.git, words)
            marks, got = take(a, seeds[n], a.binary, words)
            assert want[0] == 0 and least and marks > least, (want[2], least, marks)
            wrong += [k for k, x, y in zip(('exit', 'stdout', 'stderr', 'index', 'files'), want, got) if x != y]
            adds.append((marks - least) / (count - 1))
        good = not wrong and max(adds) <= EACH and adds[1] <= 1.25 * adds[0]
        told(name, good, '; '.join(f'{count} of {n:,} files: {add:.0f} comparisons a file' for (n, count), add in zip(cells, adds)) + f'; bound {EACH}'
             + (f'; differs from Git: {sorted(set(wrong))}' if wrong else ''))
    repo = other(a)
    before = take(a, repo, 'true', [])[1]
    for name, words in OTHERS.items():
        _, want = take(a, repo, a.git, words.split())
        _, got = take(a, repo, a.binary, words.split())
        if name in KNOWN:
            good = got[:3] == KNOWN[name] and got[3:] == before[3:] and want[0] == {'submodule-below': 0, 'unmerged': 128}[name]
        else:
            good = got == want
        told(name, good, '' if good else f'Git {want[:3]} den {got[:3]} index {got[3] == want[3]} files {got[4] == want[4]}')
    print(f'mv-work: {rows} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
