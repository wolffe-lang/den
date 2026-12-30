#!/usr/bin/env python3
"""An edit that no stat data shows is still seen after a command that writes the index, beside the pinned Git (den#556).

A file changed in the second in which the index was written, at the same size, looks unchanged; who reads that index knows
it by its time. A command that writes the index again gives it a later time. Here `b` is edited like that, by times set by
hand, then one command works on another file, or on none. Each row then asks three things of three copies, in both tools:

  what `git status` lists, and what is on the disk
  whether `commit -a` holds the edit
  whether a checkout of a branch with another `b` leaves the edit alone

  young-edit-<command>    the edit is there
  young-same-<command>    `b` is as young, and not edited: nothing is listed, and the index holds its size, as Git's does
  young-big, young-link   a file read in several parts and changed in the last; a symbolic link as young, and not changed
  young-mv-<edit>-<age>   an edited file is moved: its entry keeps the size it had, unless nothing else would show the edit
  young-read-<command>    a marked copy names each file it reads, each time: with old times only those the command is about; with `b` as
                          young as the index, `b` too"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OLD, YOUNG = 1600000000, 1600000100
# Two commits on main, the second in c alone; `ahead` is one more in c, `elsewhere` one in b, `side` one in a file of its own.
SEED = r'''set -e
new() { "$G" init -q -b main "$1"; "$G" -C "$1" config maintenance.auto false; "$G" -C "$1" config gc.auto 0; }
new part; cd part; echo part > part; "$G" add .; "$G" commit -qm part; cd ..
new seed; cd seed; for f in a b c; do echo "$f$f$f$f" > $f; done; "$G" add .; "$G" commit -qm one
echo cc2 > c; "$G" commit -qam two
"$G" checkout -qb ahead; echo cc3 > c; "$G" commit -qam three
"$G" checkout -qb elsewhere main; echo other > b; "$G" commit -qam four
"$G" checkout -qb side main; echo s > s; "$G" add s; "$G" commit -qm five
"$G" checkout -qb linked main; "$G" submodule --quiet add ../part sub; "$G" commit -qm six; "$G" checkout -q main; rm -rf sub .git/modules
cd ..; "$G" clone -q -c maintenance.auto=false seed far; cd far; "$G" checkout -qB main origin/ahead; cd ..'''
CHANGE = 'echo cx9 > c; '
# A submodule is cloned from a path here, which Git allows only when told.
ALLOW = {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'protocol.file.allow', 'GIT_CONFIG_VALUE_0': 'always'}
COMMANDS = {
    'rm': ('', 'rm -q c'), 'rm-cached': ('', 'rm -q --cached c'), 'mv': ('', 'mv c d'), 'mv-self': ('', 'mv b d'), 'add': (CHANGE, 'add c'), 'add-all': (CHANGE, 'add -A'), 'add-new': ('echo n > n', 'add n'),
    'restore': (CHANGE, 'restore c'), 'restore-staged': (CHANGE + '"$G" add c', 'restore --staged c'), 'restore-source': ('', 'restore --source=HEAD~ -SW c'),
    'checkout-path': (CHANGE, 'checkout HEAD -- c'), 'checkout-branch': ('', 'checkout -q ahead'), 'checkout-new': ('', 'checkout -q -b fresh'), 'switch': ('', 'switch -q ahead'),
    'reset': (CHANGE + '"$G" add c', 'reset -q'), 'reset-back': ('', 'reset -q HEAD~'), 'reset-hard': ('', 'reset -q --hard'),
    'merge-ff': ('', 'merge -q ahead'), 'merge-true': ('echo m > a; "$G" commit -qam a', 'merge -m m side'), 'cherry-pick': ('', 'cherry-pick side'), 'cherry-pick-edit': ('', 'cherry-pick ahead'),
    'revert': ('', 'revert --no-edit HEAD'), 'rebase': ('', 'rebase side'), 'pull': ('"$G" remote add origin ../far', 'pull -q --ff-only origin main'),
    'stash': (CHANGE, 'stash -q'), 'stash-alone': ('', 'stash -q'), 'stash-keep': (CHANGE + '"$G" add c', 'stash -q -k'), 'stash-pop': (CHANGE + '"$G" stash -q', 'stash pop -q'),
    'stash-apply': (CHANGE + '"$G" stash -q', 'stash apply -q'), 'commit': (CHANGE + '"$G" add c', 'commit -qm x'), 'commit-all': (CHANGE, 'commit -qam x'),
    'commit-empty': ('', 'commit -q --allow-empty -m x'), 'commit-amend': ('', 'commit -q --amend -m y'),
    'status': ('touch c', 'status --porcelain'), 'diff': ('touch c', 'diff --quiet'), 'submodule-add': ('', 'submodule --quiet add ../part sub'),
    'submodule-switch': ('', 'checkout -q linked'), 'write-tree': (CHANGE + '"$G" add c', 'write-tree'), 'write-tree-again': (CHANGE + '"$G" add c; "$G" write-tree', 'write-tree'),
}
SAME = ['rm', 'mv', 'add', 'restore', 'checkout-branch', 'reset', 'merge-ff', 'merge-true', 'cherry-pick', 'stash', 'commit', 'rebase', 'pull', 'status', 'write-tree', 'write-tree-again']

# What den does not do yet: a merge that makes a commit, beside any unstaged edit. It says so, and must leave all as it was.
LIMITS = {'merge-true': b'den: not yet implemented: merge dirty recursive recovery\n'}
# checkout reads b twice: its scan, to know what it would write over, and the write of its index, which does not know of that.
TWICE = ['checkout']
READ = {'rm': 'rm -q a', 'mv': 'mv a d', 'add': 'add c', 'commit': 'commit -qm x', 'checkout': 'checkout -q ahead'}


def mark(dst):
    """A copy of the source that says each file whose content it reads."""
    src = shutil.copytree(ROOT / 'src', dst)
    f = src / 'worktree/scan.lu'
    s = f.read_text()
    for name, path in (('read_into', 'str_from_utf8(path) else "?"'), ('hash_file', 'str_from_utf8(path) else "?"'), ('holds_blob', 'full')):
        assert s.count(f'fn {name}(') == 1, name
        at = s.index(' {\n', s.index(f'fn {name}(')) + 3
        s = s[:at] + f'    eprint("READ {{{path}}}")\n' + s[at:]
    f.write_text(s)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--wolf', required=True)
    p.add_argument('--tier', default='native')
    p.add_argument('--den')
    a = p.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'young-edit-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)
    work = top / 'work'

    def run(cwd, *argv, check=True, **env):
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=900, env=dict(os.environ, GIT_EDITOR='true', **ALLOW, **env))
        assert not check or r.returncode == 0, (argv, r.stderr[-600:])
        return r

    def ready(before, edited, young=True):
        if work.exists():
            shutil.rmtree(work)
        run(top, 'cp', '-Rp', 'seed', 'work')
        run(work, 'sh', '-c', before or ':', G=git)
        for name in ('a', 'b'):
            os.utime(work / name, (YOUNG if name == 'b' and young else OLD,) * 2)
        run(work, git, 'update-index', '-q', '--refresh', check=False)
        if before == 'touch c':
            os.utime(work / 'c', (OLD + 7, OLD + 7))
        if edited:
            (work / 'b').write_bytes(b'EDIT\n')
            os.utime(work / 'b', (YOUNG, YOUNG))
        os.utime(work / '.git/index', (YOUNG, YOUNG))

    def size():
        # An index the command did not write says of `b` what it said before.
        if (work / '.git/index').stat().st_mtime == YOUNG:
            return 'kept'
        said = run(work, git, 'ls-files', '--debug', '--', 'b').stdout.decode()
        return next((x.split('size:')[1].split()[0] for x in said.splitlines() if 'size:' in x), 'none')

    def ends(tool, before, words, edited, limit=None):
        out = []
        for end in ('status', 'commit', 'checkout') if edited else ('status',):
            ready(before, edited)
            first = run(work, git, 'rev-parse', 'HEAD').stdout, (work / '.git/index').read_bytes()
            r = run(work, tool, *words.split(), check=False)
            code = r.returncode
            if limit and tool == den and edited:
                now = run(work, git, 'rev-parse', 'HEAD').stdout, (work / '.git/index').read_bytes()
                code = 0 if (code, r.stderr) == (2, limit) and now == first else ('not the known limit', code, r.stderr, now == first)
            disk = lambda: next((p.read_bytes() for p in (work / 'b', work / 'd') if p.exists()), None)
            if end == 'status':
                held = '' if edited else size()
                out.append((code, run(work, git, 'status', '--porcelain').stdout, disk(), held, run(work, git, 'show', 'stash:b', check=False).stdout))
            elif end == 'commit':
                run(work, tool, 'commit', '-qam', 'all', check=False)
                out.append((run(work, git, 'show', 'HEAD:b' if (work / 'b').exists() else 'HEAD:d', check=False).stdout, disk()))
            else:
                last = run(work, tool, 'checkout', '-q', 'elsewhere', check=False).returncode
                out.append((last, disk()))
        return out

    run(top, 'sh', '-ec', SEED, G=git)
    rows = failed = 0
    for kind, names in (('edit', COMMANDS), ('same', SAME)):
        for name in names:
            before, words = COMMANDS[name]
            want, got = (ends(tool, before, words, kind == 'edit', LIMITS.get(name)) for tool in (git, den))
            rows, failed = rows + 1, failed + (want != got)
            print('PASS' if want == got else 'FAIL', f'young-{kind}-{name}', words, want if want == got else f'Git {want} den {got}', flush=True)
    for name in ('big', 'link'):
        seen = []
        for tool in (git, den):
            ready('', False)
            f = work / name
            if name == 'big':
                f.write_bytes(bytes(200000))
            else:
                f.symlink_to('aaaa')
            os.utime(f, (YOUNG, YOUNG), follow_symlinks=False)
            run(work, git, 'add', name)
            if name == 'big':
                f.write_bytes(bytes(199999) + b'x')
                os.utime(f, (YOUNG, YOUNG))
            os.utime(work / '.git/index', (YOUNG, YOUNG))
            code = run(work, tool, 'rm', '-q', 'c', check=False).returncode
            held = [x.split()[1] for x in run(work, git, 'ls-files', '--debug', '--', name).stdout.decode().splitlines() if x.lstrip().startswith('size:')]
            seen.append((code, held, run(work, git, 'status', '--porcelain').stdout))
        rows, failed = rows + 1, failed + (seen[0] != seen[1])
        print('PASS' if seen[0] == seen[1] else 'FAIL', f'young-{name}', f'Git {seen[0]} den {seen[1]}', flush=True)
    # The edit shows by itself: by its size, or since the entry is older than the index. (By its ctime too, once a second has passed.)
    for name, body, young in (('longer-old', b'changed much\n', False), ('longer-young', b'changed much\n', True), ('same-old', b'EDIT\n', False)):
        seen = []
        for tool in (git, den):
            ready('', False, young)
            (work / 'b').write_bytes(body)
            os.utime(work / 'b', (YOUNG if young else OLD,) * 2)
            code = run(work, tool, 'mv', 'b', 'd', check=False).returncode
            said = run(work, git, 'ls-files', '--debug', '--', 'd').stdout.decode()
            seen.append((code, [x.split()[1] for x in said.splitlines() if x.lstrip().startswith('size:')]))
        rows, failed = rows + 1, failed + (seen[0] != seen[1])
        print('PASS' if seen[0] == seen[1] else 'FAIL', f'young-mv-{name}', f'Git {seen[0]} den {seen[1]}', flush=True)
    mark(top / 'src')
    run(top, a.wolf, 'build', '--deny-warnings', top / 'src/den.lu', '-o', top / 'marked')
    for name, words in READ.items():
        for kind, young, want in (('old', False, []), ('young', True, ['b'])):
            ready('echo cx9 > c; "$G" add c' if name == 'commit' else CHANGE if name == 'add' else '', False, young)
            r = run(work, str(top / 'marked'), *words.split(), check=False)
            read = sorted(n for n in (x.split(b'/')[-1].split()[-1].decode() for x in r.stderr.splitlines() if x.startswith(b'READ ')) if n not in 'cd')
            want = want * 2 if name in TWICE else want
            good = r.returncode == 0 and read == want
            rows, failed = rows + 1, failed + (not good)
            print('PASS' if good else 'FAIL', f'young-read-{name}-{kind}', words, f'exit {r.returncode}, read {read} beside c and d, want {want}', flush=True)
    print(f'young-edit {a.tier}: {rows - failed} of {rows} rows')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
