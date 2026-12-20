#!/usr/bin/env python3
"""Peak memory of cherry-pick, revert and merge at 12,000 files, beside Git.

A replay command's working sets must not outlive the phase that made them:
each phase runs in a region and keeps only its answer, as merge's phases do.
Where one does not, every phase's scratch adds to the next and the peak grows
with the number of phases (cherry-pick held 387 MiB here, 39 times Git's).
These rows bound the peak so that no change raises it unseen.

The fixture is built by the pinned Git: 12,000 files at
dNNN/sN/fNNNNN.txt in 1,000 directories of four subdirectories each, one
commit; then side changes the first file and main the second. Its objects are
in one pack. Before each take the fixture is copied, every file's mtime is set
back, and the index is refreshed and its cache tree written, so the command
starts from a warm index, as a user's would.

Rows, each in a fresh copy, for both tools:

  replay-peak-pick    `cherry-pick side`
  replay-peak-revert  `revert --no-edit HEAD`
  replay-peak-merge   `merge --no-ff --no-edit -m joined side`

Each tool starts through minimal-parent.c --evict, so its peak resident set is
its own. Takes interleave the tools; each measure is a tool's minimum over
--takes. The exit status, stdout, stderr and HEAD must equal Git's (tools/env
pins the identity and the dates, so the two commits are the same object). den's
peak must be at most PEAK_FACTOR times Git's in the same run. Run on the release
tier, the binary den ships, on Linux.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

# A ceiling, not the bar: five times Git is the bar. Each change that lowers the
# peak lowers this factor with it.
PEAK_FACTOR = 13.0
ROWS = {
    'pick': ['cherry-pick', 'side'],
    'revert': ['revert', '--no-edit', 'HEAD'],
    'merge': ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side'],
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='release')
    parser.add_argument('--den')
    parser.add_argument('--files', type=int, default=12000)
    parser.add_argument('--takes', type=int, default=3)
    parser.add_argument('--timeout', type=float, default=300.0)
    parser.add_argument('--out')
    parser.add_argument('--filter', default='')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = Path(a.out) if a.out else root / 'target/runs' / ('replay-peak-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == \
        'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    den = a.den or str(root / 'target' / a.tier / 'den')
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'

    def run(args, cwd, data=None):
        p = subprocess.run([str(x) for x in args], cwd=cwd, capture_output=True, input=data)
        assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p.stdout

    seed = out / 'seed'
    run([git, 'init', '-q', '-b', 'main', seed], out)
    for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false'), ('index.version', '2'),
                       ('core.filemode', 'true'), ('core.logallrefupdates', 'true')):
        run([git, 'config', key, value], seed)
    paths = [f'd{i % 1000:03}/s{(i // 1000) % 4}/f{i:05}.txt' for i in range(a.files)]

    def commit(ref, mark, when, message, parent, files):
        lines = [f'commit {ref}\n', f'mark :{mark}\n', f'committer Den Tester <den@example.invalid> {when} +0000\n',
                 f'data {len(message)}\n{message}']
        if parent:
            lines.append(f'from :{parent}\n')
        for path, data in files:
            lines.append(f'M 100644 inline {path}\ndata {len(data.encode())}\n{data}\n')
        lines.append('\n')
        return lines

    stream = commit('refs/heads/main', 1, 1700000000, 'base\n', None, [(p, f'{p} original\n') for p in paths])
    stream += commit('refs/heads/side', 2, 1700000001, 'change side\n', 1, [(paths[0], 'incoming\n')])
    stream += commit('refs/heads/main', 3, 1700000002, 'change head\n', 1, [(paths[1], 'local\n')])
    run([git, 'fast-import', '--quiet'], seed, ''.join(stream).encode())
    run([git, 'reset', '-q', '--hard', 'main'], seed)
    run([git, 'repack', '-adfq', '--window=0', '--depth=0', '--no-write-bitmap-index'], seed)
    run([git, 'prune-packed', '-q'], seed)
    packs = list((seed / '.git/objects/pack').glob('*.pack'))
    assert len(packs) == 1, packs
    tree = run([git, 'rev-parse', 'main^{tree}'], seed).strip().decode()
    changed = [run([git, 'diff', '--name-only', f'{ref}^', ref], seed).decode().split() for ref in ('main', 'side')]
    assert changed == [[paths[1]], [paths[0]]], changed
    print(f'SHAPE files={len(paths)} directories=5000 packs=1 main changes {paths[1]}, side changes {paths[0]}',
          flush=True)

    parent = out / 'minimal-parent'
    report = out / 'measurement-usage'
    run(['cc', '-O2', '-o', parent, root / 'tools/minimal-parent.c'], out)

    def measure(argv, cwd):
        report.unlink(missing_ok=True)
        p = subprocess.run([str(parent), '--evict', '--timeout', str(a.timeout), str(report), *map(str, argv)],
                           cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            raise RuntimeError(('minimal parent', p.returncode, p.stderr))
        status, maxrss, user, system, wall, timed_out = report.read_text().split()
        return dict(status=int(status), stdout=p.stdout, stderr=p.stderr, wall=float(wall),
                    cpu=float(user) + float(system), maxrss_kib=int(maxrss),
                    ended=bool(int(timed_out)) or float(wall) >= a.timeout)

    floor_kib = min(measure(['/bin/true' if Path('/bin/true').exists() else '/usr/bin/true'], out)['maxrss_kib']
                    for _ in range(3))
    work = out / 'work'

    def take(tool, argv):
        if work.exists():
            shutil.rmtree(work)
        shutil.copytree(seed, work, symlinks=True)
        for path in paths:
            os.utime(work / path, (1600000000, 1600000000))
        run([git, 'update-index', '-q', '--refresh'], work)
        assert run([git, 'write-tree'], work).strip().decode() == tree, 'warm index'
        r = measure([tool, *argv], work)
        r['head'] = run([git, 'rev-parse', 'HEAD'], work).strip().decode()
        return r

    rows = []
    for name, argv in ROWS.items():
        row = f'replay-peak-{name}'
        if a.filter not in row:
            continue
        best = {}
        sample = {}
        for k in range(a.takes):
            order = (('git', git), ('den', den)) if k % 2 == 0 else (('den', den), ('git', git))
            for label, tool in order:
                r = take(tool, argv)
                sample.setdefault(label, r)
                b = best.setdefault(label, dict(wall=r['wall'], cpu=r['cpu'], maxrss_kib=r['maxrss_kib']))
                for key in ('wall', 'cpu', 'maxrss_kib'):
                    b[key] = min(b[key], r[key])
            if sample['den']['ended']:
                break
        g, d = sample['git'], sample['den']
        diffs = []
        for key in ('status', 'stdout', 'stderr', 'head'):
            if g[key] != d[key]:
                shown = (g[key], d[key]) if key in ('status', 'head') else (g[key][-160:], d[key][-160:])
                diffs.append(f'{key}: git {shown[0]!r} den {shown[1]!r}')
        if g['status'] != 0:
            diffs.append(f'git exited {g["status"]}')
        bound_kib = int(best['git']['maxrss_kib'] * PEAK_FACTOR)
        bounded = not d['ended'] and best['den']['maxrss_kib'] <= bound_kib
        ok = not diffs and bounded
        print(('PASS ' if ok else 'FAIL ') + row +
              f" den peak {best['den']['maxrss_kib']} KiB cpu {best['den']['cpu']:.3f} s wall {best['den']['wall']:.3f} s;"
              f" git peak {best['git']['maxrss_kib']} KiB cpu {best['git']['cpu']:.3f} s wall {best['git']['wall']:.3f} s;"
              f" den/git peak {best['den']['maxrss_kib'] / max(best['git']['maxrss_kib'], 1):.2f}x;"
              f" bound {bound_kib} KiB ({PEAK_FACTOR:g} times Git's; peak at"
              f" {100 * best['den']['maxrss_kib'] / max(bound_kib, 1):.1f}% of it); floor {floor_kib} KiB" +
              (f'; ended after {a.timeout} s' if d['ended'] else '') +
              ('' if not diffs else '; DIFFERS: ' + '; '.join(diffs)), flush=True)
        rows.append(dict(row=row, passed=ok, same=not diffs, bounded=bounded, best=best, bound_kib=bound_kib,
                         factor=PEAK_FACTOR, floor_kib=floor_kib))
    assert rows, 'empty selection'
    (out / 'summary.json').write_text(json.dumps(dict(files=len(paths), rows=rows), indent=2) + '\n')
    failures = sum(not r['passed'] for r in rows)
    print(f'replay-peak: {len(rows)} rows, {failures} failures; zero skips', flush=True)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(seed, ignore_errors=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
