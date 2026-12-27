#!/usr/bin/env python3
"""One red step must not hide the others: tools/check-progress runs every step it can.

The script is copied into a scratch tree where every program it starts is a
stand-in that writes down its name. With no failure it must exit 0. Then all of
them fail at once, then all but the builds, and with --units-only each alone:
the same steps must run, the exit must be 1, and the last line must count the
failed ones. Only a program whose build failed is not run."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
NOTE = '''#!/bin/sh
{ printf '%s' "$1"; shift; for word; do case "$word" in /*|--root) ;; *) printf ' %s' "$word" ;; esac; done; echo; } > "$LOG.one"
cat "$LOG.one" >> "$LOG"
case "${BREAK:-}:$(cat "$LOG.one")" in
    all:*) exit 1 ;;
    but-builds:'wolf build '*) ;;
    but-builds:*) exit 1 ;;
    *) [ "$(cat "$LOG.one")" != "${BREAK:-}" ] ;;
esac
'''
WOLF = '''#!/bin/sh
"$DEN_ROOT/note" wolf "$@" || exit 1
if [ "$1" = conform-run ]; then echo '{"verdict": "exit(0)"}'; exit 0; fi
while [ "$1" != -o ]; do shift; done
printf '#!/bin/sh\\nexec "$DEN_ROOT/note" "run %s"\\n' "$2" > "$2"
chmod +x "$2"
'''
STEP = '''import os, sys
os.execv(os.environ['DEN_ROOT'] + '/note', ['note', os.path.basename(sys.argv[0]), *sys.argv[1:]])
'''


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def take(root, flags, broken=None):
    shutil.rmtree(root / 'target', ignore_errors=True)
    log = root / 'log'
    log.write_text('')
    env = dict(os.environ, LOG=str(log), DEN_GIT='/git')
    env.pop('BREAK', None)
    if broken:
        env['BREAK'] = broken
    r = subprocess.run(['/bin/sh', root / 'tools/check-progress', *flags], env=env, capture_output=True, text=True, timeout=120)
    return r.returncode, log.read_text().splitlines(), r.stdout + r.stderr


def main():
    script = (ROOT / 'tools/check-progress').read_text()
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        write(root / 'tools/check-progress', script)
        write(root / 'note', NOTE)
        write(root / 'wolf', WOLF)
        write(root / 'tools/env', '#!/bin/sh\nexec "$@"\n')
        write(root / 'tools/lib-toolchain.sh', 'WOLF=$DEN_ROOT/wolf\n')
        for tool in (ROOT / 'tools').glob('progress-*.py'):
            write(root / 'tools' / tool.name, STEP)
        bad = 0
        for flags in ([], ['--native'], ['--units-only']):
            code, steps, text = take(root, flags)
            assert code == 0 and len(steps) == len(set(steps)), (flags, code, steps, text[-500:])
            builds = [x for x in steps if x.startswith('wolf build ')]
            for broken in ['all', 'but-builds', *(steps if flags == ['--units-only'] else [])]:
                want = [x for x in steps if not any(
                    broken in ('all', b) and x == 'run ' + b.split(' -o ')[1] for b in builds)]
                red = {'all': len(want), 'but-builds': len(want) - len(builds)}.get(broken, 1)
                code, ran, text = take(root, flags, broken)
                last = (text.strip().splitlines() or [''])[-1]
                if code != 1 or ran != want or not last.startswith(f'FAIL check-progress: {red} of {len(want)} steps: '):
                    bad += 1
                    print('FAIL', ' '.join(['progress-every-step', *flags]), f'{broken!r}: exit {code}, ran {len(ran)} of {len(want)}, last line {last[:80]!r}')
            print(f"{' '.join(['progress-every-step', *flags])}: {len(steps)} steps")
    if bad:
        raise SystemExit(1)
    print('PASS progress-every-step')


if __name__ == '__main__':
    main()
