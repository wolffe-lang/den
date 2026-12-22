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
            ('deflate', '    if t.heads.len != 32768 || t.links.len != 32768', '    eprint("WORK deflate")')):
        source = dest / f'src/zlib/{name}.lu'
        text = source.read_text()
        check(text.count(anchor) == 1, anchor)
        source.write_text(text.replace(anchor, code + '\n' + anchor))
    subprocess.run([wolf, 'build', '--deny-warnings', 'src/den.lu', '-o', 'marked-den'], cwd=dest, check=True)
    return dest / 'marked-den'


def prepare(source, shape):
    graph = CAP['GRAPH']
    if shape == 'many':
        return CAP['prepare'](source, 'many', 257)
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
    if damage in ('padding', 'identity', 'crc'):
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
            git(repo, 'verify-pack', idx)
            check(CAP['state'](repo) == before, 'object inventory changed')
        outcomes.append((rc, out, err, snapshot(repo)))
    check(outcomes[0] == outcomes[1], 'marked and ordinary command differ')
    if not damage:
        print('WORK', op, shape, 'objects', n, 'packed', work[b'WORK inflate'],
              'loose', work[b'WORK loose'], 'deflates', work[b'WORK deflate'], flush=True)
        if shape == 'loose':
            check(work[b'WORK loose'] == n and work[b'WORK inflate'] <= n and work[b'WORK deflate'] >= n,
                  'expect a single loose read and at most one packed check per object')
        elif shape == 'delta':
            check(work[b'WORK inflate'] <= 2 * n and work[b'WORK inflate'] >= n, 'delta reconstruction repeated')
        else:
            check(work == Counter({b'WORK inflate': n}), 'expected one decode and no recompression per object')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True, type=Path)
    parser.add_argument('--den', type=Path, default=ROOT / 'target/release/den')
    parser.add_argument('--op', choices=['writer', 'repack'], required=True)
    parser.add_argument('--wide', action='store_true')
    opt = parser.parse_args()
    failed = False
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as base:
        marked = mark(Path(base), opt.wolf.resolve())
        cases = [(s, '') for s in ('delta', 'loose', '4k', '1m')] if opt.wide else [
            ('many', d) for d in ('flip', 'trailer', 'short', 'padding', 'identity', 'crc', '')]
        for shape, damage in cases:
            name = opt.op + '-span-' + (shape if opt.wide else damage or 'work')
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
