#!/usr/bin/env python3
r"""mv of a directory whose tracked files are not all there, or cannot be read, beside the pinned Git.

  missing-<name>  exit, output, the files and the index the command leaves, and the same after `add -A`

Git looks at every tracked file before the first rename, and moves nothing if one is not there. With -k it moves the
others. The raw row has a name in the index that is not UTF-8 and is not on the disk: den cannot look it up, says so in
its own words, and must have changed nothing. A dry run prints less than Git's. Root may read every file, so where
the test runs as root everything is made and run as uid 65534."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SEED = r'''"$G" init -q -b main seed; cd seed; mkdir -p k/d there; for f in a b k/f k/g k/d/h there/t; do echo $f > $f; done
"$G" add .; "$G" commit -qm one'''
RAW = r'''id=$("$G" rev-parse :a); printf '100644 %s\tk/r\377w\n' $id | "$G" update-index --index-info'''
RAW_REFUSAL = (2, b'', b'den: not yet implemented: non-UTF-8 filesystem path (wolf-lang#687/#912)\n')
# name: what is done to the files first, then the command
ROWS = {
    'file': ('rm k/g', 'mv k z'), 'force': ('rm k/g', 'mv -f k z'), 'skip': ('rm k/g', 'mv -k k z'), 'dry': ('rm k/g', 'mv -n k z'),
    'into': ('rm k/g', 'mv k there'), 'second': ('rm k/g', 'mv a k there'), 'skip-second': ('rm k/g', 'mv -k a none k there'),
    'name-first': ('rm k/g', 'mv k none there'), 'directory': ('rm -r k/d', 'mv k z'), 'skip-directory': ('rm -r k/d', 'mv -k k z'),
    'file-for-directory': ('rm -r k/d; echo x > k/d', 'mv k z'),
    'skip-file-for-directory': ('rm -r k/d; echo x > k/d', 'mv -k k z'), 'all': ('rm -r k; mkdir k', 'mv k z'),
    'unreadable': ('chmod 000 k/g', 'mv k z'), 'unreadable-file': ('chmod 000 a', 'mv a there'), 'edited': ('echo edit > k/g', 'mv k z'),
    'raw': (RAW, 'mv k z'), 'raw-beside': (RAW, 'mv a k there')}


def drop():
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--tier', default='native')
    a.add_argument('--den')
    a = a.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'mv-missing-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)
    root = os.geteuid() == 0
    if root:
        os.chown(top, 65534, 65534)

    def run(cwd, *argv, check=True, **env):
        p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, **env),
                           preexec_fn=drop if root else None)
        assert not check or p.returncode == 0, (argv, p.stderr[-400:])
        return p

    def state(tree):
        found = {}
        for path in sorted(tree.rglob('*')):
            name = path.relative_to(tree)
            if name.parts[0] != '.git':
                mode = path.stat().st_mode & 0o777
                if path.is_file() and not mode:
                    path.chmod(0o600)
                found[str(name)] = (mode, path.read_bytes() if path.is_file() else None)
                path.chmod(mode)
        return found, run(tree, git, 'ls-files', '-s').stdout

    run(top, 'sh', '-ec', SEED, G=git)
    failed = 0
    for name, (first, words) in ROWS.items():
        seen = []
        for program in (git, den):
            work = top / 'work'
            if work.exists():
                shutil.rmtree(work)
            run(top, 'cp', '-Rp', 'seed', 'work')
            run(work, 'sh', '-ec', first, G=git)
            before = state(work)
            p = run(work, program, *words.split(), check=False)
            left = state(work)
            run(work, 'chmod', '-R', 'u+rw', '.')
            again = run(work, program, 'add', '-A', check=False)
            seen.append(((p.returncode, p.stdout, p.stderr), left, (again.returncode, run(work, git, 'ls-files', '-s').stdout)))
        first, second = seen
        if name.startswith('raw'):
            good = first[0][0] == 128 and first[1] == before and second[:2] == (RAW_REFUSAL, before)
        elif name == 'dry':
            good = first[1:] == second[1:] and first[0][0] == second[0][0] and first[0][2] == second[0][2]
        else:
            good = first == second
        failed += not good
        print('PASS' if good else 'FAIL', f'missing-{name}', '' if good else [
            k for k, x, y in zip(('said', 'left', 'added'), first, second) if x != y] + [first[0], second[0], sorted(second[1][0]), second[1][1].count(b'\n')], flush=True)
    print(f'mv-missing {a.tier}: {len(ROWS) - failed} of {len(ROWS)} rows')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
