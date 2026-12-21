"""Compare complete fsck records, including the two lines of each broken link.

Git's order changes when the same objects move between loose and packed
storage. No sorting of individual lines or deduplication of the expected
records: source, target, type, multiplicity and punctuation all matter.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import resource
import runpy
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
GRAPH = runpy.run_path(str(ROOT / 'tools/fsck-graph-limits.py'))
GIT = os.environ['DEN_GIT']
require = GRAPH['require']
TYPE = rb'(?:blob|tree|commit|tag)'
ID = rb'[0-9a-f]{40}'
FACT = re.compile(rb'(?:missing|dangling) ' + TYPE + rb' (' + ID + rb')\n')
EDGE = re.compile(rb'broken link from +'+ TYPE + rb' ' + ID + rb'\n +to +' + TYPE + rb' (' + ID + rb')\n')


def canonical(text):
    records = []
    pos = 0
    while pos < len(text):
        match = EDGE.match(text, pos) or FACT.match(text, pos)
        require(match, ('unrecognized fsck output', text[pos:pos+130]))
        records.append((match.re is FACT, match.group(1), match.group()))
        pos = match.end()
    return b''.join(row[2] for row in sorted(records))


def oid(obj):
    return GRAPH['sha'](GRAPH['canonical'](*obj))


def commit(tree, label):
    head = GRAPH['graph'](3)[0][-1][1]
    return b'commit', b'tree ' + oid(tree).hex().encode() + head[45:] + label


def fixture(repo, storage, count=0, shape=''):
    GRAPH['init'](repo)
    base = GRAPH['graph'](3)[0]
    root = base[-1]
    if shape == 'dag':
        # A dangling commit owns its tree; an object referenced only by that
        # tree is not an additional tip. A ref also keeps one blob alive.
        leaf = b'blob', b'leaf'
        tree = b'tree', b'100644 child\0' + oid(leaf)
        held = b'blob', b'held'
        (repo / '.git/refs/tags/held').write_text(oid(held).hex() + '\n')
        base += [tree, leaf, commit(tree, b'disconnected\n'), held]
    elif shape == 'shared':
        left = b'tree', b'100644 x\0' + bytes([49])*20
        right = b'tree', b'100644 y\0' + bytes([49])*20
        tree = b'tree', b'40000 a\0' + oid(left) + b'40000 z\0' + oid(right)
        root = commit(tree, b'shared\n')
        base = [left, right, tree, root]
    elif shape in ('reflog', 'ignore-log'):
        tip = commit(base[1], b'old\n')
        base.append(tip)
        ident = root[1].split(b'committer ')[1].split(b'\n')[0]
        log = repo/'.git/logs/refs/heads/main'
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(oid(tip).hex().encode()+b' '+oid(root).hex().encode()+b' '+ident+b'\tchanged\n')
    elif shape:
        targets = [bytes([49])*20, bytes([50])*20]
        if shape == 'repeated':
            targets = targets[:1]*3
        if shape == 'wide':
            targets = targets[:1]*65537
        tree = b'tree', b''.join(b'100644 f%06d\0' % i + target for i, target in enumerate(targets))
        pair = [tree, commit(tree, b'broken\n')]
        if shape == 'unreachable':
            base += pair
        else:
            base = pair
            root = pair[-1]
    objects = base + [(b'blob', f'free {i}\n'.encode()) for i in range(count)]
    (repo / '.git/refs/heads/main').write_text(oid(root).hex() + '\n')
    if shape == 'index':
        GRAPH['git'](repo, 'update-index', '--add', '--cacheinfo', '100644', targets[0].hex(), 'f000000')
    directory = repo / '.git/objects'
    if storage in ('loose', 'both'):
        for obj in objects:
            name = oid(obj).hex()
            (directory/name[:2]).mkdir(exist_ok=True)
            (directory/name[:2]/name[2:]).write_bytes(zlib.compress(GRAPH['canonical'](*obj)))
    if storage != 'loose':
        GRAPH['write_pair'](directory/'pack', objects[::-1] if storage == 'reverse' else objects)


def snapshot(repo):
    return {p.relative_to(repo): (p.lstat().st_mode, hashlib.sha256(p.read_bytes()).digest() if p.is_file() else None)
            for p in repo.rglob('*')}


def exercise(repo, den, storage, count, shape='', quiet=False):
    fixture(repo, storage, count, shape)
    before = snapshot(repo)
    argv = ['fsck', '--full', '--no-progress'] + (['--no-dangling'] if quiet else [])
    if shape == 'ignore-log':
        argv.append('--no-reflogs')
    def bound():
        size = 512 << 20
        resource.setrlimit(resource.RLIMIT_AS, (size, size))
    def run(tool):
        q = subprocess.run([tool, *argv], cwd=repo, input=b'', capture_output=True, timeout=90,
                           preexec_fn=bound if shape == 'wide' else None)
        require(snapshot(repo) == before, 'fsck changed repository contents or modes')
        return q.returncode, q.stdout, q.stderr
    code, output, errors = run(GIT)
    expected_count = 0 if quiet else count + int(shape in ('dag', 'unreachable', 'ignore-log'))
    require(output.count(b'dangling ') == expected_count, ('wrong tip count', output[:300]))
    missing = 1 if shape in ('repeated', 'wide', 'shared') else 2 if shape in ('missing', 'index') else 0
    require(code == (2 if missing else 0) and output.count(b'missing ') == missing and
            output.count(b'broken link from ') == missing - int(shape == 'index'), (code, output[:300], errors[:300]))
    expect = code, canonical(output), errors
    got = run(den)
    require(got == expect, (expect[0], expect[1][:270], expect[2][:180], got[0], got[1][:270], got[2][:180]))
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--den', type=Path, required=True)
    parser.add_argument('--only')
    opt = parser.parse_args()
    rows = [(f'fsck-tips-{store}-{n}', (store, n)) for store in ('loose', 'packed', 'reverse', 'both')
            for n in (0, 1, 2, 6, 80)]
    rows += [('fsck-tips-graph', ('loose', 2, 'dag')),
             ('fsck-tips-hidden', ('packed', 80, '', True)),
             ('fsck-tips-missing', ('packed', 0, 'missing')),
             ('fsck-tips-mixed', ('loose', 2, 'missing')),
             ('fsck-tips-mixed-hidden', ('both', 2, 'missing', True)),
             ('fsck-tips-repeated', ('loose', 0, 'repeated')),
             ('fsck-tips-unreachable', ('packed', 2, 'unreachable')),
             ('fsck-tips-shared', ('reverse', 1, 'shared')),
             ('fsck-tips-index', ('packed', 2, 'index')),
             ('fsck-tips-reflog', ('both', 1, 'reflog')),
             ('fsck-tips-ignore-log', ('packed', 1, 'ignore-log'))]
    if os.uname().sysname == 'Linux':
        rows.append(('fsck-tips-wide', ('packed', 0, 'wide')))
    if opt.only:
        rows = [r for r in rows if r[0] == opt.only]
    require(rows, 'empty selection')
    failed = 0
    orders = set()
    for label, args in rows:
        with tempfile.TemporaryDirectory() as d:
            try:
                text = exercise(Path(d)/'repo', opt.den.resolve(), *args)
                if len(args) == 2 and args[1] == 80:
                    orders.add(text)
            except Exception as exc:
                print('FAIL', label, flush=True)
                print(str(exc)[:650], flush=True)
                failed += 1
            else:
                print('PASS', label, flush=True)
    if not opt.only:
        print('Git: 80 tips, distinct successful listing orders:', len(orders), flush=True)
    return int(failed != 0)


if __name__ == '__main__':
    raise SystemExit(main())
