#!/usr/bin/env python3
"""A transition's refusals, beside trunk's.

A transition (worktree.transition_held, as a merge's) scans the work tree, checks
and writes it, and builds the next index's cache tree last. The scan runs in a
region of its own, and a scan that fails there is run again outside it, where
its error can leave. Everything up to the cache tree runs in one region, and a
failure there, which may come after files were written, is copied out and raised
once the region is freed: never run again. These rows force a failure in each
place and require the refusal to be what trunk 4f06309 gave on the same input:
the same text, the same exit, and the same work tree and index afterwards. A
half-applied transition must leave what trunk's left.

The fixture is made with Git alone: 32 files in d0..d3/s0..s1, committed on
main, and a second commit, `target`, that changes d0/s0/f0.txt and adds
zz/new.txt; and a tree, `big`, which is target's plus zzz-big.txt, 200,000
bytes, sorted last. probes/transition-rerun-client moves the work tree toward
main's own tree (the scan and tree rows) or toward target's or big's (the
prepare row), as a merge's transition does:

  transition-rerun-scan   (a) the index value with its last entry dropped, so
                          its cache tree names an entry it lacks, not held
                          validated: the scan refuses it; (b) a tracked file
                          replaced by a named pipe, which the scan cannot read:
                          the scan refuses it by name;
  transition-rerun-prepare  (a) d0/s0/f0.txt changed in the work tree, which
                          target changes too: the checks refuse it before any
                          write, with Git's "would be overwritten by merge"
                          message, built inside the region; (b) toward big,
                          the probe under a file-size limit of 64 KiB (set in
                          the probe's own process only, SIGXFSZ ignored): the
                          checks pass, d0/s0/f0.txt and zz/new.txt are written,
                          and the write of zzz-big.txt fails, a refusal after
                          writes have started. It is an environmental failure,
                          which Git meets the same way, so no check before the
                          writes can catch it. A guard requires the refusal and
                          the earlier write; its self-test, the same case with
                          zzz-big.txt at 1,000 bytes, must trip it;
  transition-rerun-trees  the target names added/twice.txt twice: the
                          transition writes it, then the cache tree refuses the
                          doubled entry.

The trunk figures were read with trunk's own build of this probe on this
fixture (the probe calls only what trunk already has). tools/check-worktree
builds the probe for the tier and passes it as --probe: its build may take
longer on a slow host than the 120 seconds each command here is allowed. A
probe that is not there is refused by name.
"""
import argparse
import resource
import signal
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

# case: (exit, stdout, digest of the work tree and index afterwards), as trunk 4f06309 gave them.
# Read with --observe at the rows commit, whose den code is trunk's, on native and release alike. The pipe's kind, 4,
# is the runtime's fixed code for a fifo on every host.
TRUNK = {
    'scan-malformed': (1, 'refused=invalid_index\n', '06cfac5b97d538c9'),
    'scan-file': (1, 'refused=Unsupported(tracked worktree file kind 4 at d1/s0/f2.txt)\n', '93a05a24b3c053b6'),
    'prepare-dirty': (1, 'refused=Failure(Your local changes to the following files would be overwritten by merge:\n'
                      '\td0/s0/f0.txt\nPlease commit your changes or stash them before you merge.\nAborting)\n',
                      '867babdf5cb42dff'),
    'prepare-written': (1, 'refused=io\n', '9537d874b8bda078'),
    'trees-twice': (1, 'refused=invalid_index\n', '6043f2b44d5f702c'),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--probe', required=True,
                        help='probes/transition-rerun-client built for the tier (tools/check-worktree builds it)')
    parser.add_argument('--observe', action='store_true', help='print each case as read, for the trunk figures')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = root / 'target' / 'runs' / ('transition-rerun-' + a.tier)
    # The rows' repositories stay out of target/runs, which CI uploads as
    # evidence: the named-pipe case leaves a named pipe, which the evidence
    # check refuses (tools/evidence-modes.py). Only the summary is evidence.
    trees = root / 'target' / ('transition-rerun-' + a.tier)
    for d in (out, trees):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    git = os.environ['DEN_GIT']

    def run(args, cwd, data=None, ok=True):
        p = subprocess.run([str(x) for x in args], cwd=cwd, input=data, capture_output=True, timeout=120)
        if ok:
            assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p

    probe = Path(a.probe).resolve()
    if not (probe.is_file() and os.access(probe, os.X_OK)):
        raise SystemExit('FAIL transition-rerun-probe-%s: no built probe at %s' % (a.tier, a.probe))

    seed = trees / 'seed'
    run([git, 'init', '-q', '-b', 'main', seed], trees)
    for d in range(4):
        for s in range(2):
            for f in range(4):
                path = seed / f'd{d}' / f's{s}' / f'f{f}.txt'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f'd{d}/s{s}/f{f}\n')
    run([git, 'add', '-A'], seed)
    run([git, '-c', 'user.name=Den Tester', '-c', 'user.email=den@example.invalid', '-c', 'commit.gpgsign=false',
         'commit', '-q', '-m', 'transition rerun fixture'], seed)
    tree = run([git, 'rev-parse', 'HEAD^{tree}'], seed).stdout.decode().strip()
    # target: d0/s0/f0.txt changed and zz/new.txt added, on a branch; the work tree goes back to main.
    run([git, 'switch', '-q', '-c', 'target'], seed)
    (seed / 'd0/s0/f0.txt').write_text('changed by target\n')
    (seed / 'zz').mkdir()
    (seed / 'zz/new.txt').write_text('added by target\n')
    run([git, 'add', '-A'], seed)
    run([git, '-c', 'user.name=Den Tester', '-c', 'user.email=den@example.invalid', '-c', 'commit.gpgsign=false',
         'commit', '-q', '-m', 'transition rerun target'], seed)
    target_tree = run([git, 'rev-parse', 'HEAD^{tree}'], seed).stdout.decode().strip()
    run([git, 'switch', '-q', 'main'], seed)
    assert not (seed / 'zz').exists()
    # big and small: target's tree plus zzz-big.txt (sorted after zz/new.txt) of 200,000 bytes, or of 1,000 for
    # the guard's self-test, each made in a scratch index.
    def with_file(size, index):
        blob = run([git, 'hash-object', '-w', '--stdin'], seed, b'x' * size).stdout.decode().strip()
        scratch = dict(os.environ, GIT_INDEX_FILE=str(trees / index))
        for args in (['read-tree', target_tree], ['update-index', '--add', '--cacheinfo', f'100644,{blob},zzz-big.txt']):
            p = subprocess.run([git, *args], cwd=seed, env=scratch, capture_output=True, timeout=120)
            assert p.returncode == 0, (args, p.stderr[-300:])
        p = subprocess.run([git, 'write-tree'], cwd=seed, env=scratch, capture_output=True, timeout=120)
        assert p.returncode == 0, p.stderr[-300:]
        return p.stdout.decode().strip()
    big_tree = with_file(200000, 'big.index')
    small_tree = with_file(1000, 'small.index')

    def limited():
        # The probe's own process only: a 64 KiB file-size limit, its signal ignored, so the big write fails.
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536))

    def after_writes(work, returncode):
        """The after-writes case's guard: the transition refused, and only after d0/s0/f0.txt was written."""
        if returncode == 0:
            return 'the transition did not fail'
        if (work / 'd0/s0/f0.txt').read_text() != 'changed by target\n':
            return 'no write before the failure'
        return None

    def state(work):
        """The work tree's files (kind and content) and the index's entries, as one digest."""
        files = []
        for p in sorted(work.rglob('*')):
            rel = p.relative_to(work).as_posix()
            if rel == '.git' or rel.startswith('.git/'):
                continue
            if p.is_symlink():
                files.append((rel, 'link', os.readlink(p)))
            elif p.is_fifo():
                files.append((rel, 'fifo', ''))
            elif p.is_file():
                files.append((rel, 'file', hashlib.sha256(p.read_bytes()).hexdigest()))
        index = run([git, 'ls-files', '-s'], work).stdout.decode()
        return hashlib.sha256(repr((files, index)).encode()).hexdigest()[:16]

    def case(name):
        work = trees / name
        shutil.copytree(seed, work, symlinks=True)
        args = [probe, name, work, tree]
        if name == 'prepare-dirty':
            args = [probe, 'plain', work, target_tree]
        if name == 'prepare-written':
            args = [probe, 'plain', work, big_tree]
        if name == 'guard-self-test':
            args = [probe, 'plain', work, small_tree]
        if name == 'prepare-dirty':
            (work / 'd0/s0/f0.txt').write_text('changed in the work tree\n')
        if name == 'scan-file':
            target = work / 'd1/s0/f2.txt'
            target.unlink()
            os.mkfifo(target)
        if name == 'trees-twice':
            blob = run([git, 'hash-object', '-w', '--stdin'], work, b'twice\n').stdout.decode().strip()
            args.append(blob)
        if name in ('prepare-written', 'guard-self-test'):
            p = subprocess.run([str(x) for x in args], cwd=work, capture_output=True, timeout=120, preexec_fn=limited)
        else:
            p = run(args, work, ok=False)
        assert p.stderr == b'', (name, p.stderr[-300:])
        if name == 'prepare-written':
            # The fixture's point: the refusal comes after the transition began writing.
            assert after_writes(work, p.returncode) is None, 'prepare-written: ' + str(after_writes(work, p.returncode))
        if name == 'guard-self-test':
            # Red first: with zzz-big.txt under the limit nothing fails, and the guard must say so.
            return after_writes(work, p.returncode)
        return (p.returncode, p.stdout.decode('utf-8', 'replace'), state(work))

    tripped = case('guard-self-test')
    got = {name: case(name) for name in TRUNK}
    if a.observe:
        for name, value in got.items():
            print(f'OBSERVE {name} {value!r}', flush=True)
    rows = [
        ('scan', got['scan-malformed'] == TRUNK['scan-malformed'] and got['scan-file'] == TRUNK['scan-file'],
         'a malformed value: %r (trunk %r); an unreadable file: %r (trunk %r)' % (
             got['scan-malformed'], TRUNK['scan-malformed'], got['scan-file'], TRUNK['scan-file'])),
        ('prepare', got['prepare-dirty'] == TRUNK['prepare-dirty'] and
         got['prepare-written'] == TRUNK['prepare-written'],
         'a dirty file the target changes: %r (trunk %r); a write that fails after writes began: %r (trunk %r)' % (
             got['prepare-dirty'], TRUNK['prepare-dirty'], got['prepare-written'], TRUNK['prepare-written'])),
        ('trees', got['trees-twice'] == TRUNK['trees-twice'],
         'a doubled target entry: %r (trunk %r)' % (got['trees-twice'], TRUNK['trees-twice'])),
        ('guard', tripped == 'the transition did not fail',
         'the after-writes guard, given the case with zzz-big.txt under the limit: %r' % tripped),
    ]
    failed = 0
    summary = []
    for name, ok, words in rows:
        line = '%s transition-rerun-%s-%s %s' % ('PASS' if ok else 'FAIL', name, a.tier, words)
        print(line, flush=True)
        summary.append(line)
        failed += not ok
    (out / 'summary.txt').write_text('\n'.join(summary) + '\n')
    print('transition-rerun %s: %d/%d rows pass' % (a.tier, len(rows) - failed, len(rows)), flush=True)
    raise SystemExit(1 if failed else 0)


if __name__ == '__main__':
    main()
