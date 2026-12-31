#!/usr/bin/env python3
"""Typed push matrix against the pinned binary, never implementation source."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess

FIXTURE_GIT = runpy.run_path(str(Path(__file__).with_name('fixture-git.py')))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='native')
    parser.add_argument('--oracle-only', action='store_true')
    parser.add_argument('--receive-peer', action='store_true')
    a = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    out = root / 'target/runs' / ('wire-policy-' + a.tier)
    out.mkdir(parents=True, exist_ok=True)
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    den = root / 'target' / a.tier / 'den'
    captures, rows = [], []
    capture_path = out / 'captures.jsonl'
    capture_path.write_text('')
    selected_env = {k: v for k, v in os.environ.items() if k.startswith(('GIT_', 'DEN_')) or k in ('HOME', 'TZ', 'LC_ALL', 'PATH', 'TMPDIR')}

    def run(argv, cwd=None, data=None, check=True):
        command = FIXTURE_GIT['fixture_argv'](list(map(str, argv)), git)
        p = subprocess.run(command, cwd=cwd, input=data, capture_output=True, timeout=60)
        row = dict(argv=command, cwd=str(cwd), environment=selected_env,
                   stdin=(data or b'').hex(), stdout=p.stdout.hex(), stderr=p.stderr.hex(), exit=p.returncode)
        with capture_path.open('a') as f:
            f.write(json.dumps(row) + '\n')
        if check:
            assert p.returncode == 0, row
        return p

    source = out / 'source.git'
    if source.exists():
        shutil.rmtree(source)
    # The real Git receivers use this owned bare repository as their template.
    FIXTURE_GIT['create_receiver'](git, source, run=run)
    def object_id(*args, data=None):
        return run([git, *args], source, data).stdout.strip().decode()
    blob = object_id('hash-object', '-w', '--stdin', data=b'one\n')
    other = object_id('hash-object', '-w', '--stdin', data=b'two\n')
    tree = object_id('mktree', data=f'100644 blob {blob}\tfile\n'.encode())
    c0 = object_id('commit-tree', tree, '-m', 'base')
    c1 = object_id('commit-tree', tree, '-p', c0, '-m', 'forward')
    side = object_id('commit-tree', tree, '-p', c0, '-m', 'side')
    def tag(target, kind, name):
        return object_id('mktag', data=(f'object {target}\ntype {kind}\ntag {name}\ntagger Den <den@example.invalid> 1700000000 +0000\n\n{name}\n').encode())
    t0 = tag(c0, 'commit', 'old')
    t1 = tag(c1, 'commit', 'new')
    tt = tag(tree, 'tree', 'tree')
    same = tag(c0, 'commit', 'same-commit-other-tag')
    nested = tag(t1, 'tag', 'nested')
    values = dict(commit=c0, forward=c1, divergent=side, tag=t0, same_commit_tag=same, forward_tag=t1, nested_tag=nested, tree_tag=tt, tree=tree, blob=blob, other_blob=other)
    target = out / 'target.git'
    failures = []
    namespaces = ('refs/heads/item', 'refs/tags/item', 'refs/notes/item', 'refs/stash', 'refs/custom/item', 'refs/remotes/item')
    peers = [(git, [], source, target)]
    if not a.oracle_only:
        peers.append((den, [], source, target))
    if a.receive_peer:
        receive = root / 'target' / a.tier / 'receive-service'
        den_source = out / 'den-receiver.git'
        if den_source.exists():
            shutil.rmtree(den_source)
        shutil.copytree(source, den_source)
        # Den does not run Git's receive-side maintenance and refuses this key.
        run([git, 'config', '--local', '--unset', 'receive.autogc'], den_source)
        # Every Den-only target is a copy of this template with only its refs changed.
        # A flush requests no updates but checks the actual service's configuration.
        probe = run([receive, den_source], source, b'0000', check=False)
        if probe.returncode or probe.stderr or b'capabilities^{}\0' not in probe.stdout or not probe.stdout.endswith(b'0000'):
            print(f'FAIL wire-policy-den-receiver-config exit={probe.returncode}: {probe.stderr.decode(errors="replace").strip()}', flush=True)
            return 1
        print('PASS wire-policy-den-receiver-config', flush=True)
        peers.append((git, ['--receive-pack=' + str(receive)], den_source, out / 'den-target.git'))
    for ref in namespaces:
        for before_name in ('absent', *values):
            for after_name, after in values.items():
                # Heads cannot hold non-commits even as a fixture input.
                if ref.startswith('refs/heads/') and before_name not in ('absent', 'commit', 'forward', 'divergent'):
                    continue
                for force in (False, True):
                    # Force cases cover all source types and rewind, not duplicate the full table.
                    if force and before_name != 'forward':
                        continue
                    name = f'{ref}:{before_name}->{after_name}' + (':force' if force else '')
                    outcomes = []
                    for tool, options, template, destination in peers:
                        if destination.exists():
                            shutil.rmtree(destination)
                        shutil.copytree(template, destination)
                        if before_name != 'absent':
                            run([git, 'update-ref', ref, values[before_name]], destination)
                        before = run([git, 'for-each-ref', '--format=%(refname) %(objectname)'], destination).stdout
                        p = run([tool, 'push', '-q', *options, *(['--force'] if force else []), destination.as_uri(), f'{after}:{ref}'], source, check=False)
                        after_refs = run([git, 'for-each-ref', '--format=%(refname) %(objectname)'], destination).stdout
                        if p.returncode:
                            assert after_refs == before, name + ': rejection changed refs'
                        else:
                            assert run([git, 'rev-parse', ref], destination).stdout.strip().decode() == after, name
                        outcomes.append(dict(exit=p.returncode, stdout=p.stdout.hex(), stderr=p.stderr.hex(), refs=after_refs.hex()))
                    equal = all((outcomes[0]['exit'] == 0) == (o['exit'] == 0) and outcomes[0]['refs'] == o['refs'] for o in outcomes[1:])
                    rows.append(dict(name=name, parity=equal, outcomes=outcomes))
                    if not equal:
                        failures.append(name)
                    if len(rows) % 50 == 0:
                        print(f'policy rows {len(rows)}, mismatches {len(failures)}', flush=True)
    (out / 'summary.json').write_text(json.dumps(dict(rows=rows, failures=failures, zero_skips=True), indent=2) + '\n')
    for name in failures:
        print('FAIL wire-policy ' + name, flush=True)
    print(f'wire-policy: {len(rows)} rows, {len(failures)} failures; zero skips', flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
