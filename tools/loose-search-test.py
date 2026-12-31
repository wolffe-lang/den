#!/usr/bin/env python3
"""A loose object is written once and made anew when it is packed: a light search, near zlib's level 1 in size.

den, with a counter in a disposable copy of its source, adds a text of some 40 KB, 20,000 random bytes and 1,500 small
files, and commits them, so that a large tree is written too.

  loose-search-work  at most 1.5 earlier places are tried for each byte of the text
  loose-search-size  no object of more than 4 KiB is larger than 1.05 times what zlib's level 1 makes of it
  loose-search-read  the pinned Git reads every object back, and finds the tree it makes itself
"""
import argparse
import hashlib
import os
from pathlib import Path
import random
import runpy
import shutil
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
ORACLE = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
PREFIX = b'LOOSE-SEARCH tried '
WORDS = [b'let', b'fn', b'return', b'match', b'index', b'path', b'entry', b'value', b'if', b'else', b'(mut', b'out)',
         b'->', b'=', b'{', b'}', b'\n', b'\n    ']


def mark(destination):
    # Only the disposable source copy contains the counter.
    tree = shutil.copytree(ROOT / 'src', destination)
    path = tree / 'zlib/deflate.lu'
    text = path.read_text()
    found = '    Token { value: length, distance: distance }\n'
    assert text.count(found) == 1, 'the end of a match search moved'
    path.write_text(text.replace(found, f'    eprint("{PREFIX.decode()}{{trials}}")\n' + found))


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--wolf', required=True)
    a = args.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == ORACLE, 'pinned Git digest'
    git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
    target = ROOT / 'target'
    target.mkdir(exist_ok=True)
    bad = 0
    with tempfile.TemporaryDirectory(prefix='loose-search-', dir=target) as temp:
        work = Path(temp)
        src, den, repo = work / 'src', work / 'den', work / 'repo'
        mark(src)
        subprocess.run([a.wolf, 'build', '--error-limit=0', '--deny-warnings', src / 'den.lu', '-o', den], cwd=ROOT, check=True)
        repo.mkdir()

        def g(*words, data=None):
            return subprocess.run(git_argv(git, *words), cwd=repo, input=data, capture_output=True, timeout=60, check=True).stdout

        def run(*words):
            got = subprocess.run([den, *words], cwd=repo, capture_output=True, timeout=300)
            lines = got.stderr.splitlines()
            other = [line for line in lines if not line.startswith(PREFIX)]
            assert got.returncode == 0 and not other, (words, got.returncode, other[:3])
            return sum(int(line[len(PREFIX):]) for line in lines if line.startswith(PREFIX))

        g('init', '-q', '-b', 'main')
        pick = random.Random(57)
        text = b''.join(pick.choice(WORDS) + b'%d ' % pick.randrange(1000) for _ in range(6000))
        (repo / 'text').write_bytes(text)
        (repo / 'random').write_bytes(pick.randbytes(20000))
        for n in range(1500):
            (repo / f'entry-{n:04}').write_bytes(b'%d\n' % (n % 7))
        tried = run('add', 'text') / len(text)
        run('add', '.')
        run('commit', '-q', '-m', 'all')
        worst, judged = 0.0, 0
        for path in (repo / '.git/objects').glob('??/*'):
            body = path.read_bytes()
            raw = zlib.decompress(body)
            if len(raw) > 4096:
                judged += 1
                worst = max(worst, len(body) / len(zlib.compress(raw, 1)))
        g('fsck', '--strict')
        read = g('write-tree') == g('rev-parse', 'HEAD^{tree}') and g('cat-file', 'blob', ':text') == text
        for name, ok, words in (('work', 0 < tried <= 1.5, f'tried-per-byte={tried:.2f} bound=1.5'),
                                ('size', judged == 3 and 0 < worst <= 1.05, f'worst-to-zlib-1={worst:.3f} bound=1.05 objects={judged}'),
                                ('read', read, f'same={int(read)}')):
            print('PASS' if ok else 'FAIL', 'loose-search-' + name, words, flush=True)
            bad += not ok
    return int(bad > 0)


if __name__ == '__main__':
    raise SystemExit(main())
