"""Check when status releases scratch, independently of Linux's page layout.

In a throwaway build, give the command a counted owner and reserve a large
buffer inside each of four calls. Count it while live, then check it is gone
before the next call (or the write). The tiny fixture keeps ordinary work well
below one buffer. Neither this copy nor its buffers enter any speed or fault row.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SIZE = 2 * 1024 * 1024
CALLS = [('scan', 'head_flat', 'tree'), ('scan', 'status_rows', 'rows'),
         ('commands', 'refresh_status', 'refresh'), ('status', 'render_status', 'render')]


def mark(dest):
    src = dest / 'src'
    shutil.copytree(ROOT / 'src', src)
    path = src / 'den.lu'
    text = path.read_text()
    call = '\n                return worktree.run_observed(args, mut observer)\n'
    if text.count(call) != 1:
        raise ValueError('worktree dispatch')
    path.write_text(text.replace(call, '\n                region counting {' + call + '                }\n'))
    for file, func, label in CALLS:
        path = src / 'worktree' / (file + '.lu')
        text = path.read_text()
        # Instrument the callee, not the region declaration. Missing regions
        # therefore produce measurements, not a failed source substitution.
        start = list(re.finditer(r'(?m)^(?:pub )?fn ' + func + r'\([^{}]*?\) -> [^{}]*?\{', text))
        if len(start) != 1:
            raise ValueError(func)
        pos = start[0].end()
        path.write_text(text[:pos] + '''
    let probe_before = live_region_bytes()
    var probe_buffer = List[byte]()
    (mut probe_buffer).reserve(%d)
    (mut probe_buffer).push(42 as byte)
    let probe_during = live_region_bytes()
    let probe_size = probe_buffer.len
    eprint("SCRATCH %s {probe_before} {probe_during} {probe_size}")''' % (SIZE, label) + text[pos:])
    path = src / 'worktree/commands.lu'
    text = path.read_text()
    write = '    var output = fs.stdout()'
    if text.count(write) != 1:
        raise ValueError('status write')
    path.write_text(text.replace(write, '    let probe_end = live_region_bytes()\n'
                                 '    eprint("SCRATCH write {probe_end}")\n' + write))


def retained(lines):
    if len(lines) != len(CALLS) + 1:
        raise ValueError(lines)
    before = []
    for line, (_, _, phase) in zip(lines, CALLS):
        match = re.fullmatch('SCRATCH ' + phase + r' (\d+) (\d+) 1', line)
        if not match:
            raise ValueError(line)
        low, high = map(int, match.groups())
        if high - low < SIZE:
            raise ValueError('unobserved reservation: ' + line)
        before.append(low)
    end = re.fullmatch(r'SCRATCH write (\d+)', lines[-1])
    if not end:
        raise ValueError(lines[-1])
    before.append(int(end[1]))
    return [phase for (_, _, phase), low, after in zip(CALLS, before, before[1:])
            if after - low >= SIZE // 2]


def selftest():
    for mask in range(16):
        lines, expected, low = [], [], 65536
        for i, (_, _, phase) in enumerate(CALLS):
            lines.append(f'SCRATCH {phase} {low} {low + SIZE} 1')
            if mask & (1 << i):
                expected.append(phase)
                low += SIZE
        lines.append(f'SCRATCH write {low}')
        if retained(lines) != expected:
            raise AssertionError(lines)
    for bad in [lines[:-1], lines[1:], lines[::-1], ['SCRATCH tree 0 0 1', *lines[1:]]]:
        try:
            retained(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True)
    args = parser.parse_args()
    selftest()
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as directory:
        dest = Path(directory)
        mark(dest)
        den = dest / 'marked-den'
        subprocess.run([args.wolf, 'build', '--deny-warnings', 'src/den.lu', '-o', den], cwd=dest, check=True)
        repo = dest / 'case'
        repo.mkdir()
        env = dict(os.environ, GIT_OPTIONAL_LOCKS='1')

        def run(tool, *words):
            return subprocess.run([tool, *words], cwd=repo, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, check=True, timeout=90)

        git = env['DEN_GIT']
        run(git, 'init', '-q')
        (repo / 'tracked').write_bytes(b'before\n')
        run(git, 'add', 'tracked')
        run(git, 'commit', '-qm', 'initial')
        (repo / 'tracked').write_bytes(b'after\n')
        (repo / 'untracked').write_bytes(b'new\n')
        index = repo / '.git/index'
        warm = index.read_bytes()
        reference = run(git, 'status', '--porcelain')
        index.write_bytes(warm)
        actual = run(den, 'status', '--porcelain')
        if reference.stderr or actual.stdout != reference.stdout or actual.stdout != b' M tracked\n?? untracked\n':
            raise SystemExit('FAIL status-phase-output')
        lines = actual.stderr.decode().splitlines()
        print('\n'.join(lines), flush=True)
        bad = retained(lines)
        if bad:
            raise SystemExit('FAIL status-phase-retention ' + ','.join(bad))
        print('PASS status-phase-retention tree,rows,refresh,render', flush=True)


if __name__ == '__main__':
    main()
