#!/usr/bin/env python3
"""mergetree-leaves: which compared leaves differ, the work it takes to tell, and unusual lists.

A merge, pick or revert compares the leaves of up to three trees and reads only the bodies of those that differ.
probes/mergetree-client leaves FILE calls that comparison with the lists FILE gives and reports each entry with the
size of the body it read. Every expected list here comes from the definition: an entry differs unless the
lower-bound binary search of each list finds its path with the same mode and id. For a list that is out of order or
repeats a path, that search's own answer is the definition.

  leaves-searches, leaves-compares   three trees of 10,500 files in the pull rows' shape (tools/pull-scale-test.py),
                                     one file changed a side: no binary search and at most 3 path comparisons an
                                     entry. Up to 3 searches an entry used to take about 45 comparisons.
  leaves-shifted-work                the same with one path added at the front of one tree, so no position agrees
  leaves-apart-work                  three trees without a common path: no search, at most 5 comparisons an entry
  leaves-same-*                      the exact lists, by the definition
  leaves-fallback                    lists out of order or with a repeated path are still searched, entry by entry
"""
import argparse
import os
from pathlib import Path
import random
import subprocess
import tempfile

FILES = 10500
FILE, EXEC, LINK, MODULE = 0o100644, 0o100755, 0o120000, 0o160000


def lower_bound(entries, path):
    low, high = 0, len(entries)
    while low < high:
        middle = low + (high - low) // 2
        if entries[middle][0] < path:
            low = middle + 1
        else:
            high = middle
    return low if low < len(entries) and entries[low][0] == path else -1


def expected(trees, sizes):
    """Each list with the size of the body read for each entry, and the searches the definition makes."""
    lists, searches = [], 0
    for tree in trees:
        out = []
        for path, mode, oid in tree:
            changed = False
            for other in trees:
                searches += 1
                at = lower_bound(other, path)
                if at < 0 or other[at][1:] != (mode, oid):
                    changed = True
                    break
            size = len('Subproject commit \n') + 40 if mode == MODULE else sizes[oid] if changed else 0
            out.append((mode, oid, size, path))
        lists.append(out)
    return lists, searches


def shape(files, changed=None, oid=None, same=None):
    """Paths in order, file i at d{i % 1000}/s{(i / 1000) % 4}/f{i}.txt."""
    paths = sorted(f'd{i % 1000:03}/s{i // 1000 % 4}/f{i:05}.txt'.encode() for i in range(files))
    other = f'd{changed % 1000:03}/s{changed // 1000 % 4}/f{changed:05}.txt'.encode() if changed is not None else None
    return [(p, FILE, oid if p == other else same) for p in paths]


def cases(ids):
    """Named lists for the exact rows. ids are blobs of different sizes."""
    a, b, c, d = ids[:4]
    base = [(b'a', FILE, a), (b'dir/one', FILE, b), (b'dir/two', FILE, c), (b'z', FILE, d)]
    edit = lambda at, entry: base[:at] + [entry] + base[at + 1:]
    yield 'identical', [[base, base, base]]
    yield 'shifted', [[[(b'0', FILE, a)] + base, base, base], [base, base[:2] + [(b'dir/p', FILE, a)] + base[2:], base],
                      [base, base, base + [(b'zz', FILE, a)]], [base + [(b'zz', FILE, a)], [(b'0', FILE, a)] + base, base]]
    yield 'removed', [[base[1:], base, base], [base, base[:2] + base[3:], base], [base, base, base[:-1]]]
    twice = lambda x, y: base[:1] + [(b'dir/one', FILE, x), (b'dir/one', FILE, y)] + base[2:]
    yield 'repeated', [[twice(b, a), base, base], [base, twice(a, b), base], [twice(b, a)] * 3, [twice(b, b), base],
                       [[(b'a', FILE, a), (b'a', EXEC, a)], [(b'a', FILE, a)]]]
    yield 'unordered', [[[base[1], base[0]] + base[2:], base, base], [base, base[::-1], base], [base[::-1]] * 3,
                        [base[2:] + base[:2], base]]
    yield 'mode', [[edit(0, (b'a', EXEC, a)), base, base], [base, base, edit(3, (b'z', EXEC, d))],
                   [edit(1, (b'dir/one', EXEC, b)), edit(1, (b'dir/one', EXEC, b)), base]]
    yield 'id', [[edit(0, (b'a', FILE, b)), base, base], [base, edit(2, (b'dir/two', FILE, a)), base],
                 [edit(3, (b'z', FILE, a)), edit(3, (b'z', FILE, b)), base]]
    near = sorted([b'a', b'a.b', b'a/b', b'a0', b'ab', b'a/b.c', b'a/b0', b'a/ba'])
    yield 'prefixes', [[[(p, FILE, a) for p in near], [(p, FILE, a) for p in near if p != b'a/b'], [(p, FILE, b if p == b'ab' else a) for p in near]]]
    high = sorted([b'\x01', b'~', b'\x7f', b'\x80', b'\xc3\xa9', b'\xff', b'\xff\xff'])
    yield 'high-bytes', [[[(p, FILE, a) for p in high], [(p, FILE, a) for p in high[1:]], [(p, FILE, c if p == b'\x80' else a) for p in high]]]
    yield 'empty', [[[], base, base], [base, [], base], [[], [], []], [base, base, []]]
    yield 'counts', [[base], [base, base], [base, edit(0, (b'a', FILE, d))], [base, base, base, edit(1, (b'dir/one', FILE, d))], []]
    link, module = (b'l', LINK, a), (b'm', MODULE, 'ab' * 20)
    yield 'links-and-modules', [[base + [], base[:3] + [link, module] + base[3:], base[:3] + [link, module] + base[3:]],
                                [base[:3] + [link, module] + base[3:]] * 3, [base[:3] + [(b'l', LINK, b), (b'm', MODULE, 'cd' * 20)], base[:3] + [link, module]]]


def random_cases(ids, count=300):
    r = random.Random(9029)
    names = [b'a', b'a.b', b'a/b', b'ab', b'b', b'\xff']
    for _ in range(count):
        trees = []
        for _ in range(r.randrange(1, 5)):
            if r.random() < .6:
                paths = sorted(r.sample(names, r.randrange(len(names) + 1)))
            else:
                paths = [r.choice(names) for _ in range(r.randrange(7))]
            trees.append([(p, r.choice((FILE, FILE, FILE, EXEC)), r.choice(ids[:2])) for p in paths])
        yield trees


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', default='native')
    a = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    probe, git = root / 'target' / a.tier / 'mergetree-client', os.environ['DEN_GIT']
    failures, rows = [], 0

    def row(name, ok, detail):
        nonlocal rows
        rows += 1
        print(('PASS ' if ok else 'FAIL ') + name + ': ' + detail, flush=True)
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory(dir=root / 'target') as tmp:
        work = Path(tmp)

        def run(*argv, data=None):
            return subprocess.run([git, *argv], cwd=work, input=data, capture_output=True, check=True, timeout=60).stdout.decode().strip()

        run('init', '-q')
        sizes = {run('hash-object', '-w', '--stdin', data=b'x' * n): n for n in (3, 5, 9, 17)}
        ids = list(sizes)

        def leaves(trees):
            text = ''.join('tree\n' + ''.join(f'{mode} {oid} {path.hex()}\n' for path, mode, oid in tree) for tree in trees)
            (work / 'lists').write_text(text)
            return subprocess.run([probe, 'leaves', 'lists'], cwd=work, capture_output=True, timeout=120)

        def compare(trees):
            """(result as defined, searches, comparisons, searches by the definition, detail)"""
            r = leaves(trees)
            lists, searches = expected(trees, sizes)
            wanted = b''.join(b''.join(f'{mode} {oid} {size} '.encode() + path + b'\0' for mode, oid, size, path in out) + b'\0' for out in lists)
            fields = dict(f.split('=') for f in r.stderr.decode(errors='replace').split() if '=' in f) if r.returncode == 0 else {}
            entries = sum(map(len, trees))
            same = r.returncode == 0 and r.stdout == wanted and fields.get('entries') == str(entries)
            return same, int(fields.get('searches', -1)), int(fields.get('compares', -1)), searches, f'exit {r.returncode} {r.stderr[-120:]!r}'

        plain = shape(FILES, same=ids[0])
        ours, theirs = shape(FILES, 100, ids[1], ids[0]), shape(FILES, 7000, ids[2], ids[0])
        total = 3 * FILES
        same, searches, compares, defined, detail = compare([ours, theirs, plain])
        row('leaves-searches', searches == 0, f'{searches} binary searches for {total} entries; want 0; {detail}')
        row('leaves-compares', 0 <= compares <= 3 * total, f'{compares} comparisons for {total} entries, {compares / total:.1f} an entry; want at most 3')
        row('leaves-same-large', same, f'{total} entries, two changed paths read; {detail}')
        shifted = [[(b'0first', FILE, ids[3])] + ours, theirs, plain]
        same, searches, compares, defined, detail = compare(shifted)
        row('leaves-shifted-work', searches == 0 and 0 <= compares <= 3 * total + 9, f'searches={searches} compares={compares}; want 0 and at most {3 * total + 9}')
        row('leaves-same-large-shifted', same, detail)
        apart = [[(path + suffix, mode, oid) for path, mode, oid in plain] for suffix in (b'.a', b'.b', b'.c')]
        same, searches, compares, defined, detail = compare(apart)
        row('leaves-apart-work', searches == 0 and 0 <= compares <= 5 * total, f'searches={searches} compares={compares}; want 0 and at most {5 * total}')
        row('leaves-same-large-apart', same, detail)
        fallback = []
        for name, sets in cases(ids):
            results = [compare(trees) for trees in sets]
            bad = [i for i, q in enumerate(results) if not q[0]]
            row('leaves-same-' + name, not bad, f'{len(sets) - len(bad)} of {len(sets)} sets as defined' + (f'; first wrong set {bad[0]}: {results[bad[0]][4]}' if bad else ''))
            if name in ('repeated', 'unordered'):
                fallback += [(q[1], q[3]) for q in results]
        row('leaves-fallback', len(fallback) == 9 and all(got == want > 0 for got, want in fallback), f'searches made and defined for repeated and unordered sets {fallback}')
        bad = count = 0
        for trees in random_cases(ids):
            count += 1
            bad += not compare(trees)[0]
        row('leaves-same-random', count == 300 and not bad, f'{count - bad} of {count} sets as defined, seed 9029')
        # A body that is missing or of the wrong kind is reported only if it is read, and the first one read wins.
        gone, kind = '12' * 20, run('mktree', data=b'')
        entry = lambda oid, name=b'm': (name, FILE, oid)
        cases_read = [([[entry(gone)]] * 3, 0, b''), ([[entry(gone)], [entry(ids[0])]], 1, b'not_found'), ([[entry(ids[0])], [entry(gone)]], 1, b'not_found'),
                      ([[entry(kind, b'k'), entry(gone)], []], 1, b'bad_oid'), ([[entry(gone, b'k'), entry(kind)], []], 1, b'not_found')]
        wrong = []
        for trees, code, name in cases_read:
            r = leaves(trees)
            if r.returncode != code or code and (r.stderr.strip() != name or r.stdout):
                wrong.append((r.returncode, r.stderr[-80:]))
        row('leaves-same-missing', not wrong, f'{len(cases_read) - len(wrong)} of {len(cases_read)} missing or wrong bodies reported as before {wrong}')
        r = leaves([[(b'd', 0o40000, ids[0])]])
        row('leaves-same-refusal', r.returncode == 1 and b'merge nonregular tree entry' in r.stderr and not r.stdout, f'exit {r.returncode} {r.stderr[-80:]!r}')
    print(f'mergetree-leaves: {rows} rows, {len(failures)} failures {failures}; zero skips', flush=True)
    raise SystemExit(1 if failures or rows != 23 else 0)


if __name__ == '__main__':
    main()
