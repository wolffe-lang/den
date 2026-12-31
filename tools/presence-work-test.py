#!/usr/bin/env python3
"""Pack membership on the same one-pack checkout as ratio-write-tree.

Count actual window fills (including short reads) and loose existence probes.
The cache is per reader, never per pack. Each repeated call runs inside a
fresh reclaiming region. These rows do not judge elapsed time.
"""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=['native', 'release'], required=True)
    args = parser.parse_args()
    probe = ROOT / 'target' / args.tier / 'index-client'
    git = os.environ['DEN_GIT']
    history = runpy.run_path(str(ROOT / 'tools/pull-scale-test.py'))['import_stream']
    rows = []

    def row(name, ok, detail):
        print('PASS' if ok else 'FAIL', name, detail, flush=True)
        rows.append(ok)

    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        base = Path(tmp)
        repo = base / 'work'
        objects = repo / '.git' / 'objects'

        def run(*argv, data=None, cwd=repo):
            p = subprocess.run(argv, input=data, cwd=cwd, capture_output=True, timeout=180)
            assert p.returncode == 0, (argv, p.returncode, p.stderr[-500:])
            return p.stdout.decode().strip()

        def g(*argv, **kwargs):
            return run(git, '-c', 'pack.threads=2', *argv, **kwargs)

        def counts(command, *argv):
            line = run(probe, command, repo / '.git', *argv)
            print(command, line, flush=True)
            fields = dict(word.split('=') for word in line.split())
            return {k: int(v) if k != 'root' else v for k, v in fields.items()}

        origin = base / 'origin.git'
        g('init', '--bare', '-q', '-b', 'main', origin, cwd=base)
        g('fast-import', '--quiet', data=history(12000, 5000, 'main'), cwd=origin)
        g('clone', '--no-local', '-q', origin, repo, cwd=base)
        assert len(list((objects / 'pack').glob('*.idx'))) == 1
        assert 'in-pack: 71991\n' in g('count-objects', '-v') + '\n'
        files = g('ls-files', '-s').splitlines()
        assert len(files) == 12000
        names = [line.split()[1] for line in files[:8]]
        # In an ordinary tree walk each offset delta's rebuilt base must
        # name its actual slot. Count those searches as well as the root's.
        pack = next((objects / 'pack').glob('*.pack'))
        deltas = []
        with pack.open('rb') as f:
            for row_text in g('verify-pack', '-v', pack).splitlines():
                fields = row_text.split()
                if len(fields) == 7 and fields[1] == 'tree' and 1 <= int(fields[5]) <= 4:
                    f.seek(int(fields[4]))
                    if f.read(1)[0] >> 4 & 7 == 6:
                        deltas.append(fields[0])
                        if len(deltas) == 8:
                            break
        assert len(deltas) == 8
        delta = counts('delta-work', *deltas)
        row('delta-windows', delta['count'] == 512 and 0 < delta['reads'] <= 512
            and 0 < delta['reserved'] <= 2 * 1024 * 1024, delta)
        row('delta-words', 0 <= delta['words'] <= 64, delta['words'])
        cold = counts('immutable-work', *names)
        row('immutable-windows', cold['reads'] == len(names), cold)
        one = counts('presence-work', '1', names[0])
        repeated = counts('presence-work', '128', *names)
        assert one['checks'] == one['hits'] == 1 and repeated['checks'] == repeated['hits'] == 1024
        row('presence-windows', 0 < one['reads'] <= 6 and 0 < repeated['reads'] <= 80,
            f"one={one['reads']} batch={repeated['reads']} checks=1024")
        row('presence-loose', one['loose'] == repeated['loose'] == 0,
            f"one={one['loose']} batch={repeated['loose']}")
        first = files[0].split()[-1]
        with (repo / first).open('a') as f:
            f.write('a different first file, longer than the one it replaces\n')
        g('add', first)
        loose = g('rev-parse', ':' + first)
        miss = '0' * 40
        fallback = counts('presence-work', '1', loose, miss)
        row('presence-fallback', fallback['hits'] == 1 and fallback['checks'] == fallback['loose'] == 2,
            fallback)
        tree = counts('tree-work')
        # Force Git to build its own trees, not reuse the cache tree den wrote.
        g('read-tree', 'HEAD')
        g('add', first)
        root = g('write-tree')
        row('tree-identity', tree['root'] == root and tree['checks'] == 17001, root)
        # 12,000 staged blobs and 5,001 trees. Only one blob and its three
        # ancestor trees aren't packed. 1,440 pages cover the packed names.
        row('tree-loose', tree['loose'] == 4, tree['loose'])
        row('tree-windows', 0 < tree['reads'] <= 1600, tree['reads'])
        row('tree-window-space', 0 < tree['reserved'] <= 2 * 1024 * 1024, tree['reserved'])
        # More names than the kept pages cover: each page is still read about once, not once a file.
        wide = base / 'wide'
        g('init', '-q', '-b', 'main', wide, cwd=base)
        stream = [b'commit refs/heads/main\ncommitter F <f@example.invalid> 1700000000 +0000\ndata 0\n']
        for n in range(120000):
            body = b'file %06d\n' % n
            stream.append(b'M 100644 inline d%03d/f%06d\ndata %d\n%s\n' % (n // 200, n, len(body), body))
        g('fast-import', '--quiet', data=b''.join(stream), cwd=wide)
        g('read-tree', 'main', cwd=wide)
        pages = (120000 + 601 + 1) * 20 // 1000 + 1
        many = dict(word.split('=') for word in run(probe, 'tree-work', wide / '.git').split())
        row('wide-windows', many['root'] == g('rev-parse', 'main^{tree}', cwd=wide) and int(many['reads']) <= 2 * pages,
            f"reads={many['reads']} pages={pages} checks={many['checks']}")
        idx = pack.with_suffix('.idx')
        idx.chmod(0o644)
        broken = run(probe, 'broken-index', repo / '.git', idx, loose, names[0])
        row('presence-error', broken == 'loose=true error=true', broken)
    print(f'presence-work: {len(rows)} rows, {rows.count(False)} failures; zero skips', flush=True)
    return int(not all(rows))


if __name__ == '__main__':
    raise SystemExit(main())
