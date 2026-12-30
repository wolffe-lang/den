"""Command-scoped settings for the test suite's Git, not for den."""
import os
from pathlib import Path
import subprocess
import sys

# receive-pack can start maintenance on its own, even when den sends the
# push. Configure only the fixture's owned bare receiver before using it.
QUIET_RECEIVER = ('config', '--local', 'receive.autogc', 'false')
POLICY = (('gc.auto', '0'), ('maintenance.auto', 'false'))
FLAGS = tuple(word for key, value in POLICY for word in ('-c', f'{key}={value}'))


def git_argv(git, *args):
    """Build guarded argv for the real pinned Git, without a wrapper process."""
    if args[:len(FLAGS)] == FLAGS:
        return [git, *args]
    return [git, *FLAGS, *args]


def fixture_argv(argv, git):
    """Apply the setting only when a shared launcher is about to run Git."""
    if argv and os.fspath(argv[0]) == os.fspath(git):
        return git_argv(argv[0], *argv[1:])
    return argv


def create_receiver(git, path, *, source=None, clone_args=(), run=None):
    """Create an owned bare fixture, then configure its separate Git receiver."""
    path = Path(path).resolve()
    if run is None:
        def run(argv, cwd):
            subprocess.run(argv, cwd=cwd, capture_output=True, check=True)
    if source is None:
        setup = ('init', '-q', '--bare', path)
    else:
        setup = ('clone', '-q', '--bare', *clone_args, source, path)
    run(git_argv(git, *setup), path.parent)
    for key, value in (*POLICY, QUIET_RECEIVER[-2:]):
        run(git_argv(git, 'config', '--local', key, value), path)
    return path


if __name__ == '__main__':
    git = os.environ['DEN_GIT']
    os.execv(git, git_argv(git, *sys.argv[1:]))
