#!/usr/bin/env python3
"""Real index boundaries beside Git, without retaining fixture payloads.

Generate packed unique blobs through Git fast-import in fixed-size batches.
The 400,001-object case crosses the old count bound; 524,289 crosses the
old offset sort's 19-bit slot representation; 600,001 crosses a 16 MiB
idx-v2. Selected objects cover the first/last slots and fanout edges.
A 300,001-object point read must use at most twice Git's peak memory, and
count-objects must accept a real pack over 128 MiB.
Only Git commands and documented object formats are used as the oracle.

This driver does not accept a refusal as a pass. Every child result and its
minimal-parent resource reading is retained in a fresh output directory.
Timings are observations here, not a substitute for the campaign scoreboard.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import random
import struct
import subprocess
import sys
import zlib


COUNTS = (300001, 400001, 524289, 600001)
BATCH = 1024


def payload(number):
    return f'windowed index object {number:08d}\n'.encode('ascii')


def child_memory_limit():
    # macOS maps system images above a practical RLIMIT_AS. Bound its data
    # segment instead; fixture input and our batches are independently bounded.
    kind = resource.RLIMIT_DATA if sys.platform == 'darwin' else resource.RLIMIT_AS
    limit = 2 * 1024 * 1024 * 1024
    _, hard = resource.getrlimit(kind)
    if hard != resource.RLIM_INFINITY:
        limit = min(limit, hard)
    resource.setrlimit(kind, (limit, limit))


def generate(git, directory, count, env):
    subprocess.run([git, 'init', '--bare', '-q', str(directory)], env=env, check=True)
    first, last = {}, {}
    with (directory / 'fast-import.stdout').open('wb') as stdout, \
            (directory / 'fast-import.stderr').open('wb') as stderr:
        command = [git, '-c', 'pack.threads=2', '-c', 'gc.auto=0',
                   '-c', 'fastimport.unpackLimit=0', 'fast-import', '--quiet']
        process = subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.PIPE,
                                   stdout=stdout, stderr=stderr, preexec_fn=child_memory_limit)
        try:
            for start in range(0, count, BATCH):
                batch = bytearray()
                for number in range(start, min(start + BATCH, count)):
                    body = payload(number)
                    name = hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest()
                    bucket = name[:2]
                    if bucket not in first or name < first[bucket][0]:
                        first[bucket] = (name, number)
                    if bucket not in last or name > last[bucket][0]:
                        last[bucket] = (name, number)
                    batch.extend(b'blob\ndata ' + str(len(body)).encode() + b'\n' + body + b'\n')
                process.stdin.write(batch)
                if start % (100 * BATCH) == 0:
                    print(f'fixture {count}: emitted {min(start + BATCH, count)} objects', flush=True)
            process.stdin.write(b'done\n')
        finally:
            process.stdin.close()
            code = process.wait()
        if code:
            raise RuntimeError(f'fixture fast-import exited {code}; see {directory}/fast-import.stderr')
    indexes = list((directory / 'objects' / 'pack').glob('*.idx'))
    if len(indexes) != 1:
        raise RuntimeError(f'expected one fixture index, found {indexes}')
    index = indexes[0]
    with index.open('rb') as source:
        header = source.read(1032)
    if header[:8] != b'\xfftOc\0\0\0\x02':
        raise RuntimeError('fixture did not produce an idx-v2')
    actual = struct.unpack_from('>I', header, 1028)[0]
    if actual != count:
        raise RuntimeError(f'fixture has {actual} objects, expected {count}')
    if count == 600001 and index.stat().st_size <= 16 * 1024 * 1024:
        raise RuntimeError('fixture did not cross the index byte boundary')
    selected = {'first': min(first.values()), 'last': max(last.values())}
    for bucket in ('00', '01', '7f', '80', 'fe', 'ff'):
        if bucket not in first:
            raise RuntimeError(f'fixture has no bucket {bucket}')
        selected[f'bucket-{bucket}-first'] = first[bucket]
        selected[f'bucket-{bucket}-last'] = last[bucket]
    metadata = dict(count=count, index=str(index), index_bytes=index.stat().st_size,
                    pack_bytes=index.with_suffix('.pack').stat().st_size, selected=selected)
    (directory / 'fixture.json').write_text(json.dumps(metadata, indent=2) + '\n')
    return metadata


def large_pack(git, directory, env):
    """A real incompressible pack over 128 MiB, made with 64 KiB buffers."""
    subprocess.run([git, 'init', '--bare', '-q', str(directory)], env=env, check=True)
    size = 128 * 1024 * 1024 + 1
    rng = random.Random(0x696e646578)
    digest = hashlib.sha1(b'blob ' + str(size).encode() + b'\0')
    with (directory / 'fast-import.stdout').open('wb') as stdout, \
            (directory / 'fast-import.stderr').open('wb') as stderr:
        process = subprocess.Popen([git, '-c', 'pack.threads=2', '-c', 'gc.auto=0',
                                    '-c', 'core.bigFileThreshold=1m', '-c', 'fastimport.unpackLimit=0',
                                    'fast-import', '--quiet'], cwd=directory, env=env,
                                   stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                                   preexec_fn=child_memory_limit)
        try:
            process.stdin.write(b'blob\ndata ' + str(size).encode() + b'\n')
            written = 0
            while written < size:
                block = rng.randbytes(min(65536, size - written))
                digest.update(block)
                process.stdin.write(block)
                written += len(block)
                if written % (16 * 1024 * 1024) == 0:
                    print(f'large pack: emitted {written} payload bytes', flush=True)
            process.stdin.write(b'\ndone\n')
        finally:
            process.stdin.close()
            code = process.wait()
        if code:
            raise RuntimeError(f'large-pack fast-import exited {code}')
    packs = list((directory / 'objects' / 'pack').glob('*.pack'))
    if len(packs) != 1 or packs[0].stat().st_size <= 128 * 1024 * 1024:
        raise RuntimeError('fixture did not produce one pack over 128 MiB')
    (directory / 'fixture.json').write_text(json.dumps(dict(payload_bytes=size, oid=digest.hexdigest(),
        pack_bytes=packs[0].stat().st_size), indent=2) + '\n')


def many_packs(git, directory, env):
    """257 genuine one-object pack/idx pairs, independently checked by Git."""
    subprocess.run([git, 'init', '--bare', '-q', str(directory)], env=env, check=True)
    indexes = []
    selected = None
    for number in range(257):
        body = f'pack-count object {number:04d}\n'.encode('ascii')
        name = hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).digest()
        length = len(body)
        header = bytearray([(3 << 4) | (length & 15)])
        length >>= 4
        while length:
            header[-1] |= 128
            header.append(length & 127)
            length >>= 7
        entry = bytes(header) + zlib.compress(body)
        pack = b'PACK' + struct.pack('>II', 2, 1) + entry
        pack_sum = hashlib.sha1(pack).digest()
        pack += pack_sum
        fanout = b''.join(struct.pack('>I', int(bucket >= name[0])) for bucket in range(256))
        index = b'\xfftOc' + struct.pack('>I', 2) + fanout + name
        index += struct.pack('>II', zlib.crc32(entry), 12) + pack_sum
        index += hashlib.sha1(index).digest()
        stem = directory / 'objects/pack' / ('pack-' + pack_sum.hex())
        stem.with_suffix('.pack').write_bytes(pack)
        idx = stem.with_suffix('.idx')
        idx.write_bytes(index)
        indexes.append(str(idx))
        selected = (name.hex(), body)
    assert len(list((directory / 'objects/pack').glob('*.idx'))) == 257
    result = subprocess.run([git, '-c', 'pack.threads=2', 'verify-pack', *indexes], cwd=directory,
                            env=env, capture_output=True, timeout=60, preexec_fn=child_memory_limit)
    (directory / 'fixture-verify.stdout').write_bytes(result.stdout)
    (directory / 'fixture-verify.stderr').write_bytes(result.stderr)
    if result.returncode or result.stdout or result.stderr:
        raise RuntimeError(f'257-pack fixture failed Git verification: {result.returncode}')
    (directory / 'fixture.json').write_text(json.dumps(dict(packs=257, objects=257,
        selected=selected[0]), indent=2) + '\n')
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--den', required=True, type=Path)
    parser.add_argument('--git', required=True, type=Path)
    parser.add_argument('--parent', required=True, type=Path)
    parser.add_argument('--probe', type=Path, help='pack-client; defaults beside den')
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--dry', action='store_true', help='run one real row on a small fixture')
    args = parser.parse_args()
    args.den = args.den.resolve()
    args.git = args.git.resolve()
    args.parent = args.parent.resolve()
    args.probe = (args.probe or args.den.parent / 'pack-client').resolve()
    args.out = args.out.resolve()
    binaries = (args.den, args.git, args.parent) + (() if args.dry else (args.probe,))
    for binary in binaries:
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise RuntimeError(f'not an executable: {binary}')
    args.out.mkdir(parents=True, exist_ok=False)
    home = args.out / 'home'
    home.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(HOME=str(home), SHELL='/bin/sh', LC_ALL='C',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
               GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0')
    results = []
    observations = []

    def measure(label, who, cwd, argv):
        stem = args.out / f'{label}-{who}'
        command = ([str(args.git), '-c', 'pack.threads=2'] if who == 'git'
                   else [str(args.probe)] if who == 'probe' else [str(args.den)])
        with stem.with_suffix('.stdout').open('wb') as stdout, \
                stem.with_suffix('.stderr').open('wb') as stderr:
            parent = subprocess.run([str(args.parent), '--evict', '--timeout', str(args.timeout),
                                     str(stem.with_suffix('.usage')), *command, *argv],
                                    cwd=cwd, env=env, stdout=stdout, stderr=stderr,
                                    preexec_fn=child_memory_limit)
        if parent.returncode:
            raise RuntimeError(f'measuring parent exited {parent.returncode} for {label}/{who}')
        code, peak, user, system, wall, timed = stem.with_suffix('.usage').read_text().split()
        result = dict(label=label, tool=who, command=argv, exit=int(code), peak_kib=int(peak),
                      cpu_s=float(user) + float(system), wall_s=float(wall), timed_out=bool(int(timed)),
                      stdout=stem.with_suffix('.stdout').read_bytes(),
                      stderr=stem.with_suffix('.stderr').read_bytes())
        if who == 'git' and (result['exit'] or result['timed_out']):
            raise RuntimeError(f'oracle failed for {label}: {result}')
        observations.append({**result, 'stdout': result['stdout'].hex(), 'stderr': result['stderr'].hex()})
        print(f'COST {label} tool={who} exit={code} wall={wall} cpu={result["cpu_s"]:.6f} '
              f'peak_kib={peak} timed_out={timed}', flush=True)
        return result

    def row(label, cwd, argv, expected=b'', memory=False):
        pairs = []
        for take in range(3 if memory else 1):
            key = f'{label}-take-{take}' if memory else label
            order = ('git', 'den') if take % 2 == 0 else ('den', 'git')
            sample = {who: measure(key, who, cwd, argv) for who in order}
            g, d = sample['git'], sample['den']
            if (expected is not None and g['stdout'] != expected) or g['stderr']:
                raise RuntimeError(f'unexpected oracle bytes for {label}: {g}')
            pairs.append((g, d))
        passed = all(not d['timed_out'] and (d['exit'], d['stdout'], d['stderr']) ==
                     (0, g['stdout'], g['stderr']) for g, d in pairs)
        if memory:
            g_peak = min(g['peak_kib'] for g, _ in pairs)
            d_peak = min(d['peak_kib'] for _, d in pairs)
            ratio = d_peak / g_peak
            passed = passed and ratio <= 2.0
            print(f'MEMORY {label} git_kib={g_peak} den_kib={d_peak} ratio={ratio:.6f} bound=2.0', flush=True)
        results.append(dict(name=label, passed=passed))
        print(('PASS ' if passed else 'FAIL ') + label, flush=True)
        if not passed:
            print(f'  den exit={pairs[0][1]["exit"]} stderr={pairs[0][1]["stderr"]!r}', flush=True)
        (args.out / 'results.json').write_text(json.dumps(dict(rows=results, observations=observations), indent=2) + '\n')

    def inspection_work(cwd, index, count):
        label = 'index-entry-read-work'
        result = measure(label, 'probe', cwd, ['--inspect-work', index])
        try:
            fields = {key: int(value) for key, value in
                      (word.split('=', 1) for word in result['stdout'].decode().split())}
        except (ValueError, UnicodeError):
            fields = {}
        budget = count * 256 + 1048576
        passed = result['exit'] == 0 and not result['stderr'] and not result['timed_out']
        passed = passed and fields.get('objects') == count and count <= fields.get('entry_read', -1) <= budget
        passed = passed and fields.get('pack', 0) > 0 and fields.get('reserved', -1) >= count
        passed = passed and 0 < fields.get('window', -1) <= 256
        results.append(dict(name=label, passed=passed, work=fields, byte_budget=budget))
        print(f'WORK {label} fields={fields} byte_budget={budget}', flush=True)
        print(('PASS ' if passed else 'FAIL ') + label, flush=True)
        (args.out / 'results.json').write_text(json.dumps(dict(rows=results, observations=observations), indent=2) + '\n')

    for count in ((5000,) if args.dry else COUNTS):
        fixture = args.out / f'objects-{count}.git'
        metadata = generate(str(args.git), fixture, count, env)
        name, number = metadata['selected']['first']
        if args.dry:
            row('index-window-dry', fixture, ['cat-file', '-p', name], payload(number))
        elif count == 300001:
            row('index-point-memory-300001', fixture, ['cat-file', '-p', name], payload(number), memory=True)
        elif count == 400001:
            row('index-count-400001', fixture, ['cat-file', '-p', name], payload(number))
        elif count == 524289:
            row('index-slot-width-524289', fixture, ['verify-pack', metadata['index']])
            inspection_work(fixture, metadata['index'], count)
        else:
            for position in ('first', 'last'):
                name, number = metadata['selected'][position]
                row(f'index-bytes-over-16m-{position}', fixture,
                    ['cat-file', '-p', name], payload(number))
            name, number = metadata['selected']['first']
            row('index-first-slot', fixture, ['cat-file', '-p', name], payload(number))
            for key, (name, number) in sorted(metadata['selected'].items()):
                if not key.startswith('bucket-'):
                    continue
                row(f'index-fanout-{key}', fixture, ['cat-file', '-p', name], payload(number))
    if not args.dry:
        fixture = args.out / 'inventory-large-pack.git'
        large_pack(str(args.git), fixture, env)
        row('inventory-pack-over-128m', fixture, ['count-objects', '-v'], expected=None)
        fixture = args.out / 'packs-257.git'
        name, body = many_packs(str(args.git), fixture, env)
        row('index-packs-257-read', fixture, ['cat-file', '-p', name], body, memory=True)
        row('index-packs-257-count', fixture, ['count-objects', '-v'], expected=None, memory=True)
    failures = sum(not row['passed'] for row in results)
    print(f'index-window: {len(results)} rows, {failures} failures; zero skips', flush=True)
    return int(failures != 0)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'ERROR index-window infrastructure: {error}', file=sys.stderr, flush=True)
        raise SystemExit(2)
