#!/usr/bin/env python3
"""Count index reads separately from reconstruction on the displayed-tip fixture."""
import argparse
from collections import Counter
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TIPS = runpy.run_path(str(ROOT / 'tools/fsck-tips.py'))
PACK = runpy.run_path(str(ROOT / 'tools/fsck-pack-work.py'))
require = PACK['require']
LIMIT = 65536


def mark(dest):
    PACK['mark'](dest / 'src')
    path = dest / 'src/pack/index.lu'
    text = path.read_text()
    # Both name_cmp_work and name_hex_work can read a single 20-byte name.
    for expected, anchor, extra in (
        (2, '    let bytes = index_span(index, 1032 + 20 * slot, 20)?', '    eprint("ACCESS name")'),
        (1, '    let bytes = index_span(index, 1032 + 20 * index.count + 4 * slot, 4)?', '    eprint("ACCESS crc")'),
        (1, '    if count == 0 { return List[byte]() }',
         '    if count == 4 * index.count && start == 1032 + 20 * index.count { eprint("ACCESS column {count}") }'),
    ):
        require(text.count(anchor) == expected, ('index counter', anchor, text.count(anchor)))
        text = text.replace(anchor, anchor + '\n' + extra)
    path.write_text(text)


def fixture(repo, count):
    graph = TIPS['GRAPH']
    graph['init'](repo)
    base = graph['graph'](10000)[0]
    (repo / '.git/refs/heads/main').write_text(TIPS['oid'](base[-1]).hex() + '\n')
    return graph['write_pair'](repo / '.git/objects/pack',
                               base + [(b'blob', f'free {i}\n'.encode()) for i in range(count - len(base))])


def run(tool, repo):
    before = TIPS['snapshot'](repo)
    p = subprocess.run([tool, *PACK['ARGS']], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    require(TIPS['snapshot'](repo) == before, 'fsck changed storage')
    return p.returncode, p.stdout, p.stderr


def measure(repo, den, probe, count):
    idx = fixture(repo, count)
    data = idx.read_bytes()
    offsets = {int.from_bytes(data[1032 + 24 * count + i * 4:1036 + 24 * count + i * 4], 'big')
               for i in range(count)}
    require(len(offsets) == count and min(offsets) == 12, 'wrong physical inventory')
    rc, output, errors = run(TIPS['GIT'], repo)
    require(rc == 0 and not errors and output.count(b'dangling blob ') == count - 10000, 'wrong Git fixture')
    expected = TIPS['canonical'](output)
    require(run(den, repo) == (0, expected, b''), 'unmarked fsck differs from Git')
    rc, out, err = run(probe, repo)
    require(rc == 0 and out == expected, 'marked fsck differs from Git')
    reads = Counter()
    visits = {b'inflate': set(), b'verified': set()}
    for line in err.splitlines():
        if line.startswith(b'ACCESS '):
            reads[line[7:].decode()] += 1
        elif line.startswith((b'CHECK inflate ', b'CHECK verified ')):
            kind = line.split()[1]
            offset = int(line.rsplit(None, 1)[1])
            require(offset not in visits[kind], 'repeated physical check')
            visits[kind].add(offset)
        else:
            require(line.startswith((b'CHECK parse ', b'CHECK semantic ')), line[:180])
    require(all(v == offsets for v in visits.values()), 'missing physical verification')
    wanted = Counter({'column ' + str(4 * count): 1}) if count <= LIMIT else Counter(name=count, crc=count)
    print('INDEX-READS', count, 'inflated', len(visits[b'inflate']), 'verified', len(visits[b'verified']),
          'names', reads['name'], 'crcs', reads['crc'], 'columns', sorted(k for k in reads if k.startswith('column ')),
          flush=True)
    return reads == wanted


def damaged(repo, den, probe, damage):
    fixture(repo, 10003)
    runpy.run_path(str(ROOT / 'tools/pack-span-work.py'))['rewritten_source'](repo, damage)
    plain = run(den, repo)
    rc, out, err = run(probe, repo)
    actual = b''.join(l for l in err.splitlines(keepends=True) if not l.startswith((b'CHECK ', b'ACCESS ')))
    reason = b'pack entry CRC' if damage == 'crc' else b'pack object identity'
    require(rc != 0 and reason in actual and plain == (rc, out, actual), (damage, rc, out[:80], actual[:200]))
    print('PASS fsck-index-' + damage, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True, type=Path)
    parser.add_argument('--den', default=ROOT / 'target/release/den', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        root = Path(tmp)
        mark(root)
        probe = root / 'marked-den'
        subprocess.run([args.wolf.resolve(), 'build', '--deny-warnings', 'src/den.lu', '-o', probe],
                       cwd=root, check=True)
        failed = [n for n in (60000, LIMIT, LIMIT + 1) if not measure(root / str(n), args.den.resolve(), probe, n)]
        for damage in ('crc', 'identity'):
            damaged(root / damage, args.den.resolve(), probe, damage)
        if failed:
            print('FAIL fsck-index-reads', failed, flush=True)
            raise SystemExit(1)
    print('PASS fsck-index-reads', flush=True)


if __name__ == '__main__':
    main()
