#!/usr/bin/env python3
"""`status` and `diff` given paths, beside Git: a path limits first, then renames are paired and directories collapsed.

  limit-status-*  six forms of status, each over 28 path arguments
  limit-diff-*    nine forms of diff, over the same
  limit-stat-*    which index entries each refreshes when every file's stat is stale
  limit-take-*    restore --staged, checkout HEAD -- and restore --source=HEAD~ over the same
                  paths: the index entries, their flags and every file they leave as well
  limit-far-*     the path is fine and another part of the repository is not: an attributes
                  file den does not support, a directory that may not be read, a fifo, a conflict, a tree object that is missing

A row passes when every path gives Git's exit, stdout and stderr, but for KNOWN,
which binds each remaining difference to den's own output. A run by root gives the
commands to an unprivileged user, whom modes can stop."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STATUS = {'v1': ['--porcelain'], 'all': ['--porcelain', '-uall'], 'none': ['--porcelain', '-uno'],
          'ignored': ['--porcelain', '--ignored'], 'v2': ['--porcelain=v2'], 'long': []}
DIFF = {'patch': [], 'names': ['--name-status'], 'stat': ['--stat'], 'quiet': ['--quiet'], 'head': ['HEAD', '--name-status'],
        'cached': ['--cached', '--name-status'], 'reverse': ['-R'], 'renames': ['-M', 'HEAD', '--name-status'],
        'copies': ['-C', '--name-status']}
PATHS = ['a', 'a/one', 'a/two', 'a/deep', 'a/moved', 'b/moved', 'a/moved b/moved', 'b', 'b/two', 'b/loose', 'c', 'c/gone',
         'c/kept', 'new', 'new/sub', 'new/f', 'new/sub/g', 'new/f new/sub', 'a/new', 'a/new/h', 'a/z.ign', 'top', '.', 'none',
         'a b', 'a/link', 'a/link/x', 'new/']
TAKE = {'staged': ['restore', '--staged', '--'], 'head': ['checkout', 'HEAD', '--'], 'source': ['restore', '--source=HEAD~', '--staged', '--worktree', '--']}
# A staged removal whose file is still on disk: den gives the file's mode where Git gives none.
KNOWN = {('v2', 'top'), ('v2', '.')}
SEED = '''mkdir -p a/deep b c
for f in top a/one a/two a/deep/x b/one b/two b/moved c/gone c/kept; do
    for i in 1 2 3 4 5 6 7 8 9 10 11 12; do echo "$f $i"; done > $f
done
echo '*.ign' > .gitignore; ln -s one a/link
touch -h -t 202001010000 .gitignore top a/* a/deep/* b/* c/*'''
CHANGE = '''echo x >> a/one; echo y >> b/one; rm c/gone; mv b/moved a/moved; mkdir -p new/sub a/new; echo n > new/f
echo n > new/sub/g; echo n > a/new/h; echo n > a/z.ign; echo n > b/loose; chmod +x c/kept
"$G" add -A b/moved a/moved; echo s >> a/two; "$G" add a/two; echo w >> a/two; "$G" rm -q --cached top; "$G" add -N b/loose'''
FAR = {'macro': "printf '[attr]big -text\\n* big\\n' > b/.gitattributes", 'link': 'ln -s one b/.gitattributes',
       'unreadable': 'chmod 000 b', 'fifo': 'rm b/one; mkfifo b/one',
       'conflict': '''i=$(echo other | "$G" hash-object -w --stdin); printf '0 0000000000000000000000000000000000000000\\tb/one\\n100644 %s 2\\tb/one\\n100644 %s 3\\tb/one\\n' $i $i | "$G" update-index --index-info'''}
STAT = [['status', '--porcelain'], ['status', '--porcelain', '--', 'a'], ['status', '--porcelain', '--', 'a/two'],
        ['diff', '--quiet'], ['diff', '--', 'a'], ['diff', '--', 'a/two'], ['diff', 'HEAD', '--', 'a']]


def drop():
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


def run(cwd, *argv, check=True, **env):
    p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, **env),
                       preexec_fn=drop if os.geteuid() == 0 else None)
    assert not check or p.returncode == 0, (argv, p.stderr[-300:])
    return p


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--tier', default='native')
    a.add_argument('--den')
    a = a.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'path-limit-{a.tier}'
    if top.exists():
        run(top.parent, 'chmod', '-R', 'u+rwx', str(top), check=False)
        shutil.rmtree(top)
    top.mkdir(parents=True)
    top.chmod(0o755)
    if os.geteuid() == 0:
        os.chown(top, 65534, 65534)
    run(top, git, 'init', '-q', '-b', 'main', 'seed')
    run(top / 'seed', 'sh', '-ec', SEED)
    run(top / 'seed', git, 'add', '.')
    run(top / 'seed', git, 'commit', '-qm', 'older')
    run(top / 'seed', 'sh', '-ec', 'echo older > c/kept; echo more > a/added; touch -h -t 202001010000 c/kept a/added')
    run(top / 'seed', git, 'add', '.')
    run(top / 'seed', git, 'commit', '-qm', 'base')
    results = []

    def row(name, wrong, count):
        results.append(not wrong)
        print('PASS' if not wrong else 'FAIL', f'limit-{name}', f'{count} cases', f'differ: {wrong[:12]}' if wrong else '', flush=True)

    run(top, 'cp', '-Rp', 'seed', 'work')
    work = top / 'work'
    run(work, 'sh', '-ec', CHANGE, G=git)
    # tools/env turns optional locks off, so none of these writes the index.
    for verb, forms in (('status', STATUS), ('diff', DIFF)):
        for form, flags in forms.items():
            wrong = []
            for paths in PATHS:
                seen = [run(work, x, verb, *flags, '--', *paths.split(), check=False) for x in (git, den)]
                same = len({(p.returncode, p.stdout, p.stderr) for p in seen}) == 1
                if same == (verb == 'status' and (form, paths) in KNOWN):
                    wrong.append(paths)
            row(f'{verb}-{form}', wrong, len(PATHS))
    before = (work / '.git/index').read_bytes()
    for form, words in TAKE.items():
        wrong = []
        for paths in PATHS:
            seen = []
            for x in (git, den):
                run(top, 'rm', '-rf', 'take')
                run(top, 'cp', '-Rp', 'work', 'take')
                take = top / 'take'
                p = run(take, x, *words, *paths.split(), check=False)
                left = run(take, 'sh', '-c', 'find . -path ./.git -prune -o -type f -exec cksum {} + -o -type l -print | sort').stdout
                seen.append((p.returncode, p.stdout, p.stderr, run(take, git, 'ls-files', '-s', '-t').stdout, left, (take / '.git/index.lock').exists()))
            # den names a path that matches nothing without the slash it was given.
            if paths == 'new/' and seen[1][2] == seen[0][2].replace(b"'new/'", b"'new'"):
                seen[1] = seen[1][:2] + (seen[0][2],) + seen[1][3:]
            if seen[0] != seen[1]:
                wrong.append((paths, [k for k, v in zip(('exit', 'stdout', 'stderr', 'index', 'files', 'lock'), zip(*seen)) if v[0] != v[1]]))
        row('take-' + form, wrong, len(PATHS))
    assert (work / '.git/index').read_bytes() == before, 'a row wrote the shared index'
    for words in STAT:
        seen = []
        for x in (git, den):
            run(top, 'rm', '-rf', 'stale')
            run(top, 'cp', '-Rp', 'seed', 'stale')
            stale = top / 'stale'
            run(stale, 'sh', '-ec', 'touch -t 202001010000 a/* b/* c/*; "$G" update-index -q --refresh; touch -t 202101010000 a/* b/* c/*; echo z >> a/one',
                G=git, GIT_OPTIONAL_LOCKS='1')
            run(stale, x, *words, check=False, GIT_OPTIONAL_LOCKS='1')
            listed = run(stale, git, 'ls-files', '--debug').stdout.decode()
            times = re.findall(r'^(\S+)\n +ctime.*\n +mtime: (\d+):', listed, re.M)
            seen.append([name for name, when in times if int(when) == int(os.stat(stale / name, follow_symlinks=False).st_mtime)])
        row('stat-' + '-'.join(w.replace('/', '-') for w in words if w.strip('-')), [] if seen[0] == seen[1] else seen, 1)
    for name, trouble in FAR.items():
        wrong = []
        run(top, 'rm', '-rf', 'far')
        run(top, 'cp', '-Rp', 'seed', 'far')
        far = top / 'far'
        # The copy's files have new inodes: without this both would read them all again.
        run(far, git, 'update-index', '-q', '--refresh')
        run(far, 'sh', '-ec', 'echo x >> a/one; ' + trouble, G=git)
        for words in (['status', '--porcelain'], ['diff', '--name-status'], ['diff']):
            seen = [run(far, x, *words, '--', 'a', check=False) for x in (git, den)]
            if len({(p.returncode, p.stdout, p.stderr) for p in seen}) != 1:
                wrong.append((' '.join(words), seen[1].stderr.decode()[:90]))
        run(far, 'chmod', '-R', 'u+rwx', '.', check=False)
        row('far-' + name, wrong, 3)
    run(top, 'rm', '-rf', 'far')
    run(top, 'cp', '-Rp', 'seed', 'far')
    run(top / 'far', 'sh', '-ec', 'echo x >> a/one; "$G" add a/one; t=$("$G" rev-parse HEAD:b); rm -f ".git/objects/$(echo $t | cut -c1-2)/$(echo $t | cut -c3-)"', G=git)
    wrong = []
    for words in (['diff', 'HEAD', '--name-status'], ['diff', '--cached'], ['diff', 'HEAD~', 'HEAD', '--stat'], ['restore', '--staged']):
        seen = [run(top / 'far', x, *words, '--', 'a', check=False, GIT_OPTIONAL_LOCKS='0') for x in (git, den)]
        run(top / 'far', 'sh', '-ec', '"$G" update-index --add a/one', G=git)
        if len({(p.returncode, p.stdout, p.stderr) for p in seen}) != 1:
            wrong.append((' '.join(words), seen[0].returncode, seen[1].stderr.decode()[:90]))
    row('far-tree', wrong, 4)
    failures = results.count(False)
    print(f'path-limit: {len(results)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
