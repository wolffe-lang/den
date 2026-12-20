#!/usr/bin/env python3
"""Publication order: before den writes a record that names an object (a ref, a reflog line, a pseudo-ref, an index,
a tree, commit or tag object, a command's printed id), the object is durably findable: the bytes of the file that holds
it are synced, then the directory naming that file (its fan-out directory, or objects/pack), then objects/.

Each row runs one den command under tools/publish-order.c (preloaded; Linux only), which logs every sync, every open
with write intent, rename, link, unlink, mkdir and write to standard output in call order. Fixtures are written by the
Git on PATH. A row names the objects the command's record depends on ("members") and the record's first write
("dependent event"), and checks, before that event: data (the member's file synced, or the temporary that a later
link or rename in the log names it), dir (its directory synced after it was named), root (objects/ synced after those
directory syncs). Every row prints

    ROW TIER ID NAME PASS|RED clause=value ...
    VERDICT TIER ID NAME PASS|RED

Rows (members in brackets):
- O01 tag-light-loose: `tag t1 S1` [S1 loose]. O02 tag-light-packed: the same on the packed fixture [S1's pack].
- O03 tag-annotated-target: `tag -a -m note t3 S1` [S1] before the tag object's temporary.
- O04 tag-create-reflog: `tag --create-reflog t4 S1` [S1] before its lock or reflog, and the reflog is written.
- O05 branch-start-hex: `branch nb S1`. O06 checkout-detach-hex: `checkout --detach S1` (before HEAD.lock or its log).
- O07 checkout-b-start-hex: `checkout -b nb S1`. O08 reset-soft-hex: `reset --soft C1` [C1].
- O09 merge-ff-hex: on ffb at C1, `merge --ff-only S1`.
- O10 merge-commit-theirs: `merge --no-ff -m m S1` on main [S1] before the first object temporary. S1's tree for b,
  which the merged tree takes whole, is an entry inside S1: secured with it, not fenced again.
- O11 merge-conflict-head: `merge SC` [SC] before MERGE_HEAD. O12 pick-conflict-head: `cherry-pick SC` [SC] before
  CHERRY_PICK_HEAD. O13 rebase-onto: `rebase --onto S1 C1` [S1] before HEAD.lock, its log or rebase-merge/onto.
- O14 commit-tree: `commit-tree S1^{tree} -p C1` [both]. O15 mktree: two stored blobs [both]. O16 mktag [S1].
  All three before the new object's temporary.
- O17 hash-object-stored: `hash-object -w` of stored content [that blob] before the id is printed.
- O18 add-stored-loose, O19 add-stored-packed: `add a/x` with content already stored [that blob] before index.lock is
  renamed to index.
- O20 commit-untrusted-hit: a/ restored to C1's content and added, then `commit` [C1's tree for a: stored, and the
  add invalidated its TREE record] before the first object temporary.
- O25 pick-commit-before-trees: `cherry-pick S1` on main [S1] before the first object temporary (the merged root):
  the picked commit is secured before any object that takes entries from it. O26 revert-commit-before-trees: after a
  commit C3 that changes c/, `revert --no-edit C2` [C2] before the first object temporary.
- O27 merge-stored-foreign-tree: the root tree `merge --no-ff -m m S1` would write is stored beforehand (written
  by Git, named by no commit) [S1 and that tree] before the first object temporary: a stored tree that is no
  endpoint's entry is a store hit, still fenced.
- W01 tag-during-add-window: the case the experiment observed. `add` of new content is held by the library right
  after it links the blob, before it syncs the blob's directory; meanwhile `tag --create-reflog wt BLOB` runs [the
  blob]. The row also requires that the add synced that directory only after its release (the window was open).
- F01 tag-fanout-fails, F02 tag-root-fails: `tag t1 S1` with the sync of S1's fan-out, or of objects/, refused (EIO):
  den exits nonzero and never opens the tag's lock or log; no ref, log or lock is left.
- F03 add-data-fails: `add a/x` of stored content with the sync of that blob's file refused: index unchanged, never
  renamed, no lock left. F04 commit-tree-fanout-fails: C1's fan-out refused: no object temporary, no id printed.
- K01 commit-new-object, K02 hash-object-new, K03 tag-annotated-object (controls, green before this work too): the new
  object den writes is synced, named, its directory and objects/ synced, before HEAD.lock, the printed id, the lock.
- N01 commit-trusted, N02 write-tree-trusted, N03 stash-trusted: with a valid TREE record for every unchanged
  directory, the number of syncs of object files that existed before the command is exactly EXPECTED_N[...]
  (TREE_TRUST below). N04 head-implied: `tag t6` and `branch nb2` (HEAD implied) sync nothing under objects/.
- N06 merge-entries, N07 pick-entries, N08 revert-entries: `merge --no-ff -m m S1`, `cherry-pick S1`, and (after
  C3) `revert --no-edit C2` sync exactly one object file that existed before: the commit named on the command line.
  The blobs and trees they take whole from HEAD, that commit or its parent are entries inside those commits.
- N09 add-restage-unchanged: `add a/x` of a/x made stat-dirty with its bytes unchanged syncs no object file that
  existed before: the blob is the one its own index entry names (an index record, trusted as a TREE record is).
Network and maintenance rows, with a local bare remote:
- O21 fetch-nothing-wanted: `fetch origin` when every advertised commit is stored already [C2, S1, SC] before the
  first remote-tracking ref, its log or FETCH_HEAD. A fetch first empties FETCH_HEAD, as Git does, before it
  connects; that write names nothing and is not a dependent write. O22 push-hex-tracking: `push origin C2:refs/heads/x` [C2] before
  refs/remotes/origin/x. O23 prune-packed-pack: loose copies of packed objects [the pack] before the first removal.
- O24 fetch-new-pack-root: `fetch origin` of 113 objects, which den keeps as a pack (fetch.unpackLimit, 100) [that
  pack] before the first remote-tracking write: the pack's directory, then objects/. K04 fetch-new-pack (control):
  the same, data and directory only. K05 fetch-small-loose (control): a fetch of 4 objects, which den writes as loose
  objects [those four], each synced, named, its directory and objects/ synced, before that write.
- F05 fetch-fanout-fails: O21 with C2's fan-out sync refused: no remote-tracking ref, log or FETCH_HEAD.
- N05 fetch-new-pack-existing: that fetch syncs no object file that existed before it, other than the tips it
  publishes (which O21's rule secures: the remote names them, received or not).
Every row above runs with core.fsync=all in its repository's own config: den's ordered mode, which the rows hold.
Mode rows (core.fsync as each row names; every sync the library sees is counted):
- M01 commit, M02 add of a new file, M03 add of stored content, M04 tag of a hash, M05 merge, M06 cherry-pick,
  M07 revert, M08 stash push, M10 fetch of 4 objects (loose): core.fsync unset, den syncs nothing.
- M09 fetch of 113 objects (kept as a pack), core.fsync unset: exactly the received pack's 4 syncs (its data, its
  .idx and .rev temporaries, objects/pack), and nothing outside objects/pack.
- M11 core.fsync=none: every M01 to M10 command and `repack -a -d -n` (den refuses server-info publication without -n) sync nothing.
- M12 core.fsync=pack, M13 core.fsync=committed,-loose-object: commit syncs nothing, as with the default.
- M14 core.fsync=all: commit makes its 18 ordered syncs. M15 core.fsync=reference, M16 core.fsyncObjectFiles=true
  (core.fsync unset), M17 an unknown component, M18 core.fsync=all through GIT_CONFIG_COUNT: the same 18.
- M19 `repack -a -d -n`, core.fsync unset: the new pack is secured (data, objects/pack, objects/) before the first loose
  object is removed (not repack's own journal under objects/info), as packs are synced by default.
- M20 every M01 to M10 command prints the same and exits the same with core.fsync unset and with core.fsync=all.
With --plant-row, P01 planted-missing-barrier (`hash-object` without -w, requiring a barrier nothing makes) must come
out RED, or the run fails: the rows' judge can fail in a real run. --self-test needs no den: it builds the library and
a small child, requires the child's exact event log (a refused sync, a hold), and runs the judge on planted logs.
Usage: durable-order-test.py --tier T [--library SO] [--plant-row] [--only ID,...] | --self-test [--library SO]"""
import argparse
import os
import shutil
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
a = argparse.ArgumentParser()
a.add_argument('--tier', default='native')
a.add_argument('--library')
a.add_argument('--plant-row', action='store_true')
a.add_argument('--only')
a.add_argument('--self-test', action='store_true')
A = a.parse_args()

# A valid TREE record of the index as read names a tree den (by the rule it follows) published only once it was
# secured, so a tree write that finds such a tree stored syncs nothing for it. If that trust is ruled out, only these
# expected counts change: N01 2 (the stored trees of a and b), N02 4 (root, a, b, c), N03 6 (root, a, b, c for the
# index's tree, then a and b again for the work tree's).
TREE_TRUST = True
EXPECTED_N = {'N01': 0, 'N02': 0, 'N03': 0} if TREE_TRUST else {'N01': 2, 'N02': 4, 'N03': 6}
ROW_COUNT = 67

if not sys.platform.startswith('linux'):
    print('durable-order: Linux only (the library preloads with LD_PRELOAD); not run on %s' % sys.platform)
    sys.exit(2)

OUT = ROOT / 'target' / ('durable-order-selftest' if A.self_test else 'durable-order-' + A.tier)
if ' ' in str(OUT):
    sys.exit('durable-order: the output path must not contain a space: %s' % OUT)
if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir(parents=True)

Ev = namedtuple('Ev', 'pid kind a b')
failures, reported = [], []


def library():
    if A.library:
        return str(Path(A.library).resolve())
    so = OUT / 'publish-order.so'
    p = subprocess.run(['cc', '-shared', '-fPIC', '-O2', '-Wall', '-o', str(so), str(ROOT / 'tools/publish-order.c'),
                        '-ldl'], capture_output=True, timeout=120)
    if p.returncode:
        sys.exit('durable-order: library build failed: %s' % p.stderr.decode(errors='replace')[-600:])
    return str(so)


LIB = library()


def read_log(path):
    out = []
    if not Path(path).exists():
        return out
    for raw in Path(path).read_text(errors='replace').splitlines():
        parts = raw.split(' ', 2)
        if len(parts) < 3:
            continue
        pid, kind, rest = parts
        if kind in ('rename', 'link'):
            x, y = (rest.split(' ', 1) + [''])[:2]
            x, y = os.path.normpath(x), os.path.normpath(y)
        elif kind in ('sync', 'open'):
            x, y = (rest.rsplit(' ', 1) + [''])[:2]
            x = os.path.normpath(x)
        elif kind == 'stdout':
            x, y = rest, None
        else:
            x, y = os.path.normpath(rest), None
        out.append(Ev(int(pid), kind, x, y))
    return out


def judge(evs, members, dependent):
    """Clauses for one row: dependent yes/no; data, dir and root ok/missing (root also late: synced before
    dependent but not after every member's directory sync)."""
    d = next((i for i, e in enumerate(evs) if dependent(e)), None)
    if d is None:
        return dict(dependent='no', data='missing', dir='missing', root='missing')
    before = evs[:d]

    def synced(path, after=-1):
        return [i for i, e in enumerate(before) if e.kind == 'sync' and e.a == path and e.b == 'rc=0' and i > after]

    def named_at(final):
        found = [i for i, e in enumerate(before) if e.kind in ('link', 'rename') and e.b == final]
        return max(found) if found else -1

    def data_ok(final):
        if synced(final):
            return True
        for i, e in enumerate(before):
            if e.kind in ('link', 'rename') and e.b == final:
                made = [j for j in range(i) if before[j].kind == 'open' and before[j].a == e.a]
                start = max(made) if made else -1
                if any(start < j < i for j in synced(e.a)):
                    return True
        return False

    data = dirs = True
    chosen, roots = [], set()
    for m in members:
        if m[0] == 'loose':
            gitdir, h = m[1], m[2]
            files = ['%s/objects/%s/%s' % (gitdir, h[:2], h[2:])]
            fan, root = '%s/objects/%s' % (gitdir, h[:2]), gitdir + '/objects'
        else:
            files = [m[1] + '.pack', m[1] + '.idx']
            fan = os.path.dirname(m[1])
            root = os.path.dirname(fan)
        roots.add(root)
        data = all(data_ok(f) for f in files) and data
        s = synced(fan, max(named_at(f) for f in files))
        if s:
            chosen.append(s[0])
        else:
            dirs = False
    if len(roots) != 1:
        raise ValueError('a row names one repository: %s' % sorted(roots))
    r = synced(roots.pop())
    root = 'missing' if not r else ('late' if dirs and chosen and r[-1] < max(chosen) else 'ok')
    return dict(dependent='yes', data='ok' if data else 'missing', dir='ok' if dirs else 'missing', root=root)


def report(rid, name, ok, clauses, expected_failure=False):
    text = ' '.join('%s=%s' % kv for kv in clauses.items())
    verdict = 'PASS' if ok else 'RED'
    print('ROW %s %s %s %s %s' % (A.tier, rid, name, verdict, text), flush=True)
    print('VERDICT %s %s %s %s' % (A.tier, rid, name, verdict), flush=True)
    if ok == expected_failure:
        failures.append(rid)
    if not expected_failure:
        reported.append(rid)


# ---------------------------------------------------------------------------------------------------- self-test

CHILD = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <unistd.h>
int main(int argc, char **argv) {
    char p[4096], q[4096];
    const char *d = argv[1];
    mkdir(d, 0755);
    snprintf(p, sizeof p, "%s/a.lock", d);
    int fd = open(p, O_WRONLY | O_CREAT | O_EXCL, 0644);
    if (fd < 0 || write(fd, "x", 1) != 1 || fsync(fd) != 0) return 10;
    close(fd);
    snprintf(q, sizeof q, "%s/a", d);
    if (rename(p, q) != 0) return 11;
    int dir = open(d, O_RDONLY | O_DIRECTORY);
    if (dir < 0 || fsync(dir) != 0) return 12;
    close(dir);
    snprintf(p, sizeof p, "%s/b", d);
    if (linkat(AT_FDCWD, q, AT_FDCWD, p, 0) != 0) return 13;
    snprintf(p, sizeof p, "%s/held", d);
    if (link(q, p) != 0) return 14;
    snprintf(p, sizeof p, "%s/f", d);
    fd = openat(AT_FDCWD, p, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd < 0) return 15;
    int rc = fsync(fd), saved = errno;
    fprintf(stderr, "fsync-f rc=%d eio=%d\n", rc, saved == EIO);
    close(fd);
    if (write(1, "ok\n", 3) != 3) return 16;
    struct iovec v[2] = {{"a", 1}, {"bc", 2}};
    if (writev(1, v, 2) != 3) return 17;
    snprintf(p, sizeof p, "%s/b", d);
    if (unlink(p) != 0) return 18;
    return 0;
}
'''


def self_test():
    problems = []
    src, exe = OUT / 'child.c', OUT / 'child'
    src.write_text(CHILD)
    p = subprocess.run(['cc', '-O2', '-Wall', '-o', str(exe), str(src)], capture_output=True, timeout=120)
    if p.returncode:
        sys.exit('durable-order: child build failed: %s' % p.stderr.decode(errors='replace')[-600:])
    d = str(OUT / 'd')
    log, note, go = OUT / 'child.log', OUT / 'hold.note', OUT / 'hold.go'
    os.mkfifo(go)
    env = dict(os.environ, LD_PRELOAD=LIB, DEN_ORDER_LOG=str(log), DEN_ORDER_FAIL=d + '/f',
               DEN_ORDER_HOLD_LINK=d + '/held', DEN_ORDER_HOLD_NOTE=str(note), DEN_ORDER_HOLD_GO=str(go))
    child = subprocess.Popen([str(exe), d], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 60
    while not note.exists() and child.poll() is None and time.monotonic() < deadline:
        time.sleep(0.01)
    held_note = note.read_text().strip() if note.exists() else ''
    if held_note != d + '/held':
        problems.append('hold note %r, not %r' % (held_note, d + '/held'))
    release = os.open(str(go), os.O_RDWR)
    os.write(release, b'G')
    out, err = child.communicate(timeout=60)
    os.close(release)
    if child.returncode != 0 or out != b'ok\nabc' or b'fsync-f rc=-1 eio=1' not in err:
        problems.append('child exit %r out %r err %r' % (child.returncode, out, err[-200:]))
    evs = read_log(log)
    got = [(e.kind, e.a, e.b) for e in evs]
    want = [('load', str(exe), None), ('mkdir', d, None), ('open', d + '/a.lock', 'write+creat+excl'),
            ('sync', d + '/a.lock', 'rc=0'), ('rename', d + '/a.lock', d + '/a'), ('sync', d, 'rc=0'),
            ('link', d + '/a', d + '/b'), ('link', d + '/a', d + '/held'), ('hold', d + '/held', None),
            ('release', d + '/held', None), ('open', d + '/f', 'write+creat+append'), ('sync-fail', d + '/f', None),
            ('stdout', '3', None), ('stdout', '3', None), ('unlink', d + '/b', None)]
    if got != want or len({e.pid for e in evs}) != 1:
        problems.append('child log differs: %r' % got)
    print('SELFTEST child-log %s events=%d' % ('exact' if got == want else 'DIFFERS', len(got)), flush=True)
    # The judge on planted logs: each must come out with exactly these clauses.
    g, h = '/r/.git', 'ab' + 'c' * 38
    obj, fan, rootdir = '%s/objects/ab/%s' % (g, 'c' * 38), g + '/objects/ab', g + '/objects'
    tmp, lock = fan + '/tmp_den_0', g + '/refs/tags/t.lock'

    def E(kind, x, y=None):
        return Ev(1, kind, x, y)
    dep = lambda e: e.kind == 'open' and e.a == lock
    cases = {
        'good-written': ([E('open', tmp, 'write+creat+excl'), E('sync', tmp, 'rc=0'), E('link', tmp, obj),
                          E('sync', fan, 'rc=0'), E('sync', rootdir, 'rc=0'), E('open', lock, 'write+creat+excl')],
                         dict(dependent='yes', data='ok', dir='ok', root='ok')),
        'good-fenced': ([E('sync', obj, 'rc=0'), E('sync', fan, 'rc=0'), E('sync', rootdir, 'rc=0'),
                         E('open', lock, 'write+creat+excl')], dict(dependent='yes', data='ok', dir='ok', root='ok')),
        'plant-dependent-first': ([E('open', lock, 'write+creat+excl'), E('sync', obj, 'rc=0'), E('sync', fan, 'rc=0'),
                                   E('sync', rootdir, 'rc=0')],
                                  dict(dependent='yes', data='missing', dir='missing', root='missing')),
        'plant-root-before-dir': ([E('sync', obj, 'rc=0'), E('sync', rootdir, 'rc=0'), E('sync', fan, 'rc=0'),
                                   E('open', lock, 'write+creat+excl')],
                                  dict(dependent='yes', data='ok', dir='ok', root='late')),
        'plant-failed-sync': ([E('sync', obj, 'rc=-1'), E('sync', fan, 'rc=0'), E('sync', rootdir, 'rc=0'),
                               E('open', lock, 'write+creat+excl')],
                              dict(dependent='yes', data='missing', dir='ok', root='ok')),
        'plant-dir-before-link': ([E('open', tmp, 'write+creat+excl'), E('sync', tmp, 'rc=0'), E('sync', fan, 'rc=0'),
                                   E('link', tmp, obj), E('sync', rootdir, 'rc=0'), E('open', lock, 'write+creat+excl')],
                                  dict(dependent='yes', data='ok', dir='missing', root='ok')),
        'plant-no-dependent': ([E('sync', obj, 'rc=0')],
                               dict(dependent='no', data='missing', dir='missing', root='missing')),
    }
    for name, (evs, want_clauses) in cases.items():
        got_clauses = judge(evs, [('loose', g, h)], dep)
        same = got_clauses == want_clauses
        print('SELFTEST judge %s %s' % (name, 'exact' if same else 'DIFFERS %r' % got_clauses), flush=True)
        if not same:
            problems.append('judge %s: %r' % (name, got_clauses))
    for problem in problems:
        print('SELFTEST problem: %s' % problem, flush=True)
    print('SELFTEST %s' % ('PASS' if not problems else 'FAIL'), flush=True)
    sys.exit(1 if problems else 0)


if A.self_test:
    self_test()

# ---------------------------------------------------------------------------------------------------- fixtures

DEN = ROOT / 'target' / A.tier / 'den'
GIT = shutil.which('git')
IDENTITY = dict(GIT_AUTHOR_NAME='Den Tester', GIT_AUTHOR_EMAIL='den@example.invalid', GIT_COMMITTER_NAME='Den Tester',
                GIT_COMMITTER_EMAIL='den@example.invalid', GIT_AUTHOR_DATE='1700000000 +0000',
                GIT_COMMITTER_DATE='1700000000 +0000')
BASE_ENV = {k: v for k, v in os.environ.items()
            if k not in ('LD_PRELOAD', 'DEN_ORDER_LOG', 'DEN_ORDER_FAIL') and not k.startswith('GIT_CONFIG_')}
BASE_ENV.update(IDENTITY, SHELL='/bin/sh', LC_ALL='C', TZ='UTC')
if not DEN.is_file() or not GIT:
    sys.exit('durable-order: needs %s and a git on PATH' % DEN)


def git(cwd, *args, data=None):
    p = subprocess.run([GIT, *args], cwd=cwd, env=BASE_ENV, input=data, capture_output=True, timeout=120)
    if p.returncode:
        raise SystemExit('durable-order: fixture git %s: %s' % (' '.join(args), p.stderr.decode(errors='replace')[-400:]))
    return p.stdout.decode().strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def tree_records(gitdir):
    """Valid TREE records of a version-2 index: the number of directories whose record holds an id."""
    data = (Path(gitdir) / 'index').read_bytes()
    if data[:4] != b'DIRC' or int.from_bytes(data[4:8], 'big') != 2:
        return -1
    pos, count = 12, int.from_bytes(data[8:12], 'big')
    for _ in range(count):
        end = data.index(b'\0', pos + 62)
        pos += (end - pos + 8) // 8 * 8
    valid = 0
    while pos + 8 <= len(data) - 20:
        sig, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], 'big')
        body = data[pos + 8:pos + 8 + size]
        pos += 8 + size
        if sig != b'TREE':
            continue
        at = 0
        while at < len(body):
            nul = body.index(b'\0', at)
            nl = body.index(b'\n', nul)
            entries = int(body[nul + 1:nl].split(b' ')[0])
            at = nl + 1
            if entries >= 0:
                valid += 1
                at += 20
    return valid


FIX = OUT / 'fixtures'
LOOSE = FIX / 'loose'
LOOSE.mkdir(parents=True)
git(LOOSE, 'init', '-q', '-b', 'main')
git(LOOSE, 'config', 'gc.auto', '0')
git(LOOSE, 'config', 'core.logAllRefUpdates', 'true')
for path, text in (('a/x', 'alpha 1\n'), ('b/y', 'beta 1\n'), ('c/z', 'gamma 1\n'), ('top.txt', 'top\n')):
    write(LOOSE / path, text)
git(LOOSE, 'add', '-A')
git(LOOSE, 'commit', '-q', '-m', 'c1')
git(LOOSE, 'branch', 'side')
git(LOOSE, 'branch', 'sidec')
write(LOOSE / 'a/x', 'alpha 2\n')
git(LOOSE, 'commit', '-q', '-a', '-m', 'c2')
git(LOOSE, 'checkout', '-q', 'side')
write(LOOSE / 'b/y', 'beta 2\n')
git(LOOSE, 'commit', '-q', '-a', '-m', 's1')
git(LOOSE, 'checkout', '-q', 'sidec')
write(LOOSE / 'a/x', 'alpha conflict\n')
git(LOOSE, 'commit', '-q', '-a', '-m', 'sc')
git(LOOSE, 'checkout', '-q', 'main')
# Every work-tree file 10 s in the past before the index is refreshed: Git writes a directory's cached-tree record
# invalid when the index is written in the same second as that directory's files, and the rows' trust premise
# (valid=4 below) must not depend on which second the fixture is built in.
STAMP = time.time() - 10
for path in LOOSE.rglob('*'):
    if '.git' not in path.relative_to(LOOSE).parts:
        os.utime(path, (STAMP, STAMP), follow_symlinks=False)
git(LOOSE, 'read-tree', 'HEAD')
git(LOOSE, 'update-index', '-q', '--refresh')
ID = {name: git(LOOSE, 'rev-parse', rev) for name, rev in (
    ('C1', 'main~1'), ('C2', 'main'), ('S1', 'side'), ('SC', 'sidec'), ('BX1', 'main~1:a/x'), ('BY2', 'side:b/y'),
    ('TB_SIDE', 'side:b'), ('TA_C1', 'main~1:a'), ('T_S1', 'side^{tree}'), ('TA_C2', 'main:a'), ('TC_C1', 'main~1:c'),
    ('BTOP', 'main:top.txt'))}
TREES_VALID = tree_records(LOOSE / '.git')
print('PREMISE tree-records valid=%d of 4' % TREES_VALID, flush=True)
PACKED = FIX / 'packed'
shutil.copytree(LOOSE, PACKED, symlinks=True)
git(PACKED, 'repack', '-a', '-d', '-q')
STEMS = sorted(str(p)[:-5] for p in (PACKED / '.git/objects/pack').glob('pack-*.pack'))
LEFT = [p for p in (PACKED / '.git/objects').glob('??/*')]
print('PREMISE packed packs=%d loose=%d' % (len(STEMS), len(LEFT)), flush=True)
if len(STEMS) != 1 or LEFT:
    sys.exit('durable-order: the packed fixture needs one pack and no loose object')


def fresh(fixture, rid, fsync='all'):
    """A copy of the fixture for one row, with core.fsync set in its own config (None: left unset)."""
    w = OUT / 'rows' / rid
    shutil.copytree(fixture, w, symlinks=True)
    git(w, 'update-index', '-q', '--refresh')
    if fsync is not None:
        git(w, 'config', 'core.fsync', fsync)
    return w


def den(w, args, log, data=None, extra=None):
    env = dict(BASE_ENV, LD_PRELOAD=LIB, DEN_ORDER_LOG=str(log), **(extra or {}))
    return subprocess.run([str(DEN), *args], cwd=w, env=env, input=data, capture_output=True, timeout=300)


def plain(w, args, data=None):
    """den without the library: a row's setup step."""
    p = subprocess.run([str(DEN), *args], cwd=w, env=BASE_ENV, input=data, capture_output=True, timeout=300)
    if p.returncode:
        raise SystemExit('durable-order: setup den %s: %s' % (' '.join(args), p.stderr.decode(errors='replace')[-400:]))


def loose(w, *names):
    return [('loose', str(w / '.git'), ID[n]) for n in names]


def under(w, *relative):
    """Dependent: an open, rename or link whose path (or new name) is one of these, or a lock of one of them."""
    names = {str(w / '.git' / r) for r in relative}
    names |= {n + '.lock' for n in names}
    return lambda e: e.kind in ('open', 'rename', 'link') and (e.a in names or e.b in names)


def temp(w):
    prefix = str(w / '.git/objects') + '/'
    return lambda e: e.kind == 'open' and e.a.startswith(prefix) and '/tmp_den_' in e.a


def stdout():
    return lambda e: e.kind == 'stdout'


def index_publish(w):
    g = str(w / '.git')
    return lambda e: e.kind == 'rename' and e.a == g + '/index.lock' and e.b == g + '/index'


def object_row(rid, name, fixture, args, members, dependent, exit_code=0, data=None, setup=None, check=None):
    if A.only and rid not in A.only:
        return
    w = fresh(fixture, rid)
    if setup:
        setup(w)
    log = OUT / (rid + '.log')
    p = den(w, args, log, data=data)
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(log), members(w), dependent(w)))
    ok = p.returncode == exit_code and all(clauses[k] in ('yes', 'ok') for k in ('dependent', 'data', 'dir', 'root'))
    if check:
        extra = check(w, p)
        clauses['state'] = 'ok' if extra is None else 'bad'
        ok = ok and extra is None
        if extra:
            print('DETAIL %s %s' % (rid, extra), flush=True)
    if p.returncode != exit_code:
        print('DETAIL %s stderr %r' % (rid, p.stderr[-300:]), flush=True)
    report(rid, name, ok, clauses)


# ---------------------------------------------------------------------------------------------------- O rows

object_row('O01', 'tag-light-loose', LOOSE, ['tag', 't1', ID['S1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'refs/tags/t1', 'logs/refs/tags/t1'))
object_row('O02', 'tag-light-packed', PACKED, ['tag', 't1', ID['S1']],
           lambda w: [('packed', str(w / '.git/objects/pack') + '/' + os.path.basename(STEMS[0]))],
           lambda w: under(w, 'refs/tags/t1', 'logs/refs/tags/t1'))
object_row('O03', 'tag-annotated-target', LOOSE, ['tag', '-a', '-m', 'note', 't3', ID['S1']],
           lambda w: loose(w, 'S1'), temp)


def reflog_written(name):
    def check(w, p):
        return None if (w / '.git/logs' / name).is_file() else 'no reflog %s' % name
    return check


object_row('O04', 'tag-create-reflog', LOOSE, ['tag', '--create-reflog', 't4', ID['S1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'refs/tags/t4', 'logs/refs/tags/t4'), check=reflog_written('refs/tags/t4'))
object_row('O05', 'branch-start-hex', LOOSE, ['branch', 'nb', ID['S1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'refs/heads/nb', 'logs/refs/heads/nb'))
object_row('O06', 'checkout-detach-hex', LOOSE, ['checkout', '--detach', ID['S1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'HEAD', 'logs/HEAD'))
object_row('O07', 'checkout-b-start-hex', LOOSE, ['checkout', '-b', 'nb', ID['S1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'refs/heads/nb', 'logs/refs/heads/nb', 'HEAD', 'logs/HEAD'))
object_row('O08', 'reset-soft-hex', LOOSE, ['reset', '--soft', ID['C1']], lambda w: loose(w, 'C1'),
           lambda w: under(w, 'HEAD', 'refs/heads/main', 'logs/HEAD', 'logs/refs/heads/main'))
object_row('O09', 'merge-ff-hex', LOOSE, ['merge', '--ff-only', ID['S1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'HEAD', 'refs/heads/ffb', 'logs/HEAD', 'logs/refs/heads/ffb'),
           setup=lambda w: git(w, 'checkout', '-q', '-B', 'ffb', ID['C1']))
object_row('O10', 'merge-commit-theirs', LOOSE, ['merge', '--no-ff', '-m', 'm', ID['S1']], lambda w: loose(w, 'S1'),
           temp)
object_row('O11', 'merge-conflict-head', LOOSE, ['merge', ID['SC']], lambda w: loose(w, 'SC'),
           lambda w: under(w, 'MERGE_HEAD'), exit_code=1)
object_row('O12', 'pick-conflict-head', LOOSE, ['cherry-pick', ID['SC']], lambda w: loose(w, 'SC'),
           lambda w: under(w, 'CHERRY_PICK_HEAD'), exit_code=1)
object_row('O13', 'rebase-onto', LOOSE, ['rebase', '--onto', ID['S1'], ID['C1']], lambda w: loose(w, 'S1'),
           lambda w: under(w, 'HEAD', 'logs/HEAD', 'rebase-merge/onto'))
object_row('O14', 'commit-tree', LOOSE, ['commit-tree', ID['T_S1'], '-p', ID['C1'], '-m', 'ct'],
           lambda w: loose(w, 'T_S1', 'C1'), temp)
object_row('O15', 'mktree', LOOSE, ['mktree'], lambda w: loose(w, 'BX1', 'BY2'), temp,
           data=('100644 blob %s\tx\n100644 blob %s\ty\n' % (ID['BX1'], ID['BY2'])).encode())
object_row('O16', 'mktag', LOOSE, ['mktag'], lambda w: loose(w, 'S1'), temp,
           data=('object %s\ntype commit\ntag v\ntagger Den Tester <den@example.invalid> 1700000000 +0000\n\nm\n'
                 % ID['S1']).encode())


def printed(name):
    def check(w, p):
        return None if p.stdout.decode().strip() == ID[name] else 'printed %r' % p.stdout[-80:]
    return check


object_row('O17', 'hash-object-stored', LOOSE, ['hash-object', '-w', 'stored.txt'], lambda w: loose(w, 'BX1'),
           lambda w: stdout(), setup=lambda w: write(w / 'stored.txt', 'alpha 1\n'), check=printed('BX1'))
object_row('O18', 'add-stored-loose', LOOSE, ['add', 'a/x'], lambda w: loose(w, 'BX1'), index_publish,
           setup=lambda w: write(w / 'a/x', 'alpha 1\n'))
object_row('O19', 'add-stored-packed', PACKED, ['add', 'a/x'],
           lambda w: [('packed', str(w / '.git/objects/pack') + '/' + os.path.basename(STEMS[0]))], index_publish,
           setup=lambda w: write(w / 'a/x', 'alpha 1\n'))


def restore_a(w):
    write(w / 'a/x', 'alpha 1\n')
    plain(w, ['add', 'a/x'])


object_row('O20', 'commit-untrusted-hit', LOOSE, ['commit', '-q', '-m', 'back'], lambda w: loose(w, 'TA_C1'), temp,
           setup=restore_a)


def commit_c3(w):
    write(w / 'c/z', 'gamma 3\n')
    git(w, 'commit', '-q', '-a', '-m', 'c3')


object_row('O25', 'pick-commit-before-trees', LOOSE, ['cherry-pick', ID['S1']], lambda w: loose(w, 'S1'), temp)
object_row('O26', 'revert-commit-before-trees', LOOSE, ['revert', '--no-edit', ID['C2']], lambda w: loose(w, 'C2'),
           temp, setup=commit_c3)

# The root tree `merge --no-ff S1` makes on main, stored by Git beforehand and named by no commit.
PLANTED = {}


def plant_merged_root(w):
    PLANTED['root'] = git(w, 'mktree', data=(
        '040000 tree %s\ta\n040000 tree %s\tb\n040000 tree %s\tc\n100644 blob %s\ttop.txt\n'
        % (ID['TA_C2'], ID['TB_SIDE'], ID['TC_C1'], ID['BTOP'])).encode())


def merged_onto_planted(w, p):
    got = git(w, 'rev-parse', 'HEAD^{tree}')
    return None if got == PLANTED['root'] else 'merged tree %s, planted %s' % (got, PLANTED['root'])


object_row('O27', 'merge-stored-foreign-tree', LOOSE, ['merge', '--no-ff', '-m', 'm', ID['S1']],
           lambda w: loose(w, 'S1') + [('loose', str(w / '.git'), PLANTED['root'])], temp, setup=plant_merged_root,
           check=merged_onto_planted)

# ---------------------------------------------------------------------------------------------------- W01


def window_row():
    rid, name = 'W01', 'tag-during-add-window'
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    body = b'written while a tag is made\n'
    write(w / 'w.txt', body.decode())
    blob = git(w, 'hash-object', 'w.txt')
    gitdir = str(w / '.git')
    add_log, tag_log, note, go = OUT / 'W01-add.log', OUT / 'W01-tag.log', OUT / 'W01.note', OUT / 'W01.go'
    os.mkfifo(go)
    env = dict(BASE_ENV, LD_PRELOAD=LIB, DEN_ORDER_LOG=str(add_log), DEN_ORDER_HOLD_LINK='/.git/objects/',
               DEN_ORDER_HOLD_NOTE=str(note), DEN_ORDER_HOLD_GO=str(go))
    add = subprocess.Popen([str(DEN), 'add', 'w.txt'], cwd=w, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 120
    while not note.exists() and add.poll() is None and time.monotonic() < deadline:
        time.sleep(0.01)
    held = os.path.normpath(note.read_text().strip()) if note.exists() else ''
    final = '%s/objects/%s/%s' % (gitdir, blob[:2], blob[2:])
    p = den(w, ['tag', '--create-reflog', 'wt', blob], tag_log)
    release = os.open(str(go), os.O_RDWR)
    os.write(release, b'G')
    out, err = add.communicate(timeout=300)
    os.close(release)
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(tag_log), [('loose', gitdir, blob)],
                         under(w, 'refs/tags/wt', 'logs/refs/tags/wt')))
    evs = read_log(add_log)
    fan = '%s/objects/%s' % (gitdir, blob[:2])
    released = next((i for i, e in enumerate(evs) if e.kind == 'release' and e.a == final), None)
    held_at = next((i for i, e in enumerate(evs) if e.kind == 'hold' and e.a == final), None)
    fan_syncs = [i for i, e in enumerate(evs) if e.kind == 'sync' and e.a == fan]
    window = held == final and held_at is not None and released is not None and \
        not any(held_at > i for i in fan_syncs) and any(i > released for i in fan_syncs)
    clauses['window'] = 'open' if window else 'closed'
    clauses['add-exit'] = add.returncode
    logged = (w / '.git/logs/refs/tags/wt').is_file()
    clauses['reflog'] = 'written' if logged else 'none'
    ok = p.returncode == 0 and add.returncode == 0 and window and logged and \
        all(clauses[k] in ('yes', 'ok') for k in ('dependent', 'data', 'dir', 'root'))
    if not window or add.returncode:
        print('DETAIL W01 held=%r add-exit=%r err=%r' % (held, add.returncode, err[-200:]), flush=True)
    report(rid, name, ok, clauses)


window_row()

# ---------------------------------------------------------------------------------------------------- F rows


def failure_row(rid, name, fixture, args, refused, dependent, state, setup=None):
    if A.only and rid not in A.only:
        return
    w = fresh(fixture, rid)
    if setup:
        setup(w)
    before = state(w)
    log = OUT / (rid + '.log')
    path = refused(w)
    p = den(w, args, log, extra=dict(DEN_ORDER_FAIL=path))
    evs = read_log(log)
    seen = any(e.kind == 'sync-fail' and e.a == path for e in evs)
    wrote = any(dependent(w)(e) for e in evs)
    after = state(w)
    clauses = {'exit': 'nonzero' if p.returncode else '0', 'failed-sync': 'seen' if seen else 'unseen',
               'dependent': 'written' if wrote else 'none', 'state': 'unchanged' if after == before else 'changed'}
    ok = p.returncode != 0 and seen and not wrote and after == before
    report(rid, name, ok, clauses)


def files_under(*relative):
    def state(w):
        out = {}
        for r in relative:
            p = w / '.git' / r
            out[r] = p.read_bytes() if p.is_file() else None
            out[r + '.lock'] = (w / '.git' / (r + '.lock')).exists()
        return out
    return state


failure_row('F01', 'tag-fanout-fails', LOOSE, ['tag', 't1', ID['S1']],
            lambda w: '%s/objects/%s' % (w / '.git', ID['S1'][:2]),
            lambda w: under(w, 'refs/tags/t1', 'logs/refs/tags/t1'), files_under('refs/tags/t1', 'logs/refs/tags/t1'))
failure_row('F02', 'tag-root-fails', LOOSE, ['tag', 't1', ID['S1']], lambda w: '%s/objects' % (w / '.git'),
            lambda w: under(w, 'refs/tags/t1', 'logs/refs/tags/t1'), files_under('refs/tags/t1', 'logs/refs/tags/t1'))
failure_row('F03', 'add-data-fails', LOOSE, ['add', 'a/x'],
            lambda w: '%s/objects/%s/%s' % (w / '.git', ID['BX1'][:2], ID['BX1'][2:]), index_publish,
            files_under('index'), setup=lambda w: write(w / 'a/x', 'alpha 1\n'))


def commit_tree_state(w):
    return sorted(str(p) for p in (w / '.git/objects').glob('??/*'))


failure_row('F04', 'commit-tree-fanout-fails', LOOSE, ['commit-tree', ID['T_S1'], '-p', ID['C1'], '-m', 'ct'],
            lambda w: '%s/objects/%s' % (w / '.git', ID['C1'][:2]),
            lambda w: (lambda e: temp(w)(e) or e.kind == 'stdout'), commit_tree_state)

# ---------------------------------------------------------------------------------------------------- K rows


def head_id(w):
    return git(w, 'rev-parse', 'HEAD')


def control_row(rid, name, args, setup, target, dependent, data=None):
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    if setup:
        setup(w)
    log = OUT / (rid + '.log')
    p = den(w, args, log, data=data)
    made = target(w, p)
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(log), [('loose', str(w / '.git'), made)], dependent(w)))
    ok = p.returncode == 0 and all(clauses[k] in ('yes', 'ok') for k in ('dependent', 'data', 'dir', 'root'))
    report(rid, name, ok, clauses)


def change_c(w):
    write(w / 'c/z', 'gamma 2\n')
    plain(w, ['add', 'c/z'])


control_row('K01', 'commit-new-object', ['commit', '-q', '-m', 'k'], change_c, lambda w, p: head_id(w),
            lambda w: under(w, 'HEAD'))
control_row('K02', 'hash-object-new', ['hash-object', '-w', 'new.txt'],
            lambda w: write(w / 'new.txt', 'brand new content\n'), lambda w, p: p.stdout.decode().strip(),
            lambda w: stdout())
control_row('K03', 'tag-annotated-object', ['tag', '-a', '-m', 'note', 't5', ID['S1']], None,
            lambda w, p: git(w, 'rev-parse', 'refs/tags/t5'), lambda w: under(w, 'refs/tags/t5'))

# ---------------------------------------------------------------------------------------------------- N rows


def existing_objects(w):
    g = w / '.git/objects'
    return {str(p) for p in g.glob('??/*')} | {str(p) for p in g.glob('pack/pack-*.pack')} | \
        {str(p) for p in g.glob('pack/pack-*.idx')}


def count_row(rid, name, commands, setup, expected):
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    if setup:
        setup(w)
    pre = existing_objects(w)
    exits, count = [], 0
    for i, args in enumerate(commands):
        log = OUT / ('%s-%d.log' % (rid, i))
        p = den(w, args, log)
        exits.append(p.returncode)
        if p.returncode:
            print('DETAIL %s %s stderr %r' % (rid, args[0], p.stderr[-300:]), flush=True)
        count += sum(1 for e in read_log(log) if e.kind == 'sync' and expected[0](e, pre))
    clauses = {'exit': ','.join(map(str, exits)), 'trees': TREES_VALID, 'syncs': count, 'expected': expected[1]}
    ok = not any(exits) and count == expected[1] and TREES_VALID == 4
    report(rid, name, ok, clauses)


def of_existing(e, pre):
    return e.a in pre


count_row('N01', 'commit-trusted', [['commit', '-q', '-m', 'n']], change_c, (of_existing, EXPECTED_N['N01']))
count_row('N02', 'write-tree-trusted', [['write-tree']], None, (of_existing, EXPECTED_N['N02']))
count_row('N03', 'stash-trusted', [['stash', 'push', '-q']], lambda w: write(w / 'c/z', 'gamma 3\n'),
          (of_existing, EXPECTED_N['N03']))


def head_implied():
    rid = 'N04'
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    prefix = str(w / '.git/objects')
    exits, count = [], 0
    for i, args in enumerate((['tag', 't6'], ['branch', 'nb2'])):
        log = OUT / ('N04-%d.log' % i)
        p = den(w, args, log)
        exits.append(p.returncode)
        count += sum(1 for e in read_log(log) if e.kind == 'sync' and (e.a == prefix or e.a.startswith(prefix + '/')))
    report(rid, 'head-implied', not any(exits) and count == 0,
           {'exit': ','.join(map(str, exits)), 'syncs': count, 'expected': 0})


head_implied()

count_row('N06', 'merge-entries', [['merge', '--no-ff', '-m', 'm', ID['S1']]], None, (of_existing, 1))
count_row('N07', 'pick-entries', [['cherry-pick', ID['S1']]], None, (of_existing, 1))
count_row('N08', 'revert-entries', [['revert', '--no-edit', ID['C2']]], commit_c3, (of_existing, 1))


def restage_a(w):
    # The same bytes, a different modification time: stat-dirty, so add reads and stages it again.
    write(w / 'a/x', 'alpha 2\n')
    os.utime(w / 'a/x', (1600000000, 1600000000))


count_row('N09', 'add-restage-unchanged', [['add', 'a/x']], restage_a, (of_existing, 0))
# ---------------------------------------------------------------------------------------------------- network rows

REMOTE = FIX / 'remote.git'
git(FIX, 'clone', '-q', '--bare', str(LOOSE), str(REMOTE))
SMALL = FIX / 'small.git'
git(FIX, 'clone', '-q', '--bare', str(LOOSE), str(SMALL))
git(FIX, 'clone', '-q', str(SMALL), str(FIX / 'small-work'))
write(FIX / 'small-work/d/new', 'arrives loose\n')
git(FIX / 'small-work', 'add', 'd/new')
git(FIX / 'small-work', 'commit', '-q', '-m', 'c3')
git(FIX / 'small-work', 'push', '-q', 'origin', 'main')
SMALL_IDS = [git(FIX / 'small-work', 'rev-parse', rev) for rev in ('main', 'main^{tree}', 'main:d', 'main:d/new')]
# A fetch of at least 100 objects is kept as a pack: 110 blobs, their tree, the root tree and the commit.
AHEAD = FIX / 'ahead.git'
git(FIX, 'clone', '-q', '--bare', str(LOOSE), str(AHEAD))
git(FIX, 'clone', '-q', str(AHEAD), str(FIX / 'ahead-work'))
for n in range(110):
    write(FIX / ('ahead-work/big/%03d' % n), 'arrives in a pack %d\n' % n)
git(FIX / 'ahead-work', 'add', 'big')
git(FIX / 'ahead-work', 'commit', '-q', '-m', 'c3')
git(FIX / 'ahead-work', 'push', '-q', 'origin', 'main')
AHEAD_COUNT = len(git(FIX / 'ahead-work', 'rev-list', '--objects', 'main', '--not', 'main~1').splitlines())
print('PREMISE fetch objects small=%d ahead=%d' % (len(SMALL_IDS), AHEAD_COUNT), flush=True)


def with_remote(url):
    def setup(w):
        git(w, 'remote', 'add', 'origin', str(url))
    return setup


def remote_writes(w, *more):
    """Dependent: a remote-tracking ref or its log, or FETCH_HEAD after the first time it is opened: a fetch empties
    FETCH_HEAD before it connects, a write that names nothing. One pass over a log, in order."""
    g = str(w / '.git')
    prefixes = (g + '/refs/remotes/', g + '/logs/refs/remotes/')
    exact = {g + '/' + m for m in more}
    opened = [0]

    def dependent(e):
        if e.kind not in ('open', 'rename', 'link'):
            return False
        if any(x and (x.startswith(prefixes) or x in exact) for x in (e.a, e.b)):
            return True
        if e.kind == 'open' and e.a == g + '/FETCH_HEAD.lock':
            opened[0] += 1
            return opened[0] > 1
        return False
    return dependent


def new_pack(w):
    found = sorted(str(p)[:-5] for p in (w / '.git/objects/pack').glob('pack-*.pack'))
    return [('packed', found[0])] if len(found) == 1 else [('packed', '/no/single/new/pack')]


object_row('O21', 'fetch-nothing-wanted', LOOSE, ['fetch', 'origin'], lambda w: loose(w, 'C2', 'S1', 'SC'),
           remote_writes, setup=with_remote(REMOTE))
object_row('O22', 'push-hex-tracking', LOOSE, ['push', 'origin', ID['C2'] + ':refs/heads/x'], lambda w: loose(w, 'C2'),
           remote_writes, setup=lambda w: (git(FIX, 'init', '-q', '--bare', str(OUT / 'push-O22.git')),
                                           with_remote(OUT / 'push-O22.git')(w)))


def repacked_keep_loose(w):
    git(w, 'repack', '-a', '-q')


def first_removal(w):
    prefix = str(w / '.git/objects') + '/'
    return lambda e: e.kind == 'unlink' and e.a.startswith(prefix) and '/pack/' not in e.a


def first_loose_removal(w):
    """Dependent: the first unlink of a loose object file (objects/XX/38 hex). repack -d first writes and removes its
    own journal, objects/info/den-repack-retire, which names no object and is no removal of one."""
    prefix = str(w / '.git/objects') + '/'

    def dependent(e):
        if e.kind != 'unlink' or not e.a.startswith(prefix):
            return False
        rest = e.a[len(prefix):]
        return len(rest) == 41 and rest[2] == '/' and all(c in '0123456789abcdef' for c in rest[:2] + rest[3:])
    return dependent


object_row('O23', 'prune-packed-pack', LOOSE, ['prune-packed'], new_pack, first_removal, setup=repacked_keep_loose)


def fetch_pack_row(rid, name, need_root):
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    with_remote(AHEAD)(w)
    log = OUT / (rid + '.log')
    p = den(w, ['fetch', 'origin'], log)
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(log), new_pack(w), remote_writes(w)))
    needed = ('dependent', 'data', 'dir', 'root') if need_root else ('dependent', 'data', 'dir')
    ok = p.returncode == 0 and all(clauses[k] in ('yes', 'ok') for k in needed)
    report(rid, name, ok, clauses)


fetch_pack_row('O24', 'fetch-new-pack-root', True)
fetch_pack_row('K04', 'fetch-new-pack', False)


def fetch_small():
    rid = 'K05'
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    with_remote(SMALL)(w)
    log = OUT / 'K05.log'
    p = den(w, ['fetch', 'origin'], log)
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(log), [('loose', str(w / '.git'), h) for h in SMALL_IDS], remote_writes(w)))
    ok = p.returncode == 0 and all(clauses[k] in ('yes', 'ok') for k in ('dependent', 'data', 'dir', 'root'))
    report(rid, 'fetch-small-loose', ok, clauses)


fetch_small()


def fetch_state(w):
    g = w / '.git'
    fetched = sorted(str(p) for p in (g / 'refs/remotes').rglob('*') if p.is_file()) if (g / 'refs/remotes').exists() \
        else []
    head = (g / 'FETCH_HEAD').read_bytes() if (g / 'FETCH_HEAD').exists() else b''
    return fetched, head or None


failure_row('F05', 'fetch-fanout-fails', LOOSE, ['fetch', 'origin'],
            lambda w: '%s/objects/%s' % (w / '.git', ID['C2'][:2]), remote_writes, fetch_state,
            setup=with_remote(REMOTE))


def fetch_existing():
    rid = 'N05'
    if A.only and rid not in A.only:
        return
    w = fresh(LOOSE, rid)
    with_remote(AHEAD)(w)
    tips = {'%s/objects/%s/%s' % (w / '.git', h[:2], h[2:])
            for h in git(AHEAD, 'for-each-ref', '--format=%(objectname)').split()}
    pre = existing_objects(w) - tips
    log = OUT / 'N05.log'
    p = den(w, ['fetch', 'origin'], log)
    count = sum(1 for e in read_log(log) if e.kind == 'sync' and e.a in pre)
    report(rid, 'fetch-new-pack-existing', p.returncode == 0 and count == 0,
           {'exit': p.returncode, 'syncs': count, 'expected': 0})


fetch_existing()

# ---------------------------------------------------------------------------------------------------- M rows
# core.fsync picks den's mode (git-config(1)): unset or a set within packs, den syncs only the packs it writes, as
# Git's default (committed,-loose-object) hardens only packs; none, nothing; a set naming loose-object, index or
# reference, or any unknown component, the ordered mode every row above holds.

M_CASES = (
    ('M01', 'commit-default', change_c, ['commit', '-q', '-m', 'd'], None),
    ('M02', 'add-new-default', lambda w: write(w / 'new.txt', 'brand new content\n'), ['add', 'new.txt'], None),
    ('M03', 'add-stored-default', lambda w: write(w / 'a/x', 'alpha 1\n'), ['add', 'a/x'], None),
    ('M04', 'tag-hex-default', None, ['tag', 't1', ID['S1']], None),
    ('M05', 'merge-default', None, ['merge', '--no-ff', '-m', 'm', ID['S1']], None),
    ('M06', 'pick-default', None, ['cherry-pick', ID['S1']], None),
    ('M07', 'revert-default', commit_c3, ['revert', '--no-edit', ID['C2']], None),
    ('M08', 'stash-default', lambda w: write(w / 'c/z', 'gamma 3\n'), ['stash', 'push', '-q'], None),
    ('M09', 'fetch-pack-default', None, ['fetch', 'origin'], AHEAD),
    ('M10', 'fetch-loose-default', None, ['fetch', 'origin'], SMALL),
)
# The received pack's syncs in the packs mode (src/pack/ingest.lu, received_install): its data, its .idx and .rev
# temporaries (temporary), then objects/pack. Written from the code before the row first ran.
M09_PACK_SYNCS = 4
# A commit of one changed directory in ordered mode: three new objects (file, fan-out, objects/ each), the index and
# .git, COMMIT_EDITMSG, the branch's lock, logs/HEAD, logs, its reflog, logs/refs/heads and refs/heads.
ORDERED_COMMIT_SYNCS = 18


def m_run(rid, setup, args, fsync=None, remote=None, extra=None):
    """One command on a fresh copy with core.fsync as given; the copy, the result and every sync the library saw."""
    w = fresh(LOOSE, rid, fsync=fsync)
    if remote is not None:
        with_remote(remote)(w)
    if setup:
        setup(w)
    log = OUT / (rid + '.log')
    p = den(w, args, log, extra=extra)
    if p.returncode:
        print('DETAIL %s %s stderr %r' % (rid, args[0], p.stderr[-300:]), flush=True)
    return w, p, [e for e in read_log(log) if e.kind == 'sync']


def wanted(rid):
    return not A.only or rid in A.only


for rid, name, setup, args, remote in M_CASES:
    if not wanted(rid):
        continue
    w, p, syncs = m_run(rid, setup, args, remote=remote)
    if rid == 'M09':
        pack_dir = str(w / '.git/objects/pack')
        outside = [e.a for e in syncs if e.a != pack_dir and not e.a.startswith(pack_dir + '/')]
        clauses = {'exit': p.returncode, 'syncs': len(syncs), 'expected': M09_PACK_SYNCS, 'outside-pack': len(outside)}
        ok = p.returncode == 0 and len(syncs) == M09_PACK_SYNCS and not outside
        if outside:
            print('DETAIL M09 outside %r' % outside[:4], flush=True)
    else:
        clauses = {'exit': p.returncode, 'syncs': len(syncs), 'expected': 0}
        ok = p.returncode == 0 and not syncs
        if syncs:
            print('DETAIL %s synced %r' % (rid, [e.a for e in syncs][:4]), flush=True)
    report(rid, name, ok, clauses)

if wanted('M11'):
    exits, total = [], 0
    for rid, name, setup, args, remote in M_CASES:
        _, p, syncs = m_run('M11-' + rid, setup, args, fsync='none', remote=remote)
        exits.append(p.returncode)
        total += len(syncs)
    _, p, syncs = m_run('M11-repack', None, ['repack', '-a', '-d', '-n', '-q'], fsync='none')
    exits.append(p.returncode)
    total += len(syncs)
    report('M11', 'none-syncs-nothing', not any(exits) and total == 0,
           {'exit': ','.join(map(str, exits)), 'syncs': total, 'expected': 0})


def commit_count(rid, fsync=None, extra=None, setup=None):
    def both(w):
        if setup:
            setup(w)
        change_c(w)
    _, p, syncs = m_run(rid, both, ['commit', '-q', '-m', 'd'], fsync=fsync, extra=extra)
    return p.returncode, len(syncs)


for rid, name, fsync, expected in (('M12', 'pack-as-default', 'pack', 0),
                                   ('M13', 'git-default-written-out', 'committed,-loose-object', 0),
                                   ('M14', 'all-ordered', 'all', ORDERED_COMMIT_SYNCS),
                                   ('M15', 'reference-ordered', 'reference', ORDERED_COMMIT_SYNCS),
                                   ('M17', 'unknown-ordered', 'frobnicate', ORDERED_COMMIT_SYNCS)):
    if wanted(rid):
        code, count = commit_count(rid, fsync=fsync)
        report(rid, name, code == 0 and count == expected, {'exit': code, 'syncs': count, 'expected': expected})

if wanted('M16'):
    code, count = commit_count('M16', setup=lambda w: git(w, 'config', 'core.fsyncObjectFiles', 'true'))
    report('M16', 'object-files-ordered', code == 0 and count == ORDERED_COMMIT_SYNCS,
           {'exit': code, 'syncs': count, 'expected': ORDERED_COMMIT_SYNCS})

if wanted('M18'):
    code, count = commit_count('M18', extra=dict(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.fsync',
                                                 GIT_CONFIG_VALUE_0='all'))
    report('M18', 'environment-ordered', code == 0 and count == ORDERED_COMMIT_SYNCS,
           {'exit': code, 'syncs': count, 'expected': ORDERED_COMMIT_SYNCS})

if wanted('M19'):
    w, p, _ = m_run('M19', None, ['repack', '-a', '-d', '-n', '-q'])
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(OUT / 'M19.log'), new_pack(w), first_loose_removal(w)))
    report('M19', 'repack-pack-default', p.returncode == 0 and
           all(clauses[k] in ('yes', 'ok') for k in ('dependent', 'data', 'dir', 'root')), clauses)

if wanted('M20'):
    differ = []
    for rid, name, setup, args, remote in M_CASES:
        seen = []
        for mode in (None, 'all'):
            w, p, _ = m_run('M20-%s-%s' % (rid, mode or 'default'), setup, args, fsync=mode, remote=remote)
            where = str(w).encode()
            seen.append((p.returncode, p.stdout.replace(where, b'W'), p.stderr.replace(where, b'W')))
        if seen[0] != seen[1]:
            differ.append(rid)
            print('DETAIL M20 %s default %r ordered %r' % (rid, seen[0], seen[1]), flush=True)
    report('M20', 'output-same-in-every-mode', not differ, {'differ': ','.join(differ) or 'none'})

# ---------------------------------------------------------------------------------------------------- P01


if A.plant_row and (not A.only or 'P01' in A.only):
    w = fresh(LOOSE, 'P01')
    write(w / 'stored.txt', 'alpha 1\n')
    log = OUT / 'P01.log'
    p = den(w, ['hash-object', 'stored.txt'], log)
    clauses = dict(exit=p.returncode)
    clauses.update(judge(read_log(log), loose(w, 'BX1'), stdout()))
    ok = p.returncode == 0 and all(clauses[k] in ('yes', 'ok') for k in ('dependent', 'data', 'dir', 'root'))
    report('P01', 'planted-missing-barrier', ok, clauses, expected_failure=True)

ran = len(reported)
print('ROWS %s %d' % (A.tier, ran), flush=True)
if not A.only and ran != ROW_COUNT:
    print('durable-order: ran %d rows, not %d' % (ran, ROW_COUNT), flush=True)
    failures.append('row-count')
print('durable-order %s: %d failures %s' % (A.tier, len(failures), ' '.join(failures)), flush=True)
sys.exit(1 if failures else 0)
