#!/usr/bin/env python3
"""Exercise den's real renderer under a deterministic test-only clock."""
from pathlib import Path
import argparse
import runpy
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def stage(target):
    shutil.copytree(ROOT / 'src', target / 'src')
    renderer = target / 'src/progress/progress.lu'
    text = renderer.read_text()
    start = text.index('fn render_operation_progress(')
    end = text.index('pub fn begin(', start)
    clock = 'let now = time.monotonic_ns()'
    assert text[start:end].count(clock) == 1, 'the renderer clock changed'
    # Pipe mode has no active width. The probe sets that register before each
    # event. Only the clock read changes; keep the real cap, formatter and sink.
    renderer.write_text(text[:start] + text[start:end].replace(clock, 'let now = state[6]') + text[end:])


def check(exe, name):
    child = subprocess.run([exe, name], capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
    assert (child.returncode, child.stdout) == (0, b''), child
    if name == 'events':
        parse = runpy.run_path(str(ROOT / 'tools/progress-test.py'))['phase_times']
        rows, _ = parse([(0, line) for line in child.stderr.splitlines()], 0)
        assert rows[-1][1:] == (7, 128, 128), rows
    else:
        writing = b'den: | Writing objects 3072/3072 (100%)\n'
        verified = b'den: / Verifying objects 3072/3072 (100%)\n'
        expected = writing if name == 'short' else writing + verified
        assert child.stderr == expected, (name, child.stderr, expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', type=Path, required=True)
    parser.add_argument('--tier', choices=['native', 'release'], required=True)
    args = parser.parse_args()
    exe = ROOT / 'target' / args.tier / 'repack-progress'
    exe.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as d:
        stage(Path(d))
        flags = ['--release'] if args.tier == 'release' else []
        subprocess.run([args.wolf.resolve(), 'build', *flags, '--deny-warnings', 'src/repack_progress_test.lu',
                        '-o', exe], cwd=d, check=True)
    failed = False
    for name in ('short', 'long', 'events'):
        label = 'progress-repack-' + name
        try:
            check(exe, name)
        except (AssertionError, OSError, subprocess.SubprocessError) as exc:
            print('FAIL', label, exc, flush=True)
            failed = True
        else:
            print('PASS', label, flush=True)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
