#!/usr/bin/env python3
"""Check the last bytes of a real PTY before the parent releases its slave."""
import os
from pathlib import Path
import pty
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch

Rows = runpy.run_path(str(Path(__file__).with_name('progress-test.py')))['Rows']


def short(rows, terminal):
    # Make the child finish before call() can read. Both writes fit in their
    # respective buffers. Observe real descriptors; never supply output bytes.
    openpty, popen, read, close = pty.openpty, subprocess.Popen, os.read, os.close
    pair = []
    received = bytearray()
    at_close = []

    def opening():
        pair.extend(openpty())
        return tuple(pair)

    def finished(*args, **kwargs):
        p = popen(*args, **kwargs)
        p.wait(timeout=10)
        return p

    def reading(fd, size):
        data = read(fd, size)
        if pair and fd == pair[0]:
            received.extend(data)
        return data

    def closing(fd):
        if pair and fd == pair[1]:
            at_close.append(bytes(received))
        close(fd)

    cmd = ['-I', '-B', '-c', 'import os; os.write(1,b"one\\n"); os.write(2,b"two\\n"); os._exit(2)']
    with patch.object(pty, 'openpty', opening), patch.object(subprocess, 'Popen', finished), \
            patch.object(os, 'read', reading), patch.object(os, 'close', closing):
        actual = rows.call(cmd, tty=terminal == 2, stdout_tty=terminal == 1)
    want = (2, b'one\n', b'two\n')
    assert actual == want, ('exit and streams', actual)
    assert at_close == ([want[terminal]] if terminal else []), ('bytes at slave close', at_close)


def streamed(rows):
    # Larger than the PTY buffer: waiting for exit before any read would block.
    cmd = ['-I', '-B', '-c', 'import sys; sys.stderr.buffer.write(b"a"*131072+b"tail\\n"); '
           'sys.stderr.buffer.flush(); sys.exit(2)']
    actual = rows.call(cmd, tty=True)
    assert actual == (2, b'', b'a' * 131072 + b'tail\n'), ('streamed', actual[0], len(actual[2]))


def main():
    failed = []
    with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as d:
        # Only the capture method is under test; no Git or den fixture needed.
        rows = Rows.__new__(Rows)
        rows.root = Path(d)
        rows.serial = 0
        rows.env = dict(os.environ, SHELL='/bin/sh', HOME=d)
        rows.den = sys.executable
        for label, test in [('pipes', lambda: short(rows, 0)), ('stdout', lambda: short(rows, 1)),
                            ('stderr', lambda: short(rows, 2)), ('streamed', lambda: streamed(rows))]:
            try:
                test()
            except (AssertionError, OSError, subprocess.SubprocessError) as exc:
                print('FAIL capture-' + label, repr(exc), flush=True)
                failed.append(label)
            else:
                print('PASS capture-' + label, flush=True)
    print('capture: 4 rows,', len(failed), 'failures')
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
