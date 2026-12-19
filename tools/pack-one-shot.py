#!/usr/bin/env python3
"""A full-width lookup should open one index per pack it checks.

Use the pinned Git as the pack writer and an independent byte oracle. The
Linux probe counts actual opens through libc, not session accounting. Only
a disposable test copy can pause between metadata and the first pack open.
"""
import argparse
import hashlib
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LAYOUTS = {'loose': 0, 'one': 1, 'eight': 8, 'sixty-five': 65, 'ofs': 1, 'ref': 1}
MISSING = '0' * 40


def check(value, message):
    if not value:
        raise ValueError(message)


def mark(dest):
    shutil.copytree(ROOT / 'src', dest)
    shutil.copyfile(ROOT / 'tools/pack-one-shot.lu', dest / 'one_shot.lu')
    path = dest / 'pack/read.lu'
    source = path.read_text()
    start = source.index('pub fn read_object(')
    end = source.index('\n}', start)
    block = source[start:end]
    line = '            let fd = open_pack('
    check(block.count(line) == 1, 'missing pack open in one-off reader')
    hook = '''            if (env_get("DEN_TEST_INDEX_PAUSE") else "") == "yes" {
                fs_write_chunk(1, "metadata\\n".bytes()) else |_| { return io }
                let ack = fs_read_chunk(0, 1) else |_| { return io }
                if ack.len != 1 || ack[0] != 89 as byte { return io }
            }
'''
    path.write_text(source[:start] + block.replace(line, hook + line) + source[end:])


def git(repo, *args, data=b''):
    p = subprocess.run([os.environ['DEN_GIT'], *args], cwd=repo, input=data,
                       capture_output=True, timeout=60, check=True)
    return p.stdout


def fixture(repo, layout):
    repo.mkdir()
    git(repo, 'init', '-q', '-b', 'main', '--template=', '--object-format=sha1')
    git(repo, 'config', 'gc.auto', '0')
    git(repo, 'config', 'pack.threads', '1')
    bodies = [b'packed file 0123456789 xyz\n' * 144 + f'{i:08}\n'.encode() for i in range(96)]
    ids = [git(repo, 'hash-object', '-w', '--stdin', data=b).strip().decode() for b in bodies]
    check(len(set(ids)) == 96 and all(hashlib.sha1(f'blob {len(b)}\0'.encode() + b).hexdigest() == n
                                      for b, n in zip(bodies, ids)), 'fixture identities')
    names = ''.join(n + '\n' for n in ids).encode()
    (repo / 'names').write_bytes(names)
    directory = repo / '.git/objects/pack'
    packs = LAYOUTS[layout]
    for part in range(packs):
        depth = '10' if layout in ('ofs', 'ref') else '0'
        extra = ['--delta-base-offset'] if layout == 'ofs' else []
        git(repo, 'pack-objects', '-q', '--no-reuse-object', '--no-reuse-delta', '--compression=0',
            '--window=' + depth, '--depth=' + depth, *extra, '.git/objects/pack/pack',
            data=''.join(n + '\n' for n in ids[part::packs]).encode())
    if packs:
        git(repo, 'prune-packed', '-q')
    check(len(list((repo / '.git/objects').glob('??/*'))) == (0 if packs else 96), 'loose count')
    kinds, holders, bases = set(), {}, {}
    for index in sorted(directory.glob('*.idx')):
        raw = index.with_suffix('.pack').read_bytes()
        for line in git(repo, 'verify-pack', '-v', index).decode().splitlines():
            fields = line.split()
            if len(fields) < 5 or fields[0] not in ids:
                continue
            name = fields[0]
            check(name not in holders, 'duplicate object')
            holders[name] = index.stem
            kind = (raw[int(fields[4])] >> 4) & 7
            kinds.add(kind)
            if kind in (6, 7):
                bases[name] = fields[6]
    expected = {'loose': set(), 'ofs': {3, 6}, 'ref': {3, 7}}.get(layout, {3})
    check(kinds == expected and len(holders) == (96 if packs else 0), (layout, kinds, len(holders)))
    # Den follows the filesystem's directory order, not the order of object ids.
    order = [p.stem for p in directory.iterdir() if p.suffix == '.idx']
    check(len(order) == packs and sorted(order) == sorted(set(holders.values())), 'index listing')
    oracle = git(repo, 'cat-file', '--batch', data=names)
    check(oracle == b''.join(f'{n} blob {len(b)}\n'.encode() + b + b'\n' for n, b in zip(ids, bodies)),
          'batch oracle')
    return ids, order, holders, bases, oracle


def parse(raw, ids):
    lines = raw.decode().splitlines()
    check(lines and lines[0] == 'census', 'missing observer')
    before, groups, names = [], [], []
    active = before
    for line in lines[1:]:
        verb, value = line.split()
        if verb == 'read':
            names.append(value)
            active = []
            groups.append(active)
        else:
            check(verb == 'open' and value.startswith('pack-') and value.endswith(('.idx', '.pack')),
                  ('unexpected event', line))
            active.append(value)
    check(names == ids, 'missing or reordered requests')
    return before, groups


def batch(repo, root, mode, inputs):
    ids, order, holders, _, oracle = inputs
    p = subprocess.run([root / 'probe', mode], cwd=repo, capture_output=True, timeout=90,
                       env=dict(os.environ, LD_PRELOAD=str(root / 'census.so')))
    check(not p.returncode and p.stdout == oracle, (repo.name, mode, p.returncode, p.stderr[-300:]))
    before, groups = parse(p.stderr, ids)
    nidx = npack = 0
    if mode == 'opened':
        initial = [stem + ext for stem in order for ext in ('.idx', '.pack')]
        check(before == initial + [stem + '.idx' for stem in order[:64]], 'session setup')
    else:
        check(not before, 'direct opens outside requests')
    for name, events in zip(ids, groups):
        visited = order[:order.index(holders[name]) + 1] if order else []
        idx = [e[:-4] for e in events if e.endswith('.idx')]
        pack = [e[:-5] for e in events if e.endswith('.pack')]
        nidx += len(idx)
        npack += len(pack)
        if mode == 'opened':
            check(pack == visited[-1:], 'opened reader must open only the answering pack')
            # The 65th index is beyond the held descriptor cap. Each hit
            # reads that index for search, offset, CRC and identity.
            check(idx == visited[64:] * 4, ('opened reader changed', idx))
        else:
            check(pack == visited, ('candidate order', pack, visited))
            unique = [stem for i, stem in enumerate(idx) if not i or stem != idx[i - 1]]
            check(unique == visited, ('index order', unique, visited))
            check(not visited or events[0] == visited[0] + '.idx', 'read before metadata')
    print(f'OPENS {repo.name} {mode} requests={len(ids)} idx={nidx} pack={npack} setup={len(before)}',
          flush=True)
    return nidx, npack


def changed_index(raw, name, column):
    count = int.from_bytes(raw[1028:1032], 'big')
    names = [raw[1032 + i * 20:1052 + i * 20].hex() for i in range(count)]
    pos = 1032 + column * count + 4 * names.index(name)
    out = bytearray(raw)
    if column == 20:
        out[pos] ^= 1
    else:
        out[pos:pos + 4] = bytes(4)
    out[-20:] = hashlib.sha1(out[:-20]).digest()
    return bytes(out)


def diagnose(repo, root, name, expected, cap=1000000):
    p = subprocess.run([root / 'probe', 'repeat', name, str(cap)], cwd=repo, capture_output=True, timeout=60)
    lines = p.stdout.decode().splitlines()
    check(not p.returncode and not p.stderr and len(lines) == 33 and lines[:32] == [expected] * 32,
          (expected, lines[:2], p.stderr[-200:]))
    label, a, b = lines[-1].split()
    check(label == 'descriptors' and int(a) >= 3 and a == b, ('descriptor leak', lines[-1]))
    print(f'REPEAT {expected} attempts=32 descriptors={a}/{b}', flush=True)


def intervention(repo, name, index, raw, case, during):
    pack = index.with_suffix('.pack')
    original = pack.read_bytes()
    file = pack if case == 'binding' else index
    initial = file.stat()
    # Use only a generated copy. A root container must demonstrate that
    # revoking permissions actually denies this child a fresh open.
    drop = {'user': 65534, 'group': 65534, 'extra_groups': []} if case == 'denied' and os.geteuid() == 0 else {}
    expected = {
        'replace': 'Unsupported(pack entry CRC)',
        'truncate': 'Unsupported(pack index changed)' if during else 'Unsupported(pack index truncated)',
        'remove': 'not_found' if during else 'Unsupported(pack missing index)',
        'denied': 'denied',
        'binding': 'Unsupported(pack index binding)',
    }[case]

    def mutate():
        if case == 'replace':
            tmp = repo / 'replacement'
            tmp.write_bytes(changed_index(raw, name, 20))
            tmp.replace(index)
            check(index.stat().st_size == initial.st_size and index.stat().st_ino != initial.st_ino,
                  'same-length exchange')
        elif case == 'truncate':
            index.chmod(0o644)
            index.write_bytes(raw[:100])
        elif case == 'remove':
            index.unlink()
        elif case == 'denied':
            index.chmod(0)
        else:
            pack.chmod(0o644)
            pack.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))

    try:
        if not during:
            mutate()
        env = dict(os.environ, DEN_TEST_INDEX_PAUSE='yes' if during else 'no')
        child = subprocess.Popen(['./probe', 'once', name, '1000000'], cwd=repo, env=env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **drop)
        try:
            if during:
                check(select.select([child.stdout], [], [], 30)[0] and child.stdout.readline() == b'metadata\n',
                      ('missing metadata boundary', case))
                mutate()
        finally:
            out, err = child.communicate(b'Y', timeout=30)
        check(not child.returncode and not err and out == f'error {expected}\n'.encode(),
              (case, during, expected, child.returncode, out, err))
        print('INDEX', case, 'during' if during else 'before', expected, flush=True)
    finally:
        if file.exists():
            file.chmod(0o644)
        file.write_bytes(original if file == pack else raw)
        file.chmod(initial.st_mode & 0o777)


def run(root):
    results = {}

    def row(name, ok):
        check(name not in results, 'duplicate row')
        results[name] = ok
        print('PASS' if ok else 'FAIL', name, flush=True)

    counts, cases = {}, {}
    for layout in LAYOUTS:
        repo = root / layout
        cases[layout] = fixture(repo, layout)
        counts[layout] = batch(repo, root, 'direct', cases[layout])
        batch(repo, root, 'opened', cases[layout])
    row('pack-one-shot-loose', counts['loose'] == (0, 0))
    row('pack-one-shot-miss-order', all(counts[k][1] > 96 for k in ('eight', 'sixty-five')))
    row('pack-one-shot-bytes', sum(len(x[0]) for x in cases.values()) == 576)
    row('pack-held-unaffected', len(cases['sixty-five'][1]) == 65)
    row('pack-one-shot-idx-per-hit', counts['one'] == (96, 96) and
        all(counts[k][0] == counts[k][1] for k in ('eight', 'sixty-five')))
    row('pack-one-shot-delta-idx-per-hit', all(counts[k] == (96, 96) for k in ('ofs', 'ref')))
    repo = root / 'one'
    name = cases['one'][0][0]
    index, = (repo / '.git/objects/pack').glob('*.idx')
    raw = index.read_bytes()
    shutil.copy2(root / 'probe', repo / 'probe')
    (repo / 'probe').chmod(0o755)
    for case in ('replace', 'truncate', 'remove', 'denied', 'binding'):
        for during in (False, True):
            intervention(repo, name, index, raw, case, during)
    row('pack-one-shot-change', index.read_bytes() == raw)
    length = 144 * len(b'packed file 0123456789 xyz\n') + 9
    diagnose(repo, root, name, f'blob {length}')
    diagnose(repo, root, MISSING, 'error not_found')
    diagnose(repo, root, name, 'error Unsupported(limit: an object larger than its read allows)', 1)
    index.chmod(0o644)
    for field, error, label in ((24, 'pack index offsets', 'bad-offset'), (20, 'pack entry CRC', 'bad-crc')):
        index.write_bytes(changed_index(raw, name, field))
        diagnose(repo, root, name, f'error Unsupported({error})')
        row('pack-one-shot-' + label, True)
    index.write_bytes(raw[:100])
    diagnose(repo, root, name, 'error Unsupported(pack index truncated)')
    index.write_bytes(raw)
    for case in ('ofs', 'ref'):
        delta, base = next(iter(cases[case][3].items()))
        target, = (root / case / '.git/objects/pack').glob('*.idx')
        target.chmod(0o644)
        target.write_bytes(changed_index(target.read_bytes(), base, 20))
        diagnose(root / case, root, delta, 'error Unsupported(pack entry CRC)')
    row('pack-one-shot-corrupt-base', True)
    row('pack-one-shot-close', True)
    # Ordinary object reads do not check the final index checksum; the
    # strict commands must still reject it. Test a valid pair first.
    for broken in (False, True):
        if broken:
            index.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            diagnose(repo, root, name, f'blob {length}')
        args = ['verify-pack', str(index)]
        p = subprocess.run([ROOT / 'target/release/den', *args], cwd=repo, capture_output=True, timeout=60)
        check((p.returncode != 0 and b'pack index checksum' in p.stderr) if broken else not p.returncode,
              ('strict verification', broken, p.returncode, p.stderr[:300]))
    row('pack-strict-unchanged', True)
    check(len(results) == 12, 'row count')
    failed = sum(not ok for ok in results.values())
    print(f'pack-one-shot: 12 rows, {failed} failures; zero skips', flush=True)
    return int(bool(failed))


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--mark', type=Path)
    mode.add_argument('--wolf', type=Path)
    args = p.parse_args()
    if args.mark:
        mark(args.mark)
        return 0
    check(hashlib.sha256(Path(os.environ['DEN_GIT']).read_bytes()).hexdigest() ==
          'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60', 'Git digest')
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        root = Path(tmp)
        mark(root / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', 'src/one_shot.lu', '-o', 'probe'],
                       cwd=root, check=True)
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        ROOT / 'tools/pack-one-shot.c', '-ldl', '-o', root / 'census.so'], check=True)
        return run(root)


if __name__ == '__main__':
    raise SystemExit(main())
