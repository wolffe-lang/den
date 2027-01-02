#!/usr/bin/env python3
"""Deflate streams at the edges of the format, and a differential between two inflaters.

Each stream is written here bit by bit from RFC 1951 sections 3.1 to 3.2.7, so that its codes, its bad code
sets and its last bit are known, and goes through every entry point of the inflater at once (zpipe
inflate_batch). A named row states the answer, the reason fsck would give, and the bytes consumed. Where
the stream is whole, Python's zlib must agree.

--against BINARY runs --streams more, random and malformed, through both binaries. Every line must be the
same: the answer, the bytes made and consumed, the reason, and where a cut reading stands and how it ends.
"""
import argparse
from collections import Counter
from hashlib import sha1, sha256
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import zlib

ORDER = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]


class Bits:
    def __init__(self):
        self.value = self.count = 0

    def put(self, value, width):
        self.value |= value << self.count
        self.count += width

    def code(self, value, width):
        for i in reversed(range(width)):
            self.put(value >> i & 1, 1)

    def align(self):
        self.count = (self.count + 7) // 8 * 8

    def bytes(self):
        return self.value.to_bytes((self.count + 7) // 8, 'little')


def codes(lengths):
    """Section 3.2.2, also for sets that are not complete."""
    result, code = {}, 0
    for width in range(1, 16):
        code *= 2
        for symbol, n in enumerate(lengths):
            if n == width:
                result[symbol] = (code & (1 << width) - 1, width)
                code += 1
    return result


def length_parts(n):
    if n == 258:
        return 285, 0, 0
    if n < 11:
        return 254 + n, 0, 0
    extra = (n - 3).bit_length() - 3
    return 257 + 4 * (extra + 1) + ((n - 3) >> extra) - 4, (n - 3) & (1 << extra) - 1, extra


def distance_parts(n):
    if n < 5:
        return n - 1, 0, 0
    extra = (n - 1).bit_length() - 2
    return 2 * (extra + 1) + ((n - 1) >> extra) - 2, (n - 1) & (1 << extra) - 1, extra


FIXED = [8] * 144 + [9] * 112 + [7] * 24 + [8] * 8


def emit(w, items, literal, distance, out):
    """items: a byte value, 256, ('raw', code, width), or (length, distance)."""
    for item in items:
        if isinstance(item, int):
            w.code(*literal[item])
            if item < 256:
                out.append(item)
        elif item[0] == 'raw':
            w.code(item[1], item[2])
        else:
            for (symbol, value, extra), table in ((length_parts(item[0]), literal), (distance_parts(item[1]), distance)):
                w.code(*table[symbol])
                w.put(value, extra)
            if item[1] <= len(out):
                for _ in range(item[0]):
                    out.append(out[-item[1]])


def dynamic(w, literal, distance, items, out, final=1, code_lengths=None):
    w.put(final, 1)
    w.put(2, 2)
    w.put(len(literal) - 257, 5)
    w.put(len(distance) - 1, 5)
    # Every width 0 to 15 has a four-bit code, so any set can be written.
    cl = code_lengths or [4] * 16 + [0] * 3
    w.put(15, 4)
    for symbol in ORDER:
        w.put(cl[symbol], 3)
    table = codes(cl)
    for n in literal + distance:
        w.code(*table.get(n, (0, 4)))
    emit(w, items, codes(literal), codes(distance), out)


def wrap(body, out, window=7):
    head = window << 12 | 8 << 8
    head += 31 - head % 31
    return struct.pack('>H', head) + body + struct.pack('>I', zlib.adler32(bytes(out)))


def ladder(symbols, size):
    """Widths 1, 2, ... 14, 15, 15 for sixteen symbols: complete, and as deep as a code may be."""
    result = [0] * size
    for i, symbol in enumerate(symbols):
        result[symbol] = min(i + 1, 15)
    return result


def rows():
    deep = ladder([97, 98, 256, 257] + list(range(1, 11)) + [258, 285], 286)
    far = ladder(list(range(12)) + [15, 16, 28, 29], 30)
    one = [1]
    made = []

    def row(name, body, out, error=None, why='', consumed=None, cap=None, window=7):
        data = body if error in ('truncated', 'header') else wrap(body, out, window)
        made.append((name, data, len(out) if cap is None else cap, error, why, bytes(out)))

    def block(literal, distance, items, **more):
        w, out = Bits(), bytearray()
        dynamic(w, literal, distance, items, out, **more)
        return w.bytes(), out

    row('literal-width-15', *block(deep, one, [97, 10, 97, 9, 10, 98, 256]))
    items = [97] * 200 + [(258, 1)] * 130 + [(258, 32768), (3, 24577), (4, 16385), (258, 32768), 256]
    row('length-and-distance-width-15', *block(deep, far, items))
    row('distance-32768', *block(deep, far, [98] + [(258, 1)] * 127 + [97] + [(258, 32768), 256]))
    # With room to spare, so that only the start of the output refuses it.
    row('distance-one-past-start', *block(deep, far, [97, 98, 97, (3, 4), 256]), 'invalid', 'invalid distance too far back', cap=300)
    w, out = Bits(), bytearray()
    dynamic(w, deep, far, [97, 98] * 150 + [(3, 257), 256], out)
    row('distance-past-window', w.bytes(), out, 'invalid', 'invalid distance too far back', window=0)
    w, out = Bits(), bytearray()
    dynamic(w, deep, far, [97, 98] * 150 + [(3, 256), 256], out)
    row('distance-at-window', w.bytes(), out, window=0)

    short = [0] * 257
    short[97], short[98], short[256] = 2, 2, 2
    row('literal-set-incomplete', *block(short, one, [97, 256]), 'invalid', 'invalid literal/lengths set')
    short[99] = short[100] = 2
    row('literal-set-over', *block(short, one, [97, 256]), 'invalid', 'invalid literal/lengths set')
    lone = [0] * 257
    lone[256] = 1
    row('literal-set-one-code', *block(lone, one, [256]))
    row('literal-set-one-code-unused-half', *block(lone, one, [('raw', 1, 1)] + [('raw', 0, 1)] * 80), 'invalid', 'invalid literal/length code')
    row('literal-set-without-end', *block([1, 1] + [0] * 255, one, [0]), 'invalid', 'invalid code -- missing end-of-block')
    row('distance-set-incomplete', *block(deep, [2, 2, 2], [97, 256]), 'invalid', 'invalid distances set')
    row('distance-set-over', *block(deep, [1, 1, 1], [97, 256]), 'invalid', 'invalid distances set')
    row('distance-set-one-code', *block(deep, one, [97, (3, 1), 256]))
    three = codes(deep)[257]
    row('distance-set-one-code-unused-half', *block(deep, one, [97, ('raw', *three), ('raw', 1, 1)] + [('raw', 0, 1)] * 80), 'invalid', 'invalid distance code')
    row('distance-set-empty', *block(deep, [0], [97, 98, 256]))
    row('distance-set-empty-used', *block(deep, [0], [97, ('raw', *three)] + [('raw', 0, 1)] * 80), 'invalid', 'invalid distance code')
    row('width-set-incomplete', *block(deep, one, [256], code_lengths=[4] * 15 + [0] * 4), 'invalid', 'invalid code lengths set')
    row('width-set-over', *block(deep, one, [256], code_lengths=[4] * 17 + [0] * 2), 'invalid', 'invalid code lengths set')

    fixed, flat = codes(FIXED), codes([5] * 32)
    for symbol in (286, 287):
        w, out = Bits(), bytearray()
        w.put(3, 3)
        emit(w, [97, symbol] + [97] * 12, fixed, flat, bytearray())
        out.append(97)
        row(f'fixed-length-code-{symbol}', w.bytes(), out, 'invalid', 'invalid literal/length code')
    for code in (30, 31):
        w = Bits()
        w.put(3, 3)
        emit(w, [97, ('raw', 1, 7), ('raw', code, 5)] + [97] * 12, fixed, flat, bytearray())
        row(f'fixed-distance-code-{code}', w.bytes(), b'a', 'invalid', 'invalid distance code')
    w, out = Bits(), bytearray()
    w.put(3, 3)
    emit(w, list(range(256)) + [(n, 1 + n % 256) for n in range(3, 259)] + [256], fixed, flat, out)
    row('fixed-every-literal-and-length', w.bytes(), out)

    for size in (0, 1, 65535):
        data = random.Random(size).randbytes(size)
        w = Bits()
        w.put(1, 3)
        row(f'stored-{size}', w.bytes() + struct.pack('<HH', size, 65535 - size) + data, data)
    row('stored-length-check', b'\x01' + struct.pack('<HH', 3, 65535) + b'abc', b'abc', 'invalid', 'invalid stored block lengths')

    # The last code ends at each bit of the last byte in turn, so a reader
    # that takes a byte too many or too few loses the checksum.
    for bit in range(8):
        for extra in range(16):
            w, out = Bits(), bytearray()
            dynamic(w, deep, one, [98] * 20 + [97] * extra + [256], out)
            if w.count % 8 == bit:
                row(f'last-bit-{bit}', w.bytes(), out)
                break
        else:
            raise AssertionError(bit)
    # Cut inside a code of width 15, at each of its bits that begins a byte
    # count, and inside a distance's extra bits.
    w, out = Bits(), bytearray()
    dynamic(w, deep, far, [97] * 40 + [10] * 9 + [(4, 40)], out)
    for lost in range(1, 9):
        row(f'cut-{lost}', wrap(w.bytes(), out)[:-4 - lost], out, 'truncated')
    body, out = block(deep, one, [97] * 50 + [(258, 1), 256])
    row('one-byte-over-the-size', body, out, 'limit', cap=len(out) - 1)
    return made


def record(data, cap, split):
    return struct.pack('<III', len(data), cap, split) + data


def batch(binary, records, place):
    place.write_bytes(b''.join(records))
    result = subprocess.run([binary, 'inflate_batch', place, place, '0', '0'], capture_output=True, timeout=1200)
    assert result.returncode == 0 and not result.stderr, (binary, result.returncode, result.stderr[:500])
    lines = result.stdout.decode().splitlines()
    assert len(lines) == len(records), (len(lines), len(records))
    return lines


def python_answer(data, cap):
    d = zlib.decompressobj(15)
    try:
        out = d.decompress(data, cap + 1)
        # Python stops at the cap before it reads the end of the last block.
        while not d.eof and len(out) <= cap and d.unconsumed_tail:
            more = d.decompress(d.unconsumed_tail, cap + 1)
            out += more
    except zlib.error:
        return None
    return (out, len(data) - len(d.unused_data)) if d.eof and len(out) <= cap else None


def split_widths(rng, count, deepest):
    """A random complete set: split leaves until there are enough."""
    widths = [1, 1]
    while len(widths) < count:
        at = rng.randrange(len(widths)) if rng.random() < .5 else widths.index(max(w for w in widths if w < deepest))
        if widths[at] < deepest:
            widths[at] += 1
            widths.append(widths[at])
    return widths


def written(rng):
    """A block of random codes, whole or with one thing wrong."""
    count = rng.choice([2, 3, 5, 17, 40, 120, 286])
    symbols = [256] + rng.sample([i for i in range(286) if i != 256], count - 1)
    literal = [0] * (max(symbols + [256]) + 1)
    widths = split_widths(rng, count, rng.choice([9, 10, 11, 15]))
    rng.shuffle(widths)
    for symbol, width in zip(symbols, widths):
        literal[symbol] = width
    spread = rng.choice([1, 2, 3, 9, 30])
    chosen = rng.sample(range(30), spread)
    distance = [0] * (max(chosen) + 1)
    for symbol, width in zip(chosen, [1] if spread == 1 else split_widths(rng, spread, 15)):
        distance[symbol] = width
    fault = rng.randrange(8)
    if fault == 0:
        literal[rng.randrange(len(literal))] = rng.randrange(16)
    elif fault == 1:
        distance[rng.randrange(len(distance))] = rng.randrange(16)
    lt, dt = codes(literal), codes(distance)
    w, out = Bits(), bytearray()
    blocks = rng.randrange(1, 4)
    for b in range(blocks):
        items = []
        size = len(out)
        for _ in range(rng.randrange(120)):
            symbol = rng.choice(list(lt)) if lt else 256
            if symbol < 256:
                items.append(symbol)
                size += 1
            elif symbol > 256 and dt:
                code = rng.choice(list(dt))
                base = code + 1 if code < 4 else (2 + code % 2 << code // 2 - 1) + 1
                if base <= size or fault == 2:
                    n = next(n for n in range(3, 259) if length_parts(n)[0] == symbol)
                    items.append((n, base))
                    size += n
        if fault == 3:
            items.append(('raw', rng.randrange(1 << 15), 15))
        if 256 in lt:
            items.append(256)
        dynamic(w, literal, distance, items, out, final=int(b == blocks - 1))
    return wrap(w.bytes(), out, rng.choice([7, 7, 7, 0, 3])), len(out)


def packed(rng):
    n = rng.choice([0, 1, 5, 60, 240, 900, 3000])
    shape = rng.randrange(4)
    if shape == 0:
        data = rng.randbytes(n)
    elif shape == 1:
        data = bytes(rng.choice(b'abcd') for _ in range(n))
    elif shape == 2:
        words = [b'tree ', b'parent ', b'author ', b'fixture ', b'<a@b>', b'0123', b'9f4e', b'\n']
        data = b''.join(rng.choice(words) for _ in range(n // 4))
    else:
        data = bytes([n % 256]) * n
    c = zlib.compressobj(rng.choice([0, 1, 6, 9]), zlib.DEFLATED, rng.choice([9, 12, 15]), rng.choice([1, 8, 9]),
                         rng.choice([zlib.Z_DEFAULT_STRATEGY, zlib.Z_FIXED, zlib.Z_HUFFMAN_ONLY, zlib.Z_RLE]))
    at = rng.randrange(len(data) + 1)
    encoded = c.compress(data[:at])
    if rng.random() < .3:
        encoded += c.flush(rng.choice([zlib.Z_SYNC_FLUSH, zlib.Z_FULL_FLUSH]))
    return encoded + c.compress(data[at:]) + c.flush(), len(data)


def differential(new, old, count, work):
    rng, kinds, answers, inputs = random.Random(0x1951), Counter(), Counter(), sha256()
    done = 0
    while done < count:
        records, streams = [], []
        while len(records) < min(5000, count - done):
            data, size = rng.choice([written, packed])(rng)
            kind = rng.choice(['whole', 'whole', 'cut', 'bits', 'junk', 'after', 'size'])
            if kind == 'cut':
                data = data[:rng.randrange(len(data) + 1)]
            elif kind == 'bits':
                data = bytearray(data)
                for _ in range(rng.randrange(1, 4)):
                    data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
                data = bytes(data)
            elif kind == 'junk':
                data = data[:2] + rng.randbytes(rng.randrange(60))
            elif kind == 'after':
                data += rng.randbytes(rng.randrange(1, 12))
            elif kind == 'size':
                size = max(0, size + rng.choice([-1, 1, -300, 300]))
            kinds[kind] += 1
            records.append(record(data, size, rng.randrange(len(data) + 1)))
            streams.append((data, size))
            inputs.update(records[-1])
        a, b = batch(new, records, work / 'new'), batch(old, records, work / 'old')
        for line, other, (data, size) in zip(a, b, streams):
            assert line == other, (data.hex(), size, line, other)
            answers[line.split()[0]] += 1
            answers['reason ' + line.split(' | ')[3].split(' ', 4)[-1]] += 1
        done += len(records)
    print('kinds', dict(kinds))
    print('answers', dict(answers))
    print(f'PASS inflate-differential streams={done} different=0 input={inputs.hexdigest()}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--binary', type=Path, default=Path('target/native/zpipe'))
    ap.add_argument('--against', type=Path)
    ap.add_argument('--streams', type=int, default=100000)
    args = ap.parse_args()
    binary = args.binary.resolve(strict=True)
    bad = 0
    with tempfile.TemporaryDirectory(prefix='codec-edges-') as temp:
        work = Path(temp)
        table = rows()
        # Each stream alone, and with more bytes behind it, as in a pack: a
        # whole one consumes the same, and so does a refused one's reason.
        tails = [b'', b'\xff', b'\x00' * 9, b'\xa5' * 40]
        cases = [(row, tail) for row in table for tail in tails if not (tail and row[3] == 'truncated')]
        lines = batch(binary, [record(row[1] + tail, row[2], len(row[1]) // 2) for row, tail in cases], work / 'in')
        failed = Counter()
        for (row, tail), line in zip(cases, lines):
            name, data, cap, error, why, out = row
            whole, _, sized, seen, _ = line.split(' | ')
            if error:
                ok = whole == sized == error and (seen == 'limit' if error == 'limit' else seen.split(' ', 4)[4] == why)
                # Python reads a copy from past the header's window (den#547).
                ok = ok and (name == 'distance-past-window' or python_answer(data + tail, cap) is None)
            else:
                want = f'ok {len(data)} {len(out)} {sha1(out).hexdigest()}'
                ok = whole == sized == want and seen.startswith('true ') and python_answer(data + tail, cap) == (out, len(data))
            if not ok:
                failed[name] += 1
                print('observed', name, len(tail), line, python_answer(data + tail, cap) is not None)
        for row in table:
            print('FAIL' if failed[row[0]] else 'PASS', 'inflate-edge-' + row[0], row[3] or 'whole', row[4])
        bad = len(failed)
        print(f'inflate edges: {len(table)} rows, {len(cases)} streams, failed {bad}', flush=True)
        if args.against:
            differential(binary, args.against.resolve(strict=True), args.streams, work)
    return int(bool(bad))


if __name__ == '__main__':
    raise SystemExit(main())
