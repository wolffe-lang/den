#!/usr/bin/env python3
"""Terminal progress integration rows; only owned fixtures and explicit argv."""
import argparse
import errno
import hashlib
import json
import os
import pathlib
import pty
import re
import selectors
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time
import zlib
import fcntl

PHASES = (b'Preparing transfer', b'Copying objects', b'Counting objects',
          b'Compressing objects', b'Receiving objects', b'Writing objects',
          b'Verifying objects', b'Resolving deltas', b'Updating files',
          b'Updating index', b'Scanning files', b'Walking history')


def progress(data):
    return b'den: ' in data and any(x in data for x in PHASES)


# The repack's own phases: existing packs verified, objects counted, compressed, written, the new pack verified.
REPACK_PHASES = (b'Verifying objects', b'Counting objects', b'Compressing objects', b'Writing objects')
# The forms a non-quiet repack accepts; each also has its -q form, unchanged.
REPACK_FORMS = (['repack', '-a', '-n'], ['repack', '-a', '-d', '-n'], ['repack', '-a', '-d', '-k', '-n'])
# Retirement after the new pack's read back: a repository in RETIRE_PACKS packs of RETIRE_FILES files each, every
# file 32 lines of hex, so the read back is long enough to draw its own record on a fast host. Everything a
# repack -a -d does after that record (Verifying objects N/N) must take at most RETIRE_BOUND times as long as the
# read back itself, however many packs it retires.
RETIRE_PACKS = 24
RETIRE_FILES = 125
RETIRE_BOUND = 8
VERIFIED = re.compile(rb'den: \S+ Verifying objects (\d+)/\1 \(100%\)( \d+s)?')
TIERS = ('native', 'release')
# The compressing, counting and reuse rows hold a span of den's repack to the pinned Git's repack of a copy of the
# same fixture: den's span (between two of its progress records) must take at most K[tier] times the least CPU, user
# and system, of GIT_TAKES runs of Git's repack (the form named for the row), each on its own copy made before den's
# repack, from a small parent that reports wait4's usage. Git runs with the fixture's own configuration (two pack
# threads). Each row once divided by another phase of the same den repack (a verification or a read back), and a
# change that made that phase faster raised the ratio with no change to the span; Git's time is not moved by den.
# Each K is at least twice the highest reading of its row and tier on Linux, checked against macOS and the hosted
# runner.
GIT_TAKES = 3
GIT_PARENT = """import os, sys
pid = os.fork()
if pid == 0:
    os.chdir(sys.argv[1])
    fd = os.open(os.devnull, os.O_RDWR)
    for k in (0, 1, 2):
        os.dup2(fd, k)
    os.execv(sys.argv[2], sys.argv[2:])
_, status, ru = os.wait4(pid, 0)
print(os.waitstatus_to_exitcode(status), ru.ru_utime + ru.ru_stime)
"""
# Compressing many small objects: TINY_FILES unique 32-byte blobs in one pack, so the encoder's fixed cost per
# deflate call is most of its work. The compressing span (the Compressing objects N/N record minus the record before
# it, a Counting objects record) must take at most COMPRESS_K[tier] times Git's CPU for `repack -a -d -n -F` of the
# same repository, which deflates every object again with a delta search, as den's encoder does here.
TINY_FILES = 9000
COMPRESS_GIT = ['repack', '-a', '-d', '-n', '-F', '-q']
COMPRESS_K = {'native': 32, 'release': 16}
# macOS has its own K at native. Its Git takes 405-605 ms of CPU for -F on this fixture on a quiet host, against
# 100-255 ms on Linux, while den's span is about the same on both, so the row reads 2.6-5.7 on macOS against 7.4-15.7
# on Linux, and Linux's K would pass both compress plants on macOS (10.66-10.78 and 12.81-13.98). 9 is 1.58 times the
# highest hosted macOS reading, 5.68. On a quiet Mac both plants read over it, the match-tables plant by only 1.18 to
# 1.20 times; on a loaded one Git's CPU rose to 720-900 ms and both passed (7.17 and 8.97). Linux, where they read
# 51.04 and 65.18 against 32, is their strong witness. macOS has no reading at release: that tier keeps Linux's K.
COMPRESS_K_PLATFORM = {'darwin': {'native': 9}}
COMPRESSED = re.compile(rb'den: \S+ Compressing objects (\d+)/\1 \(100%\)( \d+s)?')
# Counting through many packs: MANY_PACKS fast-imports of MANY_FILES files of 32 hex lines, each kept as a pack of
# its own. The counting span (from the record before the first Counting objects record, the existing packs'
# verification, to the last Counting objects record) must take at most COUNT_K[tier] times Git's CPU for the whole
# `repack -a -d -n` of the same repository.
MANY_PACKS = 48
MANY_FILES = 64
COUNT_GIT = ['repack', '-a', '-d', '-n', '-q']
COUNT_K = {'native': 5, 'release': 3}
# Reuse on one pack: the large shape (1,517 objects in one pack). The span from the last Counting objects record to
# the Writing objects N/N record (compressing and writing: copying under 100 ms draws no Compressing record of its
# own) must take at most REUSE_K[tier] times Git's CPU for the whole `repack -a -d -n` of the same repository, which
# reuses its entries as den now copies them. One untimed verify-pack of the same pack runs first, so a newly built
# den's start-up stays out of the reading. The tier is the den binary's directory under target/.
REUSE_GIT = ['repack', '-a', '-d', '-n', '-q']
REUSE_K = {'native': 35, 'release': 22}
# The row repacks the same repository three times and judges the least ratio: noise only ever adds time.
REUSE_RUNS = 3
# Reuse's peak memory: den's repack of the large shape in one or two packs (entries copied) may peak above repacking
# the same objects held loose (every object encoded, as before reuse) by at most REUSE_PEAK_SHARE of
# the pack's size: the copy must not hold more than it writes. Each repack runs on a fresh copy, measured from a small
# parent (a child forked from this test would keep the test's own peak through exec on Linux), the least of two takes
# each; the floor is `true` measured alike.
REUSE_PEAK_SHARE = 0.25
PEAK_PARENT = """import os, sys
pid = os.fork()
if pid == 0:
    os.chdir(sys.argv[2])
    fd = os.open(os.devnull, os.O_RDWR)
    for k in (0, 1, 2):
        os.dup2(fd, k)
    os.execv(sys.argv[3], sys.argv[3:])
_, status, ru = os.wait4(pid, 0)
peak = ru.ru_maxrss // 1024 if sys.platform == 'darwin' else ru.ru_maxrss
print(os.waitstatus_to_exitcode(status), peak)
"""
WRITTEN = re.compile(rb'den: \S+ Writing objects (\d+)/\1 \(100%\)( \d+s)?')
# The repack's own pack: OWN_FILES files in one pack, then a commit of OWN_LOOSE files that fast-import leaves loose
# (fewer objects than its default unpack limit of 100), and a loose copy of one packed blob. The read back must count
# every object, and prune-packed must find every loose one in the pack the same repack installed.
OWN_FILES = 3000
OWN_LOOSE = 60


def snapshot(path):
    """Every path, mode and byte under a repository: a refusal must leave it as it was."""
    rows = []
    for f in sorted(path.rglob('*')):
        data = os.readlink(f).encode() if f.is_symlink() else f.read_bytes() if f.is_file() else b''
        rows.append((str(f.relative_to(path)), f.lstat().st_mode, hashlib.sha256(data).hexdigest()))
    return hashlib.sha256(repr(rows).encode()).hexdigest()


# A drawn receiving frame that already counts bytes: the transfer is live, not just announced.
LIVE_FRAME = re.compile(rb'den: \S+ Receiving objects \d')
# How long the interrupt row waits for that frame before it names the failure.
FRAME_BOUND = 15


class Rows:
    def __init__(self, args):
        self.args = args
        self.root = pathlib.Path(args.root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.git = str(pathlib.Path(args.git).resolve())
        self.den = str(pathlib.Path(args.den).resolve())
        self.home = self.root / 'home'
        self.home.mkdir(exist_ok=True)
        config = self.root / 'gitconfig'
        config.write_text('[user]\n name = Progress Fixture\n email = progress@example.invalid\n'
                          '[commit]\n gpgsign = false\n'
                          '[init]\n defaultBranch = main\n[core]\n pager = cat\n')
        self.env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin')}
        self.env.update(HOME=str(self.home), SHELL='/bin/sh', LC_ALL='C.UTF-8', TZ='UTC',
                        XDG_CONFIG_HOME=str(self.home / 'xdg'), GIT_CONFIG_NOSYSTEM='1',
                        GIT_CONFIG_GLOBAL=str(config), GIT_TERMINAL_PROMPT='0',
                        GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000',
                        GIT_PAGER='cat', PAGER='cat', GIT_EDITOR='/usr/bin/false',
                        TMPDIR=str(self.root), TERM='xterm-256color')
        self.genv = dict(self.env, GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='pack.threads',
                         GIT_CONFIG_VALUE_0='2')
        self.source = self.root / 'source'
        self.g(['init', '-q', '-b', 'main', str(self.source)])
        stream = bytearray()
        for n in range(16):
            stream.extend(f'commit refs/heads/main\nmark :{n+1}\ncommitter Progress Fixture <progress@example.invalid> {1700000000+n} +0000\ndata {len(str(n))+8}\nfixture {n}\n'.encode())
            if n:
                stream.extend(f'from :{n}\n'.encode())
            data = b''.join(hashlib.sha256(f'{n}:{k}'.encode()).digest() for k in range(512))
            stream.extend(f'M 100644 inline f{n:02d}\ndata {len(data)}\n'.encode())
            stream.extend(data + b'\n\n')
        stream.extend(b'done\n')
        self.g(['fast-import', '--quiet'], cwd=self.source, data=bytes(stream))
        self.g(['reset', '--hard', '-q', 'HEAD'], cwd=self.source)
        self.g(['branch', 'alternate', 'HEAD~5'], cwd=self.source)
        self.serial = 0

    def g(self, argv, cwd=None, data=None):
        p = subprocess.run([self.git] + list(map(str, argv)), cwd=cwd or self.root,
                           env=self.genv, input=data, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
        if p.returncode:
            raise AssertionError(('fixture git', argv, p.returncode, p.stderr))
        return p.stdout

    def fresh(self, name):
        p = self.root / name
        self.g(['clone', '-q', str(self.source), str(p)])
        self.g(['branch', 'alternate', 'origin/alternate'], cwd=p)
        return p

    def lagged(self, name):
        p = self.root / name
        self.g(['clone', '-q', '--no-local', '--single-branch', '-b', 'alternate', str(self.source), str(p)])
        self.g(['branch', '-m', 'main'], cwd=p)
        self.g(['config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/origin/*'], cwd=p)
        self.g(['config', 'branch.main.merge', 'refs/heads/main'], cwd=p)
        return p

    def call(self, argv, cwd=None, tty=False, stdout_tty=False, extra=None):
        """Capture both fds independently; PTY is real, not an isatty mock."""
        self.serial += 1
        masters, slaves = {}, {}
        for fd, enabled in [(1, stdout_tty), (2, tty)]:
            if enabled:
                m, s = pty.openpty()
                attr = termios.tcgetattr(s)
                attr[1] &= ~termios.ONLCR
                termios.tcsetattr(s, termios.TCSANOW, attr)
                fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
                assert os.isatty(s)
                masters[fd], slaves[fd] = m, s
        env = dict(self.env)
        env.update(extra or {})
        child = subprocess.Popen([self.den] + list(map(str, argv)), cwd=cwd or self.root,
                                 env=env, stdin=subprocess.DEVNULL,
                                 stdout=slaves.get(1, subprocess.PIPE),
                                 stderr=slaves.get(2, subprocess.PIPE))
        # The child can exit before our first read. Keep a slave open until
        # the last bytes have been read, rather than relying on a terminal
        # retaining unread data after its last slave closes.
        output = {1: bytearray(), 2: bytearray()}
        deadline = time.monotonic() + 60

        def read_ready(fd, channel):
            try:
                data = os.read(fd, 65536)
            except BlockingIOError:
                return False
            if data:
                output[channel].extend(data)
                return True
            if channel in masters:
                raise AssertionError('unexpected EOF with PTY slave open')
            selector.unregister(fd)
            return False

        try:
            with selectors.DefaultSelector() as selector:
                for fd, stream in [(1, child.stdout), (2, child.stderr)]:
                    if fd in masters:
                        os.set_blocking(masters[fd], False)
                    selector.register(masters.get(fd, stream), selectors.EVENT_READ, fd)
                while selector.get_map():
                    if time.monotonic() >= deadline:
                        raise AssertionError('owned command exceeded integration deadline')
                    if slaves and child.poll() is not None:
                        # Exit, not hangup, tells us when to drain each PTY.
                        for channel, master in masters.items():
                            while read_ready(master, channel):
                                pass
                            selector.unregister(master)
                            os.close(slaves.pop(channel))
                        continue
                    for key, _ in selector.select(.01 if slaves else 1):
                        read_ready(key.fd, key.data)
            rc = child.wait(timeout=5)
        finally:
            for fd in (*slaves.values(), *masters.values()):
                os.close(fd)
            for stream in [child.stdout, child.stderr]:
                if stream:
                    stream.close()
        prefix = self.root / f'command-{self.serial:03d}'
        prefix.with_suffix('.stdout').write_bytes(output[1])
        prefix.with_suffix('.stderr').write_bytes(output[2])
        prefix.with_suffix('.json').write_text(json.dumps(dict(argv=argv, exit=rc,
            stderr_tty=tty, stdout_tty=stdout_tty), default=str) + '\n')
        return rc, bytes(output[1]), bytes(output[2])

    def interrupt(self):
        service = self.root / 'slow-upload'
        service.write_text('#!/usr/bin/python3 -I\n'
            'import json, os, signal, subprocess, sys, time\n'
            'for s in [signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM]: signal.signal(s, signal.SIG_DFL)\n'
            'signal.pthread_sigmask(signal.SIG_SETMASK, [])\n'
            'isolated = os.environ.get("PROGRESS_TEST_QUIT") == "1"\n'
            'if isolated: os.setpgid(0, 0)\n'
            'p = subprocess.Popen([os.environ["PROGRESS_TEST_GIT"], "upload-pack", sys.argv[1]], stdin=0, stdout=subprocess.PIPE, stderr=2)\n'
            'marker = os.environ["PROGRESS_TEST_MARKER"]\n'
            # Past 16 KiB every chunk is paced beyond the 100 ms refresh cap and the transfer stays
            # live for seconds, so whatever packet sizes upload-pack picks, a receiving frame with
            # bytes is drawn mid-transfer. The subject's death (a broken pipe) ends the loop.
            'total = 0\n'
            'marked = False\n'
            'while True:\n'
            ' data = os.read(p.stdout.fileno(), 4096)\n'
            ' if not data: break\n'
            ' try:\n'
            '  os.write(1, data)\n'
            ' except BrokenPipeError:\n'
            '  break\n'
            ' total += len(data)\n'
            ' if total >= 32768 and not marked:\n'
            '  marked = True\n'
            '  metadata = dict(bytes=total, helper_pid=os.getpid(), helper_pgid=os.getpgrp(), subject_pgid=int(os.environ["PROGRESS_TEST_SUBJECT_PGID"]), isolated=isolated)\n'
            '  with open(marker + ".tmp", "w") as f: json.dump(metadata, f)\n'
            '  os.replace(marker + ".tmp", marker)\n'
            ' if total >= 16384: time.sleep(0.15)\n'
            'if isolated:\n'
            ' p.stdout.close()\n'
            ' code = p.wait()\n'
            ' with open(marker + ".helper-exit.tmp", "w") as f: json.dump(dict(python_exit=0, service_exit=code), f)\n'
            ' os.replace(marker + ".helper-exit.tmp", marker + ".helper-exit")\n'
            ' sys.exit(0)\n'
            'sys.exit(p.wait())\n')
        service.chmod(0o755)
        for number, control in [(signal.SIGINT, b'\x03'), (signal.SIGQUIT, b'\x1c')]:
            marker = self.root / f'transfer-started-{number}'
            master, slave = pty.openpty()
            proof_read, proof_write = os.pipe()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            controller = os.fork()
            if controller == 0:
                # Keep a session owner alive after the foreground command dies.
                # Without it macOS hangs up the PTY before mode inspection.
                os.close(master)
                os.close(proof_read)
                result = {}
                try:
                    import resource
                    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
                    os.setsid()
                    fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
                    signal.signal(signal.SIGTTOU, signal.SIG_IGN)
                    initial = termios.tcgetattr(slave)
                    worker = os.fork()
                    if worker == 0:
                        os.setpgid(0, 0)
                        for fd in [0, 1, 2]:
                            os.dup2(slave, fd)
                        if slave > 2:
                            os.close(slave)
                        for signum in [signal.SIGHUP, signal.SIGINT, signal.SIGQUIT,
                                       signal.SIGTERM, signal.SIGPIPE, signal.SIGXFSZ,
                                       signal.SIGTTOU, signal.SIGTTIN, signal.SIGTSTP]:
                            signal.signal(signum, signal.SIG_DFL)
                        signal.pthread_sigmask(signal.SIG_SETMASK, [])
                        # Wait until the controller installs this foreground group.
                        while os.tcgetpgrp(0) != os.getpgrp():
                            time.sleep(0.001)
                        env = dict(self.env, DEN_UPLOAD_PACK=str(service),
                            PROGRESS_TEST_GIT=self.git, PROGRESS_TEST_MARKER=str(marker),
                            PROGRESS_TEST_SUBJECT_PGID=str(os.getpgrp()),
                            PROGRESS_TEST_QUIT='1' if number == signal.SIGQUIT else '0')
                        argv = [self.den, 'clone', '--progress', '--no-local',
                            'file://' + str(self.source), str(self.root / f'interrupted-{number}')]
                        os.execve(self.den, argv, env)
                    os.setpgid(worker, worker)
                    os.tcsetpgrp(slave, worker)
                    _, status = os.waitpid(worker, 0)
                    os.tcsetpgrp(slave, os.getpgrp())
                    after = termios.tcgetattr(slave)
                    sentinel = subprocess.run(['/bin/sh', '-c', "printf '\\r\\nPROGRESS-READY\\n'"],
                        stdin=slave, stdout=slave, stderr=slave, env=self.env, timeout=5)
                    result = dict(pid=worker, status=status, requested_signal=number,
                        default_dispositions=True, mode_equal=initial == after,
                        initial=initial[:6], after=after[:6], sentinel=sentinel.returncode)
                except BaseException as exc:
                    result = dict(error=repr(exc))
                os.write(proof_write, json.dumps(result).encode())
                os._exit(0 if 'error' not in result else 1)
            os.close(proof_write)
            os.close(slave)
            os.set_blocking(master, False)
            trace = bytearray()
            # Write 0x03 only once a live receiving frame is on the terminal, waiting at most
            # FRAME_BOUND seconds; without one the row fails by name (a keystroke after is cleanup).
            waited_from = time.monotonic()
            deadline = waited_from + FRAME_BOUND
            status = None
            ready = False
            try:
                while time.monotonic() < deadline:
                    try:
                        trace.extend(os.read(master, 65536))
                    except (BlockingIOError, OSError):
                        pass
                    done, found = os.waitpid(controller, os.WNOHANG)
                    if done:
                        status = found
                        break
                    if marker.exists() and LIVE_FRAME.search(trace):
                        ready = True
                        break
                    time.sleep(0.005)
                frame_wait_ms = int((time.monotonic() - waited_from) * 1000)
                helper = json.loads(marker.read_text()) if marker.exists() else None
                quit_safe = (helper is not None and helper['isolated'] and
                             helper['helper_pgid'] != helper['subject_pgid'])
                if status is None:
                    # Never send QUIT unless the Python forwarder proved that it
                    # left the subject's foreground group. INT is safe cleanup.
                    sent = control if number != signal.SIGQUIT or quit_safe else b'\x03'
                    os.write(master, sent)
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        try:
                            trace.extend(os.read(master, 65536))
                        except (BlockingIOError, OSError):
                            pass
                        done, found = os.waitpid(controller, os.WNOHANG)
                        if done:
                            status = found
                            break
                        time.sleep(0.005)
                assert status is not None, ('terminal interrupt did not reap owned session', controller)
                proof = json.loads(os.read(proof_read, 65536))
                try:
                    trace.extend(os.read(master, 65536))
                except (BlockingIOError, OSError):
                    pass
                (self.root / f'interrupt-{number}.pty').write_bytes(trace)
                proof['transfer_started'] = ready
                proof['frame_wait_ms'] = frame_wait_ms
                proof['helper'] = helper
                if ready and number == signal.SIGQUIT:
                    receipt = pathlib.Path(str(marker) + '.helper-exit')
                    deadline = time.monotonic() + 5
                    while not receipt.exists() and time.monotonic() < deadline:
                        time.sleep(0.005)
                    assert quit_safe and helper['subject_pgid'] == proof['pid'], (helper, proof)
                    assert receipt.exists(), 'isolated Python helper did not exit on pipe EOF'
                    proof['helper_exit'] = json.loads(receipt.read_text())
                    assert proof['helper_exit']['python_exit'] == 0, proof
                (self.root / f'interrupt-{number}.json').write_text(json.dumps(proof) + '\n')
                assert 'error' not in proof, proof
                assert ready, ('no mid-transfer progress frame within %d s before the interrupt' % FRAME_BOUND, bytes(trace))
                assert os.WIFSIGNALED(proof['status']) and os.WTERMSIG(proof['status']) == number, proof
                assert proof['mode_equal'], proof
                assert b'\x1b[?25l' not in trace, 'cursor was hidden'
                assert proof['sentinel'] == 0 and b'PROGRESS-READY' in trace, (proof, bytes(trace))
            finally:
                os.close(master)
                os.close(proof_read)

    def receive_wait(self):
        # Prebuild a real pack; the upload fixture controls only packet timing.
        oid = self.g(['rev-parse', 'HEAD'], cwd=self.source).strip()
        pack = self.g(['pack-objects', '--stdout', '--revs'], cwd=self.source, data=oid + b'\n')
        assert len(pack) > 16384
        fixture = self.root / 'wire-pack'
        fixture.write_bytes(pack)
        helper = self.root / 'paced-upload'
        helper.write_text('#!/bin/sh\nexec ' + ' '.join(map(shlex.quote, [
            sys.executable, '-I', str(pathlib.Path(__file__).resolve()),
            '--paced-upload', oid.decode('ascii'), str(fixture)])) + '\n')
        helper.chmod(0o755)
        env = {'DEN_UPLOAD_PACK': str(helper)}
        url = self.source.as_uri()
        okay = self.call(['clone', '--no-local', url, 'received'], tty=True, extra=env)
        cold = self.root / 'cold'
        self.g(['init', '-q', '-b', 'main', str(cold)])
        self.g(['remote', 'add', 'origin', url], cwd=cold)
        fetched = self.call(['fetch', '--progress', 'origin'], cwd=cold, extra=env)
        fail = self.call(['clone', '--no-local', url, 'failed'], tty=True,
                         extra=dict(env, DEN_TEST_RECEIVE_FAIL='1'))
        quiet = self.call(['clone', '--no-local', '--quiet', '--progress', url, 'quiet'],
                          tty=True, extra=env)
        off = self.call(['clone', '--no-local', url, 'redirected'], extra=env)
        for row in (okay, fetched, fail, quiet, off):
            assert b'ignored remote text' not in row[2] and b'\x1b' not in row[2], row
        assert okay[0:2] == (0, b''), okay
        assert fetched[0:2] == (0, b''), fetched
        for row in (okay, fetched):
            assert re.search(rb'Receiving objects [1-9]\d*s[\r\n ]', row[2]), row
            assert re.search(rb'Receiving objects 8\.0 KiB', row[2]), row
        assert b'\r' not in fetched[2], fetched
        assert fail[0] != 0 and fail[1] == b'' and not (self.root / 'failed').exists(), fail
        assert re.search(rb'Receiving objects [1-9]\d*s\r\r +\rden: wire:', fail[2]), fail
        assert quiet == (0, b'', b''), quiet
        assert off[0:2] == (0, b'') and not progress(off[2]), off

    def quiet(self):
        for tty in [False, True]:
            for flags in [['--quiet', '--progress'], ['--progress', '--quiet'],
                          ['-q', '--progress'], ['--progress', '-q']]:
                row = self.call(['clone'] + flags + [str(self.source),
                    f'quiet-{self.serial}'], tty=tty)
                assert row == (0, b'', b''), (flags, tty, row)
        bad = self.call(['clone', '--quiet', '--progress', 'missing-source', 'quiet-bad'], tty=True)
        assert bad[0] != 0 and b'does not exist' in bad[2] and not progress(bad[2]), bad

    def terminal(self):
        row = self.call(['clone', str(self.source), 'terminal-auto'], tty=True)
        assert row[0] == 0 and row[1] == b'', row
        assert progress(row[2]) and b'\r' in row[2], ('real stderr PTY has no live phase', row)

    def fd2(self):
        row = self.call(['clone', str(self.source), 'fd2-auto'], tty=True)
        inverted = self.call(['clone', str(self.source), 'fd1-auto'], stdout_tty=True)
        forced = self.call(['clone', '--progress', str(self.source), 'fd2-force'])
        assert row[0] == inverted[0] == forced[0] == 0, (row, inverted, forced)
        assert progress(row[2]) and not progress(inverted[2]), (row, inverted)
        assert progress(forced[2]) and b'\r' not in forced[2], forced

    def nontty(self):
        off = self.call(['clone', '--no-progress', str(self.source), 'pipe-off'])
        auto = self.call(['clone', str(self.source), 'pipe-auto'])
        stdout_terminal = self.call(['clone', str(self.source), 'stdout-terminal'], stdout_tty=True)
        assert off[0] == auto[0] == stdout_terminal[0] == 0, (off, auto, stdout_terminal)
        for row in [off, auto, stdout_terminal]:
            assert not progress(row[2]) and b'\r' not in row[2], row

    def parity(self):
        for command, rest in [('status', ['--porcelain=v1', '-z']),
                              ('log', ['--format=%H%n%s', '-n', '3']),
                              ('checkout', ['alternate'])]:
            plain = self.fresh(command + '-plain')
            forced = self.fresh(command + '-forced')
            a = self.call([command, '--no-progress'] + rest, plain)
            b = self.call([command, '--progress'] + rest, forced)
            assert a[0] == b[0] == 0, (command, a, b)
            assert a[:2] == b[:2], (command, a, b)
            assert progress(b[2]), (command, 'force did not emit a phase', b)
            if command == 'checkout':
                assert self.g(['rev-parse', 'HEAD'], plain) == self.g(['rev-parse', 'HEAD'], forced)
                assert self.g(['status', '--porcelain'], plain) == self.g(['status', '--porcelain'], forced)
        rejected = [self.call(['log', flag, '--format=%H%x00%s', '-n', '1'], self.source) for flag in ['--no-progress', '--progress']]
        assert rejected[0][0] == rejected[1][0] != 0 and rejected[0][:2] == rejected[1][:2], rejected
        a = self.call(['clone', '--no-progress', str(self.source), 'clone-plain'])
        b = self.call(['clone', '--progress', str(self.source), 'clone-forced'])
        assert a[0] == b[0] == 0 and a[:2] == b[:2], (a, b)
        assert progress(b[2]), b
        for command in ['fetch', 'pull']:
            results = []
            clients = []
            for mode, flag in [('plain', '--no-progress'), ('forced', '--progress')]:
                client = self.lagged(command + '-' + mode)
                clients.append(client)
                args = [command, flag] + (['--ff-only'] if command == 'pull' else ['origin'])
                results.append(self.call(args, client))
            assert results[0][0] == results[1][0] == 0, (command, results)
            assert results[0][:2] == results[1][:2] and progress(results[1][2]), (command, results)
            assert self.g(['rev-parse', 'refs/remotes/origin/main'], clients[0]) == self.g(['rev-parse', 'refs/remotes/origin/main'], clients[1])
            if command == 'pull':
                assert self.g(['rev-parse', 'HEAD'], clients[0]) == self.g(['rev-parse', 'HEAD'], clients[1])
                assert self.g(['status', '--porcelain'], clients[0]) == self.g(['status', '--porcelain'], clients[1])
        pushes = []
        for mode, flag in [('plain', '--no-progress'), ('forced', '--progress')]:
            target = self.root / ('push-' + mode + '.git')
            self.g(['init', '-q', '--bare', str(target)])
            client = self.fresh('push-client-' + mode)
            pushes.append((self.call(['push', flag, 'file://' + str(target), 'main:refs/heads/main'], client), target))
        assert pushes[0][0][0] == pushes[1][0][0] == 0, pushes
        assert pushes[0][0][:2] == pushes[1][0][:2] and progress(pushes[1][0][2]), pushes
        assert self.g(['rev-parse', 'refs/heads/main'], pushes[0][1]) == self.g(['rev-parse', 'refs/heads/main'], pushes[1][1])
        maintenance = self.fresh('maintenance')
        off = self.call(['repack', '--no-progress', '-a', '-n', '-q'], maintenance)
        forced = self.call(['repack', '--progress', '-a', '-n', '-q'], maintenance)
        assert off == forced == (0, b'', b''), (off, forced)
        for flag in ['--no-progress', '--progress']:
            bad = self.call(['checkout', flag, 'missing-branch'], self.source)
            assert bad[0] != 0 and bad[1] == b'', bad
        assert self.call(['checkout', '--no-progress', 'missing-branch'], self.source)[:2] == self.call(['checkout', '--progress', 'missing-branch'], self.source)[:2]


    def maint(self, name, shape):
        """An owned repository for the repack rows, built by the fixture Git."""
        p = self.root / name
        self.g(['init', '-q', '-b', 'main', str(p)])
        if shape == 'empty':
            return p
        if shape == 'orphan':
            self.g(['hash-object', '-w', '--stdin'], cwd=p, data=b'unreachable only\n')
            return p
        if shape == 'large':
            # 1,500 incompressible 16 KiB blobs in one commit: a repack long enough to draw.
            stream = bytearray(b'commit refs/heads/main\ncommitter Progress Fixture '
                               b'<progress@example.invalid> 1700000000 +0000\ndata 6\nlarge\n')
            for n in range(1500):
                data = b''.join(hashlib.sha256(f'large {n}:{k}'.encode()).digest() for k in range(512))
                stream.extend(f'M 100644 inline d{n // 100:02d}/f{n:04d}\ndata {len(data)}\n'.encode())
                stream.extend(data + b'\n')
            stream.extend(b'\ndone\n')
            self.g(['fast-import', '--quiet'], cwd=p, data=bytes(stream))
            return p
        if shape == 'tiny':
            # TINY_FILES unique 32-byte blobs in one fast-import commit, a hundred to a directory.
            stream = bytearray(b'commit refs/heads/main\ncommitter Progress Fixture '
                               b'<progress@example.invalid> 1700000000 +0000\ndata 5\ntiny\n')
            for n in range(TINY_FILES):
                data = hashlib.sha256(f'tiny {n}'.encode()).hexdigest().encode()[:31] + b'\n'
                stream.extend(f'M 100644 inline d{n // 100:02d}/f{n:04d}\ndata {len(data)}\n'.encode())
                stream.extend(data + b'\n')
            stream.extend(b'\ndone\n')
            self.g(['fast-import', '--quiet'], cwd=p, data=bytes(stream))
            # Every object also written loose, in the loose object format: repack copies a one-pack repository's
            # entries instead of encoding them, but never an object also held loose, so all of them stay the
            # encoder's. A copied commit or tree would put the copy inside the compressing span.
            names = self.g(['cat-file', '--batch-all-objects', '--batch-check=%(objectname)'], cwd=p).split()
            batch = self.g(['cat-file', '--batch'], cwd=p, data=b''.join(n + b'\n' for n in names))
            at = 0
            for name in names:
                end = batch.index(b'\n', at)
                got, kind, size = batch[at:end].split()
                assert got == name, ('cat-file --batch order', got, name)
                data = batch[end + 1:end + 1 + int(size)]
                at = end + 1 + int(size) + 1
                raw = kind + b' ' + size + b'\0' + data
                assert hashlib.sha1(raw).hexdigest().encode() == name, ('loose copy', name)
                path = p / '.git/objects' / name[:2].decode() / name[2:].decode()
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(zlib.compress(raw))
                path.chmod(0o444)
            assert at == len(batch) and len(names) == TINY_FILES + TINY_FILES // 100 + 2, ('tiny objects', len(names))
            return p
        if shape == 'own-pack':
            for k, (prefix, count) in enumerate((('d', OWN_FILES), ('later', OWN_LOOSE))):
                stream = bytearray(f'commit refs/heads/main\ncommitter Progress Fixture <progress@example.invalid> '
                                   f'{1700000000 + k} +0000\ndata 7\nown {k:03d}\n'.encode())
                if k:
                    stream.extend(b'from refs/heads/main^0\n')
                for n in range(count):
                    data = b''.join(hashlib.sha256(f'{prefix}:{n}:{j}'.encode()).hexdigest().encode() + b'\n'
                                    for j in range(32))
                    path = f'd{n // 100:02d}/f{n:04d}' if k == 0 else f'later/f{n:02d}'
                    stream.extend(f'M 100644 inline {path}\ndata {len(data)}\n'.encode())
                    stream.extend(data + b'\n')
                stream.extend(b'\ndone\n')
                self.g(['fast-import', '--quiet'], cwd=p, data=bytes(stream))
            return p
        if shape == 'many-packs':
            # Each import holds fewer objects than fast-import's default unpack limit (100), so the limit is set to
            # 0 for the import alone: git-config(1) fastimport.unpackLimit.
            for k in range(MANY_PACKS):
                stream = bytearray(f'commit refs/heads/main\ncommitter Progress Fixture <progress@example.invalid> '
                                   f'{1700000000 + k} +0000\ndata 7\npack {k:02d}\n'.encode())
                if k:
                    stream.extend(b'from refs/heads/main^0\n')
                for n in range(MANY_FILES):
                    data = b''.join(hashlib.sha256(f'{k}:{n}:{j}'.encode()).hexdigest().encode() + b'\n'
                                    for j in range(32))
                    stream.extend(f'M 100644 inline p{k:02d}/f{n:03d}\ndata {len(data)}\n'.encode())
                    stream.extend(data + b'\n')
                stream.extend(b'\ndone\n')
                self.g(['-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet'], cwd=p, data=bytes(stream))
            return p
        if shape == 'packs':
            # One fast-import, one pack, per commit; each commit adds its files in a directory of its own, so the
            # closure walk queues each tree once and stays far below den's object and link bounds.
            for k in range(RETIRE_PACKS):
                stream = bytearray(f'commit refs/heads/main\ncommitter Progress Fixture <progress@example.invalid> '
                                   f'{1700000000 + k} +0000\ndata 7\npack {k:02d}\n'.encode())
                if k:
                    stream.extend(b'from refs/heads/main^0\n')
                for n in range(RETIRE_FILES):
                    data = b''.join(hashlib.sha256(f'{k}:{n}:{j}'.encode()).hexdigest().encode() + b'\n'
                                    for j in range(32))
                    stream.extend(f'M 100644 inline p{k:02d}/f{n:03d}\ndata {len(data)}\n'.encode())
                    stream.extend(data + b'\n')
                stream.extend(b'\ndone\n')
                self.g(['fast-import', '--quiet'], cwd=p, data=bytes(stream))
            return p
        for n in range(8):
            (p / f'f{n}').write_bytes(f'file {n}\n'.encode() * (n + 1))
        self.g(['add', '.'], cwd=p)
        self.g(['commit', '-q', '-m', 'loose'], cwd=p)
        if shape in ('packed', 'mixed'):
            self.g(['repack', '-a', '-d', '-q'], cwd=p)
        if shape == 'mixed':
            (p / 'later').write_bytes(b'later\n')
            self.g(['add', 'later'], cwd=p)
            self.g(['commit', '-q', '-m', 'later'], cwd=p)
        return p

    def copy(self, base, name):
        p = self.root / name
        shutil.copytree(base, p, symlinks=True)
        return p

    def objects(self, p):
        return self.g(['cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)'], cwd=p)

    def gitcall(self, argv, cwd):
        p = subprocess.run([self.git] + argv, cwd=cwd, env=self.genv, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def timed(self, argv, cwd):
        """One run in a pipe, each stderr line stamped as it arrives; the end is the child's exit."""
        self.serial += 1
        child = subprocess.Popen([self.den] + list(map(str, argv)), cwd=cwd, env=self.env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        selector = selectors.DefaultSelector()
        selector.register(child.stdout, selectors.EVENT_READ, 1)
        selector.register(child.stderr, selectors.EVENT_READ, 2)
        out, lines, partial = bytearray(), [], b''
        started = time.monotonic()
        self.timed_start = started
        while selector.get_map():
            if time.monotonic() - started > 600:
                child.kill()
                raise AssertionError('owned command exceeded the timed deadline')
            for key, _ in selector.select(1):
                data = os.read(key.fileobj.fileno(), 65536)
                now = time.monotonic()
                if not data:
                    selector.unregister(key.fileobj)
                elif key.data == 1:
                    out.extend(data)
                else:
                    partial += data
                    while b'\n' in partial:
                        line, partial = partial.split(b'\n', 1)
                        lines.append((now, line))
        selector.close()
        rc = child.wait(timeout=30)
        end = time.monotonic()
        child.stdout.close()
        child.stderr.close()
        prefix = self.root / f'command-{self.serial:03d}'
        prefix.with_suffix('.stdout').write_bytes(bytes(out))
        prefix.with_suffix('.stderr').write_bytes(b''.join(f'{(t - started) * 1000:10.1f} '.encode() + x + b'\n'
                                                          for t, x in lines) + partial)
        prefix.with_suffix('.json').write_text(json.dumps(dict(argv=argv, exit=rc, timed=True,
            end_ms=round((end - started) * 1000, 1))) + '\n')
        return rc, bytes(out), lines, partial, end

    def git_least(self, base, argv):
        """The least CPU in seconds of GIT_TAKES runs of the pinned Git's argv, each on a fresh copy of base."""
        cpus = []
        for take in range(GIT_TAKES):
            work = self.root / f'{base.name}-git-{take}'
            shutil.copytree(base, work, symlinks=True)
            p = subprocess.run([sys.executable, '-I', '-S', '-c', GIT_PARENT, str(work), self.git, *argv],
                               env=self.genv, stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
            assert p.returncode == 0, ('the measuring parent failed', p.returncode, p.stderr[-300:])
            code, cpu = p.stdout.split()
            assert int(code) == 0, ('the pinned Git\'s repack failed', argv, int(code))
            assert len(list((work / '.git/objects/pack').glob('*.pack'))) == 1, ('Git left more than one pack', argv)
            shutil.rmtree(work)
            cpus.append(float(cpu))
        return min(cpus)

    def bound_k(self, table, tier):
        k = table[tier]
        assert k is not None, f'no K for the {tier} tier'
        return k

    def repack_retire_span(self):
        p = self.maint('retire-packs', 'packs')
        packdir = p / '.git/objects/pack'
        assert len(list(packdir.glob('*.pack'))) == RETIRE_PACKS, ('fixture packs', sorted(packdir.iterdir()))
        before = self.objects(p)
        rc, out, lines, rest, end = self.timed(['repack', '--progress', '-a', '-d', '-n'], p)
        assert rc == 0 and out == b'' and rest == b'', (rc, out, rest, lines[-4:])
        verified = [i for i, (_, line) in enumerate(lines) if VERIFIED.fullmatch(line)]
        # The read back's own span runs from the record before its own: Writing objects, or Compressing objects
        # when writing ended inside the 100 ms refresh. Either way the span is at least the read back.
        assert verified and verified[-1] > 0 and any(
            x in lines[verified[-1] - 1][1] for x in (b' Writing objects ', b' Compressing objects ')), (
            'no Verifying objects N/N record after the writing records: a read back under the 100 ms refresh '
            'draws none, so this fixture is too small for this host', [x for _, x in lines[-6:]])
        last = verified[-1]
        total = int(VERIFIED.fullmatch(lines[last][1]).group(1))
        assert total == len(before.splitlines()), ('the record does not count every object', total)
        span = lines[last][0] - lines[last - 1][0]
        tail = end - lines[last][0]
        ratio = tail / span
        print(f'READING maint-repack-retire-span packs={RETIRE_PACKS} objects={total} span_ms={span * 1000:.0f} '
              f'tail_ms={tail * 1000:.0f} ratio={ratio:.2f} bound={RETIRE_BOUND}', flush=True)
        assert ratio <= RETIRE_BOUND, (f'retirement took {ratio:.1f} times the new pack\'s read back '
                                       f'(bound {RETIRE_BOUND}): {tail * 1000:.0f} ms after it, {span * 1000:.0f} ms')
        assert len(list(packdir.glob('*.pack'))) == 1 and self.objects(p) == before, 'objects after the repack'
        self.g(['fsck', '--full', '--no-progress'], cwd=p)

    def repack_compress_span(self):
        p = self.maint('compress-tiny', 'tiny')
        packdir = p / '.git/objects/pack'
        before = self.objects(p)
        git_cpu = self.git_least(p, COMPRESS_GIT)
        # The first run of a newly built den took about 230 ms longer to its first record on macOS. One untimed
        # verify-pack of the same pack first keeps that out of verifying_ms, which is printed as a reading.
        warm = self.call(['verify-pack', str(next(packdir.glob('*.idx')))], p)
        assert warm == (0, b'', b''), ('the untimed verify-pack', warm)
        rc, out, lines, rest, end = self.timed(['repack', '--progress', '-a', '-d', '-n'], p)
        assert rc == 0 and out == b'' and rest == b'', (rc, out, rest, lines[-4:])
        assert lines and b' Verifying objects ' in lines[0][1], (
            'the first record is not the existing pack\'s verification', [x for _, x in lines[:3]])
        compressed = [i for i, (_, line) in enumerate(lines) if COMPRESSED.fullmatch(line)]
        # Compressing ending inside the 100 ms refresh draws no N/N record: then the fixture is too small for
        # this host, and the row says so rather than measuring something else.
        assert compressed and compressed[-1] > 0 and b' Counting objects ' in lines[compressed[-1] - 1][1], (
            'no Compressing objects N/N record right after a Counting objects record: compressing ended inside '
            'the 100 ms refresh, so this fixture is too small for this host', [x for _, x in lines[-6:]])
        last = compressed[-1]
        total = int(COMPRESSED.fullmatch(lines[last][1]).group(1))
        assert total == len(before.splitlines()), ('the record does not count every object', total)
        verifying = lines[0][0] - self.timed_start
        span = lines[last][0] - lines[last - 1][0]
        ratio = span / git_cpu
        table = dict(COMPRESS_K, **COMPRESS_K_PLATFORM.get(sys.platform, {}))
        bound = table[self.args.tier]
        print(f'READING maint-repack-compress-span tier={self.args.tier} objects={total} '
              f'compressing_ms={span * 1000:.0f} git_cpu_ms={git_cpu * 1000:.1f} ratio={ratio:.2f} bound={bound} '
              f'verifying_ms={verifying * 1000:.0f}', flush=True)
        bound = self.bound_k(table, self.args.tier)
        assert ratio <= bound, (f'compressing took {ratio:.1f} times Git\'s CPU for repack -F of the same '
                                f'repository (bound {bound} at {self.args.tier}): {span * 1000:.0f} ms against '
                                f'{git_cpu * 1000:.1f} ms')
        assert len(list(packdir.glob('*.pack'))) == 1 and self.objects(p) == before, 'objects after the repack'
        self.g(['fsck', '--full', '--no-progress'], cwd=p)

    def repack_count_span(self):
        p = self.maint('count-many-packs', 'many-packs')
        packdir = p / '.git/objects/pack'
        assert len(list(packdir.glob('*.pack'))) == MANY_PACKS, ('fixture packs', sorted(packdir.iterdir()))
        before = self.objects(p)
        git_cpu = self.git_least(p, COUNT_GIT)
        rc, out, lines, rest, end = self.timed(['repack', '--progress', '-a', '-d', '-n'], p)
        assert rc == 0 and out == b'' and rest == b'', (rc, out, rest, lines[-4:])
        counting = [i for i, (_, line) in enumerate(lines) if b' Counting objects ' in line]
        # Counting ending inside the 100 ms refresh draws no record: then the fixture is too small for this host.
        assert counting and counting[0] > 0 and b' Verifying objects ' in lines[counting[0] - 1][1], (
            'no Counting objects record right after a Verifying objects record: counting drew no record, so this '
            'fixture is too small for this host', [x for _, x in lines[:8]])
        verified = [i for i, (_, line) in enumerate(lines) if VERIFIED.fullmatch(line)]
        assert verified and verified[-1] > counting[-1] + 1, (
            'no Verifying objects N/N record after the writing records', [x for _, x in lines[-6:]])
        last = verified[-1]
        total = int(VERIFIED.fullmatch(lines[last][1]).group(1))
        assert total == len(before.splitlines()), ('the record does not count every object', total)
        span = lines[counting[-1]][0] - lines[counting[0] - 1][0]
        readback = lines[last][0] - lines[last - 1][0]
        ratio = span / git_cpu
        bound = COUNT_K[self.args.tier]
        print(f'READING maint-repack-count-span tier={self.args.tier} packs={MANY_PACKS} objects={total} '
              f'counting_ms={span * 1000:.0f} git_cpu_ms={git_cpu * 1000:.1f} ratio={ratio:.2f} bound={bound} '
              f'readback_ms={readback * 1000:.0f}', flush=True)
        bound = self.bound_k(COUNT_K, self.args.tier)
        assert ratio <= bound, (f'counting took {ratio:.1f} times Git\'s CPU for repack of the same repository '
                                f'(bound {bound} at {self.args.tier}): {span * 1000:.0f} ms against '
                                f'{git_cpu * 1000:.1f} ms')
        assert len(list(packdir.glob('*.pack'))) == 1 and self.objects(p) == before, 'objects after the repack'
        self.g(['fsck', '--full', '--no-progress'], cwd=p)

    def peak(self, argv, cwd):
        p = subprocess.run([sys.executable, '-I', '-S', '-c', PEAK_PARENT, 'peak', str(cwd), *map(str, argv)],
                           env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
        code, kib = p.stdout.split()
        return int(code), int(kib)

    def repack_reuse_peak(self):
        one = self.maint('peak-one', 'large')
        two = self.maint('peak-two', 'large')
        # One more commit, packed on its own by the fixture Git: the same objects and one more in two packs.
        stream = (b'commit refs/heads/main\ncommitter Progress Fixture <progress@example.invalid> 1700000001 +0000\n'
                  b'data 5\nmore\nfrom refs/heads/main^0\nM 100644 inline more\ndata 5\nmore\n\ndone\n')
        self.g(['fast-import', '--quiet'], cwd=two, data=stream)
        self.g(['repack', '-d', '-q'], cwd=two)
        for repo, want in ((one, 1), (two, 2)):
            got = sorted((repo / '.git/objects/pack').glob('*.pack'))
            assert len(got) == want and not any((repo / '.git/objects').glob('[0-9a-f][0-9a-f]/*')), (
                'fixture packs', repo.name, len(got))
        pack_kib = sum(x.stat().st_size for x in (one / '.git/objects/pack').glob('*.pack')) // 1024
        # Two packs now also copy. Keep an independent encoder baseline by
        # unpacking the original objects in an otherwise identical repository.
        loose = self.copy(one, 'peak-loose')
        packdir = loose / '.git/objects/pack'
        (original,) = packdir.glob('*.pack')
        payload = original.read_bytes()
        for path in packdir.glob('pack-*'):
            path.unlink()
        self.g(['unpack-objects', '-q'], cwd=loose, data=payload)
        del payload
        assert not list(packdir.glob('*.pack')) and self.objects(loose) == self.objects(one)
        peaks = {}
        for name, repo in (('one_pack', one), ('two_packs', two), ('loose', loose)):
            takes = []
            for k in range(2):
                work = self.root / f'{repo.name}-{k}'
                shutil.copytree(repo, work, symlinks=True)
                code, kib = self.peak([self.den, 'repack', '-a', '-d', '-n', '-q'], work)
                assert code == 0, (name, k, code)
                assert len(list((work / '.git/objects/pack').glob('*.pack'))) == 1, (name, k, 'packs after')
                shutil.rmtree(work)
                takes.append(kib)
            peaks[name] = min(takes)
        floor = self.peak(['/usr/bin/true'], self.root)[1]
        excess = max(peaks['one_pack'], peaks['two_packs']) - peaks['loose']
        print(f'READING maint-repack-reuse-peak one_pack_kib={peaks["one_pack"]} two_packs_kib={peaks["two_packs"]} '
              f'loose_kib={peaks["loose"]} excess_kib={excess} pack_kib={pack_kib} share={excess / pack_kib:.2f} bound={REUSE_PEAK_SHARE} '
              f'floor_kib={floor}', flush=True)
        assert excess <= REUSE_PEAK_SHARE * pack_kib, (
            f'copying peaked {excess} KiB above repacking the same objects held loose, '
            f'{excess / pack_kib:.2f} of the {pack_kib} KiB pack (bound {REUSE_PEAK_SHARE})')
        shutil.rmtree(one)
        shutil.rmtree(two)
        shutil.rmtree(loose)

    def repack_reuse_least(self):
        # The reuse row judges the least of its three runs' ratios: noise only ever adds time. One outlier over the
        # bound, even the first run, must not fail it; three runs over the bound must.
        least, ok = reuse_verdict([9.00, 2.80, 2.90], 6)
        assert (least, ok) == (2.80, True), ('one outlier of three failed the row', least, ok)
        least, ok = reuse_verdict([7.00, 6.50, 8.00], 6)
        assert (least, ok) == (6.50, False), ('three runs over the bound passed the row', least, ok)
        print('READING maint-repack-reuse-least outlier=9.00,2.80,2.90->2.80 pass; over=7.00,6.50,8.00->6.50 fail',
              flush=True)

    def repack_reuse_span(self):
        tier = pathlib.Path(self.den).parent.name
        assert tier in TIERS, ('no tier: the den binary is not under target/native or target/release', self.den)
        p = self.maint('reuse-large', 'large')
        packdir = p / '.git/objects/pack'
        old = sorted(packdir.glob('*.pack'))
        assert len(old) == 1, ('fixture packs', old)
        before = self.objects(p)
        git_cpu = self.git_least(p, REUSE_GIT)
        warm = self.call(['verify-pack', str(old[0].with_suffix('.idx'))], p)
        assert warm == (0, b'', b''), ('the untimed verify-pack', warm)
        runs = []
        for run in range(REUSE_RUNS):
            rc, out, lines, rest, end = self.timed(['repack', '--progress', '-a', '-d', '-n'], p)
            assert rc == 0 and out == b'' and rest == b'', (run, rc, out, rest, lines[-4:])
            counting = [i for i, (_, line) in enumerate(lines) if b' Counting objects ' in line]
            written = [i for i, (_, line) in enumerate(lines) if WRITTEN.fullmatch(line)]
            verified = [i for i, (_, line) in enumerate(lines) if VERIFIED.fullmatch(line)]
            assert counting and written and verified and counting[-1] < written[-1] < verified[-1], (
                'the Counting, Writing N/N and Verifying N/N records are not all there, in that order', run,
                [x for _, x in lines[-8:]])
            total = int(VERIFIED.fullmatch(lines[verified[-1]][1]).group(1))
            assert total == len(before.splitlines()), ('the record does not count every object', run, total)
            span = lines[written[-1]][0] - lines[counting[-1]][0]
            readback = lines[verified[-1]][0] - lines[written[-1]][0]
            print(f'READING maint-repack-reuse-span-run run={run} tier={tier} span_ms={span * 1000:.0f} '
                  f'git_cpu_ms={git_cpu * 1000:.1f} ratio={span / git_cpu:.2f} readback_ms={readback * 1000:.0f}',
                  flush=True)
            runs.append((span / git_cpu, span, readback))
            assert len(list(packdir.glob('*.pack'))) == 1 and self.objects(p) == before, ('objects after the repack', run)
        ratio, span, readback = min(runs)
        bound = REUSE_K[tier]
        print(f'READING maint-repack-reuse-span tier={tier} objects={total} span_ms={span * 1000:.0f} '
              f'git_cpu_ms={git_cpu * 1000:.1f} ratio={ratio:.2f} bound={bound} readback_ms={readback * 1000:.0f}',
              flush=True)
        bound = self.bound_k(REUSE_K, tier)
        judged, ok = reuse_verdict([r for r, _, _ in runs], bound)
        assert ok, (f'compressing and writing took {judged:.1f} times Git\'s CPU for repack of the same repository '
                    f'(bound {bound} at {tier}): {span * 1000:.0f} ms against {git_cpu * 1000:.1f} ms')
        assert len(list(packdir.glob('*.pack'))) == 1 and self.objects(p) == before, 'objects after the repack'
        self.g(['fsck', '--full', '--no-progress'], cwd=p)
        shutil.rmtree(p)

    def loose_names(self, p):
        return sorted(d.name + f.name for d in (p / '.git/objects').iterdir()
                      if len(d.name) == 2 and all(c in '0123456789abcdef' for c in d.name) for f in d.iterdir())

    def repack_session_own_pack(self):
        p = self.maint('own-pack', 'own-pack')
        packdir = p / '.git/objects/pack'
        # A loose copy of one packed blob, in the loose object format: the deflated header and body.
        blob = self.g(['rev-parse', 'HEAD~1:d00/f0000'], cwd=p).decode().strip()
        body = self.g(['cat-file', 'blob', blob], cwd=p)
        path = p / '.git/objects' / blob[:2] / blob[2:]
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(zlib.compress(f'blob {len(body)}'.encode() + b'\0' + body))
        path.chmod(0o444)
        old = sorted(packdir.glob('*.pack'))
        loose = self.loose_names(p)
        before = self.objects(p)
        names = b''.join(line.split(b' ')[0] + b'\n' for line in before.splitlines())
        bodies = self.g(['cat-file', '--batch'], cwd=p, data=names)
        assert len(old) == 1 and blob in loose and len(loose) == OWN_LOOSE + 4, ('fixture', old, len(loose))
        rc, out, lines, rest, end = self.timed(['repack', '--progress', '-a', '-d', '-n'], p)
        assert rc == 0 and out == b'' and rest == b'', (rc, out, rest, lines[-4:])
        verified = [i for i, (_, line) in enumerate(lines) if VERIFIED.fullmatch(line)]
        # A read back under the 100 ms refresh draws no N/N record: then the fixture is too small for this host.
        assert verified, ('no Verifying objects N/N record: the read back drew none, so this fixture is too small '
                          'for this host', [x for _, x in lines[-6:]])
        total = int(VERIFIED.fullmatch(lines[verified[-1]][1]).group(1))
        new = sorted(packdir.glob('*.pack'))
        listed = set()
        if len(new) == 1:
            for line in self.g(['verify-pack', '-v', new[0].with_suffix('.idx')], cwd=p).decode().splitlines():
                field = line.split(' ')[0]
                if len(field) == 40:
                    listed.add(field)
        left = self.loose_names(p)
        print(f'READING maint-repack-session-own-pack loose_only={len(loose) - 1} loose_duplicate=1 verified={total} '
              f'objects={len(before.splitlines())} packs={len(new)} listed={len(listed)} loose_left={len(left)}',
              flush=True)
        assert total == len(before.splitlines()), ('the read back did not count every object', total)
        assert len(new) == 1 and new != old, ('packs after the repack', new)
        assert listed == {line.split(b' ')[0].decode() for line in before.splitlines()}, 'objects in the new pack'
        assert not left and not any(len(d.name) == 2 for d in (p / '.git/objects').iterdir()), ('loose left', left)
        assert self.objects(p) == before and self.g(['cat-file', '--batch'], cwd=p, data=names) == bodies, 'objects'
        self.g(['fsck', '--full', '--no-progress'], cwd=p)

    def repack_parity(self):
        for shape in ('empty', 'loose', 'packed', 'mixed', 'orphan'):
            base = self.maint('parity-' + shape, shape)
            for i, form in enumerate(REPACK_FORMS):
                gp, dp = self.copy(base, f'parity-{shape}-{i}-git'), self.copy(base, f'parity-{shape}-{i}-den')
                git = self.gitcall(form, gp)
                den = self.call(form, dp)
                assert den == git, (shape, form, 'exit, stdout and stderr against Git in a pipe', git, den)
                assert self.objects(dp) == self.objects(gp), (shape, form, 'objects after the repack')

    def repack_same(self):
        base = self.maint('same-mixed', 'mixed')
        for i, form in enumerate(REPACK_FORMS):
            plain, quiet = self.copy(base, f'same-{i}-plain'), self.copy(base, f'same-{i}-quiet')
            a = self.call(form, plain)
            b = self.call(form + ['-q'], quiet)
            assert a[0] == b[0] == 0 and a[2] == b[2] == b'', (form, a, b)
            assert self.objects(plain) == self.objects(quiet), (form, 'objects')
            packs = [len(list((p / '.git/objects/pack').glob('*.pack'))) for p in (plain, quiet)]
            assert packs[0] == packs[1], (form, 'packs', packs)
            for p in (plain, quiet):
                self.g(['fsck', '--full', '--no-progress'], cwd=p)

    def repack_terminal(self):
        base = self.maint('terminal-large', 'large')
        piped = self.call(['repack', '-a', '-d', '-n'], self.copy(base, 'terminal-pipe'))
        row = self.call(['repack', '-a', '-d', '-n'], self.copy(base, 'terminal-pty'), tty=True)
        assert piped == (0, b'', b''), ('the pipe run', piped)
        assert row[0] == 0 and row[1] == piped[1], ('the terminal run', row[:2], row[2][-400:])
        assert progress(row[2]) and b'\r' in row[2], ('no live repack frame on a real stderr PTY', row[2][-400:])
        seen = sorted(x.decode() for x in REPACK_PHASES if x in row[2])
        assert len(seen) >= 2, ('frames from fewer than two repack phases', seen, row[2][-400:])
        tail = row[2].rstrip(b'\r').rsplit(b'\r', 1)[-1]
        assert row[2].endswith(b'\r') and tail.strip(b' ') == b'', ('the last write does not clear the row', row[2][-200:])
        # The captures stay as evidence; the 24 MiB repositories need not.
        for name in ('terminal-large', 'terminal-pipe', 'terminal-pty'):
            shutil.rmtree(self.root / name)

    def repack_forced(self):
        row = self.call(['repack', '--progress', '-a', '-d', '-n'], self.maint('forced-large', 'large'))
        assert row[0] == 0 and row[1] == b'', (row[:2], row[2][-400:])
        assert progress(row[2]) and b'\r' not in row[2] and b'\x1b' not in row[2], ('forced pipe records', row[2][-400:])
        shutil.rmtree(self.root / 'forced-large')

    def repack_quiet(self):
        base = self.maint('quiet-mixed', 'mixed')
        for tty in (False, True):
            for flags in (['-q'], ['-q', '--progress'], ['--progress', '-q'], ['--quiet', '--progress']):
                row = self.call(['repack'] + flags + ['-a', '-d', '-n'], self.copy(base, f'quiet-{self.serial}'), tty=tty)
                assert row == (0, b'', b''), (flags, tty, row)

    def repack_refusals(self):
        base = self.maint('refusal-mixed', 'mixed')
        for argv, feature in ((['repack', '-a'], b'repack server-info publication (use -n)'),
                              (['repack', '-a', '-q'], b'repack server-info publication (use -n)'),
                              (['repack'], b'repack incremental selection'),
                              (['repack', '-d', '-n'], b'repack incremental selection'),
                              (['repack', '-a', '-k', '-n', '-q'], b'repack -k without -d'),
                              (['repack', '-A', '-d', '-n'], b'repack -A'),
                              (['gc'], b'gc expiry, reflog, ref-packing and commit-graph policy')):
            before = snapshot(base)
            for tty in (False, True):
                row = self.call(argv, base, tty=tty)
                assert row[0] == 2 and row[1] == b'' and feature in row[2] and not progress(row[2]), (argv, tty, row)
            assert snapshot(base) == before, (argv, 'the refusal changed the repository')


def reuse_verdict(readings, bound):
    """The reuse row's verdict over its runs' ratios: (the ratio judged, whether it is within the bound)."""
    judged = min(readings)
    return judged, judged <= bound


ROWS = {'progress-bytes-exits': 'parity', 'progress-nontty-silent': 'nontty',
        'progress-auto-pty': 'terminal', 'progress-fd2-gate': 'fd2',
        'progress-quiet-veto': 'quiet', 'progress-interrupt-pty': 'interrupt',
        'progress-receive-wait': 'receive_wait',
        'maint-repack-pipe-parity': 'repack_parity', 'maint-repack-same-result': 'repack_same',
        'maint-repack-auto-pty': 'repack_terminal', 'maint-repack-force-pipe': 'repack_forced',
        'maint-repack-quiet-veto': 'repack_quiet', 'maint-repack-refusals-kept': 'repack_refusals',
        'maint-repack-retire-span': 'repack_retire_span', 'maint-repack-compress-span': 'repack_compress_span',
        'maint-repack-count-span': 'repack_count_span',
        'maint-repack-reuse-span': 'repack_reuse_span', 'maint-repack-reuse-least': 'repack_reuse_least',
        'maint-repack-reuse-peak': 'repack_reuse_peak',
        'maint-repack-session-own-pack': 'repack_session_own_pack'}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--den', required=True)
    p.add_argument('--git', default='/usr/bin/git')
    p.add_argument('--root', required=True)
    p.add_argument('--row', choices=list(ROWS), required=True)
    p.add_argument('--tier', choices=list(TIERS), required=True)
    args = p.parse_args()
    try:
        rows = Rows(args)
        getattr(rows, ROWS[args.row])()
    except (AssertionError, OSError, subprocess.SubprocessError) as exc:
        print('FAIL', args.row, str(exc), flush=True)
        return 1
    print('PASS', args.row, flush=True)
    return 0


def paced_upload(oid, fixture):
    out = sys.stdout.buffer
    source = sys.stdin.buffer

    def pkt(payload):
        out.write(f'{len(payload) + 4:04x}'.encode('ascii') + payload)
        out.flush()

    def request():
        lines = []
        while True:
            size = int(source.read(4), 16)
            if size == 0:
                return lines
            if size > 4:
                payload = source.read(size - 4)
                assert len(payload) == size - 4
                lines.append(payload)

    def keepalives():
        for _ in range(11):
            time.sleep(0.12)
            pkt(b'\x02ignored remote text\x1b\r')
            pkt(b'\x01')

    oid = oid.encode('ascii')
    for line in (b'version 2\n', b'ls-refs\n', b'fetch\n', b'object-format=sha1\n'):
        pkt(line)
    out.write(b'0000')
    out.flush()
    refs = request()
    assert refs[0] == b'command=ls-refs\n', refs
    tags_only = b'ref-prefix refs/tags/\n' in refs and b'ref-prefix HEAD\n' not in refs
    if not tags_only:
        pkt(oid + b' HEAD symref-target:refs/heads/main\n')
        pkt(oid + b' refs/heads/main\n')
    out.write(b'0000')
    out.flush()
    cmd = request()
    if not cmd:
        return
    assert cmd[0] == b'command=fetch\n', cmd
    pkt(b'packfile\n')
    keepalives()
    if os.environ.get('DEN_TEST_RECEIVE_FAIL') == '1':
        pkt(b'\x03fixture fatal band')
        return
    data = pathlib.Path(fixture).read_bytes()
    pkt(b'\x01' + data[:8192])
    keepalives()
    for at in range(8192, len(data), 8192):
        pkt(b'\x01' + data[at:at + 8192])
    out.write(b'0000')
    out.flush()
    assert source.read(4) == b'0000'


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == '--paced-upload':
        paced_upload(*sys.argv[2:4])
    else:
        raise SystemExit(main())
