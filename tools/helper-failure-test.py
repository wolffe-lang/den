#!/usr/bin/env python3
"""den#190: a transport helper that cannot start answers as Git does.

Every cell runs the pinned Git and den on fresh copies of one fixture, under tools/env, and passes when den's exit
status, stdout and stderr (the cell's directory written as $W) and the cell's whole tree (every path, .git
included, by kind and content) equal Git's. Fixture, made with Git alone: a bare src.git two commits ahead of a
clone `clone` (origin configured, one behind), a work repository w, and an empty bare dst.git.

In every cell where a helper is missing, PATH is a private directory holding only `touch`: no git-upload-pack, no
git-receive-pack, no ssh. tools/env sets no GIT_SSH or GIT_SSH_COMMAND, and the fixture sets no core.sshCommand.
Git's global configuration is tools/env's, whose init.templateDir is an empty template: the relocated oracle's
"templates not found" warning does not arise.

Rows:
  helper-file-explicit   the helper given as a path that does not exist (--upload-pack= / --receive-pack=, or
                         remote.origin.uploadpack / receivepack), over file://: clone, clone -q, fetch -q URL
                         SRC:DST, fetch -q origin with and without an earlier FETCH_HEAD, pull --ff-only, push -q
                         URL, push -q origin, ls-remote URL and ls-remote with a plain path
  helper-file-parent-not-directory  the explicit helper's parent component is a regular file, not a directory;
                         the same ten commands, full output/status/tree comparisons on both tiers
  helper-file-default    the same commands with no helper on PATH; Git runs on a private copy of its exec path
                         without git-upload-pack and git-receive-pack
  helper-ssh-url         the same commands (without the plain path) over ssh://localhost/..., no ssh on PATH
  helper-ssh-scp         the same over localhost:..., no ssh on PATH
  helper-quoting-path    ls-remote with a missing helper and a repository path holding each of ', a space,
                         $(touch SENT), `touch SENT`, ;touch SENT;, a newline and !; fetch -q origin (the plain
                         path) and push -q file://URL with one path holding all seven. Equal to Git's, and no
                         sentinel from either tool
  helper-quoting-program the seven in the helper's program word, over ls-remote. Git runs that word as shell text
                         (its sentinels appear); den keeps it one literal word. den's exit 128 and stderr must equal
                         the shell's own line for the literal word, /bin/sh -c "<sq prog> <sq path>" "<prog>
                         <sq path>", followed by Git's paragraph, with no sentinel; a newline in the word is den's
                         named refusal before anything runs (exit 2, `den: wire: invalid`). Git's answer is printed
                         beside it and not compared
  helper-started-once    a helper that starts, appends one byte to a counter and exits 3, over ls-remote, fetch -q
                         origin and push -q URL: each tool runs it exactly once, and den's answer equals Git's
  helper-present         clone -q, fetch -q origin, push -q URL and ls-remote with the helpers on PATH (tools/env's):
                         exit, output, and each repository's refs, HEAD and checked-out files equal to Git's

Each row prints den's and Git's largest CPU (user + system) and peak resident set over its cells, read from
tools/minimal-parent.c, beside that parent's floor: a reading, not a bound.
"""
import argparse
import hashlib
import json
import os
import runpy
import shutil
import subprocess
from pathlib import Path

true_program = runpy.run_path(str(Path(__file__).with_name('measurement-command.py')))['true_program']

PARAGRAPH = ('fatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights\n'
             'and the repository exists.\n')
MISSING_UP, MISSING_RP = '/nonexistent/git-upload-pack', '/nonexistent/git-receive-pack'
SPECIALS = (('quote', "q'uote"), ('space', 'sp ace'), ('dollar', 'd$(touch SENT-dollar)'),
            ('backquote', 'b`touch SENT-back`'), ('semicolon', 's;touch SENT-semi;'), ('newline', 'n\nl'),
            ('bang', 'ex!cl'))
COMBINED = ' '.join(text for _, text in SPECIALS)


def sq(text):
    """Git's sq_quote: the word in single quotes, each ' and ! as '\\'' and '\\!'."""
    return "'" + ''.join("'\\" + c + "'" if c in "'!" else c for c in text) + "'"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--den', help="another den binary to hold to Git (default: the tier's build)")
    parser.add_argument('--observe', action='store_true', help='print every cell as read')
    parser.add_argument('--only', choices=('helper-file-parent-not-directory',))
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    den = a.den or str(root / 'target' / a.tier / 'den')
    git = os.environ['DEN_GIT']
    out = root / 'target' / 'runs' / ('helper-failure-' + a.tier)
    # The cells' trees stay out of target/runs, which CI uploads as evidence; the quoting cells' names hold a
    # newline and shell syntax, and are removed when the run ends.
    trees = root / 'target' / ('helper-failure-' + a.tier)
    for d in (out, trees):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    # The cells live inside den's own work tree (target/): discovery stops at the cells' root, so a command run
    # outside a cell's repository finds none, as it would anywhere else (git(1) GIT_CEILING_DIRECTORIES).
    full = dict(os.environ, GIT_CEILING_DIRECTORIES=str(trees))
    binary = trees / 'bin'
    binary.mkdir()
    os.symlink(shutil.which('touch', path='/usr/bin:/bin'), binary / 'touch')
    exec_path = full['GIT_EXEC_PATH']
    private = trees / 'exec-nohelper'
    private.mkdir()
    for entry in sorted(os.listdir(exec_path)):
        if entry not in ('git-upload-pack', 'git-receive-pack'):
            os.symlink(os.path.join(exec_path, entry), private / entry)
    parent = trees / 'minimal-parent'
    subprocess.run(['cc', '-O2', '-o', str(parent), str(root / 'tools/minimal-parent.c')], check=True)
    report = trees / 'usage'

    def run(args, cwd, ok=True):
        p = subprocess.run([git, *args], cwd=cwd, env=full, capture_output=True, timeout=120)
        if ok:
            assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p

    def measured(argv, cwd, env):
        report.unlink(missing_ok=True)
        with open(trees / 'o.tmp', 'wb') as o, open(trees / 'e.tmp', 'wb') as e:
            p = subprocess.run([str(parent), '--evict', str(report), *argv], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=o, stderr=e, timeout=120)
        assert p.returncode == 0, ('minimal parent', p.returncode)
        status, maxrss, user, system, _ = report.read_text().split()
        result = dict(exit=int(status), stdout=(trees / 'o.tmp').read_bytes(), stderr=(trees / 'e.tmp').read_bytes(),
                      cpu=float(user) + float(system), kib=int(maxrss))
        with (out / 'captures.jsonl').open('a') as capture:
            capture.write(json.dumps(dict(argv=argv, cwd=str(cwd), **{
                k: v.hex() if isinstance(v, bytes) else v for k, v in result.items()})) + '\n')
        return result

    floor = min(measured([true_program()], trees, full)['kib'] for _ in range(3))

    def env_for(missing, tool, default=False):
        env = dict(full)
        if missing:
            env['PATH'] = str(binary)
        if default and tool == 'git':
            env['GIT_EXEC_PATH'] = str(private)
        return env

    def tree(work):
        """The cell's whole tree, by kind and content, with the cell's own path in any content written as $W."""
        rows = []
        for p in sorted(work.rglob('*')):
            rel = p.relative_to(work).as_posix()
            if p.is_symlink():
                rows.append((rel, 'link', os.readlink(p).replace(str(work), '$W')))
            elif p.is_dir():
                rows.append((rel, 'dir', ''))
            else:
                body = p.read_bytes().replace(str(work).encode(), b'$W')
                rows.append((rel, 'file', hashlib.sha256(body).hexdigest()))
        return hashlib.sha256(repr(rows).encode()).hexdigest()[:16]

    seed = trees / 'seed'
    run(['init', '-q', '--bare', '-b', 'main', str(seed / 'src.git')], trees)
    run(['init', '-q', '-b', 'main', str(seed / 'w')], trees)
    (seed / 'w/a.txt').write_text('a\n')
    run(['add', 'a.txt'], seed / 'w')
    run(['commit', '-q', '-m', 'one'], seed / 'w')
    run(['push', '-q', str(seed / 'src.git'), 'main'], seed / 'w')
    (seed / 'w/a.txt').write_text('a2\n')
    run(['commit', '-q', '-am', 'two'], seed / 'w')
    run(['push', '-q', str(seed / 'src.git'), 'main'], seed / 'w')
    run(['clone', '-q', str(seed / 'src.git'), str(seed / 'clone')], trees)
    run(['reset', '-q', '--hard', 'HEAD~1'], seed / 'clone')
    run(['update-ref', 'refs/remotes/origin/main', 'HEAD'], seed / 'clone')
    run(['init', '-q', '--bare', '-b', 'main', str(seed / 'dst.git')], trees)

    def commands(case, work):
        """(name, cwd, argv, config, FETCH_HEAD first) for one case in cell directory WORK."""
        if case.startswith('file'):
            def url(name):
                return 'file://' + str(work / name)
        elif case == 'ssh-url':
            def url(name):
                return 'ssh://localhost' + str(work / name)
        else:
            def url(name):
                return 'localhost:' + str(work / name)
        explicit = case in ('file-explicit', 'file-parent-not-directory')
        missing_up = str(work / 'notdir/git-upload-pack') if case == 'file-parent-not-directory' else MISSING_UP
        missing_rp = str(work / 'notdir/git-receive-pack') if case == 'file-parent-not-directory' else MISSING_RP
        up = ['--upload-pack=' + missing_up] if explicit else []
        rp = ['--receive-pack=' + missing_rp] if explicit else []
        cfg = {'remote.origin.url': url('src.git')}
        if explicit:
            cfg.update({'remote.origin.uploadpack': missing_up, 'remote.origin.receivepack': missing_rp})
        rows = [('clone-q', '.', ['clone', '-q', *up, url('src.git'), 'out'], {}, False),
                ('clone', '.', ['clone', *up, url('src.git'), 'out'], {}, False),
                ('fetch-url', 'clone', ['fetch', '-q', *up, url('src.git'), 'refs/heads/main:refs/remotes/origin/main'],
                 {}, False),
                ('fetch-remote', 'clone', ['fetch', '-q', 'origin'], cfg, False),
                ('fetch-head-kept', 'clone', ['fetch', '-q', 'origin'], cfg, True),
                ('pull', 'clone', ['pull', '--ff-only'], cfg, False),
                ('push-url', 'w', ['push', '-q', *rp, url('dst.git'), 'main'], {}, False),
                ('push-remote', 'clone', ['push', '-q', 'origin', 'HEAD:refs/heads/side'], cfg, False),
                ('ls-remote', '.', ['ls-remote', *up, url('src.git')], {}, False)]
        if case.startswith('file'):
            rows.append(('ls-remote-path', '.', ['ls-remote', *up, str(work / 'src.git')], {}, False))
        return rows

    def prepare(work, cfg, fetch_head):
        shutil.copytree(seed, work, symlinks=True)
        for key, value in cfg.items():
            run(['config', key, value], work / 'clone')
        if fetch_head:
            (work / 'clone/.git/FETCH_HEAD').write_text('0' * 40 + '\t\tbranch main of earlier\n')

    def compare(label, g, d, gw, dw, gb, db, extra=()):
        wrong = list(extra)
        gs, ds = g['stderr'].replace(str(gw).encode(), b'$W'), d['stderr'].replace(str(dw).encode(), b'$W')
        if (d['exit'], d['stdout'], ds) != (g['exit'], g['stdout'], gs):
            wrong.append('%s: den %d %r, git %d %r' % (label, d['exit'], ds[:160], g['exit'], gs[:160]))
        if tree(dw) != tree(gw):
            wrong.append(label + ': tree differs from git')
        if a.observe:
            print(f"OBSERVE {label} git={g['exit']} den={d['exit']} wrong={wrong or '-'}", flush=True)
        return wrong

    summary, failed = [], 0

    def row(name, notes, cells, costs):
        nonlocal failed
        den_cpu = max(c[1]['cpu'] for c in costs) if costs else 0
        git_cpu = max(c[0]['cpu'] for c in costs) if costs else 0
        den_kib = max(c[1]['kib'] for c in costs) if costs else 0
        git_kib = max(c[0]['kib'] for c in costs) if costs else 0
        line = '%s helper-%s-%s %d cells%s' % ('FAIL' if notes else 'PASS', name, a.tier, cells,
                                              (': ' + '; '.join(notes)) if notes else '')
        print(line[:2000], flush=True)
        print(f'  COST helper-{name}-{a.tier}: den cpu max {den_cpu * 1000:.1f} ms peak max {den_kib} KiB; '
              f'git cpu max {git_cpu * 1000:.1f} ms peak max {git_kib} KiB; floor {floor} KiB', flush=True)
        summary.append(line)
        failed += bool(notes)

    for case, name in (('file-explicit', 'file-explicit'), ('file-default', 'file-default'), ('ssh-url', 'ssh-url'),
                       ('ssh-scp', 'ssh-scp'), ('file-parent-not-directory', 'file-parent-not-directory')):
        if a.only and 'helper-' + name != a.only:
            continue
        notes, costs, cells = [], [], 0
        for index, (command, cwd, _, _, _) in enumerate(commands(case, Path('/x'))):
            got = {}
            for tool, exe in (('git', git), ('den', den)):
                work = trees / 'cells' / f'{case}.{command}.{tool}'
                _, _, args, cfg, fetch_head = commands(case, work)[index]
                prepare(work, cfg, fetch_head)
                if case == 'file-parent-not-directory':
                    (work / 'notdir').write_text('a regular file, not a directory\n')
                before = tree(work)
                r = measured([exe, *args], work / cwd, env_for(True, tool, case == 'file-default'))
                got[tool] = (r, work, before)
            (g, gw, gb), (d, dw, db) = got['git'], got['den']
            notes += compare(command, g, d, gw, dw, gb, db)
            costs.append((g, d))
            cells += 1
        row(name, notes, cells, costs)

    if a.only:
        (out / 'summary.txt').write_text('\n'.join(summary) + '\n')
        print('helper-failure %s: %d/%d rows pass' % (a.tier, len(summary) - failed, len(summary)), flush=True)
        raise SystemExit(1 if failed else 0)

    # quoting, the repository path: equal to Git's, no sentinel
    notes, costs, cells = [], [], 0
    quoting = trees / 'quoting'
    for label, text in SPECIALS:
        got = {}
        for tool, exe in (('git', git), ('den', den)):
            work = quoting / f'path-{label}.{tool}'
            run(['init', '-q', '--bare', str(work / text / 'src.git')], trees)
            before = tree(work)
            r = measured([exe, 'ls-remote', '--upload-pack=' + MISSING_UP, str(work / text / 'src.git')], work,
                         env_for(True, tool))
            got[tool] = (r, work, before)
        (g, gw, gb), (d, dw, db) = got['git'], got['den']
        sentinels = sorted(str(p.relative_to(quoting)) for w in (gw, dw) for p in w.rglob('SENT-*'))
        notes += compare('ls-remote ' + label, g, d, gw, dw, gb, db,
                         ['ls-remote %s: sentinels %s' % (label, sentinels)] if sentinels else [])
        costs.append((g, d))
        cells += 1
    for command in ('fetch-remote', 'push-url'):
        got = {}
        for tool, exe in (('git', git), ('den', den)):
            work = quoting / f'path-all.{command}.{tool}'
            shutil.copytree(seed, work / COMBINED, symlinks=True)
            base = work / COMBINED
            if command == 'fetch-remote':
                run(['config', 'remote.origin.url', str(base / 'src.git')], base / 'clone')
                run(['config', 'remote.origin.uploadpack', MISSING_UP], base / 'clone')
                cwd, args = base / 'clone', ['fetch', '-q', 'origin']
            else:
                # den's push takes a plain path for a remote's name; a file:// URL is a URL to both tools
                cwd, args = base / 'w', ['push', '-q', '--receive-pack=' + MISSING_RP, 'file://' + str(base / 'dst.git'),
                                         'main']
            before = tree(work)
            r = measured([exe, *args], cwd, env_for(True, tool))
            got[tool] = (r, work, before)
        (g, gw, gb), (d, dw, db) = got['git'], got['den']
        sentinels = sorted(str(p.relative_to(quoting)) for w in (gw, dw) for p in w.rglob('SENT-*'))
        notes += compare(command + ' all', g, d, gw, dw, gb, db,
                         ['%s all: sentinels %s' % (command, sentinels)] if sentinels else [])
        costs.append((g, d))
        cells += 1
    row('quoting-path', notes, cells, costs)

    # quoting, the program word: den against the shell's own line for the literal word
    notes, costs, cells = [], [], 0
    for label, text in SPECIALS:
        prog = '/nonexistent/' + text
        got = {}
        for tool, exe in (('git', git), ('den', den)):
            work = quoting / f'program-{label}.{tool}'
            run(['init', '-q', '--bare', str(work / 'src.git')], trees)
            before = tree(work)
            r = measured([exe, 'ls-remote', '--upload-pack=' + prog, str(work / 'src.git')], work,
                         env_for(True, tool))
            got[tool] = (r, work, before)
        (g, gw, gb), (d, dw, db) = got['git'], got['den']
        repo = str(dw / 'src.git')
        expected = subprocess.run(['/bin/sh', '-c', sq(prog) + ' ' + sq(repo), prog + ' ' + sq(repo)], cwd=dw,
                                  env=env_for(True, 'den'), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, timeout=60).stderr + PARAGRAPH.encode()
        den_sentinels = sorted(p.name for p in dw.rglob('SENT-*'))
        wrong = []
        # A newline in a helper value is refused before anything runs (den's named refusal, as for any
        # service value): no shell, no sentinel, nothing written.
        want = (2, b'', b'den: wire: invalid\n') if '\n' in text else (128, b'', expected)
        if (d['exit'], d['stdout'], d['stderr']) != want:
            wrong.append('program %s: den %d %r, the literal word wants %d %r' % (label, d['exit'], d['stderr'][:160],
                                                                               want[0], want[2][:160]))
        if den_sentinels:
            wrong.append('program %s: den left %s' % (label, den_sentinels))
        if tree(dw) != db:
            wrong.append('program %s: den changed its tree' % label)
        print('  GIT-BESIDE program %s: git %d %r sentinels %s' % (
            label, g['exit'], g['stderr'].replace(str(gw).encode(), b'$W')[:160],
            sorted(p.name for p in gw.rglob('SENT-*'))), flush=True)
        notes += wrong
        costs.append((g, d))
        cells += 1
    row('quoting-program', notes, cells, costs)
    shutil.rmtree(quoting)

    # a helper that starts and exits 3 runs once in each tool
    notes, costs, cells = [], [], 0
    for command in ('ls-remote', 'fetch-remote', 'push-url'):
        got, counts = {}, {}
        for tool, exe in (('git', git), ('den', den)):
            work = trees / 'started' / f'{command}.{tool}'
            prepare(work, {}, False)
            helper = work / 'helper'
            helper.write_text('#!/bin/sh\nprintf x >> "' + str(work / 'count') + '"\nexit 3\n')
            helper.chmod(0o755)
            if command == 'ls-remote':
                cwd, args = work, ['ls-remote', '--upload-pack=' + str(helper), 'file://' + str(work / 'src.git')]
            elif command == 'fetch-remote':
                run(['config', 'remote.origin.url', 'file://' + str(work / 'src.git')], work / 'clone')
                run(['config', 'remote.origin.uploadpack', str(helper)], work / 'clone')
                cwd, args = work / 'clone', ['fetch', '-q', 'origin']
            else:
                cwd, args = work / 'w', ['push', '-q', '--receive-pack=' + str(helper),
                                         'file://' + str(work / 'dst.git'), 'main']
            before = tree(work)
            r = measured([exe, *args], cwd, env_for(True, tool))
            counts[tool] = len((work / 'count').read_text()) if (work / 'count').exists() else 0
            got[tool] = (r, work, before)
        (g, gw, gb), (d, dw, db) = got['git'], got['den']
        extra = [] if counts == {'git': 1, 'den': 1} else ['%s: runs %s' % (command, counts)]
        notes += compare(command, g, d, gw, dw, gb, db, extra)
        costs.append((g, d))
        cells += 1
    row('started-once', notes, cells, costs)

    # the helpers present: a guard that the success path is unchanged. A clone den writes is not Git's byte for byte
    # (its index and config differ), so this row compares what a user reads: exit, output, and each repository's
    # refs, HEAD and checked-out files.
    def state(work):
        rows = []
        for repo in sorted(p.parent if p.name == '.git' else p for p in list(work.glob('*/.git')) +
                           list(work.glob('*.git'))):
            refs = run(['for-each-ref', '--format=%(refname) %(objectname)'], repo).stdout
            head = run(['rev-parse', '-q', '--verify', 'HEAD'], repo, ok=False).stdout
            files = sorted((p.relative_to(repo).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
                           for p in repo.rglob('*') if p.is_file() and '.git' not in p.relative_to(repo).parts
                           and repo.suffix != '.git')
            rows.append((repo.name, refs, head, files))
        return rows

    notes, costs, cells = [], [], 0
    for command in ('clone-q', 'fetch-remote', 'push-url', 'ls-remote'):
        got = {}
        for tool, exe in (('git', git), ('den', den)):
            work = trees / 'present' / f'{command}.{tool}'
            cfg = {'remote.origin.url': 'file://' + str(work / 'src.git')} if command == 'fetch-remote' else {}
            prepare(work, cfg, False)
            args = next(c[2] for c in commands('file-default', work) if c[0] == command)
            cwd = next(c[1] for c in commands('file-default', work) if c[0] == command)
            r = measured([exe, *args], work / cwd, env_for(False, tool))
            got[tool] = (r, work)
        (g, gw), (d, dw) = got['git'], got['den']
        gs, ds = g['stderr'].replace(str(gw).encode(), b'$W'), d['stderr'].replace(str(dw).encode(), b'$W')
        if (d['exit'], d['stdout'], ds) != (g['exit'], g['stdout'], gs):
            notes.append('%s: den %d %r, git %d %r' % (command, d['exit'], ds[:160], g['exit'], gs[:160]))
        if state(dw) != state(gw):
            notes.append(command + ': refs, HEAD or checked-out files differ from git')
        costs.append((g, d))
        cells += 1
    row('present', notes, cells, costs)

    (out / 'summary.txt').write_text('\n'.join(summary) + '\n')
    print('helper-failure %s: %d/%d rows pass' % (a.tier, len(summary) - failed, len(summary)), flush=True)
    raise SystemExit(1 if failed else 0)


if __name__ == '__main__':
    main()
