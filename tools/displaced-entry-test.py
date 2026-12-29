#!/usr/bin/env python3
r"""A path that takes the place of a tracked one, beside the pinned Git: a directory where the index has a file, or the reverse.

  displaced-<name>  the command's exit and output, the files and the index it leaves, then `commit`:
                    its exit, the tree it wrote and what `git fsck` says of the repository

An index with both `w` and `w/new` is no tree: commit fails until one is removed. The raw rows
have a second repository, whose index also names `v/r\377w`, which is not UTF-8. KNOWN names the
commands den refuses where Git completes them; each must have changed nothing."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SEED = r'''"$G" init -q -b main inner; echo x > inner/x; "$G" -C inner add x; "$G" -C inner commit -qm x
"$G" init -q -b main seed; cd seed; "$G" -c protocol.file.allow=always submodule add -q "$PWD/../inner" sub
mkdir -p deep/in k v x; for f in a b deep/in/f gone k/f k/g v/f v/g w x/y z; do echo $f > $f; done
"$G" add .; "$G" commit -qm one
"$G" rm -rq x; echo x > x; "$G" rm -q z; mkdir z; echo q > z/q; "$G" add .; "$G" commit -qm two
rm gone w; mkdir w; echo new > w/new; echo more > w/more; rm -r v deep; echo new > v; echo new > deep'''
# The disk may not take such a name, so only the index and the commit hold it.
RAW = r'''cd raw; id=$("$G" rev-parse :a); printf '100644 %s\tv/r\377w\n' $id | "$G" update-index --index-info; "$G" commit -qm raw'''
ROWS = {
    'raw-add-above': 'add v', 'raw-add-all': 'add -A', 'raw-mv-above': 'mv -f a v', 'raw-add-below': 'add w/new', 'raw-mv-submodule': 'mv a sub',
    'add-below': 'add w/new', 'add-two-below': 'add w/new w/more', 'add-directory': 'add w', 'add-slash': 'add w/', 'add-all': 'add -A',
    'add-force': 'add -f w/new', 'add-intent': 'add -N w/new', 'add-above': 'add v', 'add-above-deep': 'add deep', 'add-dry': 'add -n w/new',
    'mv-file-into': 'mv a w', 'mv-directory-into': 'mv k w', 'mv-directory-onto': 'mv k gone', 'mv-directory-onto-slash': 'mv k gone/',
    'mv-file-onto': 'mv -f a gone', 'mv-two-into': 'mv a k w', 'mv-above': 'mv -f a v', 'mv-above-deep': 'mv -f a deep',
    'mv-submodule': 'mv a sub', 'mv-submodule-two': 'mv a k sub', 'mv-skip': 'mv -k a none w', 'mv-dry': 'mv -n a w', 'commit-all': 'commit -qam x',
    'checkout-below': 'checkout HEAD~ -- x/y', 'checkout-above': 'checkout HEAD~ -- z', 'restore-below': 'restore --source=HEAD~ --staged x/y'}
KNOWN = {'checkout-below': (128, "fatal: cannot write 'x/y': 'x' is a file, not a directory"),
         'checkout-above': (128, "fatal: cannot overwrite directory 'z': it holds 'z/q'"), 'restore-below': (128, 'fatal: io')}
# Git also prints what it checks of each rename.
OUTPUT_DIFFERS = {'mv-dry'}


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--tier', default='native')
    a.add_argument('--den')
    a = a.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'displaced-entry-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)

    def run(cwd, *argv, check=True, **env):
        p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, **env))
        assert not check or p.returncode == 0, (argv, p.stderr[-400:])
        return p

    def state(tree):
        h = hashlib.sha256()
        for path in sorted(tree.rglob('*')):
            name = path.relative_to(tree)
            if name.parts[0] != '.git':
                h.update(repr((str(name), path.is_dir(), path.read_bytes() if path.is_file() else b'')).encode())
        return h.hexdigest(), run(tree, git, 'ls-files', '-s').stdout

    run(top, 'sh', '-ec', SEED, G=git)
    run(top, 'cp', '-Rp', 'seed', 'raw')
    run(top, 'sh', '-ec', RAW, G=git)
    before, failed = state(top / 'seed'), 0
    for name, words in ROWS.items():
        seen = []
        for program in (git, den):
            work = top / 'work'
            if work.exists():
                shutil.rmtree(work)
            run(top, 'cp', '-Rp', 'raw' if name.startswith('raw-') else 'seed', 'work')
            p = run(work, program, *words.split(), check=False)
            left = state(work)
            said = (p.returncode, p.stdout, p.stderr)
            c = run(work, program, 'commit', '-qm', 'three', check=False)
            seen.append((said, left, (c.returncode, run(work, git, 'rev-parse', 'HEAD^{tree}').stdout, run(work, git, 'fsck', check=False).returncode)))
        first, second = seen
        if name in KNOWN:
            code, text = KNOWN[name]
            good = first[0][0] == 0 and second[0] == (code, b'', (text + '\n').encode()) and second[1] == before
        else:
            good = first[1:] == second[1:] and (first[0] == second[0] or name in OUTPUT_DIFFERS and first[0][0] == second[0][0])
        failed += not good
        print('PASS' if good else 'FAIL', f'displaced-{name}', '' if good else [k for k, x, y in zip(('said', 'left', 'commit'), first, second) if x != y] + [
            first[0], second[0], [x.split(b'\t')[1].decode(errors='backslashreplace') for x in second[1][1].splitlines()], second[2]], flush=True)
    print(f'displaced-entry {a.tier}: {len(ROWS) - failed} of {len(ROWS)} rows')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
