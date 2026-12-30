#!/usr/bin/env python3
"""A staged edit that the index's cache tree hides is never lost (den#465).

The index's TREE extension may name HEAD's own tree while an entry holds a
staged change: another program changed the entry and copied the extension along.
No den or Git command is known to write such an index, so it is made here: the
entries of an index with d1/b (or the file the command changes) staged, followed
by the extension of the index before it, with a new checksum.

  hidden-*-elsewhere  the edit is in a file the command does not touch
  hidden-*-same-file  the edit is in the file the command changes
  In all twelve the edit is still staged, still in the file on disk and in no
  commit afterwards, and no lock is left. The exit, the message and HEAD's tree
  are the pinned Git's, but for the rows of tests/review/hidden-edit.json, which
  binds both tools' results: den refuses every such cherry-pick, revert and
  rebase, a rebase before it starts, and Git loses the edit in merge-same-file.
  After den's refusal of one of these three, status lists the edit, and once it
  is stashed the command succeeds, as the message says.
  honest-*            the same edits with the cache tree `git add` leaves: Git's exit,
                      output, HEAD tree, index entries and files. A merge is the
                      exception: den refuses any staged edit there by a message of its own.
  clean-*             nothing staged: Git's result again.
  name-*              nothing staged, and the cache tree gives d1, which no command
                      touches, the name of another tree: the cache tree proves nothing
                      then, HEAD's own trees do, and the result is that of clean-*.

--make DIR leaves a repository with d1/b staged and hidden in DIR, and runs nothing.
"""
import argparse, hashlib, json, os, pathlib, runpy, shutil, struct, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
_FIXTURE = runpy.run_path(str(ROOT / "tools/fixture-git.py"))
git_argv, fixture_argv = _FIXTURE["git_argv"], _FIXTURE["fixture_argv"]
PATHS = ('d0/a', 'd0/b', 'd1/a', 'd1/b', 'd2/s2/f2', 'top')
COMMANDS = {
    'pick': (['cherry-pick', 'side'], 'd0/a'),
    'revert': (['revert', '--no-edit', 'HEAD'], 'd2/s2/f2'),
    'merge': (['merge', '--no-edit', 'side'], 'd0/a'),
    'switch': (['switch', 'side'], 'd0/a'),
    'rebase': (['rebase', 'side'], 'd0/a'),
    'rm': (['rm', '-q', 'd0/b'], 'd0/b'),
}
EDIT = b'staged!\n'
BLOB = hashlib.sha1(b'blob %d\0' % len(EDIT) + EDIT).hexdigest()
OLD = (1600000000, 1600000000)
REVIEW = json.loads((ROOT / 'tests/review/hidden-edit.json').read_text())['rows']


def entries_end(raw):
    """Where a version-2 index's extensions start."""
    assert raw[:8] == b'DIRC' + struct.pack('>I', 2)
    at = 12
    for _ in range(struct.unpack('>I', raw[8:12])[0]):
        end = raw.index(b'\0', at + 62) + 1
        at += (end - at + 7) // 8 * 8
    return at


def hide(staged, before):
    """The staged index's entries under the cache tree of the index before it."""
    extension = before[entries_end(before):-20]
    assert extension[:4] == b'TREE'
    body = staged[:entries_end(staged)] + extension
    return body + hashlib.sha1(body).digest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--make', type=pathlib.Path)
    args = parser.parse_args()
    git, den = os.environ['DEN_GIT'], str(ROOT / f'target/{args.tier}/den')
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'
    failed, count = [], 0

    def report(name, ok, detail):
        nonlocal count
        count += 1
        if not ok:
            failed.append(name)
        print('PASS' if ok else 'FAIL', name, detail, flush=True)

    def run(repo, *words):
        return subprocess.run(git_argv(git, *words), cwd=repo, capture_output=True, check=True, timeout=60).stdout

    def named(repo, name):
        found = subprocess.run([git, 'rev-parse', '-q', '--verify', name], cwd=repo, capture_output=True, timeout=60)
        return found.stdout.decode().strip()

    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as scratch:
        scratch = pathlib.Path(scratch)
        seed = scratch / 'seed'
        seed.mkdir()
        run(seed, 'init', '-q', '--template=', '-b', 'main')
        run(seed, 'config', 'index.version', '2')
        for path in PATHS:
            (seed / path).parent.mkdir(parents=True, exist_ok=True)
            (seed / path).write_text(path + ' original\n')
        run(seed, 'add', '.')
        run(seed, 'commit', '-qm', 'base')
        run(seed, 'checkout', '-qb', 'side')
        (seed / 'd0/a').write_text('incoming\n')
        run(seed, 'commit', '-qam', 'side')
        run(seed, 'checkout', '-q', 'main')
        (seed / 'd2/s2/f2').write_text('local\n')
        run(seed, 'commit', '-qam', 'local')

        def prepare(edited, hidden):
            """A fresh clean checkout at one fixed path, the edit staged in it."""
            repo = scratch / 'work'
            if repo.exists():
                shutil.rmtree(repo)
            shutil.copytree(seed, repo)
            for path in PATHS:
                os.utime(repo / path, OLD)
            run(repo, 'update-index', '--refresh')
            run(repo, 'write-tree')
            before = (repo / '.git/index').read_bytes()
            if edited:
                (repo / edited).write_bytes(EDIT)
                os.utime(repo / edited, OLD)
                run(repo, 'add', edited)
                staged = (repo / '.git/index').read_bytes()
                if hidden:
                    (repo / '.git/index').write_bytes(hide(staged, before))
                    # The state under test: Git itself lists nothing as staged.
                    assert run(repo, 'diff', '--cached', '--name-only') == b''
            return repo

        if args.make:
            shutil.copytree(prepare('d1/b', True), args.make)
            return 0

        for name, (words, changed) in COMMANDS.items():
            for place in ('elsewhere', 'same-file'):
                edited = 'd1/b' if place == 'elsewhere' else changed
                label = f'hidden-{name}-{place}'

                def hidden(tool):
                    """What the tool did, each question asked by itself, and the tree HEAD names."""
                    repo = prepare(edited, True)
                    old = named(repo, 'HEAD')
                    got = subprocess.run(fixture_argv([tool, *words], git), cwd=repo, capture_output=True, timeout=60)
                    index = run(repo, 'ls-files', '-s', edited).decode().split()[1:3] == [BLOB, '0']
                    disk = (repo / edited).is_file() and (repo / edited).read_bytes() == EDIT
                    commit = named(repo, 'HEAD:' + edited) == BLOB
                    edit = 'committed' if commit else 'kept' if index and disk else 'lost'
                    seen = dict(status=got.returncode, stderr=got.stderr.decode(), moved=named(repo, 'HEAD') != old, edit=edit)
                    return repo, seen, named(repo, 'HEAD^{tree}'), f'index={index} disk={disk} commit={commit}'

                _, theirs, reached, _ = hidden(git)
                repo, ours, tree, detail = hidden(den)
                want = dict(theirs)
                if label in REVIEW:
                    assert theirs == REVIEW[label]['git'], ('the review no longer describes Git', theirs)
                    want = REVIEW[label]['den']
                right = ours == want and (tree == reached or ours['moved'] != theirs['moved'])
                right = right and not (repo / '.git/index.lock').exists()
                if name in ('pick', 'revert', 'rebase') and right:
                    shown = run(repo, 'diff', '--cached', '--name-only').decode().split() == [edited]
                    stash = subprocess.run([den, 'stash'], cwd=repo, capture_output=True, timeout=60)
                    again = subprocess.run([den, *words], cwd=repo, capture_output=True, timeout=60)
                    saved = named(repo, 'refs/stash^2:' + edited) == BLOB
                    detail += f' status lists it={shown} stash={stash.returncode} holds it={saved} then exit={again.returncode}'
                    right = shown and stash.returncode == 0 and saved and again.returncode == 0
                report(label, right, f'exit={ours["status"]} edit={ours["edit"]} moved={ours["moved"]} {detail} {ours["stderr"][:120]!r}')

        def result(tool, words, edited):
            return finish(prepare(edited, False), tool, words)

        def finish(repo, tool, words):
            got = subprocess.run(fixture_argv([tool, *words], git), cwd=repo, capture_output=True, timeout=60)
            return dict(exit=got.returncode, stdout=got.stdout, stderr=got.stderr, head=named(repo, 'HEAD'),
                        tree=named(repo, 'HEAD^{tree}'), index=run(repo, 'ls-files', '-s'),
                        staged=run(repo, 'diff', '--cached', '--name-only'), lock=(repo / '.git/index.lock').exists(),
                        files={path: (repo / path).read_bytes() for path in PATHS if (repo / path).is_file()})

        for kind in ('honest', 'clean'):
            for name, (words, changed) in COMMANDS.items():
                for place in (('elsewhere', 'same-file') if kind == 'honest' else ('all',)):
                    edited = '' if kind == 'clean' else 'd1/b' if place == 'elsewhere' else changed
                    want, got = result(git, words, edited), result(den, words, edited)
                    if kind == 'honest' and name == 'merge':
                        assert b'would be overwritten by merge' in want['stderr']
                        want['stderr'] = b'den: not yet implemented: merge dirty recursive recovery\n'
                    differs = [key for key in want if want[key] != got[key]]
                    label = f'{kind}-{name}' + ('' if kind == 'clean' else '-' + place)
                    report(label, not differs, f'exit={got["exit"]} differs={differs} {got["stderr"][:80]!r}')
        for name, (words, _) in COMMANDS.items():
            want = result(den, words, '')
            repo = prepare('', False)
            raw = (repo / '.git/index').read_bytes()
            right, other = (bytes.fromhex(named(repo, f'HEAD:{folder}')) for folder in ('d1', 'd0'))
            assert raw[entries_end(raw):].count(right) == 1
            body = raw[:entries_end(raw)] + raw[entries_end(raw):-20].replace(right, other)
            (repo / '.git/index').write_bytes(body + hashlib.sha1(body).digest())
            got = finish(repo, den, words)
            differs = [key for key in want if want[key] != got[key]]
            report(f'name-{name}', not differs and want['exit'] == 0, f'exit={got["exit"]} differs={differs} {got["stderr"][:80]!r}')
    print(f'hidden-edit: {count} rows, {len(failed)} failures {failed}; zero skips')
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
