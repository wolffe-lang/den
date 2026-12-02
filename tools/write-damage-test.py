#!/usr/bin/env python3
"""A write over an object it does not change, whose stored copy is damaged, replaced or missing, beside the pinned Git.

commit and write-tree name every staged entry's object, and write the trees the index makes; stash and merge write
trees and blobs that may already be stored. Git checks only that such an object exists: it never reads it to write
past it. Each row's fixture is made once and copied for each tool, and each copy's index is refreshed untimed. Every
object is a loose file. The object is either replaced by bytes that do not inflate (damaged), by a valid object of
other content under the same name (replaced), by a header declaring 2,000,000,000 bytes over a short body
(oversize), or removed (missing); or an index entry names a tree under a blob's mode (tree-as-blob).

  commit-*        one file changed and staged; `commit -q -m x`
  write-tree-*    the same; `write-tree`
  *-blob          an unchanged file's blob (f05.txt)
  *-tree-as-blob  t.txt staged as 100644 naming the tree of dir/
  commit-*-stored-tree
                  dir/d1.txt changed and staged, and the trees it makes stored by Git's write-tree first: dir/'s
                  new tree is the object
  stash-*-stored-tree
                  f01.txt changed and staged, and the trees it makes stored first: the index's root tree, which
                  stash writes as its entry's index tree, is the object; `stash`
  merge-*-stored-*
                  main and other change dir/m.txt in different lines; the same merge was made once by Git and
                  undone, so its result blob (dir/m.txt) and result tree (dir/) are stored; `merge --no-edit other`

Each row compares den's exit status, stdout, stderr, HEAD, index, refs, operation state and work tree with Git's.
EXPECT says which must be equal and which differences are named, each with den's exact value (or "as before": the
repository as the seed left it) and why. What the pinned Git does, read beside it:

- **commit and write-tree complete past a damaged, oversize or wrong-type object** (Git checks only that it
  exists). den reads every staged object and refuses: red at trunk, seven rows, until den checks existence only.
- **A missing staged object is refused by both.** Git: `error: invalid object 100644 <id> for 'f05.txt'` (twice for
  commit, which exits 1; write-tree adds `fatal: git-write-tree: error building trees`, exit 128). den prints
  `fatal: not a git repository …` (the message den#213 names): red at trunk until den prints Git's.
- **stash and merge read a stored tree or blob again in the same command** (stash's index tree for its reset,
  merge's result for its checkout), so Git refuses there when it is damaged, and so does den, with the
  repository as before. Only the messages differ (den prints `fatal: invalid`). Under a damaged result blob, Git's
  merge leaves dir/m.txt empty; den leaves it as it was.
- **A stored tree replaced by another valid tree:** Git's stash reports the hash mismatch and dies on signal 11; den
  refuses (`fatal: bad_oid`) and leaves the repository as before. **A stored blob replaced by another valid blob:**
  Git's merge completes and writes the other bytes to dir/m.txt. den's write only checks that the result exists
  (contract 23), but its checkout reads the blob and checks its hash, and refuses (`bad_oid`) with the repository
  as before: den is stricter on read here, and the row names it (ruled).

After each row whose object is damaged, oversize, replaced or of the wrong type, both tools read it in their own
repository: `cat-file -p`, and the first command that reads it (`checkout -- f05.txt` with the file removed,
`ls-tree`, `cat-file blob`). A damaged object must be refused by both; an oversize one's readings are printed
(Git's streaming reader prints its short body and exits 0). Then the pinned Git's `fsck` and den's own run in den's
repository. Git's must name the object (its id, or its loose path), whatever its exit status (it names a tree
staged under a blob's mode and exits 0). den's must name it too,
or refuse with its `not yet implemented: fsck … diagnostics` message, which the row names as a gap of den's fsck
(den#170's family), never as a pass.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import zlib

GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
ROWS = {
    'commit-damaged-blob': ('commit', 'blob', 'damaged'),
    'commit-oversize-blob': ('commit', 'blob', 'oversize'),
    'commit-tree-as-blob': ('commit', 'tree-as-blob', None),
    'commit-missing-blob': ('commit', 'blob', 'missing'),
    'commit-damaged-stored-tree': ('commit', 'stored-tree', 'damaged'),
    'write-tree-damaged-blob': ('write-tree', 'blob', 'damaged'),
    'write-tree-oversize-blob': ('write-tree', 'blob', 'oversize'),
    'write-tree-tree-as-blob': ('write-tree', 'tree-as-blob', None),
    'write-tree-missing-blob': ('write-tree', 'blob', 'missing'),
    'stash-damaged-stored-tree': ('stash', 'stored-tree', 'damaged'),
    'stash-replaced-stored-tree': ('stash', 'stored-tree', 'replaced'),
    'stash-missing-stored-tree': ('stash', 'stored-tree', 'missing'),
    'merge-damaged-stored-blob': ('merge', 'stored-blob', 'damaged'),
    'merge-replaced-stored-blob': ('merge', 'stored-blob', 'replaced'),
    'merge-missing-stored-blob': ('merge', 'stored-blob', 'missing'),
    'merge-damaged-stored-tree': ('merge', 'stored-tree', 'damaged'),
}
ARGV = {
    'commit': ['commit', '-q', '-m', 'x'],
    'write-tree': ['write-tree'],
    'stash': ['stash'],
    'merge': ['merge', '--no-edit', 'other'],
}
REPLACED_BLOB = b'other bytes under this name\n'
FIELDS = ('status', 'stdout', 'stderr', 'head', 'index', 'refs', 'state', 'work')
# What each row requires of den against Git. 'parity': every field equal. Otherwise the fields allowed to differ,
# each with den's exact value ('before': as the seed left it) and why; every other field must equal Git's.
GIT_CRASHES = 'Git dies on signal 11 after reporting the hash mismatch'
DEN_READ = 'den refuses on reading it, as it checks the hash; Git writes the other bytes'
EXPECT = {name: 'parity' for name in ROWS}
EXPECT.update({
    'stash-damaged-stored-tree': {'stderr': ('fatal: invalid', 'den names no zlib error or object')},
    'merge-damaged-stored-tree': {'stderr': ('fatal: invalid', 'den names no zlib error or object')},
    'merge-damaged-stored-blob': {'stderr': ('fatal: invalid', 'den names no zlib error or object'),
                                  'work': ('before', 'Git leaves dir/m.txt empty; den leaves it as it was')},
    # den refuses on reading the replaced blob for its checkout (it checks the hash); Git reads without checking and
    # writes the other bytes. The write side follows Git (contract 23); the read is den's own, ruled kept.
    'merge-replaced-stored-blob': {'status': (128, DEN_READ), 'stdout': ('', DEN_READ), 'stderr': ('fatal: bad_oid', DEN_READ),
                                   **{k: ('before', DEN_READ) for k in ('head', 'index', 'refs', 'state', 'work')}},
    # Git's death is a reading, never a requirement: den must refuse and leave the repository as before.
    'stash-replaced-stored-tree': {'status': (128, GIT_CRASHES), 'stderr': ('fatal: bad_oid', GIT_CRASHES),
                                   **{k: ('before', 'den leaves it as before; ' + GIT_CRASHES)
                                      for k in ('head', 'index', 'refs', 'state', 'work')}},
})
READERS = {'blob': ['checkout', '--', 'f05.txt'], 'tree-as-blob': ['ls-tree', '{oid}'],
           'stored-tree': ['ls-tree', '{oid}'], 'stored-blob': ['cat-file', 'blob', '{oid}']}
FSCK_GAP = 'den: not yet implemented: fsck '


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--filter', default='')
    parser.add_argument('--names', action='store_true')
    parser.add_argument('--show', action='store_true', help='print both tools\' full readings for each row')
    a = parser.parse_args()
    if a.names:
        print('\n'.join('write-damage-' + n for n in ROWS))
        return 0
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    den = root / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit(f'FAIL write-damage-input: build target/{a.tier}/den first')
    out = root / 'target/runs' / ('write-damage-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    (out / 'home').mkdir(parents=True)
    env = dict(os.environ, HOME=str(out / 'home'), GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='A',
               GIT_AUTHOR_EMAIL='a@example.invalid', GIT_COMMITTER_NAME='C', GIT_COMMITTER_EMAIL='c@example.invalid',
               GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000', LC_ALL='C', TZ='UTC',
               SHELL='/bin/sh', GIT_EDITOR='true', GIT_MERGE_AUTOEDIT='no')
    for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY'):
        env.pop(k, None)

    def run(argv, cwd):
        return subprocess.run([str(x) for x in argv], cwd=cwd, env=env, capture_output=True, timeout=120,
                              stdin=subprocess.DEVNULL)

    def g(cwd, *args):
        p = run([git, *args], cwd)
        assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p.stdout.decode().strip()

    def write(repo, path, text):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)

    def loose(repo, oid):
        return repo / '.git/objects' / oid[:2] / oid[2:]

    def damage(repo, oid, how):
        p = loose(repo, oid)
        assert p.is_file(), p
        os.chmod(p, 0o644)
        kind = g(repo, 'cat-file', '-t', oid)
        if how == 'missing':
            p.unlink()
        elif how == 'damaged':
            p.write_bytes(b'x\x9cthis is not a deflate stream at all' + bytes(range(32)))
        elif how == 'oversize':
            p.write_bytes(zlib.compress(f'{kind} 2000000000\0'.encode() + b'a short body\n'))
        else:
            # A valid object of the same type and other content: for a blob, other bytes; for a tree, HEAD's root
            # tree's own entries.
            body = REPLACED_BLOB if kind == 'blob' else \
                run([git, 'cat-file', 'tree', 'HEAD^{tree}'], repo).stdout
            p.write_bytes(zlib.compress(f'{kind} {len(body)}\0'.encode() + body))

    def fixture(caller, shape, how, repo):
        """The seed for a row, and the id of its object."""
        repo.mkdir(parents=True)
        g(repo, 'init', '-q', '-b', 'main')
        g(repo, 'config', 'gc.auto', '0')
        g(repo, 'config', 'maintenance.auto', 'false')
        for i in range(1, 9):
            write(repo, f'f{i:02d}.txt', f'file {i} first\n')
        for i in range(1, 4):
            write(repo, f'dir/d{i}.txt', f'dir file {i} first\n')
        write(repo, 'dir/m.txt', ''.join(f'line {i}\n' for i in range(1, 8)))
        g(repo, 'add', '.')
        g(repo, 'commit', '-q', '-m', 'first')
        if caller == 'merge':
            g(repo, 'checkout', '-q', '-b', 'other')
            write(repo, 'dir/m.txt', ''.join(f'line {i}{" other" if i == 1 else ""}\n' for i in range(1, 8)))
            g(repo, 'commit', '-q', '-am', 'other')
            g(repo, 'checkout', '-q', 'main')
            write(repo, 'dir/m.txt', ''.join(f'line {i}{" main" if i == 7 else ""}\n' for i in range(1, 8)))
            g(repo, 'commit', '-q', '-am', 'main')
            tip = g(repo, 'rev-parse', 'HEAD')
            g(repo, 'merge', '-q', '--no-edit', 'other')
            oid = g(repo, 'rev-parse', 'HEAD:dir/m.txt' if shape == 'stored-blob' else 'HEAD:dir')
            g(repo, 'reset', '-q', '--hard', tip)
            for n in ('ORIG_HEAD',):
                (repo / '.git' / n).unlink(missing_ok=True)
            shutil.rmtree(repo / '.git/logs', ignore_errors=True)
        elif shape == 'blob':
            write(repo, 'f01.txt', 'file 1 changed\n')
            g(repo, 'add', 'f01.txt')
            oid = g(repo, 'rev-parse', 'HEAD:f05.txt')
        elif shape == 'tree-as-blob':
            write(repo, 'f01.txt', 'file 1 changed\n')
            g(repo, 'add', 'f01.txt')
            oid = g(repo, 'rev-parse', 'HEAD:dir')
            g(repo, 'update-index', '--add', '--cacheinfo', f'100644,{oid},t.txt')
            write(repo, 't.txt', 'not the tree\n')
        else:
            changed = 'dir/d1.txt' if caller == 'commit' else 'f01.txt'
            write(repo, changed, 'changed\n')
            g(repo, 'add', changed)
            root_tree = g(repo, 'write-tree')
            oid = g(repo, 'rev-parse', f'{root_tree}:dir') if caller == 'commit' else root_tree
        g(repo, 'update-index', '-q', '--refresh')
        original = run([git, 'cat-file', '-p', oid], repo).stdout
        if how:
            damage(repo, oid, how)
        return oid, original

    def state(repo, p=None):
        digest = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()
        work = sorted((str(f.relative_to(repo)), digest(f)) for f in repo.rglob('*')
                      if f.is_file() and '.git' not in f.relative_to(repo).parts)
        return dict(status=p and p.returncode, stdout=p and p.stdout.decode(errors='replace'),
                    stderr=p and p.stderr.decode(errors='replace').strip(),
                    head=run([git, 'rev-parse', 'HEAD'], repo).stdout.decode().strip(),
                    index=run([git, 'ls-files', '-s'], repo).stdout.decode(),
                    refs=run([git, 'for-each-ref', '--format=%(refname) %(objectname)'], repo).stdout.decode(),
                    state=sorted(n for n in ('rebase-merge', 'rebase-apply', 'MERGE_HEAD')
                                 if (repo / '.git' / n).exists()),
                    work=work)

    def short(v):
        return repr(v if len(str(v)) < 160 else str(v)[:160] + '...')

    rows = failures = 0
    for name, (caller, shape, how) in ROWS.items():
        if a.filter not in name:
            continue
        rows += 1
        seed = out / name / 'seed'
        oid, original = fixture(caller, shape, how, seed)
        seen = {}
        for tool, binary in (('git', git), ('den', den)):
            repo = out / name / tool
            shutil.copytree(seed, repo, symlinks=True)
            run([git, 'update-index', '-q', '--refresh'], repo)
            before = state(repo)
            seen[tool] = state(repo, run([binary, *ARGV[caller]], repo))
        gs, ds = seen['git'], seen['den']
        if a.show:
            for k in FIELDS:
                print(f'SHOW {name} {k} git {gs[k]!r}\nSHOW {name} {k} den {ds[k]!r}', flush=True)
        expect = EXPECT[name]
        why, named = [], []
        for k in FIELDS:
            rule = expect.get(k) if expect != 'parity' else None
            if rule and rule[0] == 'before':
                # den must leave it as the seed did, whatever Git does.
                if ds[k] != before[k]:
                    why.append(f'den {k} {short(ds[k])}, not as before {short(before[k])}')
                elif gs[k] != ds[k]:
                    named.append(f'{k} differs from Git\'s, den\'s as before ({rule[1]})')
                continue
            if gs[k] == ds[k]:
                continue
            if rule:
                want, reason = rule
                if ds[k] != want:
                    why.append(f'den {k} {short(ds[k])}, not the named {short(want)}')
                else:
                    named.append(f'{k} differs ({reason})')
            else:
                why.append(f'{k}: git {short(gs[k])} den {short(ds[k])}')
        verdict = f'git exit {gs["status"]}, den exit {ds["status"]}'
        if shape == 'stored-blob' and how == 'replaced':
            # What following Git means here (the owner's ruling, an item before them): the stored object's bytes,
            # not the merge's own result, land in dir/m.txt, and fsck names the object afterwards (below).
            for t in ('git', 'den'):
                m = out / name / t / 'dir/m.txt'
                got = m.read_bytes() if m.is_file() else None
                said = ("the merge's own result" if got == original else
                        f"{oid[:12]}'s stored bytes, not the merge's own result" if got == REPLACED_BLOB else
                        'neither (as before the merge)' if got == (out / name / 'seed/dir/m.txt').read_bytes() else
                        'other bytes' if got is not None else 'no file')
                verdict += f'; {t} dir/m.txt: {said}'
        if how in ('damaged', 'replaced', 'oversize') or shape == 'tree-as-blob':
            reader = [x.replace('{oid}', oid) for x in READERS[shape]]
            for argv in (['cat-file', '-p', oid], reader):
                exits = []
                for t in ('git', 'den'):
                    repo = out / name / t
                    if argv[0] == 'checkout':
                        (repo / argv[-1]).unlink(missing_ok=True)
                    exits.append(run([git if t == 'git' else den, *argv], repo).returncode)
                verdict += f'; `{argv[0]} {argv[1]}`: git exit {exits[0]}, den exit {exits[1]}'
                if how == 'damaged' and 0 in exits:
                    why.append(f'`{" ".join(argv)}` read the {how} object without refusing (exits {exits})')
            for t in ('git', 'den'):
                p = run([git if t == 'git' else den, 'fsck', '--no-dangling'], out / name / 'den')
                text = (p.stdout + p.stderr).decode(errors='replace').strip()
                if a.show:
                    print(f'SHOW {name} fsck {t} exit {p.returncode} {text!r}', flush=True)
                if oid in text or f'{oid[:2]}/{oid[2:]}' in text:
                    verdict += f'; {t} fsck names it (exit {p.returncode})'
                elif t == 'den' and text.startswith(FSCK_GAP) and '\n' not in text and p.returncode == 2:
                    named.append(f'den fsck does not name it: {text!r} (a gap of den\'s fsck)')
                else:
                    why.append(f'{t} fsck does not name {oid[:12]} (exit {p.returncode}: {short(text)})')
        if named:
            verdict += '; named: ' + '; '.join(named)
        failures += bool(why)
        print(('FAIL ' if why else 'PASS ') + f'write-damage-{name}: `{" ".join(ARGV[caller])}` ' +
              ('; '.join(why) + f' | readings: {verdict}' if why else verdict), flush=True)
        shutil.rmtree(out / name)
    print(f'write-damage: {rows} rows, {failures} failures', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
