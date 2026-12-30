#!/usr/bin/env python3
"""Count index encodings in an ordinary add, and hold early index refusals."""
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
ENCODING = b'ADD-ENCODE index\n'


def mark(destination):
    # Only the disposable source copy contains an instrumentation call.
    path = shutil.copytree(ROOT / 'src', destination) / 'index/index.lu'
    text = path.read_text()
    signature = 'pub fn serialize_counted(value: Index, mut parses: int) -> List[byte] ! IndexErrors {\n'
    assert text.count(signature) == 1, 'index encoding entry point changed'
    path.write_text(text.replace(signature, signature + '    eprint("ADD-ENCODE index")\n'))


def run(command, repo):
    return subprocess.run(command, cwd=repo, capture_output=True, timeout=60)


def marked_result(den, repo):
    got = run([den, 'add', '--', 'new'], repo)
    lines = got.stderr.splitlines(keepends=True)
    return got.returncode, got.stdout, b''.join(line for line in lines if line != ENCODING), lines.count(ENCODING)


def state(repo):
    """Index, objects, HEAD and both worktree files, including stray locks."""
    gitdir = repo / '.git'
    paths = [repo / 'tracked', repo / 'new', gitdir / 'index', gitdir / 'HEAD', gitdir / 'index.lock']
    paths += sorted(p for p in (gitdir / 'objects').rglob('*') if p.is_file())
    return {str(path.relative_to(repo)): path.read_bytes() if path.is_file() else None for path in paths}


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--wolf', required=True)
    a = args.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == ORACLE, 'pinned Git digest'
    git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']

    def g(repo, *words):
        got = run(git_argv(git, *words), repo)
        assert got.returncode == 0, (words, got.stderr)
        return got.stdout

    target = ROOT / 'target'
    target.mkdir(exist_ok=True)
    bad = 0
    with tempfile.TemporaryDirectory(prefix='add-encoding-', dir=target) as temp:
        work = Path(temp)
        src, den = work / 'src', work / 'den'
        mark(src)
        subprocess.run([a.wolf, 'build', '--error-limit=0', '--deny-warnings', src / 'den.lu', '-o', den],
                       cwd=ROOT, check=True)
        repo = work / 'repo'
        repo.mkdir()
        g(repo, 'init', '-q', '-b', 'main')
        (repo / 'tracked').write_bytes(b'base\n')
        g(repo, 'add', '--', 'tracked')
        g(repo, 'commit', '-qm', 'base')
        index = repo / '.git/index'
        original = index.read_bytes()
        (repo / 'new').write_bytes(b'one new path\n')
        oracle = run(git_argv(git, 'add', '--', 'new'), repo)
        assert oracle.returncode == 0, oracle.stderr
        staged = g(repo, 'ls-files', '--stage', '-z')
        index.write_bytes(original)
        rc, stdout, stderr, count = marked_result(den, repo)
        same = (rc, stdout, stderr) == (oracle.returncode, oracle.stdout, oracle.stderr) and g(repo, 'ls-files', '--stage', '-z') == staged
        ok = count == 1 and same
        print(f'{"PASS" if ok else "FAIL"} add-one-encoding encodings={count} parity={int(same)}', flush=True)
        bad += not ok

        extension = original[:-20] + b'JUNK\0\0\0\0'
        for name, raw, expected_rc, expected_stderr in (
                ('damaged', b'X' + original[1:], 128, b'fatal: invalid_index\n'),
                ('unknown', extension + hashlib.sha1(extension).digest(), 2, b'den: not yet implemented: index extension JUNK\n')):
            index.write_bytes(raw)
            (repo / 'new').write_bytes(f'unstored content for {name}\n'.encode())
            before = state(repo)
            rc, stdout, stderr, count = marked_result(den, repo)
            same = state(repo) == before
            ok = (rc, stdout, stderr, count, same) == (expected_rc, b'', expected_stderr, 0, True)
            print(f'{"PASS" if ok else "FAIL"} add-encoding-refuses-{name} exit={rc} encodings={count} unchanged={int(same)}'
                  + ('' if ok else f' stderr={stderr!r}'), flush=True)
            bad += not ok
    return int(bad > 0)


if __name__ == '__main__':
    raise SystemExit(main())
