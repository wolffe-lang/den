"""Count real fast-forward endpoint reads; independently check the full pull."""
import argparse
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(exe, cwd, *args, data=None, check=True):
    return subprocess.run([exe, *args], cwd=cwd, input=data, capture_output=True, timeout=120, check=check)


def nested_stream():
    paths = [f'd{i:02}/s{j}/f{k}.txt' for i in range(10) for j in range(3) for k in range(4)]
    data = bytearray()
    for seq, changed in enumerate((paths, [paths[0]])):
        data.extend(f'commit refs/heads/main\ncommitter Den Tester <den@example.invalid> {1700000000+seq} +0000\n'
                    'data 4\nedit\n'.encode())
        for path in changed:
            body = f'{path} revision {seq}\n'.encode()
            data.extend(f'M 100644 inline {path}\ndata {len(body)}\n'.encode()+body)
        data.extend(b'\n')
    return bytes(data)


def measure(root, git, probe, stream, moved):
    def g(path, *args, data=None):
        return run(git, path, *args, data=data).stdout

    origin, behind, seed = (root/x for x in ('origin.git', 'behind.git', 'seed'))
    g(root, 'init', '-q', '--bare', '-b', 'main', origin)
    g(origin, 'fast-import', '--quiet', data=stream)
    g(root, 'clone', '-q', '--no-local', '--bare', origin, behind)
    g(behind, 'update-ref', 'refs/heads/main', f'HEAD~{moved}')
    g(root, 'clone', '-q', '--no-local', '-b', 'main', behind, seed)
    g(seed, 'remote', 'set-url', 'origin', origin.as_uri())
    g(seed, 'config', 'gc.auto', '0')
    g(seed, 'config', 'maintenance.auto', 'false')
    g(seed, 'write-tree')
    assert len(g(seed, 'ls-files').splitlines()) == 120
    work = root/'take'
    states = []
    for exe in (git, probe):
        if work.exists():
            shutil.rmtree(work)
        subprocess.run(['cp', '-a', seed, work], check=True)
        g(work, 'update-index', '--refresh')
        p = run(exe, work, 'pull' if exe == git else '--no-rebase',
                *(['--no-rebase'] if exe == git else []), 'origin', 'main', check=False)
        assert p.returncode == 0, (exe, p.returncode, p.stdout, p.stderr)
        err = re.sub(rb'^endpoint reads=\d+ common=\d+\n', b'', p.stderr, flags=re.M)
        records = re.findall(rb'^endpoint reads=(\d+) common=(\d+)$', p.stderr, re.M)
        snapshots = [g(work, 'rev-parse', name) for name in ('HEAD', 'ORIG_HEAD', 'FETCH_HEAD', 'refs/remotes/origin/main')]
        states.append((p.returncode, p.stdout, err, snapshots, g(work, 'ls-files', '--stage', '-z'),
                       g(work, 'status', '--porcelain', '-z'),
                       [(str(q.relative_to(work)), q.read_bytes(), q.stat().st_mode & 0o777)
                        for q in sorted(work.glob('d*/**/*.txt'))]))
    counts = tuple(map(int, records[0])) if len(records) == 1 else None
    return counts, states[0] == states[1] and states[0][0] == 0 and states[0][5] == b'', states


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tier', choices=('native','release'), default='native')
    args = ap.parse_args()
    probe = ROOT/'target'/args.tier/'pull-endpoint-client'
    git = Path(os.environ['DEN_GIT']).resolve()
    for role in ('AUTHOR', 'COMMITTER'):
        os.environ[f'GIT_{role}_NAME'] = 'Den Tester'
        os.environ[f'GIT_{role}_EMAIL'] = 'den@example.invalid'
        os.environ[f'GIT_{role}_DATE'] = '1700000000 +0000'
    import_stream = runpy.run_path(str(ROOT/'tools/pull-scale-test.py'))['import_stream']
    root = ROOT/'target'
    failures = 0

    def row(name, passed, note):
        nonlocal failures
        failures += not passed
        print(f'{"PASS" if passed else "FAIL"} {name} {note}', flush=True)

    with tempfile.TemporaryDirectory(dir=root) as tmp:
        small, nested = Path(tmp)/'small', Path(tmp)/'nested'
        small.mkdir(); nested.mkdir()
        a, ap, a_info = measure(small, git, probe, import_stream(120, 80, 'main'), 20)
        b, bp, b_info = measure(nested, git, probe, nested_stream(), 1)
        row('pull-ff-paired-tree-reads', a is not None and a[0] == 218, f'actual={a} expected reads=218')
        row('pull-ff-paired-common-entries', a is not None and a[1] == 0, f'actual={a} expected common=0')
        row('pull-ff-paired-nested-reuse', b == (6, 0), f'actual={b} expected=(6, 0)')
        for name, parity, info in (('small', ap, a_info), ('nested', bp, b_info)):
            differing = [i for i,(x,y) in enumerate(zip(*info)) if x != y]
            row('pull-ff-paired-'+name+'-state', parity, f'column differences={differing}')
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
