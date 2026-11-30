#!/usr/bin/env python3
"""den#193: the index is parsed once per command. A command that reads the index and then opens an index transaction
passes what it read to index.begin_from, which takes index.lock exactly as index.begin does and reads the file under
it. It keeps the held value only when the file's bytes are identical, length and every byte, to the bytes that value
was parsed from; otherwise it parses what it has just read. Nothing is trusted but byte equality.

probes/index-client `once GITDIR MODE [FILE]` holds a read of GITDIR's index, lets a foreign writer act (MODE), then
calls begin_from and prints the parses it made, what the transaction holds, and whether that equals a fresh read:
by serialization (same-as-fresh) and field by field (fields-as-fresh: the version, each entry's stat, id, flags,
extended flags and path, each extension), which also sees the fields a write derives again. Every row that holds a
value wants both.
The index is one the pinned Git wrote with a full cache tree (60 files over three levels of directories).

  index-once-unchanged     the file untouched: 0 parses, the value a fresh read gives
  index-once-changed       the pinned Git's index with one more path installed between the read and the lock:
                           1 parse, the new path held
  index-once-skiphash      an index the pinned Git wrote under index.skipHash (a null trailer), untouched: 0 parses;
                           byte equality needs no checksum
  index-once-absent        no index at the read, the pinned Git's installed before the lock: 1 parse, Git's entries
  index-once-damaged       fix 3's damaged cache tree installed: 1 parse, refused as begin refuses it
  index-once-last-byte     the same size, only the trailer's last byte changed: 1 parse, begin's result (a read does
                           not check the trailer, so the same entries)
  index-once-size          the trailer written twice: its last 20 bytes equal the held trailer, the size 20 more:
                           1 parse, begin's result
  index-once-after-commit  a transaction after this command's own commit, from what it wrote: 0 parses
  index-once-after-commit-skewed
                           the same after a commit of a value held unlike its written form (version 3 with no
                           extended entry, flags without their name-length bits): 0 parses, and the value kept is
                           what a fresh read gives, field by field (den#205)
  index-once-lock          a foreign index.lock: begin_from refuses with `exists` and leaves the lock; the writer
                           then installs a changed index, and begin_from parses once and holds the writer's entries,
                           never the held copy
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess

GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    damaged = runpy.run_path(str(root / 'tools/index-tree-test.py'))['damaged']
    probe = root / 'target' / a.tier / 'index-client'
    if not probe.is_file():
        raise SystemExit(f'FAIL index-once-input: build target/{a.tier}/index-client first')
    out = root / 'target/runs' / ('index-once-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    def run(argv, cwd, check=True):
        p = subprocess.run([str(x) for x in argv], cwd=cwd, capture_output=True, timeout=120)
        if check:
            assert p.returncode == 0, (argv, p.stdout[-300:], p.stderr[-300:])
        return p.stdout.decode()

    base = out / 'base'
    run([git, 'init', '-q', base], out)
    for i in range(60):
        f = base / f'd{i % 5}' / f's{i % 3}' / f't{i % 2}' / f'f{i}.txt'
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f'{i}\n')
    run([git, 'add', '.'], base)
    run([git, 'write-tree'], base)
    original = (base / '.git/index').read_bytes()
    assert b'TREE' in original, 'write-tree left no cache tree'
    entries = 60

    def fresh(name):
        repo = out / name
        shutil.copytree(base, repo, symlinks=True)
        return repo

    def side(name, data):
        path = out / f'{name}.index'
        path.write_bytes(data)
        return path

    # The pinned Git's index with one more path, written in a copy.
    grown = fresh('grown')
    (grown / 'new.txt').write_text('new\n')
    run([git, 'add', 'new.txt'], grown)
    changed = side('changed', (grown / '.git/index').read_bytes())
    assert len(changed.read_bytes()) != len(original)

    rows = []

    def row(name, ok, detail):
        rows.append(ok)
        print(('PASS ' if ok else 'FAIL ') + f'{name}: {detail}', flush=True)

    def once(repo, mode, file=None):
        # A probe that stops with an error (a plant can leave it nothing valid to read) fails its row by name.
        argv = [probe, 'once', repo / '.git', mode] + ([file] if file is not None else [])
        p = subprocess.run([str(x) for x in argv], cwd=out, capture_output=True, timeout=120)
        lines = p.stdout.decode().splitlines()
        if p.returncode != 0:
            lines.append(f'exit {p.returncode}: {p.stderr.decode().strip()[-200:]}')
        return {line.split(' ', 1)[0]: line.split(' ', 1)[1] if ' ' in line else '' for line in lines}, lines

    def held_ok(got, parses, count):
        return (got.get('parses') == str(parses) and got.get('begin_from') == f'ok {count}' and
                got.get('same-as-fresh') == 'yes' and got.get('fields-as-fresh') == 'yes' and 'exit' not in got)

    got, lines = once(fresh('unchanged'), 'none')
    row('index-once-unchanged', held_ok(got, 0, entries), f'{lines}; 0 parses and the fresh read wanted')

    got, lines = once(fresh('changed'), 'replace', changed)
    row('index-once-changed', held_ok(got, 1, entries + 1), f'{lines}; 1 parse and {entries + 1} entries wanted')

    skip = fresh('skiphash')
    run([git, 'config', 'index.skipHash', 'true'], skip)
    run([git, 'update-index', '--force-write-index'], skip)
    assert (skip / '.git/index').read_bytes()[-20:] == bytes(20), 'the pinned Git wrote a trailer'
    got, lines = once(skip, 'none')
    row('index-once-skiphash', held_ok(got, 0, entries), f'{lines}; 0 parses wanted: a null trailer, bytes equal')

    absent = fresh('absent')
    (absent / '.git/index').unlink()
    got, lines = once(absent, 'replace', side('original', original))
    row('index-once-absent', held_ok(got, 1, entries), f'{lines}; 1 parse and the installed index wanted')

    def as_begin(name, data):
        """begin_from on a held read with data installed before the lock, against begin on data itself."""
        file = side(name, data)
        target = fresh(f'{name}-begin')
        (target / '.git/index').write_bytes(data)
        want = run([probe, 'begin', target / '.git'], out).strip()
        got, lines = once(fresh(name), 'replace', file)
        result = ('begin_from ' + got['begin_from']) if 'begin_from' in got else ''
        same = result.replace('begin_from', 'begin', 1) == want
        if want.startswith('begin ok'):
            same = same and got.get('same-as-fresh') == 'yes' and got.get('fields-as-fresh') == 'yes'
        return got.get('parses') == '1' and same and 'exit' not in got, f'{lines}; 1 parse and `{want}` wanted'

    ok, detail = as_begin('damaged', damaged(original))
    row('index-once-damaged', ok, detail)

    flipped = bytearray(original)
    flipped[-1] ^= 0xff
    ok, detail = as_begin('last-byte', bytes(flipped))
    row('index-once-last-byte', ok, detail)

    ok, detail = as_begin('size', original[:-20] + original[-20:] + original[-20:])
    row('index-once-size', ok, detail)

    got, lines = once(fresh('after-commit'), 'commit')
    row('index-once-after-commit', held_ok(got, 0, entries), f'{lines}; 0 parses after the command\'s own commit')

    got, lines = once(fresh('after-commit-skewed'), 'commit-skewed')
    row('index-once-after-commit-skewed', held_ok(got, 0, entries),
        f'{lines}; 0 parses after a commit of a value held unlike its written form, and a fresh read\'s value kept')

    locked = fresh('lock')
    got, lines = once(locked, 'lock', changed)
    ok = (got.get('first') == 'exists' and got.get('lock') == 'kept yes' and held_ok(got, 1, entries + 1) and
          not (locked / '.git/index.lock').exists())
    row('index-once-lock', ok,
        f'{lines}; `exists` with the lock kept, then 1 parse and the writer\'s {entries + 1} entries wanted')

    failures = rows.count(False)
    print(f'index-once: {len(rows)} rows, {failures} failures', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
