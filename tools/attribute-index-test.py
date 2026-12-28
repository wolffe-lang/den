#!/usr/bin/env python3
"""Which commands take attributes from the index, beside Git.

`diff`, `diff --cached`, `diff <commit>` and the summary of `commit` use a .gitattributes that
is in the index and missing on disk. A comparison of two commits does not: `diff A B`, `log`, `show` and
`stash show` look at the files on disk and at info/attributes only, and never need the index at all.

  attribute-index-tree-STATE    the commands that compare commits
  attribute-index-index-STATE   the commands that use the index
  attribute-index-commit-STATE  the summary of a commit

States: the file `*.txt -diff` only in the index, at the root, beside the changed file, or in another directory;
the same file conflicted; on disk; in info/attributes; and an index that may not be read, is damaged, or is not
there. Every command must give Git's exit, stdout and stderr. A run by root gives the commands to an
unprivileged user, whom modes can stop."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RULE = '*.txt -diff\n'
TREE = {'patch': ['diff', 'HEAD~', 'HEAD'], 'stat': ['diff', '--stat', 'HEAD~', 'HEAD'], 'numstat': ['diff', '--numstat', 'HEAD~', 'HEAD'],
        'dotted': ['diff', 'HEAD~..HEAD'], 'reverse': ['diff', '-R', 'HEAD~', 'HEAD'], 'path': ['diff', 'HEAD~', 'HEAD', '--', 'd/f.txt'],
        'quiet': ['diff', '--quiet', 'HEAD~', 'HEAD'], 'log': ['log', '-p'], 'log-stat': ['log', '--stat'], 'show': ['show', 'HEAD'],
        'show-stat': ['show', '--stat', 'HEAD'], 'show-merge': ['show', 'joined'], 'stash': ['stash', 'show', '-p'], 'stash-stat': ['stash', 'show']}
INDEX = {'worktree': ['diff'], 'worktree-stat': ['diff', '--stat'], 'cached': ['diff', '--cached'], 'commit': ['diff', 'HEAD'],
         'one-stat': ['diff', '--stat', 'HEAD~']}
STATES = {'root': '', 'beside': 'd/', 'elsewhere': 'e/', 'conflict': '', 'disk': '', 'info': None, 'unreadable': None, 'damaged': None, 'absent': None}


def drop():
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


def run(cwd, *argv, check=True):
    p = subprocess.run([str(x) for x in argv], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                       preexec_fn=drop if os.geteuid() == 0 else None)
    assert not check or p.returncode == 0, (argv, p.stdout[-200:], p.stderr[-300:])
    return p


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def seed(a, name, state):
    """Three commits, a stash and a merge that needed resolving; then the state."""
    repo, g = a.work / name, lambda *w, **k: run(a.work / name, a.git, *w, **k)
    repo.mkdir()
    if os.geteuid() == 0:
        os.chown(repo, 65534, 65534)
    where = STATES[state]
    run(repo, 'sh', '-c', 'mkdir d e; echo old > d/f.txt; echo old > f.txt; echo plain > e/g')
    for words in (('init', '-q', '-b', 'main'), ('config', 'gc.auto', '0'), ('config', 'maintenance.auto', 'false'), ('add', '.'), ('commit', '-qm', 'base'),
                  ('checkout', '-qb', 'side')):
        g(*words)
    run(repo, 'sh', '-c', 'printf "side\\nold\\n" > d/f.txt')
    g('commit', '-qam', 'side')
    g('checkout', '-q', 'main')
    run(repo, 'sh', '-c', 'printf "old\\nmain\\n" > d/f.txt')
    g('commit', '-qam', 'main')
    g('merge', '-q', 'side', check=False)
    run(repo, 'sh', '-c', 'printf "side\\nold\\nmain\\nboth\\n" > d/f.txt')
    g('commit', '-qam', 'joined')
    g('tag', 'joined')
    run(repo, 'sh', '-c', 'echo second > d/f.txt; echo second > f.txt')
    g('commit', '-qam', 'second')
    run(repo, 'sh', '-c', 'echo stashed > d/f.txt')
    g('stash', '-q')
    if where is not None:
        run(repo, 'sh', '-c', f"printf '{RULE.strip()}\\n' > {where}.gitattributes")
        if state != 'disk':
            g('add', where + '.gitattributes')
            run(repo, 'rm', where + '.gitattributes')
    if state == 'conflict':
        i = g('rev-parse', ':0:.gitattributes').stdout.decode().strip()
        run(repo, 'sh', '-c', f"printf '0 {'0' * 40}\\t.gitattributes\\n100644 {i} 1\\t.gitattributes\\n100644 {i} 3\\t.gitattributes\\n' | '{a.git}' update-index --index-info")
    if state == 'info':
        run(repo, 'sh', '-c', f"mkdir -p .git/info; printf '{RULE.strip()}\\n' > .git/info/attributes")
    if state == 'unreadable':
        run(repo, 'chmod', '000', '.git/index')
    if state == 'damaged':
        run(repo, 'sh', '-c', 'printf "not an index at all, thirty-two bytes" > .git/index')
    if state == 'absent':
        run(repo, 'rm', '.git/index')
    return repo


def compare(a, state, rows, before=None):
    """The commands whose answer is not Git's."""
    wrong = []
    for name, words in rows.items():
        seen = []
        for program in (a.git, a.den):
            shutil.rmtree(a.work / 'copy', ignore_errors=True)
            shutil.copytree(a.work / state, a.work / 'copy', symlinks=True) if state != 'unreadable' else run(a.work, 'cp', '-Rp', state, 'copy', check=False)
            if state == 'unreadable':
                run(a.work, 'sh', '-c', 'rm -f copy/.git/index; echo x > copy/.git/index; chmod 000 copy/.git/index')
            if before:
                before(a.work / 'copy')
            p = run(a.work / 'copy', program, *words, check=False)
            seen.append((p.returncode, p.stdout, p.stderr))
        if seen[0] != seen[1]:
            kind = lambda s: 'binary' if b'inary' in s[1] or b'Bin ' in s[1] else 'text'
            wrong.append(f"{name} (Git {seen[0][0]} {kind(seen[0])}, den {seen[1][0]} {kind(seen[1])} {seen[1][2][:60]!r})")
    return wrong


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), default='native')
    p.add_argument('--den', type=Path)
    a = p.parse_args()
    a.git, a.den = os.environ['DEN_GIT'], str((a.den or ROOT / 'target' / a.tier / 'den').resolve())
    a.work = ROOT / 'target' / f'attribute-index-{a.tier}'
    if a.work.exists():
        subprocess.run(['chmod', '-R', 'u+rwX', a.work], check=False)
        shutil.rmtree(a.work)
    a.work.mkdir(parents=True)
    if os.geteuid() == 0:
        os.chown(a.work, 65534, 65534)
    failures = count = 0

    def row(name, wrong):
        nonlocal failures, count
        count += 1
        failures += bool(wrong)
        print('FAIL' if wrong else 'PASS', name, '; '.join(wrong), flush=True)

    for state in STATES:
        seed(a, state, state)
        row(f'attribute-index-tree-{state}', compare(a, state, TREE))
        if state in ('root', 'beside', 'elsewhere', 'disk', 'info'):
            staged = lambda repo: run(repo, 'sh', '-c', f"echo third > d/f.txt; '{a.git}' add d/f.txt; echo fourth > d/f.txt")
            row(f'attribute-index-index-{state}', compare(a, state, INDEX, staged))
            row(f'attribute-index-commit-{state}', compare(a, state, {'commit': ['commit', '-m', 'x']}, staged))
    print(f'attribute-index: {count} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
