#!/usr/bin/env python3
"""Exercise check-pack wiring with deliberate stubs, not encoder/oracle evidence.

An old gate that never invokes the scale rows must fail this test. The fixture
also holds failure propagation, both tiers, fresh output directories and the
explicit unmeasured path on hosts without the scale driver's memory limit.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


def fixture(root, gate, platform, fail):
    for child in ('tools', 'bin', 'home', 'target/native', 'target/release'):
        (root / child).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(gate, root / 'tools/check-pack')
    (root / 'tools/lib-toolchain.sh').write_text('WOLF="$DEN_ROOT/bin/wolf"\n')
    interpreter = f'#!{sys.executable} -I\n'
    executable(root / 'bin/wolf', interpreter + '''import pathlib,sys
args=sys.argv[1:]
if args[0]=='build':
    out=pathlib.Path(args[args.index('-o')+1]);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text('#!/bin/sh\\nexit 0\\n');out.chmod(0o755)
elif args[0]=='conform-run':
    print('{"verdict":"exit(0)"}')
''')
    executable(root / 'bin/cc', interpreter + '''import pathlib,sys
args=sys.argv[1:]
out=pathlib.Path(args[args.index('-o')+1]);out.parent.mkdir(parents=True,exist_ok=True)
out.write_text('#!/bin/sh\\nexit 0\\n');out.chmod(0o755)
''')
    for tier in ('native', 'release'):
        executable(root / 'target' / tier / 'den', '#!/bin/sh\nexit 0\n')
    executable(root / 'bin/python3', '#!/bin/sh\nexit 0\n')
    executable(root / 'bin/uname', '#!/bin/sh\nprintf "%s\\n" "' + platform + '"\n')
    executable(root / 'tools/env', interpreter + '''import json,os,pathlib,sys
args=sys.argv[1:]
if 'tools/index-window-test.py' in args:
    den=args[args.index('--den')+1]
    tier=pathlib.Path(den).parent.name
    out=pathlib.Path(args[args.index('--out')+1])
    base=pathlib.Path(os.environ['DEN_ROOT'])
    parent=pathlib.Path(args[args.index('--parent')+1])
    assert args[:3]==['python3','-I','tools/index-window-test.py']
    assert pathlib.Path(den)==base/'target'/tier/'den' and pathlib.Path(den).is_file()
    assert args[args.index('--git')+1]==os.environ['DEN_GIT']
    assert parent==base/'target/index-window-parent' and parent.is_file()
    assert out.is_relative_to(base/'target/runs')
    with open(os.environ['WIRING_LOG'],'a') as log:
        log.write(json.dumps(dict(tier=tier,args=args,out=str(out)))+'\\n')
    out.mkdir(parents=True,exist_ok=False)
    if os.environ['WIRING_FAIL']==tier:
        sys.exit(53)
''')
    env = dict(PATH=str(root / 'bin') + os.pathsep + os.defpath, HOME=str(root / 'home'),
               SHELL='/bin/sh', LC_ALL='C', TZ='UTC', DEN_GIT='/fixture/oracle/git',
               WIRING_LOG=str(root / 'calls.jsonl'), WIRING_FAIL=fail)
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gate', type=Path, default=Path(__file__).resolve().parent / 'check-pack')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.gate = args.gate.resolve()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    rows = []
    for name, platform, fail in (
        ('both-tiers', 'Linux', ''),
        ('native-failure', 'Linux', 'native'),
        ('release-failure', 'Linux', 'release'),
        ('unmeasured', 'Darwin', ''),
    ):
        root = args.out / name
        env = fixture(root, args.gate, platform, fail)
        runs = []
        for take in range(2 if name == 'both-tiers' else 1):
            result = subprocess.run(['/bin/sh', str(root / 'tools/check-pack')], cwd=root,
                                    env=env, capture_output=True, timeout=30)
            (root / f'run-{take}.stdout').write_bytes(result.stdout)
            (root / f'run-{take}.stderr').write_bytes(result.stderr)
            runs.append(result)
        calls_path = root / 'calls.jsonl'
        calls = [json.loads(line) for line in calls_path.read_text().splitlines()] if calls_path.exists() else []
        tiers = [call['tier'] for call in calls]
        if name == 'both-tiers':
            ok = all(run.returncode == 0 for run in runs) and tiers == ['native', 'release'] * 2
            ok = ok and len({call['out'] for call in calls}) == 4
        elif fail:
            expected = ['native'] if fail == 'native' else ['native', 'release']
            ok = runs[0].returncode == 53 and tiers == expected
        else:
            text = runs[0].stdout.decode()
            ok = runs[0].returncode == 0 and not calls
            ok = ok and all(f'SKIP index-window-{tier}' in text for tier in ('native', 'release'))
            ok = ok and 'not measured' in text and 'zero skips' not in text
        row = dict(name='index-window-gate-' + name, passed=ok,
                   exits=[run.returncode for run in runs], tiers=tiers)
        rows.append(row)
        print(('PASS ' if ok else 'FAIL ') + row['name'], flush=True)
    # The gate's run directories are evidence another user uploads: every directory
    # it made under target/runs must carry the others' read and search bits, as the
    # evidence-modes leaf requires of the whole upload.
    private = []
    for name in ('both-tiers', 'native-failure', 'release-failure', 'unmeasured'):
        runs = args.out / name / 'target/runs'
        paths = [runs] + sorted(runs.rglob('*')) if runs.is_dir() else []
        for path in paths:
            mode = path.lstat().st_mode
            if path.is_dir() and not path.is_symlink() and mode & 0o005 != 0o005:
                private.append(f'{path.relative_to(args.out).as_posix()}/ mode={mode & 0o7777:04o}')
    row = dict(name='index-window-gate-readable-runs', passed=not private, private=private)
    rows.append(row)
    print(('PASS ' if not private else 'FAIL ') + row['name'], flush=True)
    for line in private:
        print('  private ' + line, flush=True)
    (args.out / 'results.json').write_text(json.dumps(rows, indent=2) + '\n')
    return int(any(not row['passed'] for row in rows))


if __name__ == '__main__':
    raise SystemExit(main())
