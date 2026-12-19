#!/usr/bin/env python3
"""Check the commit-graph parser independently of earlier store limits."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = runpy.run_path(str(ROOT / 'tools/fsck-graph-limits.py'))
git, init, require = BASE['git'], BASE['init'], BASE['require']
sha, canonical = BASE['sha'], BASE['canonical']


def objects(shape, n):
    tree = sha(canonical(b'tree', b''))
    bodies = [(b'tree', b'')]
    parents = {}
    expected = {}
    ids = []
    for i in range(n if shape == 'nodes' else 3):
        # Repeated parents are intentional: this exercises a large EDGE
        # vector with only three nodes, so the node guard cannot mask it.
        if shape == 'nodes':
            links = ids[-1:]
        else:
            links = [ids[k % 2] for k in range(n)] if i == 2 else []
        timestamp = 1700000000 + i
        identity = f'A <a@example.invalid> {timestamp} +0000\n'.encode()
        body = (b'tree ' + tree.hex().encode() + b'\n' +
                b''.join(b'parent ' + k.hex().encode() + b'\n' for k in links) +
                b'author ' + identity + b'committer ' + identity + b'\ncommit\n')
        oid = sha(canonical(b'commit', body))
        ids.append(oid)
        bodies.append((b'commit', body))
        parents[oid] = links
        expected[oid] = f'{oid.hex()} {tree.hex()} {timestamp} {len(links)}\n'.encode()
    require(len(ids) == len(parents), 'duplicate commit')
    return bodies, ids[-1], parents, b''.join(expected[k] for k in sorted(expected))


def check_chunks(graph, parents):
    require(graph[:6] == b'CGPH\x01\x01' and graph[7] == 0 and sha(graph[:-20]) == graph[-20:],
            'graph header or checksum')
    chunks = [struct.unpack_from('>4sQ', graph, 8 + 12 * i) for i in range(graph[6] + 1)]
    require(chunks[-1] == (b'\0' * 4, len(graph) - 20), 'terminator')
    fields = {tag: graph[pos:end] for (tag, pos), (_, end) in zip(chunks, chunks[1:])}
    ids = sorted(parents)
    require(fields[b'OIDL'] == b''.join(ids) and len(fields[b'CDAT']) == 36 * len(ids), 'OID order')
    require(struct.unpack_from('>I', fields[b'OIDF'], 1020)[0] == len(ids), 'node count')
    indices = {name: slot for slot, name in enumerate(ids)}
    edges = fields.get(b'EDGE', b'')
    extra = 0
    for i, oid in enumerate(ids):
        first, second = struct.unpack_from('>II', fields[b'CDAT'], i * 36 + 20)
        wanted = [indices[k] for k in parents[oid]]
        require(first == (wanted[0] if wanted else 0x70000000), 'first parent')
        if len(wanted) <= 1:
            require(second == 0x70000000, 'unexpected second parent')
            continue
        require(second == 0x80000000 + extra, 'EDGE start')
        for j, slot in enumerate(wanted[1:], 1):
            raw, = struct.unpack_from('>I', edges, extra * 4)
            require(raw == slot + (0x80000000 if j == len(wanted) - 1 else 0), 'EDGE order or end')
            extra += 1
    require(len(edges) == extra * 4, 'trailing edges')
    return extra


def case(repo, shape, n, den, client):
    init(repo)
    bodies, head, parents, expected = objects(shape, n)
    BASE['write_pair'](repo / '.git/objects/pack', bodies)
    git(repo, 'update-ref', 'refs/heads/main', head.hex())
    git(repo, '-c', 'commitGraph.generationVersion=1', 'commit-graph', 'write', '--reachable', '--no-progress')
    graph = (repo / '.git/objects/info/commit-graph').read_bytes()
    extra = check_chunks(graph, parents)
    require(extra == (0 if shape == 'nodes' else n - 1), 'wrong fixture')
    snapshot = BASE['PACK']['snapshot']
    before = snapshot(repo)
    git(repo, 'commit-graph', 'verify', '--no-progress')
    reference = BASE['capture'](repo, os.environ['DEN_GIT'])
    require(reference == dict(status=0, stdout='', stderr='') and snapshot(repo) == before,
            ('reference rejected input', reference))
    p = subprocess.run([client, repo / '.git', 'graph'], cwd=repo, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=180)
    require(p.returncode >= 0 and snapshot(repo) == before, 'probe failed or changed input')
    actual = BASE['capture'](repo, den)
    require(snapshot(repo) == before, 'fsck changed input')
    parsed = p.returncode == 0 and not p.stderr and p.stdout == expected
    matched = actual == reference
    print(f"COMMIT-GRAPH {shape} count={n} nodes={len(parents)} extra={extra} "
          f"probe={p.returncode} fields={int(parsed)} fsck={actual['status']} equal={int(matched)}", flush=True)
    if not (parsed and matched):
        print('  parser:', p.stderr[:250], 'fsck:', bytes.fromhex(actual['stderr'])[:250], flush=True)
    return dict(n=n, nodes=len(parents), extra=extra, git=reference, den=actual, parsed=parsed,
                probe=p.returncode, error=p.stderr.hex(), actual_sha=hashlib.sha256(p.stdout).hexdigest(),
                expected_sha=hashlib.sha256(expected).hexdigest(), ok=parsed and matched)


def run(root, den, client, report):
    groups = {}
    failed = 0
    for shape in ('nodes', 'extra-parents'):
        cases = [case(root / f'{shape}-{n}', shape, n, den, client) for n in (9999, 10000, 10001)]
        groups[shape] = cases
        good = all(r['ok'] for r in cases)
        failed += int(not good)
        print('PASS' if good else 'FAIL', 'fsck-c2-commit-graph-' + shape, flush=True)
    report.write_text(json.dumps(groups, indent=2, sort_keys=True) + '\n')
    print(f'fsck-commit-graph-limits: 2 rows, 6 cases, {failed} failures; zero skips', flush=True)
    return int(bool(failed))


def main():
    require(hashlib.sha256(Path(os.environ['DEN_GIT']).read_bytes()).hexdigest() == BASE['PACK']['GIT_SHA'],
            'Git digest')
    target = ROOT / 'target'
    (target / 'runs').mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        return run(Path(tmp), target / 'release/den', target / 'native/housekeeping-client',
                   target / 'runs/fsck-commit-graph-limits.json')


if __name__ == '__main__':
    raise SystemExit(main())
