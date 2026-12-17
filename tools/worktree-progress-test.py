#!/usr/bin/env python3
"""Capture the actual add and stash push commands on a private stderr PTY."""
import argparse
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import selectors
import shutil
import struct
import subprocess
import sys
import termios
import time

SAVED = b'Saved working directory and index state On main: census\n'
FRAME = re.compile(rb'^den: [|/\\-] Writing objects ([1-9][0-9]*)(?: [1-9][0-9]*s)? *$')
WRITES = ('add-write-pty', 'stash-push-write-pty', 'commit-all-write-pty')
ROWS = WRITES + ('add-redirect', 'stash-push-redirect', 'commit-all-redirect',
                 'add-quiet-refusal', 'stash-push-quiet', 'commit-all-quiet')
# Wall and monotonic spans may differ by the wall clock's 1 ms floor and
# frequency correction; a larger difference means one clock stepped.
CLOCK_SLACK = .005
# A PTY read is an upper bound on emission: receipt scheduling jitter.
RESET_JITTER = .075


def body(i, mark):
    raw = f'{mark}:{i:06d}'.encode()
    return raw + b' ' + hashlib.sha256(raw).hexdigest().encode() + b'\n'


def filename(i):
    return f'd{i // 100:04d}/f{i:06d}'


def git(a, cwd, *args, stdin=None):
    p = subprocess.run([a.git, *map(str, args)], cwd=cwd, env=a.env, input=stdin,
                       capture_output=True, timeout=180)
    assert p.returncode == 0, (args, p.returncode, p.stderr)
    return p.stdout


def setup(a, files):
    a.work.mkdir()
    a.result.mkdir()
    home = a.work / 'home'
    home.mkdir()
    who = {'NAME': 'Fixture', 'EMAIL': 'fixture@example.invalid', 'DATE': '1700000000 +0000'}
    a.env = {f'GIT_{role}_{field}': value for role in ('AUTHOR', 'COMMITTER') for field, value in who.items()}
    a.env.update(PATH=os.environ.get('PATH', '/usr/bin:/bin'), HOME=str(home), SHELL='/bin/sh',
                 XDG_CONFIG_HOME=str(home / 'xdg'), TMPDIR=str(a.work), GIT_CONFIG_NOSYSTEM='1',
                 GIT_CONFIG_GLOBAL='/dev/null', LC_ALL='C', TERM='xterm-256color', TZ='UTC')
    origin = a.work / 'origin.git'
    template = a.work / 'template'
    git(a, a.work, 'init', '--bare', '--initial-branch=main', origin)
    stream = bytearray(b'commit refs/heads/main\ncommitter Fixture <fixture@example.invalid> 1700000000 +0000\ndata 1\nx\n')
    for i in range(files):
        data = body(i, 'base')
        stream += f'M 100644 inline {filename(i)}\ndata {len(data)}\n'.encode() + data + b'\n'
    stream += b'\ndone\n'
    git(a, origin, 'fast-import', '--quiet', stdin=stream)
    git(a, a.work, 'clone', '--quiet', '--no-local', origin, template)
    assert len(git(a, template, 'ls-files', '-z').split(b'\0')) - 1 == files
    return template


class FrameReader:
    def __init__(self):
        self.partial = b''
        self.frames = []
        self.erases = []

    def add(self, data, elapsed, live):
        pieces = re.split(rb'[\r\n]', self.partial + data)
        self.partial = pieces.pop()
        for text in pieces:
            match = FRAME.fullmatch(text)
            if match:
                self.frames.append((elapsed, int(match[1]), live))
            elif text and not text.strip(b' '):
                self.erases.append(elapsed)


def self_test():
    reader = FrameReader()
    reader.add(b'noise\rden: | Writ', .249, True)
    reader.add(b'ing objects 1\r\r', .25, True)
    reader.add(b'\rden: / Writing objects 99\n', .350, True)
    reader.add(b'\rden: - Writing objects 100/100\r', .501, False)
    reader.add(b'\rden: - Writing objects 101 1s\r\r      \r', 1.101, True)
    assert reader.frames == [(.25, 1, True), (.35, 99, True), (1.101, 101, True)], reader.frames
    assert reader.erases == [1.101]
    print('PASS worktree progress receipt parser')
    # The child's monotonic anchor is its own: 7 s here is 5 s after spawn.
    spawn = 1700000000 * 10**9
    receipt = dict(started_wall_ns=spawn, elapsed=6.0, frames=[(4.9, 10, True)], erases=[4.95])
    marks = [('stash-ref-begin', 6900000000, 1700000004900), ('stash-reset-begin', 7000000000, 1700000005000)]
    assert abs(align(receipt, marks[1][2]) - 5.0) < 1e-9
    agree(marks)
    window(receipt, marks)
    assert reset_boundary(receipt, marks) == (5.0, 4.95, 4.9)
    refused('stale write line at reset', reset_boundary, dict(receipt, erases=[5.2]), marks)
    refused('mark outside the child', window, receipt, marks + [('late', 8000000000, 1700000016000)])
    refused('clocks disagree', agree, marks + [('stepped', 7100000000, 1700000006100)])
    print('PASS clock alignment self-test refuses three planted faults')
    drawn = b'\rden: | Writing objects 3\r'
    late = dict(frames=[(.3, 3, True)], stderr=(drawn + b'\r      \r').hex())
    assert late_and_cleared(dict(frames=[], stderr='')) is False and late_and_cleared(late) is True
    refused('frame before 250 ms', late_and_cleared, dict(late, frames=[(.2, 3, True)]))
    refused('write line left on screen', late_and_cleared, dict(late, stderr=drawn.hex()))
    print('PASS small-run frame rule refuses two planted faults')


def refused(reason, check, *args):
    try:
        check(*args)
    except AssertionError as exc:
        assert exc.args and exc.args[0][0] == reason, (reason, exc)
        return
    raise AssertionError(('planted fault passed', reason))


def read_marks(path):
    """Each line is `phase monotonic_ns wall_ms` from the child."""
    marks = []
    for line in path.read_text().splitlines():
        phase, mono, wall = line.split()
        marks.append((phase, int(mono), int(wall)))
    return marks


def agree(marks):
    """The child's two clocks measure the same spans, or neither is evidence."""
    for (_, mono0, wall0), (_, mono1, wall1) in zip(marks, marks[1:]):
        assert mono1 >= mono0, ('monotonic clock went back', marks)
        assert abs((wall1 - wall0) / 1e3 - (mono1 - mono0) / 1e9) <= CLOCK_SLACK, ('clocks disagree', marks)


def align(receipt, wall_ms):
    """A child's wall reading in seconds after spawn, on the receipt timeline."""
    return (wall_ms * 1000000 - receipt['started_wall_ns']) / 1e9


def window(receipt, marks):
    """Every mark was taken while the child ran."""
    for name, _, wall in marks:
        at = align(receipt, wall)
        assert -CLOCK_SLACK <= at <= receipt['elapsed'] + CLOCK_SLACK, (
            'mark outside the child', name, at, receipt['elapsed'])


def reset_boundary(receipt, marks):
    """The last repaint and its erase both arrive before the reset starts."""
    begins = [wall for name, _, wall in marks if name == 'stash-reset-begin']
    assert len(begins) == 1, ('one stash reset', marks)
    reset = align(receipt, begins[0])
    frames, erases = receipt['frames'], receipt['erases']
    assert frames and erases, ('no write line to clear', receipt)
    # Allow receipt jitter, not a stale frame throughout reset.
    assert frames[-1][0] <= erases[-1] <= reset + RESET_JITTER, (
        'stale write line at reset', reset, erases[-1], frames[-1][0])
    return reset, erases[-1], frames[-1][0]


def capture(a, repo, cmd, tty):
    master = slave = None
    if tty:
        master, slave = pty.openpty()
        settings = termios.tcgetattr(slave)
        settings[1] &= ~termios.ONLCR
        termios.tcsetattr(slave, termios.TCSANOW, settings)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
        assert os.isatty(slave)
        assert struct.unpack('HHHH', fcntl.ioctl(slave, termios.TIOCGWINSZ, b'\0' * 8))[:2] == (24, 80)
    start = time.monotonic()
    # The one clock shared with the child's marks; receipts stay monotonic.
    started_wall_ns = time.time_ns()
    child = subprocess.Popen([a.den, *cmd], cwd=repo, env=a.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=slave if tty else subprocess.PIPE)
    if tty:
        os.close(slave)
    reader = FrameReader()
    outputs = {1: bytearray(), 2: bytearray()}
    status = peak = cpu = None
    deadline = start + a.timeout

    def reap():
        nonlocal status, peak, cpu
        pid, raw, usage = os.wait4(child.pid, os.WNOHANG)
        if pid:
            status = os.waitstatus_to_exitcode(raw)
            peak, cpu = usage.ru_maxrss, usage.ru_utime + usage.ru_stime
            child.returncode = status

    try:
        with selectors.DefaultSelector() as sel:
            sel.register(child.stdout, selectors.EVENT_READ, 1)
            sel.register(master if tty else child.stderr, selectors.EVENT_READ, 2)
            while sel.get_map() or status is None:
                if status is None:
                    reap()
                assert time.monotonic() < deadline, ('command exceeded timeout', cmd, outputs, reader.frames)
                for key, _ in sel.select(.05):
                    try:
                        chunk = os.read(key.fd, 65536)
                    except OSError as exc:
                        if not tty or key.data != 2 or exc.errno != errno.EIO:
                            raise
                        chunk = b''
                    if not chunk:
                        sel.unregister(key.fileobj)
                        continue
                    outputs[key.data].extend(chunk)
                    if key.data == 2:
                        # Receipt while still running, not a frame drained after exit.
                        if status is None:
                            reap()
                        reader.add(chunk, time.monotonic() - start, status is None)
    finally:
        if status is None:
            child.kill()
            child.wait(timeout=5)
        child.stdout.close()
        if child.stderr is not None:
            child.stderr.close()
        if tty:
            os.close(master)
    return dict(exit=status, pty=tty, elapsed=time.monotonic() - start, cpu_s=cpu, maxrss=peak,
                maxrss_unit='KiB' if sys.platform == 'linux' else 'bytes', frames=reader.frames,
                started_s=start, started_wall_ns=started_wall_ns, erases=reader.erases,
                stdout=bytes(outputs[1]).hex(), stderr=bytes(outputs[2]).hex())


def changed(a, repo, selector):
    args = ['diff', '--name-only', '-z'] + selector
    return git(a, repo, *args).split(b'\0')[:-1]


def late_and_cleared(receipt):
    """A small run is silent, unless storage holds its writes past 250 ms.

    Then it may draw, but no frame arrives before 250 ms after spawn (the
    writes start after spawn and a receipt follows emission), stderr holds
    only frames and erases, and the line ends erased.
    """
    errors = bytes.fromhex(receipt['stderr'])
    if not receipt['frames']:
        assert errors == b'', ('stderr without a frame', receipt)
        return False
    assert all(at >= .25 for at, _, _ in receipt['frames']), ('frame before 250 ms', receipt)
    pieces = [piece for piece in re.split(rb'[\r\n]', errors) if piece]
    assert all(FRAME.fullmatch(piece) or not piece.strip(b' ') for piece in pieces), ('stderr beyond frames', receipt)
    assert not errors.rstrip(b'\r').rsplit(b'\r', 1)[-1].strip(b' '), ('write line left on screen', receipt)
    return True


def verify(a, row, repo, n, total, receipt):
    want = [filename(i).encode('ascii') for i in range(n)]
    output = bytes.fromhex(receipt['stdout'])
    errors = bytes.fromhex(receipt['stderr'])
    if row == 'add-quiet-refusal':
        assert receipt['exit'] == 2 and output == b'' and b'add --quiet' in errors and not receipt['frames']
        assert changed(a, repo, ['--cached']) == [] and changed(a, repo, []) == want
        return
    assert receipt['exit'] == 0, receipt
    if row.startswith('add-'):
        assert output == b'' and changed(a, repo, ['--cached']) == want and changed(a, repo, []) == []
    elif row.startswith('commit-all-'):
        assert (output == b'' if row.endswith('-quiet') else f' {n} files changed'.encode() in output), output[-1000:]
        assert changed(a, repo, ['HEAD^', 'HEAD']) == want and changed(a, repo, []) == []
    else:
        assert output == (b'' if row.endswith('-quiet') else SAVED), output
        assert changed(a, repo, ['HEAD', 'refs/stash']) == want and changed(a, repo, []) == []
    if not row.endswith('-pty'):
        assert not receipt['frames'] and errors == b'', receipt
        return
    if a.smoke:
        late_and_cleared(receipt)
        return
    assert receipt['elapsed'] >= 1 and receipt['pty'], receipt
    if a.expect == 'red':
        assert not receipt['frames'] and errors == b'', receipt
        return 'expected-red'
    frames = receipt['frames']
    assert frames and any(live for _, _, live in frames), receipt
    assert all(0 < count <= total and elapsed >= .25 for elapsed, count, _ in frames), frames
    assert all(after[1] >= before[1] for before, after in zip(frames, frames[1:])), frames
    assert len(frames) <= 1 + int(10 * receipt['elapsed']), frames
    assert not errors.rstrip(b'\r').rsplit(b'\r', 1)[-1].strip(b' '), errors


def timed_spans(marks, row):
    assert len(marks) >= 7 and all(b[1] >= a[1] for a, b in zip(marks, marks[1:])), marks
    opens, spans = {}, []
    for phase, stamp, _ in marks:
        if phase.endswith('-begin'):
            stem = phase.removesuffix('-begin')
            assert stem not in opens, marks
            opens[stem] = stamp
        elif phase.endswith('-end'):
            stem = phase.removesuffix('-end')
            spans.append((stem, (stamp - opens.pop(stem)) / 1e9))
        else:
            assert phase == 'walk-first-read' and 'walk' in opens, marks
            opens['read-through-walk-end'] = stamp
        if phase == 'walk-end' and 'read-through-walk-end' in opens:
            spans.append(('read-through-walk-end', (stamp - opens.pop('read-through-walk-end')) / 1e9))
    assert not opens, (opens, marks)
    if row.startswith('add-'):
        need = {'walk', 'read-through-walk-end', 'add-stage', 'add-index'}
    else:
        need = {'walk', 'read-through-walk-end', 'stash-scan', 'stash-index', 'stash-objects',
                'stash-index-tree', 'stash-work-tree', 'stash-index-commit', 'stash-work-commit',
                'stash-ref', 'stash-reset'}
    assert need <= {name for name, _ in spans}, (need, marks)
    return spans


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--self-test', action='store_true')
    p.add_argument('--smoke', action='store_true')
    p.add_argument('--timing', action='store_true')
    p.add_argument('--expect', choices=('red', 'green'), default='red')
    p.add_argument('--den')
    p.add_argument('--git', default='/usr/bin/git')
    p.add_argument('--work', type=Path)
    p.add_argument('--result', type=Path)
    p.add_argument('--timeout', type=int, default=120)
    p.add_argument('--rows', help='comma-separated subset of the rows, run in their usual order')
    p.add_argument('--files', type=int, help='tracked files in the fixture')
    p.add_argument('--edits', type=int, help='files edited before each row')
    p.add_argument('--label', default='', help='names this run in its summary lines')
    a = p.parse_args()
    if a.self_test:
        self_test()
        return 0
    files, edits = (305, 150) if a.smoke else (50000, 4096)
    files, edits = a.files or files, a.edits or edits
    assert 0 < edits <= files, (files, edits)
    cases = ROWS[:2] if a.smoke else ROWS
    if a.rows:
        chosen = a.rows.split(',')
        assert len(set(chosen)) == len(chosen) and set(chosen) <= set(cases), (chosen, cases)
        cases = tuple(row for row in cases if row in chosen)
    suffix = f' at {a.label}' if a.label else ''
    template = setup(a, files)
    commands = {'add-write-pty': ['add', '-A'], 'stash-push-write-pty': ['stash', 'push', '-m', 'census'],
                'add-redirect': ['add', '-A'], 'stash-push-redirect': ['stash', 'push', '-m', 'census'],
                'add-quiet-refusal': ['add', '--quiet', '-A'], 'stash-push-quiet': ['stash', 'push', '--quiet', '-m', 'census'],
                'commit-all-write-pty': ['commit', '-a', '-m', 'census'],
                'commit-all-redirect': ['commit', '-a', '-m', 'census'],
                'commit-all-quiet': ['commit', '-a', '--quiet', '-m', 'census']}
    failures, expected = [], []
    for row in cases:
        repo = a.work / row
        shutil.copytree(template, repo)
        receipt = {}
        try:
            n = min(1900, edits) if row.startswith('commit-all-') else edits
            for i in range(n):
                (repo / filename(i)).write_bytes(body(i, 'edit'))
            tty = row.endswith('-pty') or row.endswith('-quiet') or row.endswith('-refusal')
            trace = a.result / f'{row}.timing'
            traced = a.timing and row in WRITES[:2]
            if traced:
                a.env['DEN_TEST_PROGRESS_TIMING'] = str(trace)
            else:
                a.env.pop('DEN_TEST_PROGRESS_TIMING', None)
            receipt = capture(a, repo, commands[row], tty)
            tag = verify(a, row, repo, n, files, receipt)
            if traced:
                marks = read_marks(trace)
                agree(marks)
                window(receipt, marks)
                spans = timed_spans(marks, row)
                receipt['spans_seconds'] = spans
                print(f'CLOCK {row} marks={len(marks)} first={align(receipt, marks[0][2]):.3f}s '
                      f'last={align(receipt, marks[-1][2]):.3f}s elapsed={receipt["elapsed"]:.3f}s', flush=True)
                if a.expect == 'green' and not a.smoke and row == 'stash-push-write-pty':
                    reset, erase, last = reset_boundary(receipt, marks)
                    receipt['reset_boundary'] = dict(reset_s=reset, erase_s=erase, last_frame_s=last)
                    print(f'CLOCK {row} last-frame={last:.3f}s erase={erase:.3f}s reset-begin={reset:.3f}s', flush=True)
                    print(f'PASS stash writes clear at reset entry{suffix}', flush=True)
                for name, seconds in spans:
                    print(f'SPAN {row} {name} {seconds:.6f}s', flush=True)
            receipt.update(row=row, edits=n, files=files, verdict=tag or 'pass')
            if tag == 'expected-red':
                expected.append(row)
            print(f'{"EXPECTED RED" if tag else "PASS"} {row} elapsed={receipt["elapsed"]:.3f}s '
                  f'cpu={receipt["cpu_s"]:.3f}s peak={receipt["maxrss"]} {receipt["maxrss_unit"]} '
                  f'frames={len(receipt["frames"])}', flush=True)
        except (AssertionError, OSError, subprocess.SubprocessError) as exc:
            failures.append(row)
            receipt.update(row=row, verdict='fail', error=repr(exc))
            print(f'FAIL {row}: {exc!r}', flush=True)
            for name in ('stdout', 'stderr'):
                print(f'{row} {name} {bytes.fromhex(receipt.get(name, ""))!r}', flush=True)
        finally:
            (a.result / (row + '.json')).write_text(json.dumps(receipt) + '\n')
            shutil.rmtree(repo)
    assert {p.stem for p in a.result.glob('*.json')} == set(cases)
    print(f'CASES {len(cases)} expected-red={len(expected)} failed={len(failures)}{suffix}', flush=True)
    if failures:
        return 1
    # A red run must miss the line in every chosen write row, and choose one.
    writes = tuple(row for row in cases if row in WRITES)
    return int(not (a.smoke or a.expect == 'green' or writes and tuple(expected) == writes))


if __name__ == '__main__':
    sys.exit(main())
