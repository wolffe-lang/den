#!/usr/bin/env python3
"""den#193: an abbreviation's prefix lookup answers as Git answers, and examines few names to do it.

pack.prefix answers which packed objects start with a hex prefix, at most two names (enough to tell unique from
ambiguous). probes/pack-client --prefix-counts prints its answer and how many index names it examined.

  pack-prefix-answers-TIER    on a repository of about 8,000 objects in four packs, made by the pinned Git: for 200
                              prefixes (unique, ambiguous and absent, odd and even lengths, 4 to 12 digits), den's
                              names agree with `git rev-parse --disambiguate`: none when Git lists none, Git's one name
                              when it lists one, two of Git's names when it lists two or more.
  pack-prefix-examined-TIER   for each of those lookups, the names examined are at most a bound the row computes from
                              the indexes it built: per pack, the binary search over the prefix's fan-out bucket
                              (the bit length of the bucket's size), plus the names in that pack that match (at most
                              two), plus one that ends the walk. A lookup that scans every slot examines thousands
                              against a bound of tens; each failing lookup prints both.
  pack-prefix-damaged-KIND-TIER  a one-pack repository whose index is damaged and resealed, KIND order (the first and
                              last names of one fan-out bucket swapped, with their CRC and offset) or fanout (one
                              bucket's count raised by one). Git loads such an index and finds a misplaced name by
                              neither its full name nor a prefix. den's exit, stdout and stderr equal Git's for
                              cat-file -t on the moved name and on its 7-digit prefix, rev-parse --verify -q on the
                              prefix, and cat-file -t on an untouched name.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess

failures = 0


def say(ok, text):
    global failures
    failures += not ok
    print(('PASS ' if ok else 'FAIL ') + text, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='native')
    a = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    den = str(root / 'target' / a.tier / 'den')
    client = str(root / 'target' / a.tier / 'pack-client')
    out = root / 'target' / ('pack-prefix-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    def run(argv, cwd, data=None, check=True):
        p = subprocess.run([str(x) for x in argv], cwd=cwd, input=data, capture_output=True)
        assert p.returncode == 0 or not check, (argv, p.stderr[-300:])
        return p

    def blobs_repo(repo, count, dirs):
        run([git, 'init', '-q', '-b', 'main', repo], out)
        stream = []
        for i in range(count):
            body = f'prefix fixture blob {i}\n'
            stream.append(f'blob\nmark :{i + 1}\ndata {len(body)}\n{body}\n')
        stream.append('commit refs/heads/main\ncommitter Den Tester <den@example.invalid> 1700000000 +0000\n'
                      'data 8\nfixture\n')
        stream += [f'M 100644 :{i + 1} d{i % dirs:02}/f{i:05}\n' for i in range(count)]
        stream.append('\n')
        run([git, 'fast-import', '--quiet'], repo, ''.join(stream).encode())

    def read_idx(path):
        data = path.read_bytes()
        assert data[:8] == b'\xfftOc\x00\x00\x00\x02', path
        fan = list(struct.unpack('>256I', data[8:1032]))
        names = [data[1032 + 20 * i:1052 + 20 * i].hex() for i in range(fan[255])]
        return fan, names

    # The lookups: about 8,000 objects spread over four packs.
    many = out / 'many'
    blobs_repo(many, 8000, 40)
    listing = run([git, 'rev-list', '--objects', '--all'], many).stdout.decode()
    names = [line.split()[0] for line in listing.splitlines()]
    old = list((many / '.git/objects/pack').glob('pack-*'))
    step = (len(names) + 3) // 4
    for start in range(0, len(names), step):
        run([git, 'pack-objects', '-q', '.git/objects/pack/pack'], many, ('\n'.join(names[start:start + step]) +
                                                                         '\n').encode())
    for p in old:
        p.unlink()
    packs = [read_idx(p) for p in sorted((many / '.git/objects/pack').glob('pack-*.idx'))]
    every = sorted(n for _, ns in packs for n in ns)
    assert len(packs) == 4 and len(every) == len(set(every)) >= 8000, (len(packs), len(every))

    prefixes = []
    for k, i in enumerate(range(0, len(every), len(every) // 120)):
        prefixes.append(every[i][:4 + k % 9])
    fours = {}
    for n in every:
        fours.setdefault(n[:4], []).append(n)
    prefixes += [p for p, ns in sorted(fours.items()) if len(ns) >= 2][:40]
    taken = set(every)
    probe = 0
    while len(prefixes) < 200:
        candidate = f'{(probe * 2654435761) % (1 << 36):09x}'[:4 + probe % 6]
        probe += 1
        if not any(n.startswith(candidate) for n in taken):
            prefixes.append(candidate)

    wrong, over, worst, kinds = [], [], (0, 0, ''), [0, 0, 0]
    total_examined = total_bound = 0
    for p in prefixes:
        listed = run([git, 'rev-parse', f'--disambiguate={p}'], many).stdout.decode().split()
        q = run([client, '--prefix-counts', many / '.git', p], out, check=False)
        words = q.stdout.decode().split()
        if q.returncode != 0 or len(words) < 2 or not words[0].startswith('examined='):
            wrong.append(f'{p}: the probe answered exit {q.returncode} {q.stderr.decode()[:80]!r}')
            continue
        examined, found = int(words[0][9:]), words[2:]
        kinds[min(len(listed), 2)] += 1
        ok = (found == [] if not listed else found == listed if len(listed) == 1
              else len(found) == 2 and len(set(found)) == 2 and set(found) <= set(listed))
        if not ok:
            wrong.append(f'{p}: git {listed[:3]} den {found}')
        bound = 0
        for fan, ns in packs:
            b = int(p[:2], 16)
            bucket = fan[b] - (fan[b - 1] if b else 0)
            matches = sum(1 for n in ns if n.startswith(p))
            bound += bucket.bit_length() + min(matches, 2) + 1
        total_examined += examined
        total_bound += bound
        if examined > bound:
            over.append(f'{p}: examined {examined}, bound {bound}')
        if examined * max(worst[1], 1) >= worst[0] * bound:
            worst = (examined, bound, p)
    say(not wrong, f'pack-prefix-answers-{a.tier} {len(prefixes)} prefixes ({kinds[1]} unique, {kinds[2]} ambiguous, '
        f'{kinds[0]} absent) over {len(every)} objects in {len(packs)} packs agree with rev-parse --disambiguate'
        + ('' if not wrong else ': ' + '; '.join(wrong[:5])))
    say(not over, f'pack-prefix-examined-{a.tier} every lookup examined at most its bound (worst {worst[0]} of '
        f'{worst[1]} for {worst[2]}; all lookups {total_examined} examined against {total_bound})'
        + ('' if not over else f': {len(over)} over, ' + '; '.join(over[:5])))

    # Damaged indexes: Git loads them and searches only the name's fan-out bucket.
    base = out / 'damaged-base'
    blobs_repo(base, 600, 10)
    run([git, 'repack', '-a', '-d', '-q'], base)
    idx = next((base / '.git/objects/pack').glob('pack-*.idx'))
    data = bytearray(idx.read_bytes())
    fan, ns = read_idx(idx)
    count = fan[255]
    crcs, offs = 1032 + 20 * count, 1032 + 24 * count
    b = next(b for b in range(1, 256) if fan[b] - fan[b - 1] >= 3)
    lo, hi = fan[b - 1], fan[b] - 1

    def reseal(d):
        d[-20:] = hashlib.sha1(bytes(d[:-20])).digest()
        return bytes(d)
    order = bytearray(data)
    for start, width in ((1032, 20), (crcs, 4), (offs, 4)):
        x, y = order[start + width * lo:start + width * (lo + 1)], order[start + width * hi:start + width * (hi + 1)]
        order[start + width * lo:start + width * (lo + 1)], order[start + width * hi:start + width * (hi + 1)] = y, x
    fanout = bytearray(data)
    fanout[8 + 4 * (b - 1):12 + 4 * (b - 1)] = struct.pack('>I', fan[b - 1] + 1)
    moved = ns[lo]
    for kind, blob, other in (('order', reseal(order), ns[lo + 1]), ('fanout', reseal(fanout), ns[lo + 1])):
        repo = out / f'damaged-{kind}'
        shutil.copytree(base, repo, symlinks=True)
        target = repo / '.git/objects/pack' / idx.name
        target.chmod(0o644)
        target.write_bytes(blob)
        assert sum(1 for n in ns if n.startswith(moved[:7])) == 1, moved
        differ = []
        for argv in (['cat-file', '-t', moved], ['cat-file', '-t', moved[:7]],
                     ['rev-parse', '--verify', '-q', moved[:7]], ['cat-file', '-t', other]):
            g = run([git, *argv], repo, check=False)
            d = run([den, *argv], repo, check=False)
            if (g.returncode, g.stdout, g.stderr) != (d.returncode, d.stdout, d.stderr):
                differ.append(f'{" ".join(argv[:-1])} {argv[-1][:9]}: git exit {g.returncode} '
                              f'{(g.stdout + g.stderr).decode(errors="replace").strip()[:60]!r}, den exit '
                              f'{d.returncode} {(d.stdout + d.stderr).decode(errors="replace").strip()[:60]!r}')
        say(not differ, f'pack-prefix-damaged-{kind}-{a.tier} a misplaced name ({kind}, bucket {b:02x}) answers as '
            f'Git answers by full name and by prefix, and an untouched one still resolves'
            + ('' if not differ else ': ' + '; '.join(differ)))
    print(f'pack-prefix-test: {failures} failures', flush=True)
    raise SystemExit(int(failures > 0))


if __name__ == '__main__':
    main()
