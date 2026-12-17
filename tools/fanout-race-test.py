#!/usr/bin/env python3
"""Hold den add after creating an empty fanout, then run Git maintenance."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, SHELL='/bin/sh', GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
           GIT_AUTHOR_NAME='Fixture', GIT_COMMITTER_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
           GIT_COMMITTER_EMAIL='fixture@example.invalid', GIT_AUTHOR_DATE='1700000001 +0000',
           GIT_COMMITTER_DATE='1700000001 +0000')
ROWS = ('gc', 'repack', 'twice', 'exhausted', 'symlink', 'replaced-root',
        'foreign-lock', 'foreign-temp', 'missing-repo', 'plain')
NEW = b'dirty 000000\n'
OID = hashlib.sha1(b'blob 13\0' + NEW).hexdigest()


def require(ok, *detail):
    if not ok:
        raise ValueError(detail)


def git(a, root, *args):
    p = subprocess.run([a.git, *args], cwd=root, env=ENV, capture_output=True, timeout=60)
    require(not p.returncode, args, p.returncode, p.stderr[-500:])
    return p.stdout


def seed(a, root):
    git(a, root, 'init', '-q', '--template=', '-b', 'main')
    (root/'d0000').mkdir()
    for i in range(2):
        f = root/f'd0000/f{i:06d}'
        f.write_bytes(f'base {i:06d}\n'.encode())
        os.utime(f, (1600000000, 1600000000))
    git(a, root, 'add', '-A')
    git(a, root, 'commit', '-qm', 'seed')
    (root/'d0000/f000000').write_bytes(NEW)
    return (root/'.git/index').read_bytes()


def exercise(a, label):
    root = a.work/label
    root.mkdir()
    if label == 'missing-repo':
        env = dict(ENV, GIT_CEILING_DIRECTORIES=str(a.work))
        p = subprocess.run([a.den, 'add', '-A'], cwd=root, env=env, capture_output=True)
        require(p.returncode == 128 and not p.stdout and b'not a git repository' in p.stderr, p)
        return
    old = seed(a, root)
    objects = root/'.git/objects'
    fanout = objects/OID[:2]
    lock = root/'.git/index.lock'
    require(not fanout.exists(), 'fixture already has fanout', fanout)
    foreign = fanout/'tmp_den_0'
    if label == 'foreign-lock':
        lock.write_bytes(b'owned elsewhere')
    elif label == 'foreign-temp':
        fanout.mkdir()
        foreign.write_bytes(b'owned elsewhere')
    env = dict(ENV, LD_PRELOAD=str(a.library), DEN_TEST_FANOUT=str(fanout))
    den = subprocess.Popen([a.den, 'add', '-A'], cwd=root, env=env, stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    observed = 0
    try:
        while True:
            mark = den.stdout.read(1)
            if not mark:
                break
            require(mark == b'M' and observed < 3, 'unexpected event', mark, observed)
            observed += 1
            require(lock.stat().st_size == 0 and (root/'.git/index').read_bytes() == old,
                    'premature index')
            require(not any(fanout.iterdir()), 'not an empty fanout')
            if observed == 1 and label in ('gc', 'repack'):
                if label == 'gc':
                    git(a, root, 'gc', '--quiet')
                else:
                    git(a, root, 'repack', '-adq', '--no-write-bitmap-index')
                require(not fanout.exists(), 'maintenance did not prune')
            elif label == 'exhausted' or (label == 'twice' and observed <= 2):
                fanout.rmdir()
            elif label == 'symlink':
                fanout.rmdir()
                (root/'peer').mkdir()
                fanout.symlink_to(root/'peer', target_is_directory=True)
            elif label == 'replaced-root':
                objects.rename(root/'.git/old-objects')
                objects.mkdir()
            den.stdin.write(b'G')
            den.stdin.flush()
    finally:
        out, err = den.communicate(timeout=60)
    result = (den.returncode, out, err)
    print('OBSERVED', label, 'mkdir', observed, 'exit', den.returncode, err[:200], flush=True)
    if label == 'replaced-root':
        require(not any(objects.iterdir()), 'wrote to replacement')
        objects.rmdir()
        (root/'.git/old-objects').rename(objects)
    if label == 'symlink':
        require(not any((root/'peer').iterdir()), 'followed link')
        fanout.unlink()
    expected = {'gc': 2, 'repack': 2, 'twice': 3, 'exhausted': 3,
                'foreign-lock': 0, 'foreign-temp': 0}.get(label, 1)
    require(observed == expected, 'mkdir count', observed, expected, result)
    if label == 'foreign-lock':
        require(lock.read_bytes() == b'owned elsewhere' and den.returncode == 128 and
                b'index.lock' in err, 'lock', result)
    else:
        require(not lock.exists(), 'left index lock')
    if label == 'foreign-temp':
        require(foreign.read_bytes() == b'owned elsewhere', 'foreign temporary changed')
        foreign.unlink()
    if label in ('symlink', 'replaced-root', 'exhausted', 'foreign-lock'):
        if label != 'foreign-lock':
            require(result == (128, b'', b'fatal: unable to write loose object\n'), 'storage error', result)
        require((root/'.git/index').read_bytes() == old and not (fanout/OID[2:]).exists(), 'published')
    else:
        require(result == (0, b'', b''), result)
        require(zlib.decompress((fanout/OID[2:]).read_bytes()) == b'blob 13\0' + NEW, 'body')
        require(git(a, root, 'rev-parse', ':d0000/f000000').strip().decode() == OID, 'index')
    require((root/'d0000/f000000').read_bytes() == NEW and
            (root/'d0000/f000001').read_bytes() == b'base 000001\n', 'worktree changed')
    require(not list(objects.glob('*/tmp_den_*')), 'temporary leak')
    git(a, root, 'fsck', '--full', '--no-progress')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), required=True)
    p.add_argument('--den', type=Path)
    p.add_argument('--field-git')
    a = p.parse_args()
    if not sys.platform.startswith('linux'):
        print('SKIP fanout-race: requires Linux dynamic interposition')
        return 0
    a.git = a.field_git or os.environ['DEN_GIT']
    a.den = a.den or ROOT/'target'/a.tier/'den'
    (ROOT/'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'target') as folder:
        a.work = Path(folder).resolve()
        a.library = a.work/'hold.so'
        subprocess.run(['cc', '-O2', '-Wall', '-Werror', '-fPIC', '-shared',
                        ROOT/'tools/fanout-hold.c', '-ldl', '-o', a.library], check=True)
        failed = []
        for label in ROWS:
            try:
                exercise(a, label)
            except Exception as e:
                failed.append(label)
                print('FAIL fanout-' + label, repr(e), flush=True)
            else:
                print('PASS fanout-' + label, flush=True)
        print('FANOUT', a.tier, len(ROWS), 'rows', len(failed), 'failed')
        return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
