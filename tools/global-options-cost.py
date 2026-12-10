"""Successful global-option CPU and RSS beside Git, through a minimal parent.

A paired base is optional for existing no-option controls. No speed ceiling is
changed here. --field labels every line as a development observation.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys

R = Path(__file__).resolve().parent.parent
p = argparse.ArgumentParser()
p.add_argument('--tier', choices=('native', 'release'), default='native')
p.add_argument('--den')
p.add_argument('--base')
p.add_argument('--field', action='store_true')
p.add_argument('--samples', type=int, default=5)
p.add_argument('--cpu-floor', type=float, default=0.2)
p.add_argument('--out', required=True)
a = p.parse_args()
if a.samples < 3 or a.cpu_floor <= 0:
    sys.exit('cost: at least three samples and a positive CPU floor required')
g = str(Path(os.environ['DEN_GIT']).resolve())
d = str(Path(a.den or R / 'target' / a.tier / 'den').resolve())
b = str(Path(a.base).resolve()) if a.base else None
version = subprocess.check_output([g, '--version'], text=True).strip()
git_sha = hashlib.sha256(Path(g).read_bytes()).hexdigest()
if not a.field and git_sha != 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60':
    sys.exit('cost: canonical Git executable digest mismatch')
mode = 'FIELD' if a.field else 'ORACLE'
out = Path(a.out).resolve()
if out.exists():
    sys.exit('cost: select a fresh output directory')
out.mkdir(parents=True)
parent = out / 'minimal-parent'
subprocess.run(['cc', '-O2', str(R / 'tools/minimal-parent.c'), '-o', str(parent)], check=True)
home = out / 'home'
home.mkdir()
config = out / 'config'
config.write_text('[user]\nname=Den Tester\nemail=den@example.invalid\n[commit]\ngpgsign=false\n'
                  '[maintenance]\nauto=false\n[gc]\nauto=0\n')
env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'DEN_'))}
env.update(HOME=str(home), XDG_CONFIG_HOME=str(home), SHELL='/bin/sh', LC_ALL='C', TZ='UTC',
           GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=str(config), GIT_TERMINAL_PROMPT='0',
           GIT_OPTIONAL_LOCKS='0', GIT_AUTHOR_DATE='1700000000 +0000',
           GIT_COMMITTER_DATE='1700000000 +0000', PATH=str(Path(g).parent) + ':/usr/bin:/bin')
report = dict(git_version=version, git_sha256=git_sha, mode=mode, tier=a.tier,
              den_sha256=hashlib.sha256(Path(d).read_bytes()).hexdigest(),
              base_sha256=hashlib.sha256(Path(b).read_bytes()).hexdigest() if b else None,
              sampling=dict(samples=a.samples, cpu_floor=a.cpu_floor), rows=[], raw=[])
serial = 0


def measure(argv, cwd):
    global serial
    serial += 1
    path = out / f'usage-{serial}'
    result = subprocess.run([str(parent), '--evict', str(path), *argv], cwd=cwd, env=env,
                            input=b'', capture_output=True, timeout=60)
    if result.returncode or not path.exists():
        raise RuntimeError(('parent failed', argv, result.returncode, result.stderr))
    status, rss, user, system, wall = path.read_text().split()[:5]
    if int(status):
        raise RuntimeError(('command failed', argv, status, result.stderr))
    item = dict(argv=argv, cwd=str(cwd), cpu=float(user) + float(system), rss_kib=int(rss),
                wall_s=float(wall), stdout=result.stdout.hex(), stderr=result.stderr.hex(),
                preparation=Path(str(path) + '.state').read_text().strip())
    report['raw'].append(item)
    return item


def sample(argv, cwd):
    total = 0.0
    count = 0
    peak = 0
    signature = None
    while total < a.cpu_floor and count < 4096:
        m = measure(argv, cwd)
        current = (m['stdout'], m['stderr'])
        if signature is not None and signature != current:
            raise RuntimeError('sample output moved')
        signature = current
        total += m['cpu']
        count += 1
        peak = max(peak, m['rss_kib'])
    if total < a.cpu_floor:
        raise RuntimeError('sample did not reach CPU floor')
    return dict(cpu=total / count, peak_kib=peak, count=count, output=signature)


report['floor'] = measure(['/usr/bin/true'], out)
for size in (454, 12000):
    repo = out / f'repo-{size}'
    repo.mkdir()
    empty = out / f'empty-{size}'
    empty.mkdir()
    subprocess.run([g, 'init', '-q', '-b', 'main', '--template=' + str(empty)], cwd=repo,
                   env=env, check=True)
    for i in range(size):
        path = repo / f'f{i:05d}'
        path.write_text('shared body\n')
        # A deterministic old mtime prevents same-second racy entries; add
        # records the file's actual inode/ctime before the untimed refresh.
        os.utime(path, (1700000000, 1700000000))
    subprocess.run([g, 'add', '.'], cwd=repo, env=env, check=True)
    subprocess.run([g, 'commit', '-qm', 'fixture'], cwd=repo, env=env, check=True)
    subprocess.run([g, 'update-index', '--refresh'], cwd=repo, env=env, check=True)
    definitions = [('plain-rev-parse', ['rev-parse', 'HEAD'], True),
                   ('global-C-rev-parse', ['-C', str(repo), 'rev-parse', 'HEAD'], False),
                   ('global-c-config', ['-c', 'test.cost=present', 'config', '--get', 'test.cost'], False),
                   ('plain-status', ['status', '--porcelain'], True),
                   ('global-C-status', ['-C', str(repo), 'status', '--porcelain'], False)]
    for name, args, control in definitions:
        tools = [('git', g), ('den', d)] + ([('base', b)] if b and control else [])
        readings = {label: [] for label, _ in tools}
        for i in range(a.samples):
            ordered = tools if i % 2 == 0 else list(reversed(tools))
            for label, tool in ordered:
                readings[label].append(sample([tool, *args], repo))
        signatures = {tuple(x['output']) for values in readings.values() for x in values}
        if len(signatures) != 1:
            raise RuntimeError(('successful-work outputs differ', name, size))
        stats = {label: dict(cpu=statistics.median(x['cpu'] for x in values),
                             peak_kib=statistics.median(x['peak_kib'] for x in values))
                 for label, values in readings.items()}
        ratios = {metric: stats['den'][metric] / stats['git'][metric]
                  for metric in ('cpu', 'peak_kib')}
        delta = ({metric: stats['den'][metric] / stats['base'][metric]
                  for metric in ('cpu', 'peak_kib')} if 'base' in stats else None)
        row = dict(name=name, files=size, readings=readings, statistics=stats,
                   fixture=dict(index_mtime_ns=(repo / '.git/index').stat().st_mtime_ns,
                                file_mtime_ns=(repo / 'f00000').stat().st_mtime_ns,
                                placement='in-place, untimed index refresh'),
                   den_over_git=ratios, head_over_base=delta)
        report['rows'].append(row)
        (out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
        print(f'COST {name} files={size} git={version!r} mode={mode} '
              f'den_cpu={stats["den"]["cpu"]:.6f} git_cpu={stats["git"]["cpu"]:.6f} '
              f'cpu_ratio={ratios["cpu"]:.3f} den_peak_kib={stats["den"]["peak_kib"]} '
              f'git_peak_kib={stats["git"]["peak_kib"]} peak_ratio={ratios["peak_kib"]:.3f} '
              f'head_over_base={delta}', flush=True)
print(f'PASS global-options-cost git={version!r} mode={mode} rows={len(report["rows"])} '
      f'floor_kib={report["floor"]["rss_kib"]}; observations, no ceiling changed', flush=True)
