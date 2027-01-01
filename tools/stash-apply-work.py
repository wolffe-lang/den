#!/usr/bin/env python3
"""Count actual work on a quiet apply in a separately compiled test copy.

Only lookups inside transition preparation count: binary searches, and paths
looked up by following a sorted list. When every list has the same paths neither
is needed, so lists that do not line up must show the second. Each worktree scan
also uses binary searches; it is counted separately, not as preparation. Count the
file, HEAD and index entries actually leaving the scan region and each kept
entry rebuilt. Mismatched files must still leave Git's complete state.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import runpy
import select
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = b'STASH-WORK '
CASES = ('aligned', 'longer', 'displaced', 'dirty')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def mark(destination):
    tree = shutil.copytree(ROOT / 'src', destination)

    def before(file, line, statements):
        path = tree / file
        text = path.read_text()
        require(text.count(line) == 1, ('mark', line))
        path.write_text(text.replace(line, statements + line))

    def insert(file, signature, statements):
        path = tree / file
        text = path.read_text()
        require(text.count(signature) == 1, ('mark', signature))
        start = text.index(' {\n', text.index(signature)) + 3
        path.write_text(text[:start] + statements + text[start:])

    # Only the test copy can stop after AUTO_MERGE, before the second preparation.
    before('stash/apply.lu', '    worktree.transition(ctx, mut tx.value, merged, "merge")?',
           '    if (env_get("DEN_TEST_REPLACE_INODE") else "") == "yes" {\n'
           '        fs_write_chunk(1, "before transition\\n".bytes())?\n'
           '        let ack = fs_read_chunk(0, 1) else |_| { return io }\n'
           '        if ack.len != 1 || ack[0] != 89 as byte { return io }\n'
           '    }\n')
    for name in ('flat_at', 'index_at', 'file_at'):
        insert('worktree/model.lu', f'fn {name}(', '    eprint("STASH-WORK search")\n')
    for name in ('flat_from', 'file_from'):
        insert('worktree/transition.lu', f'fn {name}(', '    eprint("STASH-WORK follow")\n')
    for file, name, label in (('worktree/scan.lu', 'scan_index_held', 'scan'),
                              ('index/index.lu', 'parse_counted', 'parse'),
                              ('index/index.lu', 'serialize_counted', 'serialize')):
        insert(file, f'fn {name}(', f'    eprint("STASH-WORK {label}")\n')
    before('worktree/transition.lu', '    if failed {\n        let snapshot = scan_index_held(ctx, value, validated)?',
           '    if !failed {\n'
           '        let side = if dry then "dry" else "real"\n'
           '        eprint("STASH-WORK held {side} {held[0].files.len} {held[0].head_entries.len} {held[0].index.entries.len}")\n'
           '    }\n')
    before('worktree/transition.lu', '                    entry = entry_for(snapshot.files[disk], [copy entry], add_options())?',
           '                    eprint("STASH-WORK rebuild")\n')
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
        elif word == 'follow' and active:
            counts[active + '_follow'] += 1
        elif word.startswith('held '):
            parts = word.split(' ')
            require(active is None and len(parts) == 5 and parts[1] in ('dry', 'real') and
                    all(x.isdecimal() for x in parts[2:]), ('handoff', word))
            markers.append('held-' + parts[1])
            counts[parts[1] + '_held'] = tuple(map(int, parts[2:]))
        elif word == 'rebuild' and active == 'real':
            counts['rebuilt'] += 1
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
    require(markers == ['held-dry', 'dry', 'end', 'held-real', 'real', 'end'], ('preparations', markers))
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


def race_stat(git, binary, directory, seed, proof):
    """Replace one kept file without changing its bytes, mode or mtime."""
    repo = shutil.copytree(seed, directory / 'race')
    for path in repo.glob('d*/f*.txt'):
        os.utime(path, (1600000000, 1600000000))
    for args in (['update-index', '--refresh'], ['write-tree']):
        subprocess.run([git, *args], cwd=repo, check=True, capture_output=True, timeout=60)
    index = repo / '.git/index'
    lock = repo / '.git/index.lock'
    name = 'd02/f299.txt'
    kept = repo / name
    before = proof(repo, index.read_bytes())
    require(len(before) == 300 and all(r['own_stat_equal'] for r in before), 'cold index')
    require(before[-1]['path_hex'] == name.encode().hex(), 'wrong kept path')
    old = before[-1]['index_stat'][5]
    with tempfile.TemporaryFile(dir=directory) as errors:
        child = subprocess.Popen([binary, 'stash', 'apply', '-q', 'stash@{0}'], cwd=repo,
                                 env=dict(os.environ, DEN_TEST_REPLACE_INODE='yes'),
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
        try:
            require(select.select([child.stdout], [], [], 60)[0], 'missing transition marker')
            require(child.stdout.readline() == b'before transition\n' and lock.is_file() and
                    (repo / '.git/AUTO_MERGE').is_file(), 'wrong transition boundary')
            replacement = repo / '.git/replacement'
            shutil.copy2(kept, replacement)
            replacement.replace(kept)
            new = kept.stat().st_ino & 0xffffffff
            require(old != new and kept.stat().st_mtime_ns == 1600000000 * 10**9 and
                    kept.read_bytes() == b'base 299\n', 'inode replacement failed')
        finally:
            output, _ = child.communicate(input=b'Y', timeout=60)
        errors.seek(0)
        counts, err = parse(errors.read())
    require(child.returncode == 0 and not output and not err and not lock.exists(),
            ('late replacement', child.returncode, output, err))
    require(counts['dry_held'] == (0, 0, 0) and
            (counts['scan'], counts['parse'], counts['serialize']) == (3, 2, 1), 'wrong passes')
    after = proof(repo, index.read_bytes())
    require(len(after) == 300 and after[-1]['path_hex'] == name.encode().hex() and
            after[-1]['own_worktree_stat'][5] == new and kept.read_bytes() == b'base 299\n' and
            (repo / 'd00/f000.txt').read_bytes() == b'edited 0\n', 'unexpected apply state')
    observed = after[-1]['index_stat'][5]
    print(f'INODE before={old} replacement={new} indexed={observed}', flush=True)
    return after[-1]['own_stat_equal'] and counts['real_held'] == (300, 300, 300), counts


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
            elif case == 'dirty':
                # All names still match, but the last tracked file does not.
                (repo / 'd02/f299.txt').write_bytes(b'keep this unrelated local edit\n')
            return oracle['capture']([exe, 'stash', 'apply', '-q', 'stash@{0}'], repo, index_proof=True)

        expected = run(git)
        actual = run(binary)
        counts, err = parse(bytes.fromhex(actual['stderr']))
        actual['stderr'] = err.hex()
        print('WORK', case, *(f'{k}={counts[k]}' for k in ('dry', 'real', 'dry_follow', 'real_follow', 'scan', 'parse', 'serialize')), flush=True)
        print('CARRIED', case, counts['dry_held'], counts['real_held'], 'rebuilt', counts['rebuilt'], flush=True)
        ok = (expected['status'] == 0 and not expected['stderr'] and not expected['stdout'] and
              oracle['equivalent'](expected, actual, 'index-stat-proven'))
        row(f'stash-apply-{case}-result', ok, (actual['status'], err[:250]))
        row(f'stash-apply-{case}-passes',
            (counts['scan'], counts['parse'], counts['serialize']) == (3, 2, 1), counts)
        if case == 'aligned':
            row('stash-apply-dry-path-searches', counts['dry'] == counts['dry_follow'] == 0, counts)
            row('stash-apply-real-path-searches', counts['real'] == 3 and counts['real_follow'] == 0, counts)
            row('stash-apply-dry-handoff', counts['dry_held'] == (0, 0, 0), counts)
            row('stash-apply-real-handoff', counts['real_held'] == (0, 0, 0), counts)
            row('stash-apply-kept-rebuilds', counts['rebuilt'] == 0, counts)
        else:
            # Even when all paths line up, a dirty file needs its real observation.
            # Otherwise every path is looked up in the target and on disk, once to
            # collect the paths and again for each step that uses them.
            followed = (0, 0) if case == 'dirty' else (900, 1794)
            held = (301 if case == 'longer' else 300, 300, 300)
            rebuilt = 297 if case == 'longer' else 296
            fallback = ((counts['dry'], counts['real']) == (0, 6) and
                        (counts['dry_follow'], counts['real_follow']) == followed and
                        counts['dry_held'] == counts['real_held'] == held and counts['rebuilt'] == rebuilt)
            row(f'stash-apply-{case}-fallback', fallback, counts)
    proof = oracle['INDEX_PROOF']['proof']
    row('stash-apply-race-stat', *race_stat(git, binary, directory, seed, proof))
    require(len(results) == 17, ('case count', results))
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
