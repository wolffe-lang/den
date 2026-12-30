"""Command-scoped settings for the test suite's Git, not for den."""
import os


def git_argv(git, *args):
    """Start no automatic maintenance that could outlive a fixture command."""
    return [git, '-c', 'maintenance.auto=false', *args]


def fixture_argv(argv, git):
    """Apply the setting only when a shared launcher is about to run Git."""
    if argv and os.fspath(argv[0]) == os.fspath(git):
        return git_argv(argv[0], *argv[1:])
    return argv
