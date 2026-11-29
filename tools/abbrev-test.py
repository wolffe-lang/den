#!/usr/bin/env python3
"""den#100: short object names in a large repository, as fetch, pull, merge
and checkout print them.

Git prints seven-digit names only below 16,384 packed objects; from there each
further factor of four in the packed count adds one digit (eight from 16,384,
nine from 65,536), loose objects are not counted, and an object stored in two
packs counts twice. The fetch and push summary column is at least two names
and "..." wide, at the configured length or this default. A repository the issue's size (42,651 objects) prints
eight-digit names. Each row runs the pinned Git and den on identical copies
and requires the same exit status, stdout, stderr and HEAD.

den#197: every other abbreviated name starts at the same length (diff's index
lines, log and show, rev-parse --short, stash, the ambiguity hint, commit's
summary line, status's detached line, the submodule diff header by the
superproject's count, submodule status by the submodule's, blame one longer),
held below 16,384 and over 65,536 packed objects. Each name then grows while
another object's name begins with it, stored or not: the unique-* rows make a
commit and a worktree blob whose seven-digit prefix a stored object shares,
found by hashing candidates. The config-* rows hold core.abbrev's values: auto,
the false words (the full name), integers, and the values Git refuses. For
those den prints Git's lines without the config file and line Git names, a
stated difference the rows read by taking them out of Git's text.

den#110: log and show, their patches' index lines included, at both ends of
the eight-digit band: 16,384 packed objects exactly and 65,535 (the fixture's
own pack holds three, and the commits the row makes are loose). There each
row first requires that every short name Git prints has eight digits, so a
fixture that left the band would fail rather than pass on another length.
"""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='native')
    parser.add_argument('--den')
    parser.add_argument('--filter', default='')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = root / 'target/runs' / ('abbrev-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    den = a.den or str(root / 'target' / a.tier / 'den')
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'

    def run(args, cwd, data=None):
        p = subprocess.run([str(x) for x in args], cwd=cwd, capture_output=True, input=data)
        assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p.stdout

    def blobs(n, salt):
        return ''.join(f'blob\ndata {len(body)}\n{body}\n'
                       for body in (f'{salt} {i}\n' for i in range(n))).encode()

    def fixture(name, packed=0, loose=0, duplicated=0, local=False, config=None, moved=1):
        """A clone of a small remote, its object store grown to the given shape;
        the remote then moves on by `moved` commits."""
        base = out / name
        base.mkdir()
        origin, work = base / 'origin', base / 'work'
        run([git, 'init', '-q', origin], base)
        # No background maintenance in either repository. After a commit or a
        # fetch the pinned Git starts a detached `maintenance run --auto`,
        # which holds objects/maintenance.lock while the row copies or removes
        # the fixture: a copy can list the lock and then find it gone.
        run([git, 'config', 'maintenance.auto', 'false'], origin)
        run([git, 'config', 'gc.auto', '0'], origin)
        (origin / 'a').write_text('a\n')
        run([git, 'add', 'a'], origin)
        run([git, 'commit', '-qm', 'base'], origin)
        run([git, 'clone', '-q', origin, work], base)
        run([git, 'config', 'gc.auto', '0'], work)
        run([git, 'config', 'maintenance.auto', 'false'], work)
        if config is not None:
            run([git, 'config', 'core.abbrev', config], work)
        run([git, 'repack', '-qad'], work)
        if packed:
            run([git, 'fast-import', '--quiet'], work, blobs(packed, 'packed'))
        if duplicated:
            run([git, 'fast-import', '--quiet'], work, blobs(duplicated, 'duplicated'))
            ids = run([git, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)'], work)
            wanted = [line.split()[0] for line in ids.decode().splitlines() if line.endswith(' blob')]
            run([git, 'pack-objects', '-q', '.git/objects/pack/pack'], work, ('\n'.join(wanted) + '\n').encode())
        if loose:
            src = base / 'loose'
            src.mkdir()
            paths = []
            for i in range(loose):
                p = src / str(i)
                p.write_text(f'loose {i}\n')
                paths.append(str(p))
            run([git, 'hash-object', '-w', '--stdin-paths'], work, ('\n'.join(paths) + '\n').encode())
            shutil.rmtree(src)
        if local:
            (work / 'local').write_text('local\n')
            run([git, 'add', 'local'], work)
            run([git, 'commit', '-qm', 'local'], work)
        for i in range(moved):
            (origin / 'a').write_text(f'a {i}\n')
            run([git, 'commit', '-qam', f'next {i}'], origin)
        return work

    rows = []

    def head_of(work):
        p = subprocess.run([git, 'rev-parse', 'HEAD'], cwd=work, capture_output=True)
        if p.returncode == 0:
            return p.stdout.strip().decode()
        # A core.abbrev value Git refuses stops rev-parse as well: read HEAD's files.
        head = (work / '.git/HEAD').read_text().strip()
        return (work / '.git' / head[5:]).read_text().strip() if head.startswith('ref: ') else head

    def unnamed(text):
        """Git's text without the config file and line it names, which den does not name."""
        return re.sub(r" in file '?[^ ':]+'?(?: at line [0-9]+)?", '', text)

    def row(name, argv, setup=None, abbrev=None, stated=False, digits=None, **shape):
        """argv is one command, a list of commands run one after another, or a
        function of what setup returned (setup runs on the fixture before it is
        copied; it may name another cwd and a HEAD Git must reach). With digits,
        every abbreviated name in Git's stdout must have that many digits."""
        if a.filter not in name:
            return
        work = fixture(name, **shape)
        context = setup(work) if setup else {}
        if abbrev is not None:
            run([git, 'config', 'core.abbrev', abbrev], work)
        commands = argv(context) if callable(argv) else argv
        if isinstance(commands[0], str):
            commands = [commands]
        cwd = context.get('cwd', work)
        # Both tools run at the same paths: Git on the fixture, then den on a
        # fresh copy of it put back in the same place.
        pristine = out / (name + '-pristine')
        shutil.copytree(work.parent, pristine, symlinks=True)
        results = {}
        for label, tool in (('git', git), ('den', den)):
            if label == 'den':
                shutil.rmtree(work.parent)
                shutil.copytree(pristine, work.parent, symlinks=True)
            codes, stdout, stderr = [], '', ''
            for command in commands:
                p = subprocess.run([tool, *command], cwd=cwd, capture_output=True)
                codes.append(p.returncode)
                stdout += p.stdout.decode(errors='replace')
                stderr += p.stderr.decode(errors='replace')
            results[label] = dict(exit=codes[0] if len(codes) == 1 else codes, stdout=stdout, stderr=stderr,
                                  head=head_of(work))
        shutil.rmtree(pristine)
        g, d = results['git'], results['den']
        if 'head' in context:
            assert g['head'] == context['head'], (name, g['head'], context['head'])
        if digits is not None:
            found = re.findall(r'(?<![0-9a-f])[0-9a-f]{7,39}(?![0-9a-f])', g['stdout'])
            assert found and all(len(x) == digits for x in found), (name, digits, found)
        compared = dict(g, stderr=unnamed(g['stderr'])) if stated else g
        differs = [k for k in ('exit', 'stdout', 'stderr', 'head') if compared[k] != d[k]]
        ok = not differs
        note = ' (stated: no config file and line)' if stated else ''
        print(('PASS ' if ok else 'FAIL ') + f'abbrev-{name}{note}' +
              ''.join(f' {k}: git {compared[k]!r} den {d[k]!r}' for k in differs), flush=True)
        rows.append(dict(row=name, passed=ok, argv=commands, shape=shape, abbrev=abbrev, stated=stated, git=g, den=d))
        shutil.rmtree(work.parent)

    row('fetch-below-16384', ['fetch', 'origin'], packed=16000)
    row('fetch-at-16384', ['fetch', 'origin'], packed=16384)
    row('fetch-at-65536', ['fetch', 'origin'], packed=65536)
    row('fetch-loose-uncounted', ['fetch', 'origin'], packed=8000, loose=9000)
    row('fetch-duplicates-counted', ['fetch', 'origin'], duplicated=8192)
    row('fetch-auto', ['fetch', 'origin'], packed=16384, config='auto')
    row('fetch-configured', ['fetch', 'origin'], packed=16384, config='7')
    row('fetch-configured-short', ['fetch', 'origin'], config='4')
    row('fetch-configured-long', ['fetch', 'origin'], config='10')
    row('pull-up-to-date', ['pull', 'origin', 'main'], packed=16384, moved=0)
    row('pull-fast-forward', ['pull', '--no-rebase', 'origin', 'main'], packed=16384)
    row('pull-merge', ['pull', '--no-rebase', 'origin', 'main'], packed=16384, local=True)
    row('checkout-detach', ['checkout', '--detach'], packed=16384, moved=0)
    row('reset-hard', ['reset', '--hard', 'HEAD'], packed=16384, moved=0)
    row('push-new-branch', ['push', 'origin', 'HEAD:refs/heads/topic'], packed=16384, moved=0, local=True)

    def names(work):
        listed = run([git, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)'], work)
        return listed.decode().split()

    def history(work):
        """Two commits over the base: f's lines come from neither root."""
        (work / 'f').write_text('one\ntwo\n')
        run([git, 'add', 'f'], work)
        run([git, 'commit', '-qm', 'one'], work)
        with open(work / 'f', 'a') as handle:
            handle.write('three\n')
        run([git, 'commit', '-qam', 'two'], work)
        return {}

    def modify(work):
        (work / 'a').write_text('a\nchanged\n')
        return {}

    def detach(work):
        history(work)
        run([git, 'checkout', '-q', '--detach', 'HEAD~1'], work)
        return {}

    def shared(work):
        """A four-digit prefix two stored names begin with."""
        listed = sorted(names(work))
        return {'prefix': next(x[:4] for x, y in zip(listed, listed[1:]) if x[:4] == y[:4])}

    def colliding(work):
        """An empty commit on HEAD and a content for `a`, each found by hashing
        candidates until its seven-digit prefix begins a stored object's name."""
        prefixes = {name[:7] for name in names(work)}
        tree = run([git, 'rev-parse', 'HEAD^{tree}'], work).decode().strip()
        parent = run([git, 'rev-parse', 'HEAD'], work).decode().strip()
        author = run([git, 'var', 'GIT_AUTHOR_IDENT'], work).decode().strip()
        committer = run([git, 'var', 'GIT_COMMITTER_IDENT'], work).decode().strip()
        for n in itertools.count():
            message = f'collide {n}'
            body = f'tree {tree}\nparent {parent}\nauthor {author}\ncommitter {committer}\n\n{message}\n'.encode()
            commit = hashlib.sha1(b'commit %d\0' % len(body) + body).hexdigest()
            if commit[:7] in prefixes:
                break
        for n in itertools.count():
            content = f'a\ncollide {n}\n'.encode()
            if hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()[:7] in prefixes:
                break
        return {'message': message, 'commit': commit, 'content': content}

    def collided(work):
        """colliding's commit made by Git, at the name predicted."""
        found = colliding(work)
        run([git, 'commit', '-q', '--allow-empty', '-m', found['message']], work)
        assert run([git, 'rev-parse', 'HEAD'], work).decode().strip() == found['commit']
        return found

    def submodule(source, superproject, moved):
        """Add SOURCE as submodule `s` of SUPERPROJECT; with MOVED, commit it and
        check the submodule out one commit back."""
        run([git, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', source, 's'], superproject)
        if moved:
            run([git, 'commit', '-qm', 'add s'], superproject)
            run([git, 'checkout', '-q', 'HEAD~1'], superproject / 's')

    def small(path):
        run([git, 'init', '-q', path], path.parent)
        for key, value in (('maintenance.auto', 'false'), ('gc.auto', '0')):
            run([git, 'config', key, value], path)
        history(path)
        return path

    def large_super(moved):
        """The fixture as the superproject of a small repository."""
        def setup(work):
            submodule(small(work.parent / 'sub'), work, moved)
            return {}
        return setup

    def large_sub(moved):
        """The fixture, with an annotated tag one commit back, as the submodule of
        a small superproject; the row runs in the superproject."""
        def setup(work):
            history(work)
            run([git, 'tag', '-a', '-m', 'v1', 'v1', 'HEAD~1'], work)
            superproject = small(work.parent / 'super')
            submodule(work, superproject, moved)
            if not moved:
                run([git, 'commit', '-qm', 'add s'], superproject)
            return {'cwd': superproject}
        return setup

    # den#197: the starting length, below 16,384 and over 65,536 packed objects.
    for packed, where in ((16000, 'below-16384'), (65536, 'over-65536')):
        local = dict(packed=packed, moved=0)
        row(f'diff-index-{where}', ['diff'], setup=modify, **local)
        row(f'log-oneline-{where}', ['log', '--oneline', '-3'], setup=history, **local)
        row(f'show-oneline-{where}', ['show', '-s', '--oneline', 'HEAD'], setup=history, **local)
        row(f'log-format-{where}', ['log', '--format=%h %p %t', '-3'], setup=history, **local)
        row(f'log-patch-{where}', ['log', '-p', '-2'], setup=history, **local)
        row(f'show-patch-{where}', ['show', 'HEAD'], setup=history, **local)
        row(f'rev-parse-short-{where}', ['rev-parse', '--short', 'HEAD'], **local)
        row(f'stash-message-{where}', [['stash'], ['stash', 'list']], setup=modify, **local)
        row(f'ambiguous-hint-{where}', lambda c: ['rev-parse', c['prefix']], setup=shared, **local)
        row(f'commit-summary-{where}', ['commit', '--allow-empty', '-m', 'empty'], **local)
        row(f'status-detached-{where}', ['status'], setup=detach, **local)
        row(f'blame-{where}', ['blame', '-s', 'f'], setup=history, **local)
        row(f'blame-boundary-{where}', ['blame', '-s', 'a'], **local)
        row(f'submodule-new-{where}', ['diff', '--cached', '--submodule=log'], setup=large_super(False), **local)
        row(f'submodule-diff-{where}', ['diff', '--submodule=log'], setup=large_super(True), **local)
        row(f'submodule-status-{where}', ['submodule', 'status'], setup=large_sub(False), **local)
        row(f'submodule-diff-large-sub-{where}', ['diff', '--submodule=log'], setup=large_sub(True), **local)

    # den#110: the eight-digit band's two ends, 16,384 and 65,535 packed objects
    # (three of them the fixture's own pack's).
    for packed, where in ((16381, 'at-16384'), (65532, 'at-65535')):
        local = dict(packed=packed, moved=0, digits=8)
        row(f'log-oneline-{where}', ['log', '--oneline', '-3'], setup=history, **local)
        row(f'log-format-{where}', ['log', '--format=%h %p %t', '-3'], setup=history, **local)
        row(f'log-patch-{where}', ['log', '-p', '-2'], setup=history, **local)
        row(f'show-oneline-{where}', ['show', '-s', '--oneline', 'HEAD'], setup=history, **local)
        row(f'show-patch-{where}', ['show', 'HEAD'], setup=history, **local)

    # Uniqueness at Git's default length (seven below 16,384): Git prints eight.
    below = dict(packed=16000, moved=0)
    row('unique-commit-summary', lambda c: ['commit', '--allow-empty', '-m', c['message']],
        setup=lambda w: dict(colliding(w), head=colliding(w)['commit']), **below)

    def detached_at(work):
        found = collided(work)
        run([git, 'checkout', '-q', '--detach', found['commit']], work)
        return found

    def changed(work):
        found = colliding(work)
        (work / 'a').write_bytes(found['content'])
        return found

    def stashed(work):
        found = collided(work)
        modify(work)
        return found

    row('unique-status-detached', ['status'], setup=detached_at, **below)
    row('unique-diff-index', ['diff'], setup=changed, **below)
    row('unique-log-oneline', ['log', '--oneline', '-2'], setup=collided, **below)
    row('unique-rev-parse-short', ['rev-parse', '--short', 'HEAD'], setup=collided, **below)
    row('unique-stash', [['stash'], ['stash', 'list']], setup=stashed, **below)
    row('unique-hint', lambda c: ['rev-parse', c['commit'][:7]], setup=collided, **below)

    # core.abbrev's values.
    row('config-auto-log', ['log', '--oneline', '-3'], setup=history, abbrev='auto', **below)
    row('config-auto-diff', ['diff'], setup=modify, abbrev='auto', **below)
    row('config-auto-stash', [['stash'], ['stash', 'list']], setup=modify, abbrev='auto', **below)
    row('config-auto-blame', ['blame', '-s', 'f'], setup=history, abbrev='auto', **below)
    row('config-auto-rev-parse-over-65536', ['rev-parse', '--short', 'HEAD'], abbrev='auto', packed=65536, moved=0)
    row('config-no-rev-parse', ['rev-parse', '--short', 'HEAD'], abbrev='no', **below)
    row('config-no-log', ['log', '--oneline', '-3'], setup=history, abbrev='no', **below)
    row('config-off-commit-summary', ['commit', '--allow-empty', '-m', 'empty'], abbrev='off', **below)
    row('config-false-diff', ['diff'], setup=modify, abbrev='false', **below)
    row('config-12-rev-parse', ['rev-parse', '--short', 'HEAD'], abbrev='12', **below)
    row('config-12-commit-summary', ['commit', '--allow-empty', '-m', 'empty'], abbrev='12', **below)
    row('config-41-rev-parse', ['rev-parse', '--short', 'HEAD'], abbrev='41', **below)
    row('config-0-rev-parse', ['rev-parse', '--short', 'HEAD'], abbrev='0', stated=True, **below)
    row('config-3-log', ['log', '--oneline', '-3'], setup=history, abbrev='3', stated=True, **below)
    row('config-yes-rev-parse', ['rev-parse', '--short', 'HEAD'], abbrev='yes', stated=True, **below)
    assert rows, 'empty selection'
    (out / 'summary.json').write_text(json.dumps(rows, indent=2) + '\n')
    failures = sum(not r['passed'] for r in rows)
    print(f'abbrev: {len(rows)} rows, {failures} failures; zero skips', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
