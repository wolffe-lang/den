"""Independent package client for the pure collect/render consumer boundary."""
import argparse,json,os,pathlib,runpy,shutil,subprocess
R=pathlib.Path(__file__).resolve().parent.parent
O=runpy.run_path(str(R/'tools/oracle.py'))
a=argparse.ArgumentParser();a.add_argument('--tier',required=True);a=a.parse_args()
git=os.environ['DEN_GIT'];driver=R/f'target/{a.tier}/diff-client';repo=R/f'target/diff-api-{a.tier}'
if repo.exists():shutil.rmtree(repo)
repo.mkdir(parents=True)
def g(*args):return subprocess.run([git,*args],cwd=repo,check=True,capture_output=True).stdout.strip().decode()
g('init','-q');(repo/'a').write_bytes(b'old\n');g('add','a');g('commit','-qm','base');first=g('rev-parse','HEAD')
(repo/'a').write_bytes(b'new\n');g('add','a');g('commit','-qm','next');second=g('rev-parse','HEAD')
(repo/'a').rename(repo/'moved');(repo/'moved').write_bytes(b'new\nedit\n');g('add','-A');(repo/'moved').write_bytes(b'worktree\n')
rows=[]
for endpoint in ([],['--cached'],[first,second]):
 for mode in ([],['--stat'],['--name-status'],['-U0']):
  before={'repository':O['snapshot'](repo),'worktree':O['worktree_snapshot'](repo)}
  expected=O['capture']([git,'diff',*endpoint,*mode],repo)
  actual=O['capture']([str(driver),*endpoint,*mode],repo)
  assert actual['repository']==before['repository'] and actual['worktree']==before['worktree']
  assert actual==expected,(endpoint,mode,expected['stdout'],actual['stdout'])
  rows.append({'args':[*endpoint,*mode],'result':actual})
(R/f'target/diff-api-{a.tier}.json').write_text(json.dumps({'rows':rows},indent=2)+'\n')
bad=subprocess.run([str(driver),'invalid'],cwd=repo,capture_output=True)
assert bad.returncode==1 and bad.stderr==b'invalid\n' and not bad.stdout,bad
print('diff external collect/render client: 12 exact command/state comparisons; zero skips')


def retained_work():
    """One changed path needs neither all endpoint pairs nor a second walk's scratch."""
    count = 4096
    root = R / f'target/diff-retained-{a.tier}'
    if root.exists():
        shutil.rmtree(root)
    root.mkdir()

    def run(*args, check=True):
        return subprocess.run(args, cwd=root, capture_output=True, check=check)

    run(git, 'init', '-q')
    paths = [root / f'd{i % 128:03}' / f'f{i:05}.txt' for i in range(count)]
    for path in paths:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b'first\nsecond\n')
    run(git, 'add', '.')
    paths[0].write_bytes(b'first\nchanged\n')
    index = root / '.git/index'
    # Stat-clean for every unchanged file, including at whole-second precision.
    timestamp = max(p.stat().st_mtime_ns for p in paths) + 2_000_000_000
    os.utime(index, ns=(timestamp, timestamp))
    assert run(git, 'diff', '--name-only').stdout == b'd000/f00000.txt\n'
    original = index.read_bytes()
    readings = {}
    for refresh in ('false', 'true'):
        run(git, 'config', 'diff.autoRefreshIndex', refresh)
        for flags in ((), ('--quiet',)):
            expected = run(git, 'diff', *flags, check=False)
            actual = run(driver, 'retained', 'diff', *flags, check=False)
            assert expected.returncode == int(bool(flags)) and not expected.stderr
            assert actual.returncode == expected.returncode and actual.stdout == expected.stdout
            assert index.read_bytes() == original and not (root / '.git/index.lock').exists()
            label, charge = actual.stderr.split()
            assert label == b'retained' and int(charge) > 0, actual.stderr
            readings[refresh, flags] = int(charge)
            print('READING diff-retained', a.tier, refresh, flags, int(charge), flush=True)

    # Cross several refresh batches with stat-only edits around a boundary.
    # Replay the same index on the same inodes: no stat normalization needed.
    ordered = sorted(paths)
    for pos in (1, 255, 256, count - 1):
        stamp = ordered[pos].stat().st_mtime_ns - 5_000_000_000
        os.utime(ordered[pos], ns=(stamp, stamp))
    # Off, the same four files are read and nothing is written; on, the index
    # must be Git's. The difference is what the refresh itself costs.
    refreshing = {}
    for flags in ((), ('--quiet',)):
        for refresh in ('false', 'true'):
            run(git, 'config', 'diff.autoRefreshIndex', refresh)
            left = []
            for program in ((git,), (driver, 'retained')):
                index.write_bytes(original)
                os.utime(index, ns=(timestamp, timestamp))
                ran = run(*program, 'diff', *flags, check=False)
                left.append((ran.returncode, ran.stdout, index.read_bytes(), (root / '.git/index.lock').exists()))
            assert left[0][2] == original if refresh == 'false' else flags or left[0][2] != original
            if left[0] != left[1]:
                print('FAIL diff-refresh-batches', refresh, flags, flush=True)
                raise SystemExit(1)
            label, charge = ran.stderr.split()
            assert label == b'retained' and int(charge) > 0, ran.stderr
            refreshing[refresh, flags] = int(charge)
            print('READING diff-refreshed', a.tier, refresh, flags, int(charge), flush=True)
    print('PASS diff-refresh-batches', flush=True)

    # Keep enough room for the parsed index, stat pass, lock-time index read
    # and region block rounding. The refresh is the extra work over the same
    # request with diff.autoRefreshIndex off, not a second whole command. Where
    # no compared file differs by its stat alone there is nothing to refresh,
    # and that costs nothing.
    checks = [
        ('diff-collection-bytes', max(readings['false', f] for f in ((), ('--quiet',))),
         1536 * count + 1024 * 1024),
        ('diff-refresh-bytes', refreshing['true', ()] - refreshing['false', ()], 640 * count + 512 * 1024),
    ]
    idle = max(readings['true', f] - readings['false', f] for f in ((), ('--quiet',)))
    failed = idle > 4096
    print('FAIL' if failed else 'PASS', 'diff-refresh-idle', idle, 'limit', 4096, flush=True)
    for name, charge, limit in checks:
        ok = 0 < charge <= limit
        print('PASS' if ok else 'FAIL', name, charge, 'limit', limit, flush=True)
        failed |= not ok
    if failed:
        raise SystemExit(1)


retained_work()
