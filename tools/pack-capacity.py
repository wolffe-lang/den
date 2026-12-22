"""Git differential for packed housekeeping and pack-objects, including old boundaries."""
import argparse
import hashlib
import os
from pathlib import Path
import random
import resource
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GRAPH = runpy.run_path(str(ROOT / 'tools/fsck-graph-limits.py'))
GIT = os.environ['DEN_GIT']
M = 1 << 20


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def run(tool, repo, *args, data=b'', bounded=False):
    def bound():
        resource.setrlimit(resource.RLIMIT_AS, (512*M, 512*M))
    p = subprocess.run([tool, *args], cwd=repo, input=data, capture_output=True, timeout=900,
                       preexec_fn=bound if bounded else None)
    return p.returncode, p.stdout, p.stderr


def git(repo, *args):
    rc, out, err = run(GIT, repo, *args)
    check(rc == 0, (args, rc, err[:300]))
    return out


def blob_graph(lengths, noisy=False):
    def oid(kind, body):
        return GRAPH['sha'](GRAPH['canonical'](kind, body))
    fill = random.Random(241).randbytes if noisy else bytes
    objects = [(b'blob', i.to_bytes(4, 'big') + fill(n - 4)) for i, n in enumerate(lengths)]
    tree = b''.join(b'100644 f%04d\0' % i + oid(k, v) for i, (k, v) in enumerate(objects))
    commit = GRAPH['graph'](3)[0][-1][1]
    commit = b'tree ' + oid(b'tree', tree).hex().encode() + commit[45:]
    return objects + [(b'tree', tree), (b'commit', commit)]


def prepare(repo, shape, n):
    GRAPH['init'](repo)
    if shape == 'many':
        objects = GRAPH['graph'](n)[0]
    elif shape == 'links':
        # One queued root, one tree and n-2 references to one blob.
        objects = GRAPH['graph'](3, n - 1)[0]
    elif shape == 'object':
        objects = blob_graph([n])
    else:
        overhead = sum(len(v) for _, v in blob_graph([4]*12)[-2:])
        size, extra = divmod(n - overhead, 12)
        objects = blob_graph([size + (i < extra) for i in range(12)], shape == 'output')
        check(sum(len(v) for _, v in objects) == n, 'aggregate mismatch')
    folder = repo / '.git/objects/pack'
    for group in (objects[:-1], objects[-1:]):
        GRAPH['write_pair'](folder, group)
    tip = GRAPH['sha'](GRAPH['canonical'](*objects[-1])).hex()
    (repo / '.git/refs/heads/main').write_text(tip + '\n')
    return len(objects)


def state(repo):
    objects = git(repo, 'cat-file', '--batch-all-objects', '--batch-check')
    check(run(GIT, repo, 'fsck', '--full') == (0, b'', b''), 'Git fsck')
    return git(repo, 'show-ref', '--head'), sorted(objects.splitlines())


def exercise(parent, den, op, shape, n):
    repo = parent / 'source'
    count = prepare(repo, shape, n)
    before = state(repo)
    check(len(before[1]) == count, 'wrong inventory')
    data = b''
    args = ['repack', '-a', '-d', '-n', '-q']
    if op == 'fsck':
        args = ['fsck', '--full']
    if op == 'writer':
        args = ['pack-objects', '-q', '--window=0', '.git/objects/pack/pack']
        data = b''.join(line[:40] + b'\n' for line in before[1])
    results = []
    for tool, name in ((GIT, 'oracle'), (den, 'candidate')):
        arm = parent / name
        shutil.copytree(repo, arm)
        rc, out, err = run(tool, arm, *args, data=data)
        check(rc == 0, (name, rc, err[:350]))
        folder = arm / '.git/objects/pack'
        if op == 'writer':
            # Git and den may choose different representations. Each must
            # print its own pack's trailer and that pair alone must suffice.
            check(len(out) == 41 and out.endswith(b'\n'), out)
            stem = 'pack-' + out[:-1].decode()
            payload = (folder / (stem + '.pack')).read_bytes()
            check(hashlib.sha1(payload[:-20]).digest() == payload[-20:] == bytes.fromhex(out.decode()), stem)
            for p in folder.iterdir():
                if p.stem != stem:
                    p.unlink()
            out = b''
        if op != 'fsck':
            indexes = list(folder.glob('*.idx'))
            check(len(indexes) == len(list(folder.glob('*.pack'))) == 1, list(folder.iterdir()))
            git(arm, 'verify-pack', indexes[0])
            if shape == 'output':
                check(indexes[0].with_suffix('.pack').stat().st_size > 128*M, 'output guard not exercised')
        check(state(arm) == before, name + ' changed object inventory or refs')
        results.append((rc, out, err))
    check(results[0] == results[1], results)


def hostile(parent, den):
    repo = parent / 'source'
    prepare(repo, 'many', 3)
    old = state(repo)
    data = b'0' * (2*M) + b'\n'
    # An aborted pack-objects may leave its own temporary. Never pass the
    # other command a directory that the first command has already changed.
    for tool, name in ((GIT, 'oracle'), (den, 'candidate')):
        arm = parent / name
        shutil.copytree(repo, arm)
        folder = arm / '.git/objects/pack'
        before = {p.name: (p.stat().st_mode, p.read_bytes()) for p in folder.iterdir()}
        rc, out, err = run(tool, arm, 'pack-objects', '-q', '.git/objects/pack/pack', data=data, bounded=True)
        after = {p.name: (p.stat().st_mode, p.read_bytes()) for p in folder.iterdir()}
        print('invalid-token', name, 'exit', rc, 'extra files', sorted(after.keys() - before.keys()), flush=True)
        check(rc == 128 and not out and err and b'trap' not in err, (name, rc, err[:120]))
        check(state(arm) == old, 'mutation after invalid object token')
        if name == 'candidate':
            check(after == before, 'candidate changed a pack file or left a temporary')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--den', type=Path, default=ROOT / 'target/release/den')
    parser.add_argument('--only')
    opt = parser.parse_args()
    rows = [(f'{op}-{shape}-{n}', (op, shape, n))
            for shape, sizes in (('many', (9999, 10000, 10001, 25000)),
                                 ('links', (99999, 100000, 100001, 150000)),
                                 ('object', (16*M - 1, 16*M, 16*M + 1, 24*M)),
                                 ('payload', (128*M - 1, 128*M, 128*M + 1, 160*M)))
            for n in sizes for op in (('repack',) if shape == 'links' else ('repack', 'writer')
                                      if shape == 'many' else ('fsck', 'repack', 'writer'))]
    for op in ('writer', 'repack'):
        rows.append((op + '-output-over', (op, 'output', 144*M)))
    rows.append(('writer-invalid-token', ()))
    if opt.only:
        rows = [row for row in rows if row[0] == opt.only]
    check(rows, 'empty selection')
    failed = []
    for name, params in rows:
        try:
            with tempfile.TemporaryDirectory() as d:
                if params:
                    exercise(Path(d), opt.den.resolve(), *params)
                else:
                    hostile(Path(d), opt.den.resolve())
        except Exception as e:
            print('FAIL', name, flush=True)
            print(str(e)[:500], flush=True)
            failed.append(name)
        else:
            print('PASS', name, flush=True)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
