#!/usr/bin/env python3
"""What `rm` looks at in the work tree, counted: the paths it is given, not the whole tree.

A copy of the source is built in which each lstat, open and directory listing of
src/worktree writes a line. The same `rm` runs beside Git in repositories of 2,000
and 12,000 files:

  rm-work-one      one file
  rm-work-cached   one file, --cached
  rm-work-dry      one file, -n
  rm-work-edited   one file whose bytes were rewritten the same, so its stat is stale
  rm-work-refused  one file with a local edit: both refuse
  rm-work-ten      ten files in ten directories

The counts must be the same at both sizes and at most 12 a path, or 20 where the
file must be read to tell (edited, refused), and no directory may be listed. The exit, both outputs, the index entries and the files left must be Git's."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PREFIX = b'RM-WORK '
EACH, READ = 12, 20
CALLS = {'fs_lstat(': 'stat', 'fs_open_mode(': 'open', 'fs.entries(': 'list'}


def mark(destination, modules=('worktree',)):
    """Pass the path of every such call through a function that writes the call's name."""
    tree = Path(shutil.copytree(ROOT / 'src', destination))
    seen = dict.fromkeys(CALLS.values(), 0)
    for path in sorted(p for m in modules for p in (tree / m).glob('*.lu')):
        text = path.read_text()
        seen_call = 'work_seen' if path.parent.name == 'worktree' else 'worktree.work_seen'
        for call, name in CALLS.items():
            out, at = '', 0
            for m in re.finditer(r'(?<![A-Za-z_.])' + re.escape(call), text):
                depth, end = 1, m.end()
                while depth and not (depth == 1 and text[end] == ','):
                    depth += {'(': 1, ')': -1}.get(text[end], 0)
                    end += 1
                end -= not depth
                out += text[at:m.end()] + f'{seen_call}("{name}", ' + text[m.end():end] + ')'
                at = end
                seen[name] += 1
            text = out + text[at:]
        if path == tree / 'worktree/model.lu':
            text += '\n/// Writes name, then gives path back.\npub fn work_seen(name: str, path: str) -> str {\n    eprint("RM-WORK {name}")\n    path\n}\n'
        path.write_text(text)
    assert all(seen.values()), ('nothing to mark', seen)
    return tree


def git(a, repo, *args):
    p = subprocess.run([a.git, *args], cwd=repo, capture_output=True, timeout=180)
    assert p.returncode == 0, (args, p.stderr[-300:])
    return p.stdout


def filename(i):
    return f'd{i % 100:03}/s{i % 5000 // 100:02}/f{i:05}'


def seed(a, n):
    repo = a.work / f'seed-{n}'
    for i in range(n):
        path = repo / filename(i)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'file {i}\n')
    git(a, repo, 'init', '-q', '-b', 'main')
    git(a, repo, 'config', 'gc.auto', '0')
    git(a, repo, 'config', 'maintenance.auto', 'false')
    git(a, repo, 'add', '.')
    git(a, repo, 'commit', '-qm', 'base')
    git(a, repo, 'repack', '-adq')
    for i in range(n):
        os.utime(repo / filename(i), (1600000000, 1600000000))
    git(a, repo, 'update-index', '-q', '--refresh')
    return repo


def take(a, repo, program, words, before):
    """One command from the same start; the seed is put back after it."""
    keep = a.work / 'keep'
    shutil.copytree(repo / '.git', keep)
    before(repo)
    p = subprocess.run([program, 'rm', *words], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    left = [i for i in range(a.n) if not (repo / filename(i)).exists()]
    lines = p.stderr.splitlines(keepends=True)
    marks = [line[len(PREFIX):].strip().decode() for line in lines if line.startswith(PREFIX)]
    seen = dict(exit=p.returncode, stdout=p.stdout, stderr=b''.join(x for x in lines if not x.startswith(PREFIX)),
                entries=git(a, repo, 'ls-files', '-s'), gone=left, lock=(repo / '.git/index.lock').exists())
    shutil.rmtree(repo / '.git')
    keep.rename(repo / '.git')
    for i in {*left, *range(10)}:
        path = repo / filename(i)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'file {i}\n')
        os.utime(path, (1600000000, 1600000000))
    git(a, repo, 'update-index', '-q', '--refresh')
    return seen, {k: marks.count(k) for k in CALLS.values()}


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
    a.work = ROOT / 'target/rm-work'
    if a.work.exists():
        shutil.rmtree(a.work)
    a.work.mkdir(parents=True)
    if not a.binary:
        a.binary = a.work / 'den-marked'
        subprocess.run([a.wolf.resolve(), 'build', '--deny-warnings', mark(a.work / 'src') / 'den.lu', '-o', a.binary],
                       check=True, timeout=900)
    a.binary = a.binary.resolve()
    one = filename(0)

    def rewrite(repo):
        (repo / one).write_text('file 0\n')

    def edit(repo):
        (repo / one).write_text('edited\n')

    def leave(repo):
        pass

    rows = {'one': (['-q', one], leave), 'cached': (['--cached', one], leave), 'dry': (['-n', one], leave),
            'edited': ([one], rewrite), 'refused': ([one], edit), 'ten': ([filename(i) for i in range(10)], leave)}
    counts, wrong = {}, {}
    for a.n in (2000, 12000):
        repo = seed(a, a.n)
        for name, (words, before) in rows.items():
            want, _ = take(a, repo, a.git, words, before)
            got, counts[name, a.n] = take(a, repo, a.binary, words, before)
            wrong.setdefault(name, []).extend(k for k in want if want[k] != got[k])
        shutil.rmtree(repo)
    failures = 0
    for name, (words, _) in rows.items():
        small, large = counts[name, 2000], counts[name, 12000]
        bound = (READ if name in ('edited', 'refused') else EACH) * sum(not w.startswith('-') for w in words)
        ok = not wrong[name] and small == large and not large['list'] and 0 < sum(large.values()) <= bound
        failures += not ok
        shown = lambda c: ' '.join(f'{k} {v}' for k, v in c.items())
        print('PASS' if ok else 'FAIL', f'rm-work-{name}', f'2,000 files: {shown(small)}; 12,000: {shown(large)};',
              f'bound {bound}' + (f'; differs from Git: {sorted(set(wrong[name]))}' if wrong[name] else ''), flush=True)
    print(f'rm-work: {len(rows)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
