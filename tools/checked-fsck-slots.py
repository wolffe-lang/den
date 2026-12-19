"""Require the checked machine to run both groups, not just typecheck them."""
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ('parser', 'vc14 graph parser: six bounded corruption groups; zero skips\n'),
    ('slots', 'PASS fsck-member-slots collision, growth, placeholder and duplicate\n'),
]


def check(row, output):
    return (row['verdict'] == 'exit(0)' and row['phase_reached'] == 'run' and
            row['stdout_inline'] == output and not row['diagnostics'] and not row['warnings'])


def main(wolf):
    failed = 0
    for mode, expected in CASES:
        argv = ['housekeeping-test', '--' + mode + '-only']
        args = ['--argv-hex=' + a.encode().hex() for a in argv]
        p = subprocess.run([wolf, 'conform-run', 'src/housekeeping_test.lu', '--checked', '--json', *args],
                           cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
        (ROOT / 'target' / f'housekeeping-{mode}-checked.json').write_bytes(p.stdout)
        rows = [json.loads(line) for line in p.stdout.splitlines() if line.startswith(b'{')]
        ok = p.returncode == 0 and len(rows) == 1 and check(rows[0], expected)
        if not ok:
            print(p.stderr.decode(errors='replace'), end='')
            print(p.stdout.decode(errors='replace'), end='')
            failed += 1
        print('PASS' if ok else 'FAIL', 'fsck-checked-' + mode, flush=True)
    print(f'fsck-checked: 2 rows, {failed} failures; zero skips', flush=True)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
