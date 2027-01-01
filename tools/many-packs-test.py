#!/usr/bin/env python3
"""A repository with many packs, beside Git: exit and output of each command are the same.

  many-10000-<command>   three commits, each in a pack of its own, among 10,000 packs of one file each

The small packs are written here, for Git would take a process for each; Git then checks one of them."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import zlib

ROOT = Path(__file__).resolve().parents[1]
git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
PACKS = 10000
COMMANDS = {
    'log': 'log --format=%H', 'status': 'status --porcelain', 'cat-file': 'cat-file -p HEAD~2',
    'rev-parse': 'rev-parse HEAD~2^{tree}', 'count-objects': 'count-objects -v',
}


def one_file_pack(directory, body):
    """A pack that holds one small blob, and its index (gitformat-pack(5), version 2 of both); the blob's name."""
    assert len(body) < 16
    name = hashlib.sha1(b'blob %d\0' % len(body) + body).digest()
    entry = bytes([3 << 4 | len(body)]) + zlib.compress(body)
    pack = b'PACK' + struct.pack('>II', 2, 1) + entry
    pack += hashlib.sha1(pack).digest()
    index = b'\377tOc' + struct.pack('>I', 2) + struct.pack('>256I', *(int(i >= name[0]) for i in range(256)))
    index += name + struct.pack('>II', zlib.crc32(entry), 12) + pack[-20:]
    index += hashlib.sha1(index).digest()
    stem = directory / f'pack-{pack[-20:].hex()}'
    stem.with_suffix('.pack').write_bytes(pack)
    stem.with_suffix('.idx').write_bytes(index)
    return name.hex()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', default='native')
    p.add_argument('--den')
    a = p.parse_args()
    git = os.environ['DEN_GIT']
    den = str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'many-packs-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    work = top / 'work'
    work.mkdir(parents=True)
    rows = failed = 0

    def run(tool, words, check=False):
        argv = git_argv(git, *words) if tool == git else [den, *words]
        r = subprocess.run(argv, cwd=work, stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
        assert not check or r.returncode == 0, (argv, r.stderr[-600:])
        return r

    run(git, ['init', '-q', '-b', 'main'], check=True)
    for i in range(3):
        (work / 'f').write_text(f'{i}\n')
        run(git, ['add', 'f'], check=True)
        run(git, ['commit', '-qm', str(i)], check=True)
        run(git, ['repack', '-dq'], check=True)
    (work / 'f').write_text('edited\n')
    packs = work / '.git/objects/pack'
    for i in range(PACKS):
        last = one_file_pack(packs, b'pack %d\n' % i)
    assert len(list(packs.glob('*.pack'))) == PACKS + 3
    assert run(git, ['cat-file', '-p', last], check=True).stdout == b'pack %d\n' % (PACKS - 1)

    for name, words in {**COMMANDS, 'cat-file-last': f'cat-file -p {last}'}.items():
        want, got = ((r.returncode, r.stdout, r.stderr) for r in (run(git, words.split()), run(den, words.split())))
        rows, failed = rows + 1, failed + (want != got)
        print('PASS' if want == got else 'FAIL', f'many-{PACKS}-{name}', '' if want == got else f'Git {want} den {got}', flush=True)
    shutil.rmtree(top)
    print(f'many-packs {a.tier}: {rows - failed} of {rows} rows')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
