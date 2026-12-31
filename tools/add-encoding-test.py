#!/usr/bin/env python3
"""Count index work in terminal add and mv and hold index transaction semantics."""
import argparse
from collections import Counter
import hashlib
import os
from pathlib import Path
import resource
import runpy
import shutil
import signal
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORACLE = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
ENCODING = b'ADD-ENCODE index\n'
PREFIX = b'INDEX-COPY '


def mark(destination):
    # Only the disposable source copy contains instrumentation calls.
    tree = shutil.copytree(ROOT / 'src', destination)

    def enter(file, signature, event):
        path = tree / file
        text = path.read_text()
        assert text.count(signature) == 1, (file, signature)
        at = text.index(' {\n', text.index(signature)) + 3
        path.write_text(text[:at] + f'    eprint("{event}")\n' + text[at:])

    enter('index/index.lu', 'fn serialize_counted(', 'ADD-ENCODE index')
    enter('index/index.lu', 'fn parse_counted(', 'INDEX-COPY parse')
    enter('index/index.lu', 'fn serialize_for_write(', 'INDEX-COPY buffered')
    enter('index/staging.lu', 'fn stage_all(', 'INDEX-COPY dense')
    enter('index/replacements.lu', 'fn finish_replacements(', 'INDEX-COPY dense')
    path = tree / 'worktree/add.lu'
    text = path.read_text()
    copied = '    let current = copy value\n'
    assert text.count(copied) <= 1, 'add current copy marker is ambiguous'
    path.write_text(text.replace(copied, copied + '    eprint("INDEX-COPY current")\n'))


def run(command, repo, **options):
    return subprocess.run(command, cwd=repo, capture_output=True, timeout=60, **options)


def marked_result(den, repo, *words, **options):
    got = run([den, *words], repo, **options)
    counts, other = Counter(), []
    for line in got.stderr.splitlines(keepends=True):
        if line == ENCODING:
            counts['encoding'] += 1
        elif line.startswith(PREFIX):
            event = line[len(PREFIX):].rstrip(b'\n').decode('ascii')
            assert event in ('parse', 'current', 'dense', 'buffered'), line
            counts[event] += 1
        else:
            other.append(line)
    return (got.returncode, got.stdout, b''.join(other)), counts


def state(repo):
    """Index, objects, HEAD and both worktree files, including stray locks."""
    gitdir = repo / '.git'
    paths = [repo / 'tracked', repo / 'new', gitdir / 'index', gitdir / 'HEAD', gitdir / 'index.lock']
    paths += sorted(p for p in (gitdir / 'objects').rglob('*') if p.is_file())
    return {str(path.relative_to(repo)): path.read_bytes() if path.is_file() else None for path in paths}


def seed(repo, g, paths=0, version=2):
    repo.mkdir()
    g(repo, 'init', '-q', '-b', 'main')
    g(repo, 'config', '--local', 'index.version', str(version))
    (repo / 'tracked').write_bytes(b'base\n')
    (repo / 'keep').write_bytes(b'keep\n')
    for n in range(paths):
        (repo / f'sibling-{n:03}').write_bytes(b'unrelated\n')
    g(repo, 'add', '--', '.')
    g(repo, 'commit', '-qm', 'base')
    if version == 3:
        # A v3 index only stays v3 when it carries an extended flag.
        g(repo, 'update-index', '--skip-worktree', 'keep')
    g(repo, 'update-index', f'--index-version={version}')
    (repo / 'new').write_bytes(b'one new path\n')
    index = repo / '.git/index'
    original = index.read_bytes()
    assert int.from_bytes(original[4:8], 'big') == version, original[:12]
    return index, original


def terminal_rows(work, den, git_command, g):
    bad = 0
    for version in (2, 3, 4):
        repo = work / f'terminal-v{version}'
        index, original = seed(repo, g, version=version)
        for name, paths in [('add', ('new',)), ('mv', ('tracked', 'moved'))]:
            index.write_bytes(original)
            words = (name, '--', *paths)
            expected = run(git_command(*words), repo)
            assert expected.returncode == 0, (name, version, expected.stderr)
            before = (g(repo, 'ls-files', '--stage', '-z'), g(repo, 'ls-files', '-v', '-z'), index.read_bytes()[4:8])
            if name == 'mv':
                (repo / 'moved').rename(repo / 'tracked')
            index.write_bytes(original)
            result, counts = marked_result(den, repo, *words)
            data = index.read_bytes()
            checksum = hashlib.sha1(data[:-20]).digest() == data[-20:]
            parity = result == (expected.returncode, expected.stdout, expected.stderr)
            if parity:
                parity = before == (g(repo, 'ls-files', '--stage', '-z'), g(repo, 'ls-files', '-v', '-z'), data[4:8])
            if name == 'mv':
                parity = parity and not (repo / 'tracked').exists() and (repo / 'moved').read_bytes() == b'base\n'
            ok = parity and checksum and counts == Counter(parse=1, encoding=1)
            print(f'{"PASS" if ok else "FAIL"} terminal-{name}-v{version} parse={counts["parse"]} '
                  f'encode={counts["encoding"]} current={counts["current"]} dense={counts["dense"]} '
                  f'buffered={counts["buffered"]} checksum={int(checksum)} parity={int(parity)}', flush=True)
            bad += not ok
    return bad


def limit_index_write():
    # A fixture-only limit. Let the child's own error path release its lock.
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024))


def write_failure_rows(work, den, g):
    bad = 0
    for name, paths in [('add', ('new',)), ('mv', ('tracked', 'moved'))]:
        repo = work / ('short-write-' + name)
        index, original = seed(repo, g, paths=64)
        assert len(original) > 2048, 'fixture is too small to reach the write failure'
        lock = repo / '.git/index.lock'
        result, counts = marked_result(den, repo, name, '--', *paths, preexec_fn=limit_index_write, restore_signals=False)
        unchanged, cleaned = index.read_bytes() == original, not lock.exists()
        # mv already renamed the file; preserve the existing failure semantics.
        moved = name != 'mv' or (not (repo / 'tracked').exists() and (repo / 'moved').read_bytes() == b'base\n')
        ok = result[0] > 0 and counts['encoding'] == 1 and unchanged and cleaned and moved
        print(f'{"PASS" if ok else "FAIL"} terminal-{name}-write-error reached={counts["encoding"]} '
              f'index_unchanged={int(unchanged)} lock_clean={int(cleaned)}'
              + ('' if ok else f' result={result!r}'), flush=True)
        bad += not ok
        if name == 'mv':
            (repo / 'moved').rename(repo / 'tracked')
        lock.write_bytes(b'owned by someone else\n')
        result, counts = marked_result(den, repo, name, '--', *paths)
        kept = lock.read_bytes() == b'owned by someone else\n'
        ok = result[0] > 0 and not counts and kept and index.read_bytes() == original
        print(f'{"PASS" if ok else "FAIL"} terminal-{name}-foreign-lock preserved={int(kept)}', flush=True)
        bad += not ok
    return bad


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--wolf', required=True)
    a = args.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == ORACLE, 'pinned Git digest'
    git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']

    def git_command(*words):
        return git_argv(git, *words)

    def g(repo, *words):
        got = run(git_command(*words), repo)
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
        index, original = seed(repo, g)
        oracle = run(git_command('add', '--', 'new'), repo)
        assert oracle.returncode == 0, oracle.stderr
        staged = g(repo, 'ls-files', '--stage', '-z')
        index.write_bytes(original)
        result, counts = marked_result(den, repo, 'add', '--', 'new')
        same = result == (oracle.returncode, oracle.stdout, oracle.stderr) and g(repo, 'ls-files', '--stage', '-z') == staged
        count = counts['encoding']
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
            result, counts = marked_result(den, repo, 'add', '--', 'new')
            same = state(repo) == before
            rc, stdout, stderr = result
            count = counts['encoding']
            ok = (rc, stdout, stderr, count, same) == (expected_rc, b'', expected_stderr, 0, True)
            print(f'{"PASS" if ok else "FAIL"} add-encoding-refuses-{name} exit={rc} encodings={count} unchanged={int(same)}'
                  + ('' if ok else f' stderr={stderr!r}'), flush=True)
            bad += not ok
        bad += terminal_rows(work, den, git_command, g)
        bad += write_failure_rows(work, den, g)
    return int(bad > 0)


if __name__ == '__main__':
    raise SystemExit(main())
