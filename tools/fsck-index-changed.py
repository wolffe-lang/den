#!/usr/bin/env python3
"""fsck refuses an index whose size changes while it is being read.

fsck reads the index through one held descriptor, a window at a time. A
second, marked build of den stops after its first window of the index, says
"index held" on stdout and waits for one byte on stdin. Meanwhile the test
grows or shrinks the index file. den must then refuse with its named line,
and print nothing else. An unchanged index read through the same pause must
give Git's result, as must both builds with no pause.

The fixture comes from tools/fsck-root-limits.py's builders: a 3,000-entry v2
index (216,032 bytes, four windows) whose last entry alone holds one blob.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import select
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACK = runpy.run_path(str(ROOT / 'tools/fsck-pack-work.py'))
LIMITS = runpy.run_path(str(ROOT / 'tools/fsck-root-limits.py'))
require, snapshot = PACK['require'], PACK['snapshot']
ARGS = LIMITS['ARGS']
HELD = b'index held\n'
REFUSED = b'den: not yet implemented: fsck index changed while being read (M4, vc13)\n'
ENTRIES = 3000
ANCHOR = '            var body = w.end - got\n'
PAUSE = ('            if got == 0 && (env_get("DEN_TEST_INDEX_GROW") else "") == "yes" {\n'
         '                fs_write_chunk(1, "index held\\n".bytes()) else |_| { return io }\n'
         '                let ack = fs_read_chunk(0, 1) else |_| { return io }\n'
         '                if ack.len != 1 || ack[0] != 89 as byte { return io }\n'
         '            }\n')


def mark(dest):
    """A copy of src whose fsck_index pauses after the index's first window."""
    shutil.copytree(ROOT / 'src', dest)
    path = dest / 'index/stream.lu'
    text = path.read_text()
    start = text.index('pub fn fsck_index(')
    stop = text.index('\n}\n', start)
    require(text[start:stop].count(ANCHOR) == 1, 'fsck_index pause anchor')
    where = text.index(ANCHOR, start, stop)
    path.write_text(text[:where] + PAUSE + text[where:])


def fixture(repo):
    ids = LIMITS['small'](repo)
    data = LIMITS['flat_index'](ENTRIES, ids['A'], ids['B'])
    require(len(data) == 12 + ENTRIES * 72 + 20 and len(data) > 3 * 65536, ('index size', len(data)))
    (repo / '.git/index').write_bytes(data)
    return data


def run(tool, repo, env=None):
    p = subprocess.run([str(tool), *ARGS], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=300, env=env)
    require(p.returncode >= 0, ('signal', tool, p.returncode))
    return p.returncode, p.stdout, p.stderr


def paused(marked, repo, change):
    """Run the marked build; at its pause apply change to the index, then let it go on."""
    child = subprocess.Popen([str(marked), *ARGS], cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=dict(os.environ, DEN_TEST_INDEX_GROW='yes'))
    try:
        ready = select.select([child.stdout], [], [], 60)[0]
        line = child.stdout.readline() if ready else b''
        require(line == HELD, ('missing index pause', line))
        change(repo / '.git/index')
        after = snapshot(repo)
    finally:
        out, err = child.communicate(b'Y', timeout=300)
    require(child.returncode >= 0, ('signal', child.returncode))
    return (child.returncode, line + out, err), after


def grow(path):
    with open(path, 'ab') as f:
        f.write(bytes(64))


def shrink(path):
    with open(path, 'r+b') as f:
        f.truncate(path.stat().st_size - 72)


def unchanged(path):
    require(path.stat().st_size == 12 + ENTRIES * 72 + 20, 'index changed before the pause ended')


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--mark', type=Path)
    mode.add_argument('--wolf', type=Path)
    args = p.parse_args()
    if args.mark:
        mark(args.mark)
        return 0
    require(hashlib.sha256(Path(os.environ['DEN_GIT']).read_bytes()).hexdigest() == PACK['GIT_SHA'], 'Git digest')
    den = ROOT / 'target/release/den'
    rows = {}

    def row(name, ok, detail=None):
        require(name not in rows, ('duplicate row', name))
        rows[name] = ok
        print('PASS' if ok else 'FAIL', name, flush=True)
        if not ok:
            print('DETAIL', name, repr(detail)[:600], flush=True)

    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        root = Path(tmp)
        root.chmod(0o755)
        mark(root / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', 'src/den.lu', '-o', 'marked-den'],
                       cwd=root, check=True)
        marked = root / 'marked-den'
        repo = root / 'repo'
        data = fixture(repo)
        stamp = (repo / '.git/index').stat()
        before = snapshot(repo)
        git = run(os.environ['DEN_GIT'], repo)
        require(snapshot(repo) == before, 'Git changed the fixture')
        require(git == (0, b'', b''), ('unexpected Git result', git))
        stock = run(den, repo)
        row('fsck-index-stock-control', stock == git and snapshot(repo) == before, stock)
        plain = run(marked, repo)
        row('fsck-index-marked-control', plain == git and snapshot(repo) == before, plain)
        # A build that never pauses fails these rows; it does not stop the test.
        try:
            held, after = paused(marked, repo, unchanged)
            row('fsck-index-held-unchanged', held == (git[0], HELD + git[1], git[2]) and after == before, held)
        except ValueError as e:
            row('fsck-index-held-unchanged', False, e)
        for name, change in (('grow', grow), ('shrink', shrink)):
            try:
                got, after = paused(marked, repo, change)
                row('fsck-index-changed-' + name, got == (2, HELD, REFUSED) and snapshot(repo) == after, got)
            except ValueError as e:
                row('fsck-index-changed-' + name, False, e)
            # Same file, bytes and times again, so every row starts from one fixture.
            (repo / '.git/index').write_bytes(data)
            os.utime(repo / '.git/index', ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            require(snapshot(repo) == before, 'fixture not restored')
    require(len(rows) == 5, 'wrong number of rows')
    failures = sum(not v for v in rows.values())
    print(f'fsck-index-changed: {len(rows)} rows, {failures} failures; zero skips', flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
