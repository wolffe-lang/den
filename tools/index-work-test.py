#!/usr/bin/env python3
"""How often `rm`, `mv`, `restore` and `checkout` given one path build the bytes of the whole index.

Each built and hashed them twice: once for a check, thrown away, and once to write. They must be built once.
A marked copy of den prints every build with its number of entries.

  index-work-rm, -mv, -restore, -checkout   one file of 300
  index-work-rm-folder, -mv-folder          one directory

One build of the full index each. Builds of a few entries, made while one file is read, are shown and not
bounded. The exit, both outputs, the index entries and the files left must be Git's."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FILES, ONE, FOLDER = 300, 'd0/s0/f000', 'd0'
ROWS = {'rm': ['rm', ONE], 'rm-folder': ['rm', '-r', FOLDER], 'mv': ['mv', ONE, 'moved'],
        'mv-folder': ['mv', FOLDER, 'moved'], 'restore': ['restore', '--staged', '--', ONE],
        'checkout': ['checkout', 'HEAD', '--', ONE]}


def mark(destination):
    """Print the number of entries wherever the bytes of an index are begun."""
    tree = Path(shutil.copytree(ROOT / 'src', destination))
    path, line = tree / 'index/index.lu', '    append(mut out, "DIRC".bytes())\n'
    text = path.read_text()
    assert text.count(line) == 1, 'nothing to mark'
    path.write_text(text.replace(line, '    eprint("INDEX-WORK {value.entries.len}")\n' + line))
    path, line = tree / 'index/terminal.lu', '    append(mut out.bytes, "DIRC".bytes())\n'
    text = path.read_text()
    assert text.count(line) == 1, 'terminal index writer marker changed'
    path.write_text(text.replace(line, '    eprint("INDEX-WORK {count}")\n' + line))
    return tree


def git(a, repo, *args):
    p = subprocess.run([a.git, *args], cwd=repo, capture_output=True, timeout=120)
    assert p.returncode == 0, (args, p.stderr[-300:])
    return p.stdout


def seed(a):
    repo = a.work / 'seed'
    for i in range(FILES):
        path = repo / f'd{i % 5}/s{i % 3}/f{i:03}'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'file {i}\n')
        os.utime(path, (1600000000, 1600000000))
    git(a, repo, 'init', '-q', '-b', 'main')
    for key in ('gc.auto', 'maintenance.auto'):
        git(a, repo, 'config', key, '0' if key == 'gc.auto' else 'false')
    git(a, repo, 'add', '.')
    git(a, repo, 'commit', '-qm', 'base')
    return repo


def take(a, program, name, words):
    repo = a.work / 'copy'
    shutil.rmtree(repo, ignore_errors=True)
    shutil.copytree(a.work / 'seed', repo)
    if name in ('restore', 'checkout'):
        (repo / ONE).write_text('staged\n')
        git(a, repo, 'add', ONE)
    git(a, repo, 'update-index', '-q', '--refresh')
    p = subprocess.run([program, *words], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    builds = [int(x) for x in re.findall(rb'^INDEX-WORK (\d+)$', p.stderr, re.M)]
    files = sorted((str(x.relative_to(repo)), x.read_bytes()) for x in repo.rglob('*')
                   if '.git' not in x.relative_to(repo).parts and x.is_file())
    return builds, (p.returncode, p.stdout, re.sub(rb'(?m)^INDEX-WORK \d+\n', b'', p.stderr),
                    git(a, repo, 'ls-files', '-s'), git(a, repo, 'status', '--porcelain'), files)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--wolf', type=Path)
    p.add_argument('--binary', type=Path, help='a marked den already built')
    p.add_argument('--mark', type=Path, help='only write the marked source here')
    a = p.parse_args()
    if a.mark:
        print('marked', mark(a.mark))
        return 0
    a.git, a.work, failures = os.environ['DEN_GIT'], ROOT / 'target/index-work', 0
    shutil.rmtree(a.work, ignore_errors=True)
    a.work.mkdir(parents=True)
    if not a.binary:
        a.binary = a.work / 'den-marked'
        subprocess.run([a.wolf.resolve(), 'build', '--deny-warnings', mark(a.work / 'src') / 'den.lu', '-o', a.binary],
                       check=True, timeout=900)
    a.binary = a.binary.resolve()
    seed(a)
    for name, words in ROWS.items():
        none, want = take(a, a.git, name, words)
        builds, got = take(a, a.binary, name, words)
        full = [n for n in builds if n > FILES // 2]
        ok = got == want and want[0] == 0 and not none and len(full) == 1
        failures += not ok
        print('PASS' if ok else 'FAIL', f'index-work-{name}', f'{len(full)} builds of the full index, want 1; all builds {builds}',
              '' if got == want else '; differs from Git', flush=True)
    print(f'index-work: {len(ROWS)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
