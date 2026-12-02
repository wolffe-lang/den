#!/usr/bin/env python3
"""den#222: fsck over a damaged, malformed or wrong-type object, beside the pinned Git.

Each row makes one repository (three files in two directories, one commit; every object a loose file), damages it,
copies it for each tool, and runs `fsck` in each copy. den's exit status, stdout and stderr must equal Git's, byte
for byte. a.txt's blob, which HEAD's tree names, is replaced by:

  garbage-after-header  a valid zlib header, then bytes that are no deflate stream
  truncated-in-body     the first half of the object's own stream
  truncated-in-header   its first four bytes
  bad-adler             the whole stream with its Adler-32 inverted
  flipped-body-byte     the whole stream with one byte in the middle changed
  block-type-3          a block of the reserved type
  bad-stored-lengths    a stored block whose length and its complement disagree
  trailing-garbage      the whole stream, then four more bytes
  oversize-header       a stream that inflates to `blob 2000000000`, NUL, a short body
  size-mismatch         a stream that inflates to `blob 99`, NUL, six bytes
  bad-type              `blub 6`, NUL, six bytes
  no-nul                `blob 6 hello`: no NUL
  stored-short          a stored block of `blob 10`, NUL, three bytes

and two index entries, staged with `update-index --cacheinfo 100644,<id>,t.txt`:

  index-tree-as-blob    the id of d/'s tree
  index-commit-as-blob  the id of HEAD's commit

What Git prints for each (and that den printed `not yet implemented` and exited 2 for all fifteen before den#222):
every corrupt object is `missing blob <id>` on stdout, exit 3, and on stderr the inflate error if there is one, the
phase it failed in (the header's first 32 bytes, or the contents), and `<id>: object corrupt or missing: <path>`;
a body shorter than its declared size is a hash-path mismatch, hashed with the body padded with zero bytes to that
size; a wrong-type index entry is `error: object <id> is a <kind>, not a blob`, exit 0. NAMED lists the rows where
den refuses by name instead, and why.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zlib

GIT_SHA256 = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
BODY = b''.join(b'line %d of a blob long enough to need a real deflate block\n' % i for i in range(40))
STREAM = zlib.compress(b'blob %d\0' % len(BODY) + BODY)


def stored(data):
    """One final stored block in a zlib wrapper."""
    n = len(data)
    return (b'\x78\x01\x01' + n.to_bytes(2, 'little') + (n ^ 0xffff).to_bytes(2, 'little') + data
            + zlib.adler32(data).to_bytes(4, 'big'))


MID = len(STREAM) // 2
LOOSE = {
    'garbage-after-header': b'x\x9cthis is not a deflate stream at all' + bytes(range(32)),
    'truncated-in-body': STREAM[:MID],
    'truncated-in-header': STREAM[:4],
    'bad-adler': STREAM[:-4] + bytes(b ^ 0xff for b in STREAM[-4:]),
    'flipped-body-byte': STREAM[:MID] + bytes([STREAM[MID] ^ 0x55]) + STREAM[MID + 1:],
    'block-type-3': b'\x78\x01\x07' + bytes(16),
    'bad-stored-lengths': b'\x78\x01\x01\x05\x00\x00\x00hello',
    'trailing-garbage': STREAM + b'tail',
    'oversize-header': zlib.compress(b'blob 2000000000\0a short body\n'),
    'size-mismatch': zlib.compress(b'blob 99\0hello\n'),
    'bad-type': zlib.compress(b'blub 6\0hello\n'),
    'no-nul': zlib.compress(b'blob 6 hello\n'),
    'stored-short': stored(b'blob 10\0abc'),
}
INDEX = {'index-tree-as-blob': 'HEAD:d', 'index-commit-as-blob': 'HEAD'}
# Rows where den refuses by name instead of printing Git's text: den's exit, stdout and stderr, and why.
# flipped-body-byte: its stream asks for a distance further back than the output made. Git reads a loose object in
# two calls (the header's 32 bytes, then the rest); past the first, zlib read that distance from its window without
# refusing and stopped at the checksum instead (`incorrect data check`), while one call, or Python's zlib given the
# whole stream, refuses the distance. den does not follow which later refusal that becomes.
# A body shorter than its declared size: Git reads the declared size into a buffer it does not clear, and hashes it.
# On macOS MallocScribble fills that buffer with 0xaa, so Git's id there follows the allocator, not the object.
SHORT = ('size-mismatch', 'stored-short')
GIT_FILL = {'MallocScribble': '1'} if sys.platform == 'darwin' else {}
NAMED = {
    'flipped-body-byte': (2, '', 'den: not yet implemented: fsck diagnostics past a distance too far back (M4, vc13)\n',
                          'zlib past its first call reads a distance too far back from its window'),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    parser.add_argument('--filter', default='')
    parser.add_argument('--names', action='store_true')
    a = parser.parse_args()
    if a.names:
        print('\n'.join('fsck-damage-' + n for n in [*LOOSE, *INDEX]))
        return 0
    root = Path(__file__).resolve().parents[1]
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == GIT_SHA256, 'pinned Git digest'
    den = root / 'target' / a.tier / 'den'
    if not den.is_file():
        raise SystemExit(f'FAIL fsck-damage-input: build target/{a.tier}/den first')
    out = root / 'target/runs' / ('fsck-damage-' + a.tier)
    if out.exists():
        shutil.rmtree(out)
    (out / 'home').mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(HOME=str(out / 'home'), GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='A',
               GIT_AUTHOR_EMAIL='a@example.invalid', GIT_COMMITTER_NAME='C', GIT_COMMITTER_EMAIL='c@example.invalid',
               GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000', LC_ALL='C', TZ='UTC',
               SHELL='/bin/sh')

    def run(argv, cwd, extra=None):
        return subprocess.run([str(x) for x in argv], cwd=cwd, env=dict(env, **(extra or {})), capture_output=True,
                              timeout=120, stdin=subprocess.DEVNULL)

    def g(cwd, *args):
        p = run([git, *args], cwd)
        assert p.returncode == 0, (args, p.stderr[-300:])
        return p.stdout.decode().strip()

    base = out / 'base'
    base.mkdir()
    g(base, 'init', '-q', '-b', 'main')
    g(base, 'config', 'gc.auto', '0')
    (base / 'a.txt').write_bytes(BODY)
    (base / 'b.txt').write_text('b\n')
    (base / 'd').mkdir()
    (base / 'd/c.txt').write_text('c\n')
    g(base, 'add', '.')
    g(base, 'commit', '-q', '-m', 'one')
    blob = g(base, 'rev-parse', 'HEAD:a.txt')
    assert blob == hashlib.sha1(b'blob %d\0' % len(BODY) + BODY).hexdigest()

    rows = failures = 0
    for name in [*LOOSE, *INDEX]:
        row = 'fsck-damage-' + name
        if a.filter not in row:
            continue
        rows += 1
        seed = out / name / 'seed'
        shutil.copytree(base, seed, symlinks=True)
        if name in LOOSE:
            path = seed / '.git/objects' / blob[:2] / blob[2:]
            os.chmod(path, 0o644)
            path.write_bytes(LOOSE[name])
        else:
            g(seed, 'update-index', '--add', '--cacheinfo', f'100644,{g(seed, "rev-parse", INDEX[name])},t.txt')
        seen = {}
        for tool, binary in (('git', git), ('den', den)):
            repo = out / name / tool
            shutil.copytree(seed, repo, symlinks=True)
            p = run([binary, 'fsck'], repo, GIT_FILL if tool == 'git' and name in SHORT else None)
            seen[tool] = (p.returncode, p.stdout.decode(errors='replace'), p.stderr.decode(errors='replace'))
        first = seen['git'][2].splitlines()[0] if seen['git'][2] else ''
        if name in NAMED:
            want = NAMED[name][:3]
            why = [f'den {k} {dv!r:.300}, not the named {wv!r}' for k, wv, dv in
                   zip(('exit', 'stdout', 'stderr'), want, seen['den']) if wv != dv]
            verdict = f'den refuses by name ({NAMED[name][3]}); Git: exit {seen["git"][0]}, {first!r:.160}'
        else:
            why = [f'{k}: git {gv!r:.300} den {dv!r:.300}' for k, gv, dv in
                   zip(('exit', 'stdout', 'stderr'), *seen.values()) if gv != dv]
            verdict = f'as Git: exit {seen["git"][0]}, {first!r:.160}'
        failures += bool(why)
        print(('FAIL ' if why else 'PASS ') + f'{row}: ' + ('; '.join(why) if why else verdict), flush=True)
        shutil.rmtree(out / name)
    print(f'fsck-damage: {rows} rows, {failures} failures', flush=True)
    return int(failures > 0)


if __name__ == '__main__':
    raise SystemExit(main())
