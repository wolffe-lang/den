"""Strict CPU/RSS/wall ratios on identical reachable graphs, with and without tips."""
import json, os, pathlib, runpy, shutil, statistics, subprocess, tempfile
P = pathlib.Path
root = P(__file__).resolve().parents[1]
records = root/'target/runs'
records.mkdir(parents=True, exist_ok=True)
tips = runpy.run_path('tools/fsck-tips.py')
graph = tips['GRAPH']
parent = root/'target/tips-parent'
subprocess.run(['cc', '-O2', 'tools/minimal-parent.c', '-o', parent], check=True)
programs = dict(git=os.environ['DEN_GIT'], den=root/'target/release/den')
failed = []


def take(repo, tool, args):
    report = records/'last-tips.measure'
    p = subprocess.run([parent, report, tool, *args], cwd=repo, input=b'', capture_output=True,
                       timeout=600, check=True)
    rc, rss, user, system, wall = map(float, report.read_text().split())
    return (int(rc), p.stdout, p.stderr), (user+system, rss, wall)


def case(repo, n, quiet):
    graph['init'](repo)
    base = graph['graph'](10000)[0]
    tip = tips['oid'](base[-1]).hex()
    (repo/'.git/refs/heads/main').write_text(tip+'\n')
    graph['write_pair'](repo/'.git/objects/pack', base + [(b'blob', f'free {i}\n'.encode()) for i in range(n)])
    before=tips['snapshot'](repo)
    arms=list(programs)
    raw={arm:[] for arm in arms}
    args=['fsck','--full','--no-progress']+(['--no-dangling'] if quiet else [])
    expected=None
    for turn in range(4):
        for arm in arms if turn%2==0 else arms[::-1]:
            (code,out,err),sample=take(repo,programs[arm],args)
            if code or err or out.count(b'dangling blob ') != (0 if quiet else n):
                raise ValueError((arm,code,out[:120],err[:120]))
            if arm=='git': out=tips['canonical'](out)
            if expected is None: expected=out
            if expected!=out or tips['snapshot'](repo)!=before: raise ValueError(('state or output',arm,turn))
            raw[arm].append(sample)
    median={a:list(map(statistics.median,zip(*samples[1:]))) for a,samples in raw.items()}
    ratios={a:[v/w if w else None for v,w in zip(median['den'],median[a])] for a in arms if a!='den'}
    ok=all(r is not None and r <= 5 for r in ratios['git'])
    key=f'fsck-tips-{n}'+('-hidden' if quiet else '')
    result=dict(row=key,columns=['cpu_s','peak_KiB','wall_s'],raw_with_warmup=raw,median=median,ratios=ratios,passed=ok)
    print(json.dumps(result),flush=True)
    (records/(key+'.json')).write_text(json.dumps(result))
    if not ok: failed.append(key)


print('floor',take(root,shutil.which('true'),[]),flush=True)
with tempfile.TemporaryDirectory() as tmp:
    case(P(tmp)/'repo', 50000, False)
print(('FAIL' if failed else 'PASS'), 'fsck-tips-memory-50000', flush=True)
raise SystemExit(int(bool(failed)))
