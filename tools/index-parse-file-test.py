#!/usr/bin/env python3
"""An index read a window at a time is the index read whole: the same entries, or the same refusal.

Indexes the pinned Git wrote, in versions 2, 3 and 4, each larger than several windows, with names of every length
from one byte past the length an entry can tell (4,095), are parsed both ways: as they are, cut at many places and with
bytes changed at many places, those by a window's end among them. index-client's parse-file compares the two answers.
"""
import argparse
import os
from pathlib import Path
import random
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WINDOW = 65536


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--tier', default='native')
    a = args.parse_args()
    git = os.environ['DEN_GIT']
    git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
    client = ROOT / 'target' / a.tier / 'index-client'
    pick, bad = random.Random(4095), 0
    with tempfile.TemporaryDirectory(prefix='parse-file-', dir=ROOT / 'target') as temp:
        work = Path(temp)
        repo = work / 'repo'
        repo.mkdir()

        def g(*words, data=None):
            return subprocess.run(git_argv(git, *words), cwd=repo, input=data, capture_output=True, timeout=60, check=True).stdout

        g('init', '-q', '-b', 'main')
        blob = g('hash-object', '-w', '--stdin', data=b'one\n').decode().strip()
        for shape in ('short', 'long'):
            sizes = [pick.randrange(1, 60) for _ in range(4000)] if shape == 'short' else \
                    [pick.choice([20, 700, 4085, 4094, 4095, 4096, 4097, 9000]) for _ in range(90)] + [70000]
            names = sorted({'d%d/%s%05d' % (n % 40, 'x' * size, n) for n, size in enumerate(sizes)})
            lines = ''.join(f'100644 {blob} 0\t{name}\n' for name in names).encode()
            for version in (2, 3, 4):
                (repo / '.git/index').unlink(missing_ok=True)
                g('update-index', f'--index-version={version}', '--index-info', data=lines)
                if version == 3:
                    g('update-index', '--skip-worktree', names[len(names) // 2])
                g('write-tree')
                whole = (repo / '.git/index').read_bytes()
                assert len(whole) > 2 * WINDOW and int.from_bytes(whole[4:8], 'big') == version, (shape, version, len(whole))
                near = [k * WINDOW + d for k in range(1, len(whole) // WINDOW + 1) for d in (-1, 0, 1)]
                cuts = [c for c in [0, 11, 12, 31, 32, 80, len(whole) - 1, len(whole) - 21, *near, *(pick.randrange(len(whole)) for _ in range(40))] if c < len(whole)]
                files = [whole] + [whole[:c] for c in cuts]
                for at in [8, 11, *near, *(pick.randrange(len(whole)) for _ in range(120))]:
                    if at < len(whole):
                        files.append(whole[:at] + bytes([whole[at] ^ pick.choice([1, 16, 128, 255])]) + whole[at + 1:])
                files.append(whole + b'\0' * 70000)
                paths = []
                for n, data in enumerate(files):
                    paths.append(work / f'index-{n}')
                    paths[-1].write_bytes(data)
                got = subprocess.run([client, 'parse-file', *paths], capture_output=True, text=True, timeout=300)
                rows = got.stdout.splitlines()
                same = sum(row.startswith('same ') for row in rows)
                sound = bool(rows) and len(rows[0].split()[1]) == 40
                refused = sum(len(row.split()[1]) != 40 for row in rows)
                ok = got.returncode == 0 and same == len(files) == len(rows) and sound and refused > 40
                print(f'{"PASS" if ok else "FAIL"} parse-file-{shape}-v{version} bytes={len(whole)} files={len(files)} same={same} refused={refused}'
                      + ('' if ok else f' exit={got.returncode} {got.stderr[-300:]!r} {[r for r in rows if not r.startswith("same")][:3]}'), flush=True)
                bad += not ok
                for path in paths:
                    path.unlink()
    return int(bad > 0)


if __name__ == '__main__':
    raise SystemExit(main())
