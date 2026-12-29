#!/usr/bin/env python3
"""A path that ends in a slash names a directory: every worktree command, beside the pinned Git.

  slash-<command>   the command given each operand below, most with a slash at the end
  slash-k-<command> the same from inside a directory
  slash-swap-*      the same where the index and the disk disagree on what is a directory

The operands are a tracked file with an unstaged edit, a tracked and an untracked
directory, symbolic links, an untracked and an ignored file, a submodule, an
embedded repository, a name that is not there, a tracked file replaced by a
directory, a tracked directory replaced by a file, and the other spellings of a
slash at the end (`d//`, `./d/`, `d/.`, `d/x/..`).

A case passes when den gives Git's exit, stdout and stderr and leaves Git's files
and index. KNOWN names each remaining difference with den's own answer: such a case
must give that answer and, where den refuses, must have changed nothing."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SEED = r'''"$G" init -q -b main inner; echo x > inner/x; "$G" -C inner add x; "$G" -C inner commit -qm x
"$G" init -q -b main seed; cd seed
"$G" config advice.addEmbeddedRepo false; "$G" config advice.submodulesNotUpdated false
"$G" -c protocol.file.allow=always submodule add -q "$PWD/../inner" sub
for i in 1 2; do
    mkdir -p k $DIRS; for f in a d gone k/f $MORE; do echo "$f $i" > $f; done
    rm -f l lt; if [ $i = 1 ]; then ln -s a l; ln -s a lt; else ln -s k l; ln -s d lt; fi
    "$G" add .; "$G" commit -qm $i
done
for f in a d k/f; do echo edit > $f; done
echo new > u; mkdir uk ed ig; echo new > uk/f; ln -s k ul; ln -s nowhere lx; echo no > ig/f; echo no > igf
mkdir -p .git/info; printf 'ig/\nigf\n' > .git/info/exclude
rm gone; cp -R ../inner er'''
OPERANDS = ['d/', 'd//', './d/', 'd/.', 'k/../d/', 'd/x/..', 'd', 'k/', 'k//', 'k/.', 'k', 'l/', 'lt/', 'u/', 'uk/', 'ul/', 'lx/',
            'er/', 'ed/', 'ig/', 'igf/', 'sub/', 'sub', 'none/', 'gone/']
COMMANDS = ['checkout -- P', 'checkout -- a P', 'checkout HEAD~ -- P', 'restore P', 'restore --staged P', 'restore --source=HEAD~ -S -W P',
            'rm P', 'rm -r P', 'rm -rf P', 'rm -rf a P', 'rm -r --cached P', 'rm -rf --ignore-unmatch P',
            'add P', 'add a P', 'add -u P', 'add -A P', 'add -f P', 'add P none',
            'mv a P', 'mv -f a P', 'mv -k -f a P', 'mv k P', 'mv l P', 'mv -f lt P', 'mv -f a k/f P', 'mv u P', 'mv P e', 'mv P uk',
            'status --porcelain -- P', 'status --porcelain -uall -- P', 'status --porcelain --ignored -- P', 'status -- P',
            'diff -- P', 'diff --quiet -- P', 'diff --name-status HEAD~ -- P', 'diff --cached --name-status HEAD~ -- P',
            'diff --name-status HEAD~ HEAD -- P', 'diff --name-only -- :(top)P', 'diff --name-only -- . :!P', 'diff --name-only -- :(icase)P', 'ls-files -- P', 'ls-files -s -- P']
# A tracked file `w` that is now a directory and a tracked directory `v` that is now a file.
SWAP = 'rm w; mkdir w; echo new > w/new; rm -r v; echo new > v'
SWAP_OPERANDS = ['w/', 'v/', 'w', 'v']
SWAP_COMMANDS = ['checkout -- w/ P', 'rm -r --cached P', 'add -n P', 'add d/ P', 'add -u P', 'mv P e', 'mv P uk', 'mv -f a P', 'mv -k P uk', 'ls-files -- P']
READS = ('status', 'diff', 'ls-files')
BELOW = ['../d/', 'f/', '../k/', './', '.', '../sub/', '../none/', 'none/', '../l/', '../none']
BELOW_COMMANDS = ['checkout -- P', 'restore --staged P', 'rm -rf P', 'rm P', 'add P', 'mv -f f P', 'status --porcelain -- P', 'diff --name-only -- P']
# (case, den's exit, den's words), as patterns: what den answers where it is not yet
# Git, with a slash or without one.
KNOWN = [
    # Not implemented, by name: files of a submodule, moving one, `..` for ls-files.
    (r'(k-)?(checkout|restore) .*sub/?', 2, 'den: not yet implemented: submodule restore'),
    (r'mv sub/? (e|uk)', 2, 'den: not yet implemented: submodule move'),
    (r'ls-files .*/\.\./?.*', 2, r'den: not yet implemented: ls-files path \S+ .*'),
    (r'ls-files (-s )?-- k/\.', 0, ''),
    # add stages nothing where Git stages the paths that are not ignored; and Git
    # says "error:" for an untracked directory given to add -u.
    (r'add a ig/', 1, 'The following paths are ignored by one of your .gitignore files:\nig\n.*'),
    (r'(swap-)?add -u (uk|er|ed|ig|w)/', 128, r"fatal: pathspec '\w+/' did not match any files"),
    # Moving onto a name that is another kind in the index leaves both entries.
    (r'(k-)?mv (-k )?(-f )?(a|k|l|lt|f|a k/f) (\.\./)?sub/?|mv k gone/|swap-mv -f a (w/|w|v)', 0, ''),
    # Git takes the words after `:(top)` as they are: `k//` is no directory's name.
    (r'diff --name-only -- :\(top\)k/[/.]', 0, 'k/f'),
    # A refusal in other words.
    (r'mv k (d/\.|d/x/\.\.|l/|ul/)', 128, r'fatal: destination already exists, source=k, destination=\w+'),
    (r'mv l l/', 128, 'fatal: can not move directory into itself, source=l, destination=l'),
    (r'mv l ul/', 128, 'fatal: destination exists, source=l, destination=ul'),
    (r'mv d/x/\.\. uk', 128, 'fatal: bad source, source=d/, destination=uk/'),
    (r'mv k/\. uk', 128, 'fatal: source directory is empty, source=k/, destination=uk/'),
    # Git moves the file onto itself through the link and names l/f in the index.
    (r'k-mv -f f \.\./l/', 128, 'fatal: destination is beyond a symbolic link, source=k/f, destination=l/f'),
    # Git keeps the directory it was started in.
    (r'k-rm -rf (\.\./k/|\./|\.)', 0, "rm 'k/f'"),
    # Git's untracked walk warns of `f/` and `none/` below the top.
    (r'k-add (f|none)/', 128, r"fatal: pathspec '\w+/' did not match any files"),
    (r'k-status --porcelain -- (f|none)/', 0, ''),
    # add where the index and the disk disagree on what is a directory.
    (r'swap-add -n v/?', 128, 'fatal: io'),
    (r'swap-add -n w', 0, "add 'w'\nadd 'w/new'"),
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--tier', default='native')
    a.add_argument('--den')
    a.add_argument('--show', action='store_true')
    a = a.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'trailing-slash-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)

    def run(cwd, *argv, check=True, **env):
        p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, **env))
        assert not check or p.returncode == 0, (argv, p.stderr[-400:])
        return p

    run(top, 'sh', '-ec', SEED, G=git, DIRS='', MORE='')
    run(top, 'mkdir', 'swap')
    run(top / 'swap', 'sh', '-ec', SEED + '; ' + SWAP, G=git, DIRS='v', MORE='w v/f')

    def files(tree):
        h = hashlib.sha256()
        for path in sorted(tree.rglob('*')):
            name = path.relative_to(tree)
            if name.parts[0] != '.git':
                kind = os.readlink(path).encode() if path.is_symlink() else path.read_bytes() if path.is_file() else b''
                h.update(repr((str(name), path.is_symlink(), path.is_dir(), kind)).encode())
        return h.hexdigest()

    failed = rows = 0
    used = set()
    for prefix, seed, where, commands, operands in (
            ('', top / 'seed', '.', COMMANDS, OPERANDS), ('k-', top / 'seed', 'k', BELOW_COMMANDS, BELOW),
            ('swap-', top / 'swap/seed', '.', SWAP_COMMANDS, SWAP_OPERANDS)):
        untouched = files(seed), run(seed, git, 'ls-files', '-s').stdout

        def answer(program, words):
            if words[0] in READS:
                p = run(seed / where, program, *words, check=False)
                return (p.returncode, p.stdout, p.stderr) + untouched
            copy = top / 'copy'
            if copy.exists():
                shutil.rmtree(copy)
            run(top, 'cp', '-Rp', str(seed), 'copy')
            p = run(copy / where, program, *words, check=False)
            assert not (copy / '.git/index.lock').exists(), (program, words)
            return p.returncode, p.stdout, p.stderr, files(copy), run(copy, git, 'ls-files', '-s').stdout

        for command in commands:
            wrong = []
            for operand in operands:
                words = [word[:-1] + operand if word.endswith('P') else word for word in command.split()]
                name = prefix + ' '.join(words)
                first, second = answer(git, words), answer(den, words)
                ok = first == second
                known = [i for i, (case, _, _) in enumerate(KNOWN) if re.fullmatch(case, name)]
                if known:
                    _, code, said = KNOWN[known[0]]
                    used.add(known[0])
                    ok = not ok and second[0] == code and re.fullmatch(said, (second[1] + second[2]).decode().strip(), re.S) and (
                        not code or second[3:] == untouched)
                if not ok:
                    wrong.append(operand)
                    if a.show:
                        what = [k for k, x, y in zip(('exit', 'stdout', 'stderr', 'files', 'index'), first, second) if x != y]
                        print('  ', name, what, first[:3], second[:3], flush=True)
            rows += 1
            failed += bool(wrong)
            label = '-'.join(re.findall(r'[\w~]+', command.replace('P', '')))
            print('PASS' if not wrong else 'FAIL', f'slash-{prefix}{label}', f'{len(operands)} cases',
                  f'differ: {wrong}' if wrong else '', flush=True)
        assert files(seed) == untouched[0], 'a row changed the shared files'
    unused = [case for i, (case, _, _) in enumerate(KNOWN) if i not in used]
    if unused:
        print('FAIL no longer different:', unused)
    print(f'trailing-slash {a.tier}: {rows - failed} of {rows} rows')
    raise SystemExit(bool(failed or unused))


if __name__ == '__main__':
    main()
