"""Count the work a merging pull repeats, and check the pull against Git.

The ratio rows' merging pull scanned the whole work tree five times, walked for
the merge base twice and read every tree of all three merge endpoints. Here the
layout and last twenty edits of ratio-pull-merge stand without the long
history: 12,000 files in 1,000 top-level directories of four subdirectories
each, and twenty upstream commits that change 60 of those directories. The
local branch is upstream's twentieth-last commit with one local commit that
adds a file at the root, so a pull merges. probes/pull-work-client runs that
pull through wiregit.pull_counted and prints what it counted.

Rows, exact on every host and tier:

  pull-merge-scans       two work-tree scans: one for the dirt check, the
                         staged check and the first transition, one for the
                         safety check and the second;
  pull-merge-walks       one merge-base walk: the merge takes the base the
                         pull's own walk found;
  pull-merge-tree-reads  122 tree reads for the three endpoints: none for
                         ours, whose trees the index's entries are proven to
                         hold; 121 for theirs (the root, the 60 changed
                         directories and the one changed subdirectory of
                         each); 1 for the base, whose directories are all the
                         index's (each walk read every tree it met: 5,303);
  pull-merge-transition  den's merging pull leaves Git's exit status, output,
                         HEAD, index entries and clean status.

Run through tools/env, like the other merge comparisons.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def run(cwd, *argv, data=None, env=None):
    return subprocess.run(argv, cwd=cwd, capture_output=True, input=data, check=True, timeout=180,
                          env=env).stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='native')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    probe = root / 'target' / args.tier / 'pull-work-client'
    den = probe.with_name('den')
    git = os.environ['DEN_GIT']
    # No editor: a merge commit takes its message as given, whatever stdin is.
    env = dict(os.environ, GIT_MERGE_AUTOEDIT='no')
    failures = []

    def row(name, ok, details):
        print(('PASS ' if ok else 'FAIL ') + name + ' ' + details, flush=True)
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory(dir=root / 'target') as tmp:
        base = Path(tmp)
        source = base / 'source'
        run(base, git, 'init', '-q', '-b', 'main', source)
        stream = bytearray()
        for c in [0, *range(4980, 5000)]:
            stream.extend(f'commit refs/heads/main\ncommitter Den <den@example.invalid> {1700000000+c} +0000\n'
                          'data 4\nmsg\n'.encode())
            for i in (range(12000) if not c else [(c * 7 + k * 131) % 12000 for k in range(3)]):
                path = f'd{i % 1000:03}/s{(i // 1000) % 4}/f{i:05}.txt'
                body = f'{path} revision {c}\n'
                stream.extend(f'M 100644 inline {path}\ndata {len(body)}\n{body}\n'.encode())
            stream.extend(b'\n')
        run(source, git, 'fast-import', '--quiet', data=stream)
        right = run(source, git, 'rev-parse', 'main').strip()
        # The local clone holds nothing of the twenty upstream commits, so the
        # pull fetches them, as the ratio row's does.
        run(source, git, 'update-ref', 'refs/heads/main', 'main~20')
        seed = base / 'seed'
        run(base, git, 'clone', '-q', '--no-local', '-b', 'main', source, seed)
        run(source, git, 'update-ref', 'refs/heads/main', right)
        run(seed, git, 'remote', 'set-url', 'origin', source.as_uri())
        (seed / 'local-witness.txt').write_text('local independent change\n')
        run(seed, git, 'add', 'local-witness.txt')
        run(seed, git, 'commit', '-q', '-m', 'Add an independent local change')
        local = run(seed, git, 'rev-parse', 'HEAD').strip()
        assert len(run(seed, git, 'ls-files', '-z').split(b'\0')) == 12002

        def copy(name):
            work = base / name
            shutil.copytree(seed, work, symlinks=True)
            run(work, git, 'update-index', '-q', '--refresh')
            return work

        def state(work, result, strip=b''):
            err = result.stderr.replace(strip, b'') if strip else result.stderr
            return (result.returncode, result.stdout, err, run(work, git, 'rev-parse', 'HEAD'),
                    run(work, git, 'ls-files', '--stage', '-z'), run(work, git, 'status', '--porcelain', '-z'))

        pull = ['pull', '--no-rebase', 'origin', 'main']
        oracle_work = copy('oracle')
        oracle = state(oracle_work, subprocess.run([git, *pull], cwd=oracle_work, capture_output=True, timeout=180,
                                                   env=env, stdin=subprocess.DEVNULL))
        assert oracle[0] == 0 and oracle[-1] == b'', oracle[2][-300:]
        merged = run(oracle_work, git, 'rev-parse', 'HEAD^1', 'HEAD^2').split()
        assert merged == [local, right], merged

        counted_work = copy('counted')
        p = subprocess.run([probe, *pull[1:]], cwd=counted_work, capture_output=True, timeout=180, env=env,
                           stdin=subprocess.DEVNULL)
        found = re.search(rb'scans=(\d+) walks=(\d+) reads=(\d+) exit=(-?\d+)\n\Z', p.stderr)
        counts = [int(x) for x in found.groups()] if found else None
        counted = counts is not None and p.returncode == 0 and counts[3] == 0 and \
            state(counted_work, p, found.group(0))[3:] == oracle[3:]
        said = f'exit={p.returncode} {p.stderr[-160:]!r}' if not counts else \
            f'scans={counts[0]} walks={counts[1]} reads={counts[2]} exit={counts[3]} pull as Git={counted}'
        row('pull-merge-scans', counted and counts[0] == 2, f'{said}; expected 2 scans')
        row('pull-merge-walks', counted and counts[1] == 1, f'{said}; expected 1 merge-base walk')
        row('pull-merge-tree-reads', counted and counts[2] == 122,
            f'{said}; expected 0 ours plus 121 theirs plus 1 base')

        candidate = copy('candidate')
        mine = state(candidate, subprocess.run([den, *pull], cwd=candidate, capture_output=True, timeout=180,
                                               env=env, stdin=subprocess.DEVNULL))
        row('pull-merge-transition', mine == oracle,
            f'exit={mine[0]} differences={[i for i in range(len(mine)) if mine[i] != oracle[i]]}')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
