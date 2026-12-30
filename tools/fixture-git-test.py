#!/usr/bin/env python3
"""Contract of the fixture Git launcher; no real Git or den is needed."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
FLAGS = ['-c', 'gc.auto=0', '-c', 'maintenance.auto=false']
SETTINGS = [('gc.auto', '0'), ('maintenance.auto', 'false'), ('receive.autogc', 'false')]


def test():
    policy = runpy.run_path(str(TOOLS / 'fixture-git.py'))
    git = '/pinned/bin/git'
    den = ['/owned/bin/den', 'push', 'origin']
    assert policy['git_argv'](git, 'commit', '-qm', 'seed') == [git, *FLAGS, 'commit', '-qm', 'seed'], 'fixture Git argv lacks one policy key'
    assert policy['fixture_argv'](den, git) is den, 'the Git launcher changed den argv'
    guarded = policy['git_argv'](git, 'status')
    assert policy['fixture_argv'](guarded, git) == guarded, 'the same Git argv gains a second policy prefix'
    with tempfile.TemporaryDirectory(prefix='fixture-git-contract-') as work:
        root = Path(work).resolve()  # receiver setup uses the physical path
        for source in (None, root / 'source'):
            commands = []
            receiver = root / 'receiver.git'
            make = policy['create_receiver']
            options = ('--no-local',) if source is not None else ()
            make(git, receiver, source=source, clone_args=options,
                 run=lambda argv, cwd: commands.append((argv, cwd)))
            expected = ['init', '-q', '--bare', receiver] if source is None else ['clone', '-q', '--bare', *options, source, receiver]
            assert commands == [([git, *FLAGS, *expected], root), *[([git, *FLAGS, 'config', '--local', k, v], receiver) for k, v in SETTINGS]], commands
        launcher = TOOLS / 'fixture-git'
        shell_env = dict(os.environ, DEN_GIT=str(root / 'git'), SHELL='/bin/sh')
        target = root / 'git'
        target.write_text(f'#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n')
        target.chmod(0o700)
        q = subprocess.run([str(launcher), 'fetch', '-q', 'an origin'], env=shell_env, capture_output=True, check=True)
        assert json.loads(q.stdout) == [*FLAGS, 'fetch', '-q', 'an origin'], q.stdout


if __name__ == '__main__':
    try:
        test()
    except (AssertionError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(f'FAIL fixture-git-contract {error}', flush=True)
        sys.exit(1)
    print('PASS fixture-git-contract Python, shell, and owned receiver share one Git-only policy', flush=True)
