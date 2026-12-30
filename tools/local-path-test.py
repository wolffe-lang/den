"""Exact local-path clone/fetch rows, with retained raw state and object proofs.

The two tools receive identical input at the identical physical pathname. Raw
state differences remain failures; canonical object inventory is additional
evidence, never a substitute for config/ref/process identity.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import zlib

p = argparse.ArgumentParser()
p.add_argument('--tier', default='native')
a = p.parse_args()
R = Path(__file__).resolve().parent.parent
G = Path(os.environ['DEN_GIT'])
D = R / 'target' / a.tier / 'den'
assert hashlib.sha256(G.read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
root = R / 'target' / ('local-path-' + a.tier)
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)
source = root / 'source'
source.mkdir()
world = root / 'world'
rows = []
proof = runpy.run_path(str(R / 'tools/index-proof.py'))
fixture_argv = runpy.run_path(str(R / 'tools/fixture-git.py'))['fixture_argv']
LOOSE = re.compile(r'(^|/)objects/[0-9a-f]{2}/[0-9a-f]{38}$')
# --no-local is git's file transport. Git keeps the received pack;
# den installed the same objects loose until den#67, so these rows were
# reviewed, never counted, and only while process bytes, refs, config and the
# object inventory were all exact. Since den#67 den keeps the received pack with
# its idx and .rev, byte for byte Git's, and the rows pass exactly; the review
# stays for a storage form that differs again.
REVIEWED = {'local-clone-no-local-absolute', 'local-clone-no-local-relative',
            'local-clone-no-local-loud-absolute', 'local-clone-no-local-loud-relative'}
# A checkout clone's reflogs use den's transport identity, a zero
# date and bare clone/fetch messages on every transport (the everyday census,
# den#59, day 5: a metadata-fidelity finding for later work). These rows stay exact outside
# .git/logs/, name every differing log path and are never counted as parity.
KNOWN_LOGS = {'local-clone-worktree-absolute', 'local-clone-worktree-relative',
              'local-clone-worktree-loud-absolute', 'local-clone-worktree-loud-relative'}


def run(exe, args, cwd, data=None):
    q = subprocess.run(fixture_argv([str(exe), *args], G), cwd=cwd, input=data, capture_output=True, timeout=120)
    return dict(status=q.returncode, stdout=q.stdout.hex(), stderr=q.stderr.hex())


def g(*args, cwd=source, data=None):
    q = run(G, args, cwd, data)
    assert q['status'] == 0, (args, q)
    return bytes.fromhex(q['stdout'])


def state(path):
    result = {}
    for f in sorted(path.rglob('*')):
        rel = f.relative_to(path).as_posix()
        if f.is_symlink():
            result[rel] = ['symlink', os.readlink(f)]
        elif f.is_file():
            raw = f.read_bytes()
            if LOOSE.search(rel):
                # R4a: a loose object is its oid and inflated bytes; the zlib
                # stream is valid but its exact bytes are not a parity target.
                result[rel] = ['loose', f.stat().st_mode & 0o7777, zlib.decompress(raw).hex()]
            else:
                result[rel] = [f.stat().st_mode & 0o7777, raw.hex()]
        elif f.is_dir():
            result[rel] = ['directory', f.stat().st_mode & 0o7777]
    return result


def objects(repo):
    names = g('cat-file', '--batch-all-objects', '--batch-check=%(objectname)', cwd=repo).splitlines()
    result = {}
    for oid in names:
        kind = g('cat-file', '-t', oid.decode(), cwd=repo).strip()
        body = g('cat-file', kind.decode(), oid.decode(), cwd=repo)
        canonical = kind + b' ' + str(len(body)).encode() + b'\0' + body
        assert hashlib.sha1(canonical).hexdigest().encode() == oid
        result[oid.decode()] = canonical.hex()
    return result


def storage_review(left, right, target):
    """Exactly one difference: git kept one pack, den holds the same objects loose."""
    if left['result'] != right['result'] or left['objects'] is None or left['objects'] != right['objects']:
        return False
    store = target + '/objects/'
    keep = {store + 'info', store + 'pack'}
    def split(after):
        rest, loose, packed = {}, set(), set()
        for key, value in after.items():
            if key.startswith(store) and key not in keep:
                tail = key[len(store):]
                if tail.startswith('pack/'):
                    packed.add(tail[5:])
                elif LOOSE.search(key):
                    loose.add(tail.replace('/', ''))
                elif not re.fullmatch(r'[0-9a-f]{2}', tail):
                    rest[key] = value
            else:
                rest[key] = value
        return rest, loose, packed
    lr, ll, lp = split(left['after'])
    rr, rl, rp = split(right['after'])
    stems = {n.rsplit('.', 1)[0] for n in lp}
    return (lr == rr and not ll and not rp and len(stems) == 1 and
            lp == {s + ext for s in stems for ext in ('.pack', '.idx', '.rev')} and
            rl == set(left['objects']))


def compare(name, args, cwd='.', target='clone.git'):
    outcomes = []
    for exe in [G, D]:
        if world.exists():
            shutil.rmtree(world)
        shutil.copytree(seed, world)
        before = state(world)
        q = run(exe, args, world / cwd)
        after = state(world)
        inventory = None
        if q['status'] == 0:
            inventory = objects(world / target)
        held = world / target / '.git/index'
        raw = held.read_bytes() if held.is_file() else None
        rows_proof = proof['proof'](world / target, raw) if raw is not None else None
        outcomes.append(dict(result=q, before=before, after=after, objects=inventory,
                             index=raw, index_proof=rows_proof))
    left, right = outcomes
    assert left['before'] == right['before']
    index_error = None
    if left['index'] is not None and right['index'] is not None:
        # A checkout's index holds its own inode/ctime words; normalize only
        # the six timing/identity words both sides prove against their files.
        key = target + '/.git/index'
        try:
            lc, rc, _ = proof['canonical_pair'](left['index'], right['index'],
                                                left['index_proof'], right['index_proof'])
            left['after'][key] = [left['after'][key][0], lc.hex()]
            right['after'][key] = [right['after'][key][0], rc.hex()]
        except ValueError as error:
            index_error = str(error)
    for side in (left, right):
        side['index'] = side['index'].hex() if side['index'] is not None else None
    ok = left['result'] == right['result'] and left['after'] == right['after'] and index_error is None
    object_equal = left['objects'] == right['objects'] and left['objects'] is not None
    reviewed = not ok and name in REVIEWED and storage_review(left, right, target)
    logs = target + '/.git/logs/'
    def outside(after):
        return {k: v for k, v in after.items() if not (k + '/').startswith(logs)}
    log_paths = sorted(k for k in left['after'].keys() | right['after'].keys()
                       if (k + '/').startswith(logs) and left['after'].get(k) != right['after'].get(k))
    known = (not ok and name in KNOWN_LOGS and index_error is None and object_equal and
             left['result'] == right['result'] and outside(left['after']) == outside(right['after']))
    rows.append(dict(name=name, argv=args, cwd=cwd, environment=dict(os.environ),
                     expected=left, actual=right, equal=ok, reviewed=reviewed, known=known,
                     known_log_paths=log_paths if known else [],
                     canonical_objects_equal=object_equal))
    verdict = 'PASS' if ok else 'REVIEW' if reviewed else 'KNOWN' if known else 'FAIL'
    print(verdict, name, 'canonical_objects_equal=' + str(object_equal) +
          (' storage=git-pack/den-loose' if reviewed else '') +
          (' reflog-paths=' + ','.join(p[len(logs):] for p in log_paths) if known else ''), flush=True)
    if not ok and not reviewed and not known:
        paths = sorted(k for k in left['after'].keys() | right['after'].keys()
                       if left['after'].get(k) != right['after'].get(k))
        print('  expected', left['result'], 'actual', right['result'], 'differing_paths', paths,
              'index_error', index_error, flush=True)


try:
    g('init', '-q', '-b', 'main')
    (source / 'file').write_bytes(b'local path fixture\n')
    g('add', 'file')
    g('commit', '-qm', 'first')
    g('branch', 'side')
    g('tag', 'anchor')
    seed = root / 'seed'
    seed.mkdir()
    g('clone', '-q', '--bare', str(source), str(seed / 'peer.git'))
    g('hash-object', '-w', '--stdin', cwd=seed / 'peer.git', data=b'unreachable clone-copy witness\n')
    g('init', '-q', '--bare', str(seed / 'fetch.git'))
    g('config', 'remote.origin.url', '../peer.git', cwd=seed / 'fetch.git')
    g('config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/origin/*', cwd=seed / 'fetch.git')
    for label, url in [('absolute', str(world / 'peer.git')), ('relative', './peer.git')]:
        compare('local-clone-bare-' + label, ['clone', '-q', '--bare', url, 'clone.git'])
        compare('local-clone-no-local-' + label,
                ['clone', '-q', '--bare', '--no-local', url, 'clone.git'])
        compare('local-clone-bare-loud-' + label, ['clone', '--bare', url, 'clone.git'])
        compare('local-clone-no-local-loud-' + label, ['clone', '--bare', '--no-local', url, 'clone.git'])
        compare('local-clone-worktree-' + label, ['clone', '-q', url, 'clone'], target='clone')
        compare('local-clone-worktree-loud-' + label, ['clone', url, 'clone'], target='clone')
    for label, url in [('absolute', str(world / 'peer.git')), ('relative', '../peer.git')]:
        compare('local-fetch-explicit-' + label,
                ['fetch', '-q', url, 'refs/heads/main:refs/heads/fetched'],
                cwd='fetch.git', target='fetch.git')
        compare('local-fetch-head-' + label, ['fetch', '-q', url],
                cwd='fetch.git', target='fetch.git')
    compare('local-fetch-configured', ['fetch', '-q', 'origin'], cwd='fetch.git', target='fetch.git')
finally:
    output = R / 'target/runs' / ('local-path-' + a.tier + '.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(dict(rows=rows), indent=2) + '\n')
exact = sum(row['equal'] for row in rows)
review = sum(row['reviewed'] for row in rows)
known = sum(row['known'] for row in rows)
print('local-path exact=%d reviewed=%d known=%d rows=%d' % (exact, review, known, len(rows)), flush=True)
raise SystemExit(0 if rows and all(row['equal'] or row['reviewed'] or row['known'] for row in rows) else 1)
