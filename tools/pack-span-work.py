"""Count actual codec entries on a marked copy; independently check all resulting bytes."""
import argparse
from collections import Counter
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
CAP = runpy.run_path(str(ROOT / 'tools/pack-capacity.py'))
run, check, git = CAP['run'], CAP['check'], CAP['git']


def mark(dest, wolf):
    shutil.copytree(ROOT / 'src', dest / 'src')
    for name, anchor, code in (
            ('inflate', '    if size < 0 || start < 0 || base < 0 || base > st.at',
             '    if st.phase == 0 { eprint("WORK inflate") }'),
            ('inflate', '    if src.len < 2 { return truncated }', '    eprint("WORK loose")'),
            ('deflate', '    if t.heads.len != 32768 || t.links.len != 32768', '    eprint("WORK deflate")'),
            # A pack entry's stream, made in steps, counts once, as it begins.
            ('deflate', '    let whole = head.len + count + count / 4096 + 16', '    eprint("WORK deflate")')):
        source = dest / f'src/zlib/{name}.lu'
        text = source.read_text()
        check(text.count(anchor) == 1, anchor)
        source.write_text(text.replace(anchor, code + '\n' + anchor))
    # The root heap is not on the explicit-region ledger. The writer already
    # has a candidate region; give the marked repack invocation a counted
    # owner as well. No marked code enters a timed binary.
    source = dest / 'src/den.lu'
    text = source.read_text()
    anchor = '"repack" => { return packcmd.run_observed(args, mut observer) },'
    check(text.count(anchor) == 1, anchor)
    source.write_text(text.replace(anchor, '"repack" => { region counted { '
                                   'return packcmd.run_observed(args, mut observer) } },'))
    source = dest / 'src/pack/spans.lu'
    text = source.read_text()
    anchor = '    append_range(payload, mut s.data, 12, end - 12)?'
    check(text.count(anchor) == 1, anchor)
    # Count actual allocation on the same owning region, not just a zero
    # from an unobserved root. The 12-byte header is in this buffer already.
    header = '    put32(mut s.data, 2)'
    start = '    var s = Spans {'
    check(text.count(header) == text.count(start) == 1, 'span buffer')
    text = text.replace(start, '    let before = live_region_bytes()\n' + start)
    text = text.replace(header, '    let owned = live_region_bytes() - before\n'
                         '    eprint("WORK owned {owned}")\n' + header)
    source.write_text(text.replace(anchor, '    let initial = live_region_bytes()\n' + anchor +
                                   '\n    let growth = live_region_bytes() - initial' +
                                   '\n    eprint("WORK growth {growth}")'))
    source = dest / 'src/pack/readback.lu'
    text = source.read_text()
    anchor = 'pub fn check_remaining(path: str) -> () ! PackErrors {'
    check(text.count(anchor) == 1, anchor)
    source.write_text(text.replace(anchor, anchor + '\n    eprint("WORK reparse")'))
    source = dest / 'src/pack/install.lu'
    text = source.read_text()
    anchor = 'fn check_bytes(path: str, expected: List[byte]) -> () ! PackErrors {'
    check(text.count(anchor) == 1, anchor)
    source.write_text(text.replace(anchor, anchor + '\n    eprint("WORK compare")'))
    # Count calls entering the byte-at-a-time checksum loops. Small tails
    # are expected; a full large body should take neither scalar path.
    for file, anchor, predicate, label in (
            ('zlib/inflate', '    for value in src {', 'src.len >= 4096', 'adler'),
            ('pack/spans', '    for i in start..end { c = s.crc', 'end - start >= 4096', 'crc')):
        source = dest / ('src/' + file + '.lu')
        text = source.read_text()
        check(text.count(anchor) == 1, anchor)
        source.write_text(text.replace(anchor, '    if ' + predicate + ' { eprint("WORK scalar-' + label + '") }\n' + anchor))
    subprocess.run([wolf, 'build', '--deny-warnings', 'src/den.lu', '-o', 'marked-den'], cwd=dest, check=True)
    return dest / 'marked-den'


def deep_chain(source, ref):
    # A deterministic fifty-link chain. Each object copies the same first
    # 63 bytes from its immediate predecessor, then inserts a new suffix.
    graph = CAP['GRAPH']
    graph['init'](source)
    folder = source / '.git/objects/pack'
    objects = [(b'blob', bytes(range(63)) + bytes([i])) for i in range(51)]
    def name(k, v):
        return graph['sha'](graph['canonical'](k, v))
    tree = b''.join(b'100644 f%06d\0' % i + name(k, v) for i, (k, v) in enumerate(objects))
    commit = b'tree ' + name(b'tree', tree).hex().encode() + graph['graph'](3)[0][-1][1][45:]
    graph['write_pair'](folder, [(b'tree', tree), (b'commit', commit)])
    word = graph['word']
    payload = bytearray(b'PACK' + word(2) + word(len(objects)))
    previous, records = 0, []
    for i, (kind, body) in enumerate(objects):
        start = len(payload)
        if not i:
            entry = bytes([0xb0, 4]) + zlib.compress(body)
        else:
            distance = start - previous
            check(distance < 128, 'expected one-byte offset')
            base = name(*objects[i - 1]) if ref else bytes([distance])
            delta = bytes([64, 64, 0x90, 63, 1, i])
            entry = bytes([0x76 if ref else 0x66]) + base + zlib.compress(delta)
        records.append((name(kind, body), zlib.crc32(entry), start))
        payload.extend(entry)
        previous = start
    records.sort()
    checksum = graph['sha'](payload)
    index = (b'\xfftOc' + word(2) + b''.join(word(sum(s[0][0] <= i for s in records)) for i in range(256)) +
             b''.join(s[0] for s in records) + b''.join(word(s[1]) for s in records) +
             b''.join(word(s[2]) for s in records) + checksum)
    pack = folder / ('pack-' + checksum.hex() + '.pack')
    pack.write_bytes(payload + checksum)
    pack.with_suffix('.idx').write_bytes(index + graph['sha'](index))
    (source / '.git/refs/heads/main').write_text(name(b'commit', commit).hex() + '\n')
    lines = git(source, 'verify-pack', '-v', pack.with_suffix('.idx')).splitlines()
    depths = [int(cols[5]) for line in lines if len(cols := line.split()) == 7 and len(cols[0]) == 40]
    check(sorted(depths) == list(range(1, 51)), 'not a fifty-link chain')
    print('SOURCE', 'ref' if ref else 'ofs', 'entries', len(depths), 'depth', max(depths))
    return len(objects) + 2


def prepare(source, shape):
    graph = CAP['GRAPH']
    if shape == 'many':
        return CAP['prepare'](source, 'many', 257)
    if shape in ('deep-ofs', 'deep-ref'):
        return deep_chain(source, shape == 'deep-ref')
    if shape == 'delta':
        graph['PACK']['fixture'](source, 'ofs')
        graph['PACK']['members'](source, 'ofs')
        idx, = (source / '.git/objects/pack').glob('*.idx')
        depth = [int(cols[5]) for line in git(source, 'verify-pack', '-v', idx).splitlines()
                 if len(cols := line.split()) == 7 and len(cols[0]) == 40]
        check(depth and max(depth) > 0, 'no offset deltas in fixture')
        print('SOURCE delta entries', len(depth), 'depth', max(depth))
        return 98
    graph['init'](source)
    if shape == 'loose':
        objects = graph['graph'](2048)[0]
        for kind, body in objects:
            data = graph['canonical'](kind, body)
            name = graph['sha'](data).hex()
            path = source / '.git/objects' / name[:2] / name[2:]
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(zlib.compress(data))
    else:
        size, count = {'4k': (4096, 1024), '1m': (1 << 20, 8)}[shape]
        objects = CAP['blob_graph']([size] * count, True)
        for group in (objects[:-1], objects[-1:]):
            graph['write_pair'](source / '.git/objects/pack', group)
    tip = graph['sha'](graph['canonical'](*objects[-1])).hex()
    (source / '.git/refs/heads/main').write_text(tip + '\n')
    return len(objects)


def rewritten_source(source, damage):
    # Renew all surrounding checksums. For padding, each non-final empty
    # stored block is legal: only the existing reader's bound distinguishes it.
    folder = source / '.git/objects/pack'
    idx = max(folder.glob('*.idx'), key=lambda p: p.stat().st_size)
    pack = idx.with_suffix('.pack')
    reader = runpy.run_path(str(ROOT / 'tools/pack-entry-test.py'))['Pack']
    pair = reader(pack.read_bytes(), idx.read_bytes())
    slot = pair.order[0]
    kind, size, start, end = pair.span(slot)
    stream = pair.pack[start:end]
    plain = zlib.decompress(stream)
    check(kind == 3 and len(plain) == size, 'expected a whole blob')
    if damage == 'padding':
        stream = stream[:2] + b'\0\0\0\xff\xff' * 1024 + stream[2:]
        check(zlib.decompress(stream) == plain, 'padded stream must be valid')
    elif damage == 'identity':
        stream = zlib.compress(bytes([plain[0] ^ 1]) + plain[1:])
    else:
        stream = zlib.compress(plain, 0)
    data, index = pair.rewrite(slot, pair.pack[pair.offsets[slot]:start] + stream, resign=damage != 'crc')
    pack.unlink()
    idx.unlink()
    prefix = folder / ('pack-' + data[-20:].hex())
    prefix.with_suffix('.idx').write_bytes(index)
    prefix.with_suffix('.pack').write_bytes(data)


def missing_base(source):
    # Keep both outer checksums and the dependent entry's CRC valid. Only
    # the first REF delta loses its base; no particular diagnostic is required.
    idx = max((source / '.git/objects/pack').glob('*.idx'), key=lambda p: p.stat().st_size)
    pack = idx.with_suffix('.pack')
    reader = runpy.run_path(str(ROOT / 'tools/pack-entry-test.py'))['Pack']
    pair = reader(pack.read_bytes(), idx.read_bytes())
    slot = pair.order[1]
    kind, _, start, end = pair.span(slot)
    check(kind == 7 and '00' * 20 not in pair.names, 'expected a reference delta')
    entry = pair.pack[pair.offsets[slot]:start] + bytes(20) + pair.pack[start + 20:end]
    data, index = pair.rewrite(slot, entry)
    pack.unlink()
    idx.unlink()
    stem = idx.parent / ('pack-' + data[-20:].hex())
    stem.with_suffix('.pack').write_bytes(data)
    stem.with_suffix('.idx').write_bytes(index)


def checked_depths(repo, stem, den):
    folder = repo / '.git/objects/pack'
    for p in folder.iterdir():
        if p.stem != stem:
            p.unlink()
    idx, = folder.glob('*.idx')
    git(repo, 'index-pack', '--verify', idx.with_suffix('.pack'))
    rc, out, err = run(den, repo, 'verify-pack', idx)
    check((rc, out, err) == (0, b'', b''), (rc, out, err))
    return [int(cols[5]) for line in git(repo, 'verify-pack', '-v', idx).splitlines()
            if len(cols := line.split()) == 7 and len(cols[0]) == 40]


def oracle_depths(root, source, den, data, before):
    # Every arm starts without any output from the other arms.
    for label, options in [('depth', ['--depth=0']), ('fresh', ['--window=0', '--no-reuse-object']),
                           ('disable', ['--window=0', '--no-reuse-delta']),
                           ('both', ['--depth=0', '--window=0']), ('keep', ['--window=0'])]:
        for arm, exe in [('oracle', CAP['GIT']), ('den', den)]:
            if arm == 'den' and label == 'keep':
                break
            repo = root / (arm + '-' + label)
            shutil.copytree(source, repo)
            rc, out, err = run(exe, repo, 'pack-objects', '-q', *options, '.git/objects/pack/pack', data=data)
            check((rc, err) == (0, b''), (options, rc, err))
            depths = checked_depths(repo, 'pack-' + out.strip().decode(), den)
            check(CAP['state'](repo) == before, 'chain inventory changed')
            if label == 'keep':
                check(depths, 'expected the oracle to retain a delta')
                return len(depths)
            check(not depths, (options, 'unexpected delta', len(depths)))


def row(root, marked, den, op, damage, shape):
    source = root / 'source'
    n = prepare(source, shape)
    before = CAP['state'](source)
    folder = Path('.git/objects/pack')
    args = ['pack-objects', '-q', '--window=0', '.git/objects/pack/pack']
    data = b''.join(line[:40].upper() + b' optional path\n' for line in reversed(before[1]))
    data += data.splitlines()[0]  # duplicate without newline
    if shape != 'many':
        data = git(source, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname)')
    if op == 'repack':
        args, data = ['repack', '-a', '-d', '-n', '-q'], b''
    chains = shape in ('delta', 'deep-ofs', 'deep-ref')
    if op == 'writer' and chains and not damage:
        kept = oracle_depths(root, source, den, data, before)
    if damage == 'missing-base':
        missing_base(source)
    elif damage == 'corrupt-base':
        rewritten_source(source, 'identity')
    elif damage in ('padding', 'identity', 'crc'):
        rewritten_source(source, damage)
    elif damage:
        p = max((source / folder).glob('*.pack'), key=lambda path: path.stat().st_size)
        raw = bytearray(p.read_bytes())
        if damage == 'short':
            del raw[-21:]
        else:
            raw[-1 if damage == 'trailer' else 16] ^= 1
        p.write_bytes(raw)
    def snapshot(repo):
        return {p.name: p.read_bytes() for p in (repo / folder).iterdir()}
    outcomes = []
    for binary in (den, marked):
        repo = root / binary.name
        shutil.copytree(source, repo)
        rc, out, err = run(binary, repo, *args, data=data)
        work = Counter(line for line in err.splitlines() if line.startswith(b'WORK '))
        err = b''.join(line for line in err.splitlines(True) if not line.startswith(b'WORK '))
        if damage:
            check(rc != 0 and not out and err and b'trap' not in err, (rc, out, err))
            check(snapshot(repo) == snapshot(source), 'corruption mutated storage')
        else:
            check((rc, err) == (0, b''), (rc, err))
            if op == 'writer':
                stem = 'pack-' + out.strip().decode()
                for path in (repo / folder).iterdir():
                    if path.stem != stem:
                        path.unlink()
            if shape == 'loose':
                copies = list((repo / '.git/objects').glob('??/' + '?' * 38))
                check(len(copies) == (n if op == 'writer' else 0), 'wrong loose retention')
                for loose in copies:
                    loose.unlink()
            idx, = (repo / folder).glob('*.idx')
            listing = git(repo, 'verify-pack', '-v', idx)
            if shape in ('delta', 'deep-ofs', 'deep-ref'):
                depths = [int(cols[5]) for line in listing.splitlines()
                          if len(cols := line.split()) == 7 and len(cols[0]) == 40]
                if op == 'writer':
                    verified = checked_depths(repo, stem, den)
                    check(verified == depths, 'verification changed the chain')
                    print('KEPT', shape, 'oracle', kept, 'writer', len(depths), flush=True)
                    check(len(depths) == kept, 'window zero changed the kept-delta count')
                elif shape == 'delta':
                    check(depths, 'shared-base deltas disappeared')
                else:
                    check(sorted(depths) == list(range(1, 51)), 'stored chain changed')
            check(CAP['state'](repo) == before, 'object inventory changed')
        outcomes.append((rc, out, err, snapshot(repo)))
    check(outcomes[0] == outcomes[1], 'marked and ordinary command differ')
    if not damage:
        print('WORK', op, shape, 'objects', n, 'packed', work[b'WORK inflate'],
              'loose', work[b'WORK loose'], 'deflates', work[b'WORK deflate'], flush=True)
        if shape == 'loose':
            check(work[b'WORK loose'] == n and work[b'WORK inflate'] <= n and work[b'WORK deflate'] == n,
                  'expect one loose read, at most one packed decode and no literal-only delta trials')
        elif shape in ('delta', 'deep-ofs', 'deep-ref'):
            check(work[b'WORK inflate'] == n, 'delta reconstruction repeated')
            check(work[b'WORK deflate'] == 0, 'unexpected delta compression')
        else:
            growth = [int(key.split()[2]) for key in work.elements() if key.startswith(b'WORK growth ')]
            check(work[b'WORK inflate'] == n and not work[b'WORK loose'] and not work[b'WORK deflate'],
                  'expected one decode and no recompression per object')
            if op == 'repack' and shape == 'many':
                print('RETIRE', work[b'WORK compare'], 'compares', work[b'WORK reparse'], 'reparses')
                check(work[b'WORK compare'] >= 6 and not work[b'WORK reparse'],
                      'expect a fresh comparison of both files without rebuilding index order')
            if shape in ('4k', '1m'):
                owned = [int(k.split()[2]) for k in work.elements() if k.startswith(b'WORK owned ')]
                print('BUFFER', op, shape, 'growth during append', growth, 'owned', owned, flush=True)
                check(len(growth) == 2 and max(growth) < 65536, 'output grew during append')
                payload = sum(p.stat().st_size - 32 for p in (source / folder).glob('*.pack'))
                check(len(owned) == 1 and owned[0] >= payload, 'span reservation was not observed')
                print('SCALAR', op, shape, 'adler', work[b'WORK scalar-adler'], 'crc', work[b'WORK scalar-crc'])
                check(not work[b'WORK scalar-adler'] and not work[b'WORK scalar-crc'],
                      'large bodies used one dependent checksum step per byte')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True, type=Path)
    parser.add_argument('--den', type=Path, default=ROOT / 'target/release/den')
    parser.add_argument('--op', choices=['writer', 'repack'], required=True)
    parser.add_argument('--wide', action='store_true')
    parser.add_argument('--chains', action='store_true')
    parser.add_argument('--shape', choices=['loose', 'delta', 'deep-ofs', 'deep-ref', '4k', '1m'])
    opt = parser.parse_args()
    failed = False
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as base:
        marked = mark(Path(base), opt.wolf.resolve())
        cases = [(s, '') for s in ('delta', 'deep-ofs', 'deep-ref', 'loose', '4k', '1m')] if opt.wide else [
            ('many', d) for d in ('flip', 'trailer', 'short', 'padding', 'identity', 'crc', '')]
        if opt.chains:
            cases = [(s, '') for s in ('delta', 'deep-ofs', 'deep-ref')]
        if opt.chains or opt.wide:
            cases.extend([('deep-ref', 'corrupt-base'), ('deep-ref', 'missing-base')])
        if opt.shape:
            cases = [(opt.shape, '')]
        for shape, damage in cases:
            name = opt.op + '-span-' + (damage or (shape if opt.wide or opt.shape or opt.chains else 'work'))
            try:
                with tempfile.TemporaryDirectory(dir=base) as scratch:
                    row(Path(scratch), marked, opt.den.resolve(), opt.op, damage, shape)
            except Exception as exc:
                print('FAIL', name, flush=True)
                print(str(exc)[:400], flush=True)
                failed = True
            else:
                print('PASS', name, flush=True)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
