#!/usr/bin/env python3
"""A restore or checkout that cannot be finished changes nothing (den#510).

  refuse-<name>  den refuses: exit 128, the one line it says, and every file, directory and index entry as before
  done-<name>    den completes: exit, output, files and index as the pinned Git's

In the older commit `z` and `both` are files; now they are directories with tracked files in them. `x` was a
directory and is a file. Each command names one path, or two of which only the later one is refused, and runs on a
clean tree and on one with unstaged edits. Git completes every one of these commands. With an untracked or ignored
file in the way it deletes that file without a word; den refuses and names it, on purpose
(tests/review/refuse-first.json, whose rows are held on both sides)."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SEED = r'''"$G" init -q -b main seed; cd seed; mkdir x; echo y > x/y; for f in a b both z zz; do echo "$f 1" > $f; done
echo '*.o' > .gitignore; "$G" add .; "$G" commit -qm one
"$G" rm -rq x both z; echo x > x; mkdir -p both z/deep; echo p > both/p; echo q > z/q; echo r > z/deep/r; echo a2 > a; echo zz2 > zz
"$G" add .; "$G" commit -qm two'''
EDIT = 'for f in a b both/p z/q z/deep/r zz x; do echo edit > $f; done'
WAY = {'untracked': 'echo mine > z/u', 'below': 'echo mine > z/deep/u', 'ignored': 'echo mine > z/n.o', 'empty': 'mkdir z/hollow'}
HELD = {'untracked': 'z/u', 'below': 'z/deep/u', 'ignored': 'z/n.o', 'empty': 'z/hollow'}
RESTORE = {'tree': 'restore --source=HEAD~', 'both': 'restore --source=HEAD~ -SW'}
IN_WAY = "fatal: cannot overwrite directory 'z': it holds '%s'"
REVIEW = json.loads((ROOT / 'tests/review/refuse-first.json').read_text())['rows']
FILE = "fatal: cannot write 'x/y': 'x' is a file, not a directory"
CHECKOUT = "fatal: cannot overwrite directory 'z': it holds 'z/deep/r'"


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--tier', default='native')
    a.add_argument('--den')
    a = a.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'refuse-first-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)

    def run(cwd, *argv, check=True, **env):
        p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, **env))
        assert not check or p.returncode == 0, (argv, p.stderr[-400:])
        return p

    def state(tree):
        found = {}
        for path in sorted(tree.rglob('*')):
            name = path.relative_to(tree)
            if name.parts[0] != '.git':
                found[str(name)] = path.read_bytes() if path.is_file() else 'directory'
        assert not (tree / '.git/index.lock').exists()
        return found, run(tree, git, 'ls-files', '-s').stdout

    run(top, 'sh', '-ec', SEED, G=git)
    refused, done = {}, {}
    for form, words in RESTORE.items():
        for way in WAY:
            refused[f'{form}-{way}'] = (way, f'{words} z', IN_WAY % HELD[way])
        refused[f'{form}-second'] = ('untracked', f'{words} a z', IN_WAY % 'z/u')
        refused[f'{form}-between'] = ('untracked', f'{words} a both z zz', IN_WAY % 'z/u')
        refused[f'{form}-file'] = (None, f'{words} x/y', FILE)
        refused[f'{form}-file-second'] = (None, f'{words} a both x/y', FILE)
        done[f'{form}-directory'] = (None, f'{words} z')
        done[f'{form}-two'] = (None, f'{words} a z both')
        done[f'{form}-beside'] = ('untracked', f'{words} a both')
    refused['checkout'] = (None, 'checkout HEAD~ -- z', CHECKOUT)
    refused['checkout-second'] = (None, 'checkout HEAD~ -- a z', CHECKOUT)
    refused['checkout-untracked'] = ('untracked', 'checkout HEAD~ -- a z zz', CHECKOUT)
    refused['checkout-file'] = (None, 'checkout HEAD~ -- a x/y', FILE)
    done['checkout-files'] = ('untracked', 'checkout HEAD~ -- a zz')
    done['index'] = ('untracked', 'restore a zz z')
    failed = 0
    assert set(REVIEW) == set(WAY)

    def reviewed(way, words, edited, wrong):
        work = top / 'git'
        if work.exists():
            shutil.rmtree(work)
        run(top, 'cp', '-Rp', 'seed', 'git')
        run(work, 'sh', '-ec', (EDIT if edited else ':') + '; ' + WAY[way])
        p = run(work, git, *words.split(), check=False)
        row = REVIEW[way]
        if (p.returncode, p.stdout + p.stderr, (work / HELD[way]).exists()) != (row['git']['status'], b'', row['git']['file'] == 'kept'):
            wrong.append(f'Git no longer as reviewed: exit {p.returncode} {p.stderr!r}')
        if row['den'] != {'status': 128, 'stderr': IN_WAY % HELD[way] + '\n', 'file': 'kept'}:
            wrong.append('the review does not say what this row holds den to')

    for kind, rows in (('refuse', refused), ('done', done)):
        for name, (way, words, *said) in rows.items():
            wrong = []
            for edited in (False, True):
                seen = []
                if way in REVIEW and name.split('-', 1)[-1] == way:
                    reviewed(way, words, edited, wrong)
                for program in (git, den) if kind == 'done' else (den,):
                    work = top / 'work'
                    if work.exists():
                        shutil.rmtree(work)
                    run(top, 'cp', '-Rp', 'seed', 'work')
                    run(work, 'sh', '-ec', (EDIT if edited else ':') + '; ' + WAY.get(way, ':'))
                    before = state(work)
                    p = run(work, program, *words.split(), check=False)
                    after = state(work)
                    seen.append((p.returncode, p.stdout, p.stderr, after))
                if kind == 'done':
                    good = seen[0] == seen[1] and seen[0][0] == 0
                else:
                    good = seen[0] == (128, b'', (said[0] + '\n').encode(), before)
                if not good:
                    last = seen[-1]
                    lost = sorted(k for k in before[0] if last[3][0].get(k) != before[0][k])
                    wrong.append(f"{'edited' if edited else 'clean'}: exit {last[0]} {last[2]!r} changed {lost} index {last[3][1] != before[1]}")
            failed += bool(wrong)
            print('PASS' if not wrong else 'FAIL', f'{kind}-{name}', '; '.join(wrong), flush=True)
    rows = len(refused) + len(done)
    print(f'refuse-first {a.tier}: {rows - failed} of {rows} rows')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
