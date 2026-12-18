#!/usr/bin/env python3
"""Count actual work on a quiet apply in a separately compiled test copy.

Only searches inside transition preparation count. Each worktree scan also
uses binary searches; it is counted separately, not as preparation. Both
fallbacks must do the ordinary searches and still leave Git's complete state.
"""
import argparse
from collections import Counter
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = b'STASH-WORK '
CASES = ('aligned', 'longer', 'displaced')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def mark(destination):
    tree = shutil.copytree(ROOT / 'src', destination)

    def insert(file, signature, statements):
        path = tree / file
        text = path.read_text()
        require(text.count(signature) == 1, ('mark', signature))
        start = text.index(' {\n', text.index(signature)) + 3
        path.write_text(text[:start] + statements + text[start:])

    for name in ('flat_at', 'index_at', 'file_at'):
        insert('worktree/model.lu', f'fn {name}(', '    eprint("STASH-WORK search")\n')
    for file, name, label in (('worktree/scan.lu', 'scan_index_held', 'scan'),
                              ('index/index.lu', 'parse_counted', 'parse'),
                              ('index/index.lu', 'serialize_counted', 'serialize')):
        insert(file, f'fn {name}(', f'    eprint("STASH-WORK {label}")\n')
    insert('worktree/transition.lu', 'fn prepare_observed(',
           '    if dry { eprint("STASH-WORK dry") } else { eprint("STASH-WORK real") }\n'
           '    defer eprint("STASH-WORK end")\n')


def parse(stream):
    counts = Counter()
    markers, other = [], []
    active = None
    for line in stream.splitlines(keepends=True):
        if not line.startswith(PREFIX):
            other.append(line)
            continue
        require(line.endswith(b'\n'), 'truncated mark')
        word = line[len(PREFIX):-1].decode('ascii')
        if word == 'search':
            counts[active or 'outside'] += 1
        elif word in ('scan', 'parse', 'serialize'):
            counts[word] += 1
        elif word in ('dry', 'real') and active is None:
            markers.append(word)
            active = word
        elif word == 'end' and active:
            markers.append(word)
            active = None
        else:
            raise ValueError(('unexpected mark', word))
    require(markers == ['dry', 'end', 'real', 'end'], ('preparations', markers))
    return counts, b''.join(other)


def fixture(git, seed):
    def g(*args):
        subprocess.run([git, *args], cwd=seed, capture_output=True, check=True, timeout=60)

    seed.mkdir()
    g('init', '-q', '--template=', '-b', 'main', '--object-format=sha1')
    g('config', 'index.version', '2')
    g('config', 'gc.auto', '0')
    for i in range(300):
        name = seed / f'd{i // 100:02}/f{i:03}.txt'
        name.parent.mkdir(exist_ok=True)
        name.write_bytes(f'base {i}\n'.encode())
    g('add', '.')
    g('commit', '-qm', 'base')
    g('repack', '-adq', '--window=0')
    for i in (0, 100, 200):
        (seed / f'd{i // 100:02}/f{i:03}.txt').write_bytes(f'edited {i}\n'.encode())
    g('stash', 'push', '-q', '-m', 'three edits')


def check(git, binary, directory):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    seed = directory / 'seed'
    fixture(git, seed)
    results = {}

    def row(name, ok, detail):
        require(name not in results, ('duplicate', name))
        results[name] = ok
        print('PASS' if ok else 'FAIL', name, flush=True)
        if not ok:
            print('  observed:', detail, flush=True)

    for case in CASES:
        def run(exe):
            repo = directory / 'client'
            if repo.exists():
                shutil.rmtree(repo)
            shutil.copytree(seed, repo)
            if case == 'longer':
                (repo / 'extra.txt').write_bytes(b'untracked\n')
            elif case == 'displaced':
                # Same length, different last path. Length alone is no proof.
                (repo / 'd02/f299.txt').rename(repo / 'd02/f999.txt')
            return oracle['capture']([exe, 'stash', 'apply', '-q', 'stash@{0}'], repo, index_proof=True)

        expected = run(git)
        actual = run(binary)
        counts, err = parse(bytes.fromhex(actual['stderr']))
        actual['stderr'] = err.hex()
        print('WORK', case, *(f'{k}={counts[k]}' for k in ('dry', 'real', 'scan', 'parse', 'serialize')), flush=True)
        ok = (expected['status'] == 0 and not expected['stderr'] and not expected['stdout'] and
              oracle['equivalent'](expected, actual, 'index-stat-proven'))
        row(f'stash-apply-{case}-result', ok, (actual['status'], err[:250]))
        row(f'stash-apply-{case}-passes',
            (counts['scan'], counts['parse'], counts['serialize']) == (3, 2, 3), counts)
        if case == 'aligned':
            row('stash-apply-dry-path-searches', counts['dry'] == 0, counts)
            row('stash-apply-real-path-searches', counts['real'] == 6, counts)
        else:
            # 5N in the dry pass, 10N-K in the real pass for K changed paths.
            row(f'stash-apply-{case}-fallback', (counts['dry'], counts['real']) == (1500, 2997), counts)
    require(len(results) == 10, ('case count', results))
    failed = sum(not ok for ok in results.values())
    print(f'stash-apply-work: {len(results)} rows, {failed} failures; zero skips', flush=True)
    return int(bool(failed))


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--mark', type=Path)
    mode.add_argument('--wolf', type=Path)
    mode.add_argument('--binary', type=Path)
    parser.add_argument('--git', type=Path)
    args = parser.parse_args()
    if args.mark:
        mark(args.mark)
        return 0
    require(args.git and args.git.is_absolute(), 'absolute oracle required')
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        directory = Path(tmp)
        binary = args.binary
        if args.wolf:
            mark(directory / 'src')
            binary = directory / 'den-marked'
            subprocess.run([args.wolf, 'build', '--deny-warnings', directory / 'src/den.lu', '-o', binary],
                           cwd=directory, check=True)
        return check(args.git, binary.resolve(strict=True), directory)


if __name__ == '__main__':
    raise SystemExit(main())
