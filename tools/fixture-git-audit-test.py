#!/usr/bin/env python3
"""Test that raw fixture Git invocations fail both boundary checks by name."""
import json
from pathlib import Path
import runpy
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent


def test():
    audit = runpy.run_path(str(TOOLS / 'fixture-git-audit.py'))
    source = audit['source_hits']
    python = '''\
import os, subprocess as sp
from subprocess import check_output
from pathlib import Path
G = Path(os.environ['DEN_GIT'])
sp.run([G, 'commit', '-qm', 'raw'])
check_output([str(G), 'fetch', 'origin'])
sp.run(git_argv(G, 'commit', '-qm', 'guarded'))
sp.run([den, 'commit', '-qm', 'not Git'])
GO = G
args = [GO, 'push', 'origin']
sp.Popen(args)
'''
    assert source('sample.py', python) == [(5, 'commit'), (6, 'fetch'), (11, 'push')]
    shell = '''\
#!/bin/sh
exec "$DEN_GIT" fetch origin
# "$DEN_GIT" fetch false-positive
./tools/fixture-git fetch origin
'''
    assert source('shell-case', shell) == [(2, 'fetch')]
    changes = list(audit['source_changes']({'sample.py': {'commit': 2}}, {'sample.py': {'commit': 1}}))
    assert changes == ['sample.py: commit raw launches, recorded 1, found 2']

    with tempfile.TemporaryDirectory(prefix='fixture-boundary-contract-') as scratch:
        path = Path(scratch) / 'trace.jsonl'
        good = ['/pinned/bin/git', '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', 'commit', '-qm', 'guarded']
        raw = ['/pinned/bin/git', 'commit', '-qm', 'raw']
        controls = [dict(event='start', sid='git-root', argv=good),
                    dict(event='start', sid='git-root/nested', argv=['git', 'index-pack']),
                    dict(event='start', sid='another-root', argv=raw)]
        path.write_text(''.join(json.dumps(row) + '\n' for row in controls))
        verdict = audit['trace_launches'](path, '/pinned/bin/git')
        assert verdict == (2, [raw]), verdict
        receiver = dict(event='start', sid='git-root/remote', argv=['git-receive-pack', '/owned/remote.git'])
        flags = {'gc.auto': '0', 'maintenance.auto': 'false', 'receive.autogc': 'false'}
        parameters = [dict(event='def_param', sid='git-root/remote', scope='local', param=k, value=v)
                      for k, v in flags.items()]
        path.write_text(''.join(json.dumps(row) + '\n' for row in [receiver, *parameters]))
        assert audit['trace_receivers'](path) == [('/owned/remote.git', [])]
        parameters[-1]['scope'] = 'command'  # the receiver's own setting matters
        path.write_text(''.join(json.dumps(row) + '\n' for row in [receiver, *parameters]))
        assert audit['trace_receivers'](path) == [('/owned/remote.git', ['receive.autogc'])]
        root = Path(scratch).resolve() / 'owned'
        root.mkdir()
        target = root / 'remote.git'
        target.mkdir()
        trace_receiver = dict(event='start', sid='opaque-receiver', argv=['git-receive-pack', "'remote.git'"])
        path.write_text(json.dumps(trace_receiver) + '\n')
        observed = []

        def read_config(repo):
            observed.append(repo)
            return {'core.bare': 'true', **flags}

        verify = audit['audit_receivers']
        assert verify(path, root, root, read_config) == (1, 1, [])
        assert observed == [target]
        assert verify(path, root, root, lambda _: {'core.bare': 'false', **flags}) == (1, 0, ['not bare'])
        assert verify(path, root, root, lambda _: {'core.bare': 'true', 'gc.auto': '0', 'maintenance.auto': 'false'}) == (1, 1, ['receive.autogc'])
        path.write_text(json.dumps(dict(trace_receiver, argv=['git-receive-pack', str(Path(scratch))])) + '\n')
        assert verify(path, root, root, read_config) == (1, 0, ['outside owned fixtures'])
        assert observed == [target]
    flags = {'gc.auto': '0', 'maintenance.auto': 'false', 'receive.autogc': 'false'}
    assert not audit['receiver_problems'](flags)
    flags.pop('receive.autogc')
    assert audit['receiver_problems'](flags) == ['receive.autogc']


if __name__ == '__main__':
    try:
        test()
    except (AssertionError, KeyError, OSError) as error:
        print(f'FAIL fixture-launch-boundary {error}', flush=True)
        sys.exit(1)
    print('PASS fixture-launch-boundary guards Python, shell, trace roots, and receivers', flush=True)
