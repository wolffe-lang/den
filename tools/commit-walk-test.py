"""The first quiet refresh checks the index paths, not directory contents.

Run under tools/env. Count the production scan in the commit client. Restore
.git on the same files so Git and den see the same inode and timestamps.
"""
import argparse
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
fixture = runpy.run_path(str(ROOT / 'tools/commit-head-test.py'))
git = fixture['git']
git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
args = argparse.ArgumentParser()
args.add_argument('--tier', choices=('native', 'release'), required=True)
tier = args.parse_args().tier
client = ROOT / 'target' / tier / 'commit-client'
den = client.with_name('den')
out = ROOT / 'target/runs' / ('commit-walk-' + tier)
if out.exists():
    shutil.rmtree(out)
out.mkdir(parents=True)
failed = 0


def row(name, ok, detail):
    global failed
    print('PASS' if ok else 'FAIL', 'commit-refresh-' + name, detail, flush=True)
    failed += int(not ok)


def drop():
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


def counted(repo, unprivileged=False):
    p = subprocess.run([client, 'walk-count', *fixture['COMMAND']], cwd=repo, capture_output=True,
                       preexec_fn=drop if unprivileged and os.geteuid() == 0 else None)
    match = re.fullmatch(rb'walk (\d+) (\d+) (\d+) (\d+) (\d+)\n', p.stdout)
    assert match, (p.returncode, p.stdout, p.stderr)
    return tuple(map(int, match.groups())), p.returncode, p.stderr


def state(repo):
    admin = repo / '.git'
    return [(admin / f).read_bytes() for f in ('index', 'HEAD', 'refs/heads/main', 'COMMIT_EDITMSG',
                                               'logs/HEAD', 'logs/refs/heads/main')]


def parity(repo, dirty=()):
    backup = repo.parent / 'backup'
    shutil.copytree(repo / '.git', backup)
    expected = fixture['observe'](repo, os.environ['DEN_GIT'])
    assert expected['status'] == 0 and not expected['stdout'] and not expected['stderr']
    wanted = state(repo)
    for tool in (den, client):
        shutil.rmtree(repo / '.git')
        shutil.copytree(backup, repo / '.git')
        if tool == den:
            assert fixture['observe'](repo, den) == expected
        else:
            counts, code, err = counted(repo)
            assert code == 0 and not err, (code, err)
        assert wanted == state(repo) and not list((repo / '.git').rglob('*.lock'))
        if dirty:
            assert git(repo, 'diff', '--name-only').decode().splitlines() == list(dirty)
    shutil.rmtree(repo / '.git')
    backup.rename(repo / '.git')
    return counts


def warm():
    repo = fixture['staged'](out)
    index = repo / '.git/index'
    files = git(repo, 'ls-files').decode().splitlines()
    directories = {str(p) for f in files for p in Path(f).parents if str(p) != '.'}
    assert (len(files), len(directories)) == (12000, 5000)
    assert index.stat().st_mtime_ns // 10**9 > max((repo / f).stat().st_mtime_ns for f in files) // 10**9
    for suffix in ('', '-untracked'):
        if suffix:
            extra = repo / 'd000/s0/not-tracked/inner'
            extra.mkdir(parents=True)
            (extra / 'other').write_text('untracked\n')
        listings, names, stats, probes, kept = parity(repo)
        row('directory-opens' + suffix, listings == 0, f'listings={listings} expected=0')
        row('directory-reads' + suffix, names == 0, f'names={names} expected=0')
        row('stat-budget' + suffix, stats == len(files) + len(directories), f'stats={stats} expected=17000')
        row('attribute-probes' + suffix, probes == len(directories), f'probes={probes} expected=5000')
        row('walk-parity' + suffix, kept == 0, f'records={kept} expected=0')
    # A stat-only mismatch in the last directory must not restart the walk.
    last = repo / files[-1]
    t = last.stat().st_mtime_ns
    os.utime(last, ns=(t-3_000_000_000, t-3_000_000_000))
    listings, _, stats, probes, kept = parity(repo)
    row('late-mismatch', listings == 0 and kept == 1 and stats == 17000 and probes == 5000,
        f'listings={listings} records={kept} stats={stats} probes={probes}')
    os.utime(last, ns=(t, t))
    # Restore the seed's stat cache after changing the last file's ctime.
    git(repo, 'update-index', '-q', '--refresh')
    changed = set()
    for n in (1, 10, 100):
        dirty = files[len(files)//n-1::len(files)//n]
        assert len(dirty) == n and dirty[-1] == files[-1]
        for path in set(dirty) - changed:
            with (repo / path).open('ab') as body:
                body.write(b'unstaged change\n')
        changed = set(dirty)
        listings, _, stats, probes, kept = parity(repo, dirty)
        row('dirty-' + str(n), listings == 0 and kept == n and stats == 17000 and probes == 5000,
            f'listings={listings} records={kept} stats={stats} probes={probes}')
    # A commit in the second of its add: files as young as the index are read, and the rest looked at as before.
    old = index.stat().st_mtime_ns
    newest = max((repo / f).stat().st_mtime_ns for f in files) // 10**9
    young = [f for f in files if (repo / f).stat().st_mtime_ns // 10**9 == newest]
    os.utime(index, ns=(newest * 10**9, newest * 10**9))
    listings, _, stats, probes, kept = parity(repo, dirty)
    row('young-index', listings == 0 and kept == len(set(young) | set(dirty)) and stats == 17000 and probes == 5000,
        f'listings={listings} records={kept} young={len(young)} stats={stats} probes={probes}')
    os.utime(index, ns=(old, old))
    # The final indexed directory has a source absent from the worktree.
    # A preflight can detect this without probing any earlier directory.
    attr = last.parent / '.gitattributes'
    attr.write_bytes(b'# no rules\n')
    listings, _, _, _, kept = parity(repo, dirty)
    row('late-untracked-attributes', listings == 0 and kept == 100,
        f'fallback={listings > 0} records={kept}')
    git(repo, 'add', str(attr.relative_to(repo)))
    future = attr.stat().st_mtime_ns + 3_000_000_000
    os.utime(index, ns=(future, future))
    attr.unlink()
    listings, _, _, probes, kept = parity(repo, sorted([*dirty, str(attr.relative_to(repo))]))
    row('indexed-preflight', listings > 0 and probes == 0, f'fallback={listings > 0} probes={probes}')


def staged_file(shape):
    repo = out / shape
    git(out, 'init', '-q', '-b', 'main', repo)
    git(repo, 'config', 'gc.auto', '0')
    git(repo, 'config', 'maintenance.auto', 'false')
    sub = repo / 'd'
    sub.mkdir()
    file = sub / 'f'
    file.write_bytes(b'first\n')
    git(repo, 'add', 'd/f')
    git(repo, 'commit', '-q', '-m', 'first')
    file.write_bytes(b'staged edit\n')
    git(repo, 'add', 'd/f')
    t = file.stat().st_mtime_ns + 3_000_000_000
    os.utime(repo / '.git/index', ns=(t, t))
    return repo, sub


def replaced_parent(shape):
    repo, sub = staged_file(shape)
    other = repo / 'elsewhere'
    sub.rename(other)
    if shape == 'symlink':
        # The formerly tracked file still has the same inode and metadata.
        # Do not examine any attributes through the replacement link.
        (other / '.gitattributes').write_bytes(b'[attr]custom text\n')
        sub.symlink_to('elsewhere')
    elif shape == 'file':
        sub.write_bytes(b'not a directory\n')
    listings, _, _, probes, _ = parity(repo)
    row('parent-' + shape, listings > 0 and probes == 0, f'fallback={listings > 0} probes={probes}')


def active_rule(rule, reason):
    # An untracked rule on an ancestor applies when refresh reads the file.
    # The terminal directory has no attributes file of its own.
    repo, sub = staged_file('active-' + rule)
    inner = sub / 'inner'
    inner.mkdir()
    leaf = inner / 'a'
    leaf.write_bytes(b'initial\n')
    git(repo, 'add', 'd/inner/a')
    t = leaf.stat().st_mtime_ns + 3_000_000_000
    os.utime(repo / '.git/index', ns=(t, t))
    before = state(repo)
    (sub / '.gitattributes').write_text('a ' + rule + '\n')
    leaf.write_bytes(b'unstaged edit\r\n')
    counts, code, err = counted(repo)
    expected = ('den: not yet implemented: worktree attributes: ' + reason + '\n').encode()
    ok = (counts[0] == 0 and code == 2 and err == expected and before == state(repo)
          and not list((repo / '.git').rglob('*.lock')))
    row('active-' + rule, ok, f'fallback={counts[0] > 0} exit={code} error={err!r}')


def guard(shape):
    repo, sub = staged_file(shape)
    attr = sub / '.gitattributes'
    reason = 'worktree attributes: not a regular file'
    if shape in ('regular', 'indexed'):
        attr.write_bytes(b'[attr]custom text\n')
        reason = 'worktree attributes: macro definition'
        if shape == 'indexed':
            git(repo, 'add', 'd/.gitattributes')
            attr.unlink()
    elif shape == 'denied':
        reason = 'worktree tracked path d/f: Permission denied'
    else:
        attr.symlink_to('missing' if shape == 'dangling' else '.')
    before = state(repo)
    if shape == 'denied':
        if os.geteuid() == 0:
            # Only the disposable fixture's administrative tree needs writes.
            for item in (repo / '.git').rglob('*'):
                os.lchown(item, 65534, 65534)
            os.lchown(repo / '.git', 65534, 65534)
        sub.chmod(0)
    try:
        counts, code, err = counted(repo, shape == 'denied')
    finally:
        sub.chmod(0o755)
    expected = ('den: not yet implemented: ' + reason + '\n').encode()
    ok = (counts[0] > 0 and code == 2 and err == expected and before == state(repo)
          and not list((repo / '.git').rglob('*.lock')))
    row('guard-' + shape, ok, f'fallback={counts[0] > 0} exit={code} error={err!r}')


def gone_tree():
    """A tree the index's record names has gone from the store: it is made again, whole, beside the changed one."""
    repo = out / 'gone-tree'
    repo.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    for name in ('kept/a', 'changed/b'):
        (repo / name).parent.mkdir()
        (repo / name).write_text(name + '\n')
        os.utime(repo / name, (1577836800, 1577836800))
    git(repo, 'add', '.')
    git(repo, 'commit', '-qm', 'base')
    (repo / 'changed/b').write_text('another body\n')
    git(repo, 'add', 'changed/b')
    tree = git(repo, 'rev-parse', 'HEAD:kept').decode().strip()
    (repo / '.git/objects' / tree[:2] / tree[2:]).unlink()
    later = (repo / 'changed/b').stat().st_mtime_ns + 3_000_000_000
    os.utime(repo / '.git/index', ns=(later, later))
    backup = repo.parent / 'gone-tree-backup'
    shutil.copytree(repo / '.git', backup)
    seen = []
    for tool in (os.environ['DEN_GIT'], den):
        shutil.rmtree(repo / '.git')
        shutil.copytree(backup, repo / '.git')
        seen.append((fixture['observe'](repo, tool), state(repo), git(repo, 'ls-tree', '-r', '-t', 'HEAD'),
                     subprocess.run(git_argv(os.environ['DEN_GIT'], 'fsck', '--full', '--strict'), cwd=repo,
                                    capture_output=True).returncode))
    row('gone-tree', seen[0] == seen[1] and seen[0][0]['status'] == 0 and tree.encode() in seen[1][2],
        f'same={seen[0] == seen[1]} status={seen[1][0]["status"]}')


active_rule('ident', 'ident at d/inner/a')
active_rule('text', 'text at d/inner/a (CR-LF conversion)')
for shape in ('symlink', 'file', 'missing'):
    replaced_parent(shape)
for shape in ('regular', 'dangling', 'directory', 'indexed', 'denied'):
    guard(shape)
gone_tree()
warm()
raise SystemExit(int(failed != 0))
