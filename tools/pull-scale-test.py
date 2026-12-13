#!/usr/bin/env python3
"""den#100: pulls of a repository of the reported size, timed beside Git.

The fixture has the shape of the issue's repository: about 10,500 files in
about 1,000 directories, 5,000 commits, the clone's objects in 44 packs. It is
generated with Git's fast-import (or, with --source, copied from an existing
repository). Four pulls, each in fresh copies for both tools:

  uptodate     the local branch is at the remote's tip;
  ff           the remote is --moved commits ahead (a fast-forward);
  merge        the same, with one local commit (a true merge);
  merge-dated  the merge, with its local commit dated one second after the
               remote's tip, as a commit made now is.

Every Git command here runs under tools/env, whose clock is pinned at
1700000000, so the merge row's local commit is dated before its own parent
(the generated history is dated by fast-import from 1700000000 on). A walk that takes
the newest commit first meets the whole upstream history before that commit.
merge-dated is the same pull with the local commit dated as a clock gives it.

Each pull must equal the pinned Git's exit status, stdout, stderr and HEAD.
Wall time, CPU time (user + system, from rusage) and peak resident set are the
minimum over --takes runs. Each tool is started by tools/minimal-parent.c,
which holds almost no memory: a child's ru_maxrss starts at its parent's
peak, so a tool started from this Python runner read at least the runner's
own (about 48 MB), and Git's figure was that floor, not Git's (den#114). The
floor the minimal parent gives (the resolved true executable started the same way) is printed
beside them. den must stay under the stated bounds, which are well under what
the issue's pulls took before this change (6 min 55 s for an up-to-date pull;
3.2 GiB for a moved one).

Each row also prints den's and Git's user and system CPU apart, and the ratio
of den's CPU to Git's in the same take, on every host; summary.json keeps
them. The ratio is a reading, not a bound. Measured, it moved with the kind of
core a take ran on, and CPU is not proportional to instructions: some are
cheaper than others, and about half a second of a merge pull's CPU is system
time, which instruction counts do not see. A bound on it is set later from
held readings, never from a prediction.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import threading

true_program = runpy.run_path(str(Path(__file__).with_name('measurement-command.py')))['true_program']

BOUNDS = {
    'uptodate': dict(cpu=10.0, rss_kib=512 * 1024),
    'ff': dict(cpu=90.0, rss_kib=768 * 1024),
    'merge': dict(cpu=120.0, rss_kib=768 * 1024),
    'merge-dated': dict(cpu=120.0, rss_kib=768 * 1024),
}


def import_stream(files, commits, branch):
    """Shared history for the timed rows and the pack lookup work counts."""
    stream = []
    paths = [f'd{i % 1000:03}/s{(i // 1000) % 4}/f{i:05}.txt' for i in range(files)]
    for c in range(commits):
        changed = paths if c == 0 else [paths[(c * 7 + k * 131) % len(paths)] for k in range(3)]
        stream.append(f'commit refs/heads/{branch}\n')
        stream.append(f'committer Den Tester <den@example.invalid> {1700000000 + c} +0000\n')
        message = f'change {c}\n'
        stream.append(f'data {len(message)}\n{message}')
        for p in changed:
            body = f'{p} revision {c}\n' + 'line of text\n' * 20
            stream.append(f'M 100644 inline {p}\ndata {len(body.encode())}\n{body}\n')
        stream.append('\n')
    return ''.join(stream).encode()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='native')
    parser.add_argument('--den')
    parser.add_argument('--source', help='an existing repository to copy instead of generating one')
    parser.add_argument('--branch', default='main')
    parser.add_argument('--files', type=int, default=10500)
    parser.add_argument('--commits', type=int, default=5000)
    parser.add_argument('--packs', type=int, default=44)
    parser.add_argument('--moved', type=int, default=20)
    parser.add_argument('--takes', type=int, default=3)
    parser.add_argument('--out')
    parser.add_argument('--filter', default='')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = Path(a.out) if a.out else root / 'target/runs' / ('pull-scale-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    den = a.den or str(root / 'target' / a.tier / 'den')
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'
    branch = a.branch

    def run(args, cwd, data=None, env=None):
        p = subprocess.run([str(x) for x in args], cwd=cwd, capture_output=True, input=data, env=env)
        assert p.returncode == 0, (args, p.stdout[-300:], p.stderr[-300:])
        return p.stdout

    def generate(origin):
        run([git, 'init', '-q', '--bare', '-b', branch, origin], out)
        run([git, 'fast-import', '--quiet'], origin, import_stream(a.files, a.commits, branch))

    def reshape(work, packs):
        """Spread the clone's objects over packs, as many fetches leave them."""
        old = list((work / '.git/objects/pack').glob('pack-*'))
        names = [line.split()[0] for line in run([git, 'rev-list', '--objects', '--all'], work).decode().splitlines()]
        step = (len(names) + packs - 1) // packs
        for start in range(0, len(names), step):
            run([git, 'pack-objects', '-q', '.git/objects/pack/pack'], work,
                ('\n'.join(names[start:start + step]) + '\n').encode())
        for p in old:
            p.unlink()

    origin = out / 'origin.git'
    if a.source:
        run([git, 'clone', '-q', '--bare', '--no-local', a.source, origin], out)
    else:
        generate(origin)
    tip = run([git, 'rev-parse', branch], origin).strip().decode()
    # The behind remote holds history only up to tip~moved, so a pull must
    # fetch, and its clone's packs hold nothing from later.
    behind = out / 'behind.git'
    run([git, 'clone', '-q', '--bare', '--no-local', origin, behind], out)
    run([git, 'update-ref', f'refs/heads/{branch}', f'{tip}~{a.moved}'], behind)
    run([git, 'reflog', 'expire', '--expire=now', '--all'], behind)
    run([git, 'gc', '-q', '--prune=now'], behind)
    seeds = {}
    # One second after the remote's tip: after the local commit's parent and after every commit it will merge.
    tip_time = int(run([git, 'log', '-1', '--format=%ct', tip], origin).strip())
    dated = {**os.environ, 'GIT_AUTHOR_DATE': f'{tip_time + 1} +0000', 'GIT_COMMITTER_DATE': f'{tip_time + 1} +0000'}
    for name, source in (('uptodate', origin), ('ff', behind), ('merge', behind), ('merge-dated', behind)):
        work = out / f'seed-{name}'
        run([git, 'clone', '-q', '--no-local', '-b', branch, source, work], out)
        run([git, 'config', 'gc.auto', '0'], work)
        run([git, 'config', 'maintenance.auto', 'false'], work)
        run([git, 'remote', 'set-url', 'origin', origin.as_uri()], work)
        if name in ('merge', 'merge-dated'):
            (work / 'local-witness.txt').write_text('local independent change\n')
            run([git, 'add', 'local-witness.txt'], work)
            run([git, 'commit', '-qm', 'Add an independent local change'], work,
                env=dated if name == 'merge-dated' else None)
        reshape(work, a.packs)
        seeds[name] = work
    shape = run([git, 'count-objects', '-v'], seeds['ff']).decode().replace('\n', ' ')
    files = len(run([git, 'ls-files'], seeds['ff']).decode().splitlines())
    commits = run([git, 'rev-list', '--count', tip], origin).strip().decode()
    print(f'SHAPE files={files} commits={commits} moved={a.moved} {shape}', flush=True)

    parent = out / 'minimal-parent'
    run(['cc', '-O2', '-o', parent, root / 'tools/minimal-parent.c'], out)
    report = out / 'usage'

    def measured(argv, cwd):
        """Run argv under the minimal parent: its exit, output and own usage."""
        report.unlink(missing_ok=True)
        proc = subprocess.Popen([str(parent), '--evict', str(report), *map(str, argv)], cwd=cwd,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        chunks = {}

        def drain(label, stream):
            chunks[label] = stream.read()
        readers = [threading.Thread(target=drain, args=(n, s)) for n, s in (('out', proc.stdout), ('err', proc.stderr))]
        for r in readers:
            r.start()
        for r in readers:
            r.join()
        assert proc.wait() == 0, ('minimal parent', proc.returncode)
        status, maxrss, user, system, wall = report.read_text().split()
        return dict(status=int(status), stdout=chunks['out'].hex(), stderr=chunks['err'].hex(),
                    wall=float(wall), cpu=float(user) + float(system), user=float(user), system=float(system),
                    maxrss_kib=int(maxrss))

    floor_kib = min(measured([true_program()], out)['maxrss_kib'] for _ in range(3))
    print(f'FLOOR resident set of a child of the minimal parent: {floor_kib} KiB', flush=True)

    def take(tool, argv, seed):
        work = out / 'work'
        if work.exists():
            shutil.rmtree(work)
        shutil.copytree(seed, work, symlinks=True)
        r = measured([tool, *argv], work)
        r['head'] = run([git, 'rev-parse', 'HEAD'], work).strip().decode()
        return r

    rows = []
    for name in ('uptodate', 'ff', 'merge', 'merge-dated'):
        row = f'pull-scale-{name}'
        if a.filter not in row:
            continue
        argv = ['pull', '--no-rebase', 'origin', branch]
        best = {}
        sample = {}
        for _ in range(a.takes):
            for label, tool in (('git', git), ('den', den)):
                r = take(tool, argv, seeds[name])
                sample.setdefault(label, r)
                b = best.setdefault(label, dict(wall=r['wall'], cpu=r['cpu'], user=r['user'], system=r['system'],
                                                maxrss_kib=r['maxrss_kib']))
                for k in ('wall', 'maxrss_kib'):
                    b[k] = min(b[k], r[k])
                # user and system are the split of the take with the least CPU
                if r['cpu'] < b['cpu']:
                    b.update(cpu=r['cpu'], user=r['user'], system=r['system'])
        g, d = sample['git'], sample['den']
        same = all(g[k] == d[k] for k in ('status', 'stdout', 'stderr', 'head'))
        bound = BOUNDS[name]
        bounded = best['den']['cpu'] <= bound['cpu'] and best['den']['maxrss_kib'] <= bound['rss_kib']
        ratio = best['den']['cpu'] / max(best['git']['cpu'], 1e-9)
        ok = same and bounded and d['status'] == 0
        print(('PASS ' if ok else 'FAIL ') + row +
              f" den wall {best['den']['wall']:.2f} s cpu {best['den']['cpu']:.2f} s"
              f" (user {best['den']['user']:.2f} s, system {best['den']['system']:.2f} s) peak {best['den']['maxrss_kib']} KiB;"
              f" git wall {best['git']['wall']:.3f} s cpu {best['git']['cpu']:.3f} s"
              f" (user {best['git']['user']:.3f} s, system {best['git']['system']:.3f} s) peak {best['git']['maxrss_kib']} KiB;"
              f" bounds cpu {bound['cpu']} s peak {bound['rss_kib']} KiB; floor {floor_kib} KiB;"
              f" den/git cpu {ratio:.1f}x (a reading)" +
              ('' if same else ' DIFFERS in ' + ', '.join(
                  f"{k}: git {g[k] if k in ('status', 'head') else bytes.fromhex(g[k])[-160:]!r}"
                  f" den {d[k] if k in ('status', 'head') else bytes.fromhex(d[k])[-160:]!r}"
                  for k in ('status', 'stdout', 'stderr', 'head') if g[k] != d[k])), flush=True)
        rows.append(dict(row=row, passed=ok, same=same, bounded=bounded, best=best, bound=bound,
                         ratio=ratio,
                         floor_kib=floor_kib, git=g, den=d))
    assert rows, 'empty selection'
    (out / 'summary.json').write_text(json.dumps(dict(shape=shape, files=files, commits=commits, rows=rows), indent=2) + '\n')
    failures = sum(not r['passed'] for r in rows)
    print(f'pull-scale: {len(rows)} rows, {failures} failures; zero skips', flush=True)
    shutil.rmtree(out / 'work', ignore_errors=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
