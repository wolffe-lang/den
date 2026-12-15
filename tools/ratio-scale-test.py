#!/usr/bin/env python3
"""den#193: den against Git as a ratio, at 12,000 files.

Eleven rows, each den's CPU and peak over Git's, on the same fixture state, in the same takes:

  ratio-status-cold          status --porcelain, the first scan: every entry racily clean
  ratio-status-warm          status --porcelain, the refreshed index
  ratio-diff-warm            diff, the refreshed index, nothing changed
  ratio-diff-quiet-warm      diff --quiet, the same
  ratio-diff-changed         diff, one file changed early in path order
  ratio-diff-quiet-changed   diff --quiet, the same
  ratio-pull-ff              pull --no-rebase origin main, --moved commits behind
  ratio-pull-merge           the same, with one local commit
  ratio-stash                stash, from a fresh copy of the changed checkout (one file changed early in path order)
  ratio-commit               commit -q -m ratio, from a fresh copy of the changed checkout with that file staged
  ratio-write-tree           write-tree, from the same staged copy

A row in MEASURE_ONLY is measured, its exits, trees and outputs checked as every row's are, and its ratios against
Git in the same take printed, but it is not judged against a listing or held to the host factor, which only a first
record needs, so --filter can measure it alone. Its bounds are frozen from the record after the change it measures,
when it joins FIRST and KNOWN like every other row. ratio-commit and ratio-write-tree (den#216) were measure-only
until the record after commit and write-tree stopped reading every staged object: they are listed at trunk's take
before that change, and guarded from the record after it. No row is measure-only now.

The fixture is pull-scale-test.py's, generated with Git's fast-import at --files (12,000): 1,000 directories of four
subdirectories, 5,000 commits. The pull seeds hold their objects in 44 packs, as many fetches leave them; the three
checkouts (cold, warm and changed) are plain clones of the origin, one pack each. Status and diff run in place on them,
read-only (tools/env turns optional locks off), never on copies: a copy changes every file's ctime and inode, so both
tools would re-read every file (den#196). Each pull runs on a fresh copy of its seed, and each stash on a fresh copy
of the changed checkout, refreshed untimed before the measured run. Each state is witnessed before a row reads it, from file times and Git, and each status checkout's
index must be byte-identical after its rows; a failed witness fails its row by name, and is never a pass.

Both tools are started by tools/minimal-parent.c with --evict. CPU (user plus system) and peak resident set are each
the least of --short-takes (nine) takes for status and diff, whose runs are short, and of --takes (three) for the
pulls. The takes run in rounds across the rows, each round taking every row once with the tools alternating, so a
slow stretch of the host cannot take all of one row's takes; every take prints its user and system CPU and its peak.
A row also fails if the two tools' exit statuses differ, if a pull leaves different trees (a stash: different trees
in the entry it saves), or if the two outputs differ in any take; each row says whether they were the same, byte for byte, or different.

Each ratio is den's figure in this take over Git's figure for the row in the first record (FIRST), Git's CPU
corrected by the host factor: Git's CPU on status-cold, pull-ff and pull-merge in this take over the same in the
first record. Git's own readings of its short commands (13 to 31 ms, 7 MB) move 5 to 10% between takes, too much
under a 10% ratchet, while den's figures and the host factor move 0.1 to 6%. The ratio against Git in the same take
is printed beside it as a reading. Git's own reading of each row must lie within GIT_RANGE of its corrected first
record, and the host factor within HOST_RANGE, or the row fails by name, so a broken Git take or a host unlike the
first record's cannot pass.

NEAR_GIT is the multiple of Git's CPU, and of Git's peak, that counts as near Git: 2.0 for both. RATCHET is each
metric's tolerance, 1.10 for CPU and 1.05 for peak (den's peaks move under 1% between takes), and it applies at the
target as well as to a listed ratio, so a metric that lives at the target does not flip between takes. A metric not
in KNOWN prints NEAR at or under NEAR_GIT, NEAR inside the band up to NEAR_GIT times its RATCHET (said on its line),
and fails above the band. A metric in KNOWN is a named known excess, listed with the ratio of the first record that
read it: it prints KNOWN-OVER with the target and its listed ratio, and fails if its ratio grows past its RATCHET
times the listed one, or comes in at or under NEAR_GIT over its RATCHET while still listed (the list must then lose
it). A listed ratio inside the band is said on its line, and may be delisted. A KNOWN-OVER pass never reads as near
Git. A fix removes its row's entries.

CEILING is a regression guard, not the speed bar: a fix that lowers a listed excess, without reaching the band,
sets its row's ceiling under the listing, and the row then fails over its ceiling times its RATCHET whatever the
listing allows. A later fix lowers the ceiling again; the listing stays the first record's reading until the row is
delisted.

Timed rows need an exclusive performance block, so tools/check-status-speed measures them only when DEN_PERF_ROWS=1.
--names prints the rows. --self-check runs the checks that need no den and no Git, on every host.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

NEAR_GIT = 2.0
RATCHET = {'cpu': 1.10, 'peak': 1.05}
# The known excesses, each listed with the ratio of the first record that read it, to two decimals (den#193's
# discovery take, release build, both binaries evicted, the least of three takes). Status CPU read 1.84x cold and
# 1.87x warm, inside the band, so it is not listed. Diff and quiet diff on the warm checkout were listed at 2.85x and
# 2.81x CPU; keeping clean paths out of the whole-worktree comparison brought them to 1.64x and 1.57x, at or under the
# band over the ratchet, so their CPU listings are removed and only their peaks stay listed.
KNOWN = {
    'ratio-status-cold': {'peak': 6.53},
    'ratio-status-warm': {'peak': 5.89},
    'ratio-diff-warm': {'peak': 8.53},
    'ratio-diff-quiet-warm': {'peak': 8.42},
    'ratio-diff-changed': {'cpu': 5.62, 'peak': 12.58},
    'ratio-diff-quiet-changed': {'cpu': 4.86, 'peak': 12.78},
    'ratio-pull-ff': {'cpu': 7.01, 'peak': 8.87},
    'ratio-pull-merge': {'cpu': 10.01, 'peak': 10.62},
    'ratio-stash': {'cpu': 59.60, 'peak': 28.82},
    'ratio-commit': {'cpu': 71.56, 'peak': 25.91},
    'ratio-write-tree': {'cpu': 1109.38, 'peak': 21.87},
}
# Regression guards under a listing (see the docstring). ratio-commit and ratio-write-tree: checking that each staged
# object exists, where each was read whole, and writing their trees through one batch reader, where each tree write
# reopened the repository, took commit from 71.56 times Git's CPU to 18.66 and its peak from 25.91 to 16.98, and
# write-tree from 1109.38 to 9.00 and from 21.87 to 8.42, against this first record in that change's record (19.48,
# 16.73, 9.61 and 8.32 against Git in the same take). Their guards fail commit over 19.00 times the ratchet for CPU
# and 17.00 for peak, and write-tree over 10.00 and 8.50. A guard is set on the figure it judges: commit's peak is
# judged against the first record's Git peak, 16.98, so its guard sits at 17.00 (about 5% under its failing point,
# where peaks moved 1.3 to 2.5% between records). ratio-stash: pairing its paths in one pass took its CPU
# from 59.60 times Git's to 46.67; writing its trees through the batch reader took it to 24.29 and its peak, listed at
# 28.82, to 17.18; its hard reset checking that an unchanged path's blob exists, where it read the blob whole, took
# its CPU to 12.44; building its two trees in a region of their own took its peak to 12.81 (11.31 under wolf 0.2.42,
# CPU 12.80). Its reset taking the scan's flattened HEAD, where it flattened HEAD again, is predicted to take its CPU
# to 10.6 to 11.7 times; the CPU guard fails it over 11.00 times the ratchet, the peak guard over 16.00 times its own.
CEILING = {
    'ratio-stash': {'cpu': 11.00, 'peak': 16.00},
    'ratio-commit': {'cpu': 19.00, 'peak': 17.00},
    'ratio-write-tree': {'cpu': 10.00, 'peak': 8.50},
}
# Measured, checked for exits, trees and outputs, not yet judged (see the docstring). None is, now.
MEASURE_ONLY = ()
ROWS = {
    'ratio-status-cold': ('cold', ['status', '--porcelain']),
    'ratio-status-warm': ('warm', ['status', '--porcelain']),
    'ratio-diff-warm': ('warm', ['diff']),
    'ratio-diff-quiet-warm': ('warm', ['diff', '--quiet']),
    'ratio-diff-changed': ('changed', ['diff']),
    'ratio-diff-quiet-changed': ('changed', ['diff', '--quiet']),
    'ratio-pull-ff': ('ff', ['pull', '--no-rebase', 'origin', 'main']),
    'ratio-pull-merge': ('merge', ['pull', '--no-rebase', 'origin', 'main']),
    'ratio-stash': ('stash', ['stash']),
    'ratio-commit': ('staged', ['commit', '-q', '-m', 'ratio']),
    'ratio-write-tree': ('staged', ['write-tree']),
}
CHECKOUTS = ('cold', 'warm', 'changed')
# The first record, den#193's discovery take (release build, both binaries evicted, the least of three takes): for each
# row den's CPU (ms) and peak (KiB), then Git's. Each listed ratio in KNOWN is den's over Git's here, to two decimals.
FIRST = {
    'ratio-status-cold': (129.2, 53928, 70.4, 8264),
    'ratio-status-warm': (62.3, 46848, 33.3, 7956),
    'ratio-diff-warm': (42.4, 61796, 14.9, 7244),
    'ratio-diff-quiet-warm': (42.7, 61840, 15.2, 7344),
    'ratio-diff-changed': (86.6, 97252, 15.4, 7728),
    'ratio-diff-quiet-changed': (73.8, 95316, 15.2, 7456),
    'ratio-pull-ff': (389.2, 136080, 55.5, 15348),
    'ratio-pull-merge': (971.2, 163576, 97.0, 15404),
    # stash's first record is a later take (2026-11-30, trunk 0883972, release, the same parent and eviction, the least
    # of five): den 4377.4 ms and 563576 KiB, Git 73.4 ms and 19556 KiB, at a host factor of 0.978 against the take
    # above, so both CPU figures are divided by it to stand on that take's host.
    'ratio-stash': (4475.9, 563576, 75.1, 19556),
    # commit's and write-tree's first record is trunk's take before they stopped reading every staged object
    # (2026-12-01, 4016a5a, release, the same parent and eviction, the least of five): commit den 1414.6 ms and
    # 228392 KiB, Git 19.77 ms and 8816 KiB; write-tree den 6740.6 ms and 178032 KiB, Git 6.08 ms and 8140 KiB; at a
    # host factor of 0.963 against the take above, so each CPU figure is divided by it. Git's CPU keeps two decimals:
    # at 6 to 20 ms, one decimal would move each ratio by up to 1%.
    'ratio-commit': (1469.1, 228392, 20.53, 8816),
    'ratio-write-tree': (7000.2, 178032, 6.31, 8140),
}
HOST_ROWS = ('ratio-status-cold', 'ratio-pull-ff', 'ratio-pull-merge')
HOST_RANGE = (0.80, 1.25)
GIT_RANGE = (0.75, 1.33)
ROOT = Path(__file__).resolve().parent.parent
GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'


def compare_output(git_out, den_out):
    """'same' when byte-identical, else 'differs'."""
    return 'same' if git_out == den_out else 'differs'


def output_verdict(seen):
    """A row's output reading from its takes' readings, and why that fails the row ('' when it does not)."""
    word = 'differs' if 'differs' in seen else 'same'
    return word, ('den\'s output differs from Git\'s' if word == 'differs' else '')


def ratio(den, git):
    """den's figure over Git's: above 1 when den costs more."""
    return den / git if git > 0 else float('inf')


def host_factor(git_ms):
    """Git's CPU (ms) on HOST_ROWS in this take over the same in FIRST: how fast this host runs Git."""
    return sum(git_ms[r] for r in HOST_ROWS) / sum(FIRST[r][2] for r in HOST_ROWS)


def judge(row, metric, value, known=None, ceiling=None):
    """(passes, word, detail) for one metric of one row."""
    known = KNOWN if known is None else known
    ceiling = CEILING if ceiling is None else ceiling
    listed = known.get(row, {}).get(metric)
    guard = ceiling.get(row, {}).get(metric)
    if guard is not None and value > guard * RATCHET[metric]:
        return False, 'CEILING', f'a regression guard at {guard}, fails over {guard * RATCHET[metric]:.2f}'
    top, floor = NEAR_GIT * RATCHET[metric], NEAR_GIT / RATCHET[metric]
    if listed is None:
        if value <= NEAR_GIT:
            return True, 'NEAR', f'target {NEAR_GIT}'
        if value <= top:
            return True, 'NEAR', f'over the target {NEAR_GIT}, inside the band to {top:.2f}'
        return False, 'OVER', f'target {NEAR_GIT}, band to {top:.2f}, not listed'
    limit = listed * RATCHET[metric]
    if value <= floor:
        return False, 'DELIST', f'at or under {floor:.2f} (the target {NEAR_GIT} over the ratchet) while listed at ' \
            f'{listed}: the list must lose it'
    if value > limit:
        return False, 'GREW', f'listed {listed}, fails over {limit:.2f}'
    band = f'; inside the band to {top:.2f}, may be delisted' if value <= top else ''
    held = f'; the regression guard at {guard} fails it over {guard * RATCHET[metric]:.2f}' if guard is not None else ''
    return True, 'KNOWN-OVER', f'target {NEAR_GIT}, listed {listed}, fails over {limit:.2f}{band}{held}'


def work_times(root):
    times = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not (d == str(root) and x == '.git')]
        times += [os.lstat(os.path.join(d, f)).st_mtime for f in files]
    return min(times), max(times)


def refresh_checkouts(st, git_run):
    # The witness requires a full second, not merely a different integer
    # second. Wait for the files' actual timestamps, before any timed start.
    newest = {c: work_times(st / c)[1] for c in CHECKOUTS}
    ready = max(newest.values()) + 1
    delay = ready - time.time()
    if delay > 0:
        time.sleep(delay + 0.05)
    for c in CHECKOUTS:
        git_run(['update-index', '-q', '--refresh'], st / c)
        # A clean refresh can be a no-op, leaving the clone's old timestamp.
        # Set only the index time to now, never to a synthetic future time.
        # The cold checkout is backdated separately. Keep the witness below
        # independent; a bad setup must still fail, never retry a measurement.
        path = st / c / '.git/index'
        if c != 'cold' and path.stat().st_mtime < newest[c] + 1:
            os.utime(path, None)


def self_check():
    failures = 0

    def say(ok, text):
        nonlocal failures
        failures += not ok
        print(('PASS ' if ok else 'FAIL ') + text, flush=True)

    say(NEAR_GIT == 2.0, f'ratio-scale-target NEAR_GIT is 2.0 for CPU and peak ({NEAR_GIT})')
    say(RATCHET == {'cpu': 1.10, 'peak': 1.05},
        'ratio-scale-ratchet a listed CPU ratio may grow 10%, a listed peak 5%, no more')
    say(len(ROWS) == 11 and all(n.startswith('ratio-') for n in ROWS), 'ratio-scale-names eleven rows')
    say(all(r in ROWS and r not in FIRST and r not in KNOWN and r not in CEILING for r in MEASURE_ONLY),
        'ratio-scale-measure-only every measure-only row is a row with no first record, listing or guard yet')
    bad = [f'{r}.{m}' for r, metrics in KNOWN.items() for m, v in metrics.items()
           if r not in ROWS or m not in RATCHET or type(v) not in (int, float) or v <= NEAR_GIT * RATCHET[m]]
    say(not bad, 'ratio-scale-known every listed entry names a row and a metric, with a ratio over its band'
        + (': ' + ', '.join(bad) if bad else ''))
    loose = [f'{r}.{m}' for r, metrics in CEILING.items() for m, v in metrics.items()
             if m not in KNOWN.get(r, {}) or type(v) not in (int, float) or not NEAR_GIT * RATCHET[m] < v < KNOWN[r][m]]
    say(not loose, 'ratio-scale-ceiling every regression guard names a listed metric and lies between the band and the '
        'listing' + (': ' + ', '.join(loose) if loose else ''))
    guarded, guard = {'r': {'cpu': 7.0}}, {'r': {'cpu': 5.0}}
    say(judge('r', 'cpu', 5.5, guarded, guard)[:2] == (True, 'KNOWN-OVER')
        and judge('r', 'cpu', 5.51, guarded, guard)[:2] == (False, 'CEILING')
        and judge('r', 'cpu', 7.7, guarded, guard)[:2] == (False, 'CEILING')
        and judge('r', 'cpu', 7.7, guarded, {})[:2] == (True, 'KNOWN-OVER'),
        'ratio-scale-guard listed at 7.0 and guarded at 5.0: passes 5.5, fails 5.51 and 7.7, which the listing alone '
        'passes')
    say(ratio(3.0, 1.5) == 2.0 and ratio(1.0, 2.0) == 0.5, 'ratio-scale-ratio den over Git: 3 over 1.5 is 2.0')
    wrong = [f'{r}.{m}' for r, metrics in KNOWN.items() for m, v in metrics.items() if r in FIRST
             and v != round(FIRST[r][0] / FIRST[r][2] if m == 'cpu' else FIRST[r][1] / FIRST[r][3], 2)]
    say(sorted(FIRST) == sorted(r for r in ROWS if r not in MEASURE_ONLY) and not wrong, 'ratio-scale-first every '
        'judged row has its first record, and every listed ratio is den\'s over Git\'s there'
        + (': ' + ', '.join(wrong) if wrong else ''))
    first_git = {r: FIRST[r][2] for r in HOST_ROWS}
    say(host_factor(first_git) == 1.0 and host_factor({r: 0.9 * v for r, v in first_git.items()}) == 0.9
        and HOST_RANGE == (0.80, 1.25) and GIT_RANGE == (0.75, 1.33),
        f'ratio-scale-host the host factor is 1 at the first record and follows Git\'s CPU on {", ".join(HOST_ROWS)}; '
        f'host within {HOST_RANGE}, each row\'s Git within {GIT_RANGE}')
    g = b'diff --git a/f b/f\nindex c314fc05a..e92edf203 100644\n--- a/f\n'
    say(compare_output(g, g) == 'same'
        and compare_output(g, g.replace(b'c314fc05a..e92edf203', b'c314fc0..e92edf2')) == 'differs'
        and compare_output(g, g.replace(b'c314fc05a..e92edf203', b'c314fc1..e92edf2')) == 'differs'
        and compare_output(g, g.replace(b'e92edf203 100644', b'e92edf2 100755')) == 'differs'
        and compare_output(g, g.replace(b'--- a/f', b'--- a/g')) == 'differs',
        'ratio-scale-output only byte-identical outputs read same; index-line ids of another length (den#197, '
        'fixed), another id, mode or line read differs')
    say(output_verdict({'same'}) == ('same', '') and output_verdict({'same', 'differs'})[0] == 'differs'
        and output_verdict({'same', 'differs'})[1] != '',
        'ratio-scale-output-verdict a row whose output differs from Git\'s in any take fails, and says so')
    for m in ('cpu', 'peak'):
        t = RATCHET[m]
        near, edge = NEAR_GIT, round(NEAR_GIT * t, 4)
        over, floor = round(edge + 0.01, 4), NEAR_GIT / t
        say(judge('r', m, near, {})[:2] == (True, 'NEAR') and judge('r', m, edge, {})[:2] == (True, 'NEAR')
            and 'inside the band' in judge('r', m, edge, {})[2] and judge('r', m, over, {})[:2] == (False, 'OVER'),
            f'ratio-scale-unlisted-{m} passes {near} and {edge} (inside the band, said so) and fails {over}')
        listed = {'r': {m: round(NEAR_GIT + 5, 2)}}
        top = listed['r'][m]
        say(judge('r', m, round(top * t, 4), listed)[:2] == (True, 'KNOWN-OVER')
            and judge('r', m, round(top * t + 0.01, 4), listed)[:2] == (False, 'GREW')
            and judge('r', m, floor, listed)[:2] == (False, 'DELIST')
            and judge('r', m, round(floor + 0.01, 4), listed)[:2] == (True, 'KNOWN-OVER')
            and judge('r', m, near, listed)[:2] == (True, 'KNOWN-OVER'),
            f'ratio-scale-listed-{m} at {top}: passes up to {t:.2f} times it and fails past it; fails at {floor:.4f} '
            f'and passes above it, the target included')
    # A clone can finish across a second boundary. Git may then find no
    # racy entries and leave its index untouched on update-index --refresh.
    with tempfile.TemporaryDirectory() as tmp:
        st = Path(tmp)
        second = int(time.time()) - 5
        refreshed = []

        def unchanged(args, cwd, check=True):
            assert args == ['update-index', '-q', '--refresh']
            refreshed.append(cwd.name)

        for c in CHECKOUTS:
            root = st / c
            (root / '.git').mkdir(parents=True)
            (root / 'file').write_bytes(b'clean')
            (root / '.git/index').write_bytes(b'unchanged')
            os.utime(root / 'file', (second - 0.001, second - 0.001))
            os.utime(root / '.git/index', (second, second))
        newest = work_times(st / 'warm')[1]
        before = (st / 'warm/.git/index').stat().st_mtime
        refresh_checkouts(st, unchanged)
        say(int(newest) < int(before) and before < newest + 1 and refreshed == list(CHECKOUTS)
            and all((st / c / '.git/index').stat().st_mtime >= newest + 1
                    and (st / c / '.git/index').read_bytes() == b'unchanged'
                    and work_times(st / c)[1] == newest for c in ('warm', 'changed')),
            'ratio-scale-warm-boundary a no-op refresh across a second boundary leaves a full second of separation')

    starts = [node.elts for node in ast.walk(ast.parse(Path(__file__).read_text())) if isinstance(node, ast.List)
              and node.elts and isinstance(node.elts[0], ast.Call) and 'parent' in ast.unparse(node.elts[0])]
    say(starts and all(len(e) > 1 and isinstance(e[1], ast.Constant) and e[1].value == '--evict' for e in starts),
        f'ratio-scale-evict every start of the parent passes --evict ({len(starts)} read from the source)')
    leaf = (ROOT / 'tools/check-status-speed').read_text()
    say('ratio-scale-test.py --self-check' in leaf and 'ratio-scale-test.py --names' in leaf
        and 'ratio-scale: NOT MEASURED' in leaf and 'target/runs/ratio-scale.json' in leaf,
        'ratio-scale-leaf the performance leaf runs the self-check everywhere, measures under DEN_PERF_ROWS=1, and '
        'says NOT MEASURED otherwise')
    print(f'ratio-scale-test: {failures} failures', flush=True)
    return int(failures > 0)


def measure(a):
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, git
    den = str(Path(a.den).resolve())
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'
    out = Path(a.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    rows = {r: v for r, v in ROWS.items() if a.filter in r}
    report = dict(near_git=NEAR_GIT, ratchet=RATCHET, known=KNOWN, rows={})

    def finish(fails):
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(json.dumps(report, indent=1) + '\n')
        words = [w for r in report['rows'].values() for w in (r.get('cpu_word'), r.get('peak_word'))]
        print(f'ratio-scale: MEASURED rows={len(rows)} pass={len(rows) - fails} fail={fails} '
              f'known-over={words.count("KNOWN-OVER")} near={words.count("NEAR")} '
              f'measure-only={sum(r in MEASURE_ONLY for r in rows)} (target {NEAR_GIT}; band to '
              f'{NEAR_GIT * RATCHET["cpu"]:.2f} CPU, {NEAR_GIT * RATCHET["peak"]:.2f} peak; ratchet '
              f'{RATCHET["cpu"]} CPU, {RATCHET["peak"]} peak)', flush=True)
        return int(fails > 0)

    def fail_all(why):
        for row in rows:
            report['rows'][row] = dict(verdict='FAIL', why=why)
            print(f'FAIL {row} {why}', flush=True)
        return finish(len(rows))

    def git_run(args, cwd, check=True):
        p = subprocess.run([git, *map(str, args)], cwd=cwd, capture_output=True)
        assert p.returncode == 0 or not check, (args, p.stderr[-300:])
        return p

    # The fixture: pull-scale-test.py's generator, through its up-to-date row (one take, its own reading discarded).
    fx = out / 'pull-scale'
    shape_args = ['--files', str(a.files), '--commits', str(a.commits), '--packs', str(a.packs),
                  '--moved', str(a.moved)]
    p = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'tools/pull-scale-test.py'), '--tier', 'release',
                        '--den', den, '--takes', '1', '--filter', 'uptodate', *shape_args, '--out', str(fx)],
                       capture_output=True, text=True)
    (out / 'fixture.log').write_text(p.stdout + p.stderr)
    shape = [line for line in p.stdout.splitlines() if line.startswith('SHAPE ')]
    if not shape or not all((fx / n).exists() for n in ('origin.git', 'seed-ff', 'seed-merge')):
        return fail_all(f'fixture not made (pull-scale-test.py exit {p.returncode}; see {out / "fixture.log"})')
    print(shape[0], flush=True)
    report['shape'] = shape[0]

    st = out / 'st'
    for c in CHECKOUTS:
        git_run(['clone', '-q', '--no-local', fx / 'origin.git', st / c], out)
        git_run(['config', 'gc.auto', '0'], st / c)
        git_run(['config', 'maintenance.auto', 'false'], st / c)
    first = git_run(['ls-files'], st / 'changed').stdout.decode().splitlines()[0]
    with open(st / 'changed' / first, 'a') as f:
        f.write('a different first file, longer than the one it replaces\n')
    refresh_checkouts(st, git_run)

    oldest, _ = work_times(st / 'cold')
    os.utime(st / 'cold/.git/index', (oldest - 1, oldest - 1))

    def digest(c):
        return hashlib.sha256((st / c / '.git/index').read_bytes()).hexdigest()
    digests = {c: digest(c) for c in CHECKOUTS}

    def witness(state, cwd):
        """None when cwd is in the stated state, else why not."""
        index = os.stat(cwd / '.git/index').st_mtime
        lo, hi = work_times(cwd)
        if state == 'cold':
            return None if index < lo else f'cold: the index is {index - lo:+.1f} s from the oldest file, not before it'
        if index < hi + 1:
            return f'{state}: the index is {index - hi:+.1f} s from the newest file, not a second after it'
        if state in ('warm', 'changed', 'stash', 'staged'):
            names = git_run(['diff', '--name-only'], cwd).stdout.decode().splitlines()
            want = [first] if state in ('changed', 'stash') else []
            if names != want:
                return f'{state}: {len(names)} paths differ, not {len(want)}'
        if state == 'staged':
            staged = git_run(['diff', '--cached', '--name-only'], cwd).stdout.decode().splitlines()
            if staged != [first]:
                return f'staged: {len(staged)} paths staged, not 1'
        return None

    def place(state, tool):
        if state in CHECKOUTS:
            return st / state
        work = out / f'work-{tool}'
        if work.exists():
            shutil.rmtree(work)
        seed = st / 'changed' if state in ('stash', 'staged') else fx / f'seed-{state}'
        subprocess.run(['cp', '-a', str(seed), str(work)], check=True)
        git_run(['update-index', '-q', '--refresh'], work)
        if state == 'staged':
            git_run(['add', first], work)
        return work

    parent = out / 'minimal-parent'
    subprocess.run(['cc', '-O2', '-o', str(parent), str(ROOT / 'tools/minimal-parent.c')], check=True)
    usage = out / 'usage'

    def measured(argv, cwd):
        usage.unlink(missing_ok=True)
        proc = subprocess.Popen([str(parent), '--evict', str(usage), *map(str, argv)], cwd=cwd,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        sink = {}
        readers = [threading.Thread(target=lambda n=n, s=s: sink.__setitem__(n, s.read()))
                   for n, s in (('out', proc.stdout), ('err', proc.stderr))]
        for r in readers:
            r.start()
        for r in readers:
            r.join()
        assert proc.wait() == 0, ('minimal parent', proc.returncode)
        status, maxrss, user, system, _wall = usage.read_text().split()
        state = Path(str(usage) + '.state').read_text().split()
        return dict(status=int(status), user=float(user), system=float(system), cpu=float(user) + float(system),
                    kib=int(maxrss), file_state=state[0], stdout=sink['out'])

    def takes_of(state):
        return a.short_takes if state in CHECKOUTS else a.takes

    # The takes run in rounds across the rows, each round taking every row once, so a slow stretch of the host
    # cannot take all of one row's takes.
    best, why = {row: {} for row in rows}, {row: [] for row in rows}
    for take in range(max(takes_of(state) for state, _ in rows.values())):
        for row, (state, argv) in rows.items():
            if take >= takes_of(state):
                continue
            trees, outs = {}, {}
            for tool, exe in (('git', git), ('den', den)):
                cwd = place(state, tool)
                w = witness(state, cwd)
                if w:
                    why[row].append(f'take {take + 1} {tool}: {w}')
                    continue
                m = measured([exe, *argv], cwd)
                print(f'TAKE {row} {take + 1} {tool} cpu {m["cpu"] * 1000:.1f} ms (user {m["user"] * 1000:.1f}, '
                      f'system {m["system"] * 1000:.1f}) peak {m["kib"]} KiB exit {m["status"]}', flush=True)
                report['rows'].setdefault(row, {}).setdefault('takes', []).append(
                    dict(take=take + 1, tool=tool, user=m['user'], system=m['system'], kib=m['kib'],
                         status=m['status']))
                b = best[row].setdefault(tool, dict(cpu=m['cpu'], kib=m['kib'], status=set(), file_state=set()))
                b['cpu'], b['kib'] = min(b['cpu'], m['cpu']), min(b['kib'], m['kib'])
                b['status'].add(m['status'])
                b['file_state'].add(m['file_state'])
                outs[tool] = m['stdout']
                if state not in CHECKOUTS:
                    saved = 'refs/stash^{tree}' if state == 'stash' else 'HEAD^{tree}'
                    trees[tool] = git_run(['rev-parse', saved], cwd).stdout.strip()
            if len(set(trees.values())) > 1:
                why[row].append(f'take {take + 1}: the two tools left different trees')
            if len(outs) == 2:
                seen = report['rows'].setdefault(row, {}).setdefault('outputs', set())
                seen.add(compare_output(outs['git'], outs['den']))

    missing = [r for r in HOST_ROWS if r not in rows or 'git' not in best[r]]
    host = None if missing else host_factor({r: best[r]['git']['cpu'] * 1000 for r in HOST_ROWS})
    host_why = (f'the host factor needs {", ".join(missing)} measured' if missing else None
                if HOST_RANGE[0] <= host <= HOST_RANGE[1] else
                f'the host factor {host:.3f} is outside {HOST_RANGE}: not comparable to the first record')
    report['host'] = host
    print(f'HOST factor {"none" if host is None else f"{host:.3f}"}: Git\'s CPU on {", ".join(HOST_ROWS)} against '
          f'the first record' + (f'; {host_why}' if host_why else ''), flush=True)
    fails = 0
    for row, (state, argv) in rows.items():
        if state in CHECKOUTS and digest(state) != digests[state]:
            why[row].append(f'the {state} checkout\'s index changed, so the takes did not read one state')
        if not why[row] and best[row]['git']['status'] != best[row]['den']['status']:
            why[row].append(f'exit status git {sorted(best[row]["git"]["status"])} den '
                            f'{sorted(best[row]["den"]["status"])}')
        if host_why and row not in MEASURE_ONLY:
            why[row].append(host_why)
        if not why[row] and row not in MEASURE_ONLY:
            g = best[row]['git']
            for name, got, ref in (('CPU', g['cpu'] * 1000, FIRST[row][2] * host), ('peak', g['kib'], FIRST[row][3])):
                if not GIT_RANGE[0] <= got / ref <= GIT_RANGE[1]:
                    why[row].append(f'Git\'s {name} reads {got / ref:.2f} times its first record corrected for the '
                                    f'host, outside {GIT_RANGE}')
        entry = report['rows'].setdefault(row, {})
        seen = entry.pop('outputs', set())
        entry['output'], output_why = output_verdict(seen)
        if output_why:
            why[row].append(output_why)
        if why[row]:
            fails += 1
            entry.update(verdict='FAIL', why='; '.join(why[row]))
            print(f'FAIL {row} {"; ".join(why[row])}', flush=True)
            continue
        d, g = best[row]['den'], best[row]['git']
        take_cpu, take_peak = ratio(d['cpu'], g['cpu']), ratio(d['kib'], g['kib'])
        if row in MEASURE_ONLY:
            cpu, peak = take_cpu, take_peak
            unjudged = 'against Git in this take; not judged until its first record'
            (cpu_ok, cpu_word, cpu_why), (peak_ok, peak_word, peak_why) = \
                (True, 'MEASURE-ONLY', unjudged), (True, 'MEASURE-ONLY', unjudged)
        else:
            cpu, peak = ratio(d['cpu'] * 1000, FIRST[row][2] * host), ratio(d['kib'], FIRST[row][3])
            (cpu_ok, cpu_word, cpu_why), (peak_ok, peak_word, peak_why) = judge(row, 'cpu', cpu), judge(row, 'peak', peak)
        ok = cpu_ok and peak_ok
        fails += not ok
        entry.update(verdict='PASS' if ok else 'FAIL', den_cpu=d['cpu'], den_kib=d['kib'], git_cpu=g['cpu'],
                     git_kib=g['kib'], cpu=round(cpu, 3), peak=round(peak, 3), cpu_word=cpu_word,
                     peak_word=peak_word, take_cpu=round(take_cpu, 3), take_peak=round(take_peak, 3),
                     file_state=sorted(d['file_state'] | g['file_state']),
                     takes_each=takes_of(state))
        print(f'{"PASS" if ok else "FAIL"} {row} den cpu {d["cpu"] * 1000:.1f} ms peak {d["kib"]} KiB; git cpu '
              f'{g["cpu"] * 1000:.1f} ms peak {g["kib"]} KiB; cpu {cpu:.2f}x {cpu_word} ({cpu_why}; this take '
              f'{take_cpu:.2f}x); peak {peak:.2f}x {peak_word} ({peak_why}; this take {take_peak:.2f}x); least of '
              f'{takes_of(state)}; output {entry["output"]}; file state '
              f'{",".join(entry["file_state"])}', flush=True)
    return finish(fails)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--names', action='store_true')
    parser.add_argument('--self-check', action='store_true')
    parser.add_argument('--den')
    parser.add_argument('--out', default=str(ROOT / 'target/ratio-shape'))
    parser.add_argument('--report', default=str(ROOT / 'target/runs/ratio-scale.json'))
    parser.add_argument('--files', type=int, default=12000)
    parser.add_argument('--commits', type=int, default=5000)
    parser.add_argument('--packs', type=int, default=44)
    parser.add_argument('--moved', type=int, default=20)
    parser.add_argument('--takes', type=int, default=3, help='takes of each pull row')
    parser.add_argument('--short-takes', type=int, default=9, help='takes of each status and diff row')
    parser.add_argument('--filter', default='')
    a = parser.parse_args()
    if a.names:
        print('\n'.join(ROWS))
        return 0
    if a.self_check:
        return self_check()
    assert a.den, '--den is required to measure'
    return measure(a)


if __name__ == '__main__':
    raise SystemExit(main())
