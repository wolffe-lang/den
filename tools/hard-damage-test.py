#!/usr/bin/env python3
"""A hard transition over a path it does not change, whose blob is damaged or missing, beside the pinned Git.

Each row's fixture is made once and copied for each tool, and each copy's index is refreshed untimed. The path is
c.txt (y.txt in the submodule case). The index, the work tree and the target all hold its blob's id, so the
transition never writes it. The blob's loose object is either replaced by bytes that do not inflate
(damaged) or removed (missing). Each caller runs on a fresh fixture with its own change:

  reset-hard          a.txt changed in the work tree; `reset --hard`
  checkout-f          a.txt changed; `checkout -f main`, the branch checked out (den prints "Already on 'main'"
                      for `checkout -f` with no operand, where Git prints nothing: a difference of its own)
  checkout-f-branch   a.txt changed; `checkout -f other` (other changes b.txt only)
  stash               a.txt changed; `stash`
  rebase              on topic (a.txt changed in one commit), `rebase main` (main changed b.txt since)
  submodule-update    the submodule's checkout at s1, the superproject recording s2 (x.txt changed);
                      `submodule update --force`

The hard transition checks that such a blob exists and does not read it, as Git does not. So:

- **damaged: parity, six rows.** den's exit status, stdout, stderr, HEAD, index, refs, operation state and work
  tree (the submodule's too) equal Git's: `reset --hard`, `checkout -f main`, `checkout -f other`, `stash`,
  `rebase`, `submodule update --force`. The replay's commit checks only that each staged blob exists, as Git's
  does (contract 23), so rebase completes past the damaged blob as Git does.
- **refused by name, six rows.** Each requires den's exit (128 unless named), its exact stderr and the state named,
  and Git's own answer, recorded beside it, so that the row says exactly where den is stricter.
  - Missing blob: den requires it to exist.
    - Git completes under `reset --hard`, `checkout -f main`, `checkout -f other` and `submodule update --force`;
      there den is stricter, and leaves the repository as it was.
    - Git refuses (exit 1) under `stash` and `rebase`; both refuse, with different messages. `stash`'s entry is
      written before its reset refuses (den#212), so its refs are not compared, and HEAD, the index and the work
      tree are as they were. `rebase` stops in progress as Git does, with the same HEAD, index, refs, state and
      work tree, and exits 1 as Git does. Its message is the replay's commit's: Git's `invalid object` line twice
      and `error: Error building trees`, where Git prints that line three times around `Rebasing (1/1)`, then
      `error: unable to update cache tree` and its hints. It now names the missing object (den#213 named the
      wrong failure), not yet in Git's words.

A fresh clone's checkout (clone, submodule add) has no index entry at any path, so no path is unchanged and the
question cannot arise there.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess

fixture_argv = runpy.run_path(str(Path(__file__).with_name('fixture-git.py')))['fixture_argv']

GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
NOT_FOUND = 'fatal: not_found'
CALLERS = {
    'reset-hard': ['reset', '--hard'],
    'checkout-f': ['checkout', '-f', 'main'],
    'checkout-f-branch': ['checkout', '-f', 'other'],
    'stash': ['stash'],
    'rebase': ['rebase', 'main'],
    'submodule-update': ['submodule', 'update', '--force'],
}
# Rows where den refuses, by (caller, damage): (den's stderr, Git's exit status, what den must leave).
# The replay's commit's line for c.txt's missing blob (its id is the fixture's: `c.txt first`).
REBASE_MISSING = "error: invalid object 100644 c10f7b477364522fbd6e06a373912ee67930d54b for 'c.txt'"
REFUSED = {
    ('reset-hard', 'missing'): (NOT_FOUND, 0, 'unchanged'),
    ('checkout-f', 'missing'): (NOT_FOUND, 0, 'unchanged'),
    ('checkout-f-branch', 'missing'): (NOT_FOUND, 0, 'unchanged'),
    ('submodule-update', 'missing'): ('fatal: submodule checkout: not_found', 0, 'unchanged'),
    ('stash', 'missing'): (NOT_FOUND, 1, 'unchanged but refs (den#212)'),
    ('rebase', 'missing'): ('Rebasing (1/1)\r' + '\n'.join([REBASE_MISSING] * 2) + '\nerror: Error building trees', 1,
                            'as Git leaves it (den#213: the right failure, not yet Git\'s words)', 1),
}
FIELDS = ('head', 'index', 'refs', 'state', 'work', 'sub')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--filter', default='')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    den = root / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit(f'FAIL hard-damage-input: build target/{a.tier}/den first')
    out = root / 'target/runs' / ('hard-damage-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    (out / 'home').mkdir(parents=True)
    (out / 'home/.gitconfig').write_text('[protocol "file"]\n\tallow = always\n')
    env = dict(os.environ, HOME=str(out / 'home'), GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='A',
               GIT_AUTHOR_EMAIL='a@example.invalid', GIT_COMMITTER_NAME='C', GIT_COMMITTER_EMAIL='c@example.invalid',
               GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000', LC_ALL='C', TZ='UTC',
               SHELL='/bin/sh', GIT_ALLOW_PROTOCOL='file', GIT_EDITOR='true')

    def run(argv, cwd, data=None):
        return subprocess.run(fixture_argv([str(x) for x in argv], git), cwd=cwd, env=env, capture_output=True, timeout=120,
                              input=data, stdin=None if data is not None else subprocess.DEVNULL)

    def g(cwd, *args):
        p = run([git, *args], cwd)
        assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p.stdout.decode().strip()

    def write(repo, path, text):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)

    def damage(gitdir, oid, how):
        p = Path(gitdir) / 'objects' / oid[:2] / oid[2:]
        assert p.is_file(), p
        os.chmod(p, 0o644)
        if how == 'missing':
            p.unlink()
        else:
            p.write_bytes(b'x\x9cthis is not a deflate stream at all' + bytes(range(32)))

    def fixture(caller, repo, how):
        if caller == 'submodule-update':
            sub = repo.parent / (repo.name + '-origin')
            sub.mkdir(parents=True)
            g(sub, 'init', '-q', '-b', 'main')
            write(sub, 'x.txt', 'x first\n'); write(sub, 'y.txt', 'y first\n')
            g(sub, 'add', '.'); g(sub, 'commit', '-q', '-m', 's1')
            s1 = g(sub, 'rev-parse', 'HEAD')
            write(sub, 'x.txt', 'x second\n'); g(sub, 'commit', '-q', '-am', 's2')
            s2 = g(sub, 'rev-parse', 'HEAD')
            y = g(sub, 'rev-parse', 'HEAD:y.txt')
            repo.mkdir(parents=True)
            g(repo, 'init', '-q', '-b', 'main')
            write(repo, 'top.txt', 'top\n'); g(repo, 'add', '.'); g(repo, 'commit', '-q', '-m', 'top')
            g(repo, 'submodule', 'add', '-q', str(sub), 'sub')
            g(repo / 'sub', 'checkout', '-q', s2)
            g(repo, 'add', 'sub'); g(repo, 'commit', '-q', '-m', 'sub at s2')
            g(repo / 'sub', 'checkout', '-q', s1)
            modules = Path(g(repo / 'sub', 'rev-parse', '--absolute-git-dir'))
            # The clone may have packed y.txt's blob: unpack every pack, so that each object is a loose file.
            for pack in sorted((modules / 'objects/pack').glob('*.pack')):
                data = pack.read_bytes()
                pack.unlink(); pack.with_suffix('.idx').unlink()
                for extra in pack.parent.glob(pack.stem + '.*'):
                    extra.unlink()
                p = run([git, 'unpack-objects', '-q'], repo / 'sub', data=data)
                assert p.returncode == 0, p.stderr[-300:]
            damage(modules, y, how)
            return
        repo.mkdir(parents=True)
        g(repo, 'init', '-q', '-b', 'main')
        for name in ('a.txt', 'b.txt', 'c.txt'):
            write(repo, name, f'{name} first\n')
        g(repo, 'add', '.'); g(repo, 'commit', '-q', '-m', 'first')
        c = g(repo, 'rev-parse', 'HEAD:c.txt')
        if caller == 'checkout-f-branch':
            g(repo, 'checkout', '-q', '-b', 'other'); write(repo, 'b.txt', 'b other\n')
            g(repo, 'commit', '-q', '-am', 'other'); g(repo, 'checkout', '-q', 'main')
        if caller == 'rebase':
            g(repo, 'checkout', '-q', '-b', 'topic'); write(repo, 'a.txt', 'a topic\n')
            g(repo, 'commit', '-q', '-am', 'topic')
            g(repo, 'checkout', '-q', 'main'); write(repo, 'b.txt', 'b main\n'); g(repo, 'commit', '-q', '-am', 'main')
            g(repo, 'checkout', '-q', 'topic')
        else:
            write(repo, 'a.txt', 'a changed\n')
        g(repo, 'update-index', '-q', '--refresh')
        damage(repo / '.git', c, how)

    def state(repo, caller):
        digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        work = sorted((str(p.relative_to(repo)), digest(p)) for p in repo.rglob('*')
                      if p.is_file() and '.git' not in p.relative_to(repo).parts)
        out = dict(head=run([git, 'rev-parse', 'HEAD'], repo).stdout,
                   index=run([git, 'ls-files', '-s'], repo).stdout,
                   refs=run([git, 'for-each-ref', '--format=%(refname) %(objectname)'], repo).stdout,
                   state=sorted(n for n in ('rebase-merge', 'rebase-apply', 'MERGE_HEAD', 'ORIG_HEAD')
                                if (repo / '.git' / n).exists()),
                   work=work, sub=None)
        if caller == 'submodule-update':
            out['sub'] = (run([git, 'rev-parse', 'HEAD'], repo / 'sub').stdout,
                          run([git, 'ls-files', '-s'], repo / 'sub').stdout)
        return out

    rows = failures = 0
    for caller, argv in CALLERS.items():
        for how in ('damaged', 'missing'):
            name = f'hard-damage-{caller}-{how}'
            if a.filter not in name:
                continue
            rows += 1
            seen = {}
            # One fixture, copied for each tool: the same objects, ids and submodule URL on both sides.
            fixture(caller, out / name / 'seed', how)
            for tool, binary in (('git', git), ('den', den)):
                repo = out / name / tool
                shutil.copytree(out / name / 'seed', repo, symlinks=True)
                # A copy's files have new inodes and times: refreshed untimed, so no entry is stat-dirty.
                for where in ([repo, repo / 'sub'] if caller == 'submodule-update' else [repo]):
                    run([git, 'update-index', '-q', '--refresh'], where)
                before = state(repo, caller)
                p = run([binary, *argv], repo)
                seen[tool] = dict(before=before, after=state(repo, caller), status=p.returncode, stdout=p.stdout,
                                  stderr=p.stderr.decode(errors='replace').strip())
            gs, ds = seen['git'], seen['den']
            why = []
            if (caller, how) not in REFUSED:
                for k in ('status', 'stdout', 'stderr'):
                    if gs[k] != ds[k]:
                        why.append(f'{k}: git {gs[k]!r:.120} den {ds[k]!r:.120}')
                why += [f'{k} differs from Git' for k in FIELDS if gs['after'][k] != ds['after'][k]]
                verdict = 'as Git: exit {}, the same output and the same repository'.format(gs['status'])
            else:
                message, git_status, leave = REFUSED[(caller, how)][:3]
                den_status = REFUSED[(caller, how)][3] if len(REFUSED[(caller, how)]) > 3 else 128
                if gs['status'] != git_status:
                    why.append(f'Git exit {gs["status"]}, not the recorded {git_status}')
                if ds['status'] != den_status:
                    why.append(f'den exit {ds["status"]}, not {den_status}')
                if ds['stderr'] != message:
                    why.append(f'den stderr {ds["stderr"]!r:.160}, not {message!r}')
                if ds['stdout']:
                    why.append(f'den stdout {ds["stdout"][:120]!r}')
                if leave == 'unchanged':
                    why += [f'den changed {k}' for k in FIELDS if ds['before'][k] != ds['after'][k]]
                elif leave.startswith('unchanged but refs'):
                    why += [f'den changed {k}' for k in FIELDS if k != 'refs' and ds['before'][k] != ds['after'][k]]
                elif leave.startswith('as Git'):
                    why += [f'{k} differs from Git' for k in FIELDS if gs['after'][k] != ds['after'][k]]
                else:
                    main_id = next((l.split()[1] for l in ds['before']['refs'].decode().splitlines()
                                    if l.split()[0] == 'refs/heads/main'), None)
                    if ds['after']['head'].decode().strip() != main_id:
                        why.append('den HEAD is not main')
                    if 'rebase-merge' not in ds['after']['state']:
                        why.append('den left no rebase in progress')
                    why += [f'{k} differs from Git' for k in ('index', 'work') if gs['after'][k] != ds['after'][k]]
                side = 'Git completes: den is stricter' if git_status == 0 else 'Git refuses too (exit 1)'
                verdict = f'den refuses by name (exit {den_status}, {message!r}), {leave}; {side}'
            failures += bool(why)
            print(('FAIL ' if why else 'PASS ') + f'{name}: `{" ".join(argv)}` ' +
                  ('; '.join(why) if why else verdict), flush=True)
            shutil.rmtree(out / name)
    print(f'hard-damage: {rows} rows, {failures} failures', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
