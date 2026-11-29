#!/usr/bin/env python3
"""den#193 fix 3: the index's cache-tree (TREE) extension is parsed once per index read.

probes/index-client counts the cache-tree parses of four steps on an index the pinned Git wrote with a full cache
tree (`add`, then `write-tree`, over three levels of directories), and reads two damaged copies of it. The damage
is the same in both: the record after the root has the first digit of its entry count made `x`.

  index-tree-parses-read        reading the index (index.parse): 1 parse, the record syntax and every record's
                                entry span checked in one pass
  index-tree-root-records       the root tree's id (index.parsed_root): 1 record read, the root's, the read
                                having checked every record (every record is read today)
  index-tree-parses-invalidate  invalidating one path (index.invalidate_tree): 1
  index-tree-parses-write       writing the result (index.serialize): 1
  index-tree-root-only          the root of the read value after its records past the root are made malformed in
                                the value: the root's id, as `git write-tree` prints it, since the root lookup
                                reads the root record alone
  index-tree-damage-read        an index file with that damage, its trailer recomputed: index.parse refuses it
                                (invalid_index). The read carries the check, so the narrower root lookup is
                                never reached with a damaged extension from disk.

tools/index-damage-test.py holds the same damaged file at today's exit and message on every index-reading command.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'


def damaged(data):
    """An index file's bytes with its TREE extension's record after the root made malformed, the trailer
    recomputed."""
    data = bytearray(data)
    at = data.find(b'TREE', 12 + 62)
    assert at > 0, 'no cache tree'
    size = int.from_bytes(data[at + 4:at + 8], 'big')
    ext = data[at + 8:at + 8 + size]
    pos = ext.index(b'\0') + 1
    negative = ext[pos:pos + 1] == b'-'
    pos = ext.index(b'\n', pos) + 1 + (0 if negative else 20)
    pos = ext.index(b'\0', pos) + 1
    assert ext[pos:pos + 1].isdigit(), ext[:pos + 8]
    ext[pos] = ord('x')
    data[at + 8:at + 8 + size] = ext
    data[-20:] = hashlib.sha1(bytes(data[:-20])).digest()
    return bytes(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    probe = root / 'target' / a.tier / 'index-client'
    if not probe.is_file():
        raise SystemExit(f'FAIL index-tree-input: build target/{a.tier}/index-client first')
    out = root / 'target/runs' / ('index-tree-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    def run(argv, cwd):
        p = subprocess.run([str(x) for x in argv], cwd=cwd, capture_output=True, timeout=120)
        assert p.returncode == 0, (argv, p.stdout[-300:], p.stderr[-300:])
        return p.stdout.decode()

    repo = out / 'repo'
    run([git, 'init', '-q', repo], out)
    for i in range(60):
        f = repo / f'd{i % 5}' / f's{i % 3}' / f't{i % 2}' / f'f{i}.txt'
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f'{i}\n')
    run([git, 'add', '.'], repo)
    tree = run([git, 'write-tree'], repo).strip()
    index = repo / '.git/index'
    assert b'TREE' in index.read_bytes(), 'write-tree left no cache tree'
    rows = []

    def row(name, ok, detail):
        rows.append(ok)
        print(('PASS ' if ok else 'FAIL ') + f'{name}: {detail}', flush=True)

    counts = {}
    for line in run([probe, 'tree-parses', index], out).splitlines():
        step, n = line.split()
        counts[step] = int(n)
    records = run([git, 'ls-tree', '-r', '-d', tree], repo).count('\n') + 1
    for step, want in (('read', 1), ('invalidate', 1), ('write', 1)):
        got = counts.get(step)
        row(f'index-tree-parses-{step}', got == want, f'{got} cache-tree parses, {want} wanted')
    got = counts.get('root-records')
    row('index-tree-root-records', got == 1,
        f'{got} cache-tree records read for the root, 1 wanted (the extension holds {records})')

    got = run([probe, 'root-after-damage', index], out).strip()
    row('index-tree-root-only', got == f'root {tree}',
        f'{got!r}; the root record alone gives `root {tree}`, as `git write-tree` prints it')

    bad = out / 'damaged-index'
    bad.write_bytes(damaged(index.read_bytes()))
    got = run([probe, 'read', bad], out).strip()
    row('index-tree-damage-read', got == 'read error invalid_index',
        f'{got!r}; index.parse refuses a cache tree damaged after a valid root')

    failures = rows.count(False)
    print(f'index-tree: {len(rows)} rows, {failures} failures', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
