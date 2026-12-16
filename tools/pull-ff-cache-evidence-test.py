#!/usr/bin/env python3
"""Require portable, evidence-only artifacts on both normal and failing takes."""
import argparse
import os
from pathlib import Path
import runpy
import stat
import tempfile


def check_upload(root):
    for path in (root, *sorted(root.rglob('*'))):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            need = stat.S_IROTH | stat.S_IXOTH
        elif stat.S_ISREG(mode):
            need = stat.S_IROTH
        else:
            raise AssertionError(f'unexpected artifact type: {path}')
        assert mode & need == need, f'uploader cannot read {stat.S_IMODE(mode):04o} {path}'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check-upload', type=Path)
    args = parser.parse_args()
    if args.check_upload:
        check_upload(args.check_upload)
        print('PASS pull-ff-cache-upload-readability')
        return
    source = Path(__file__).resolve().with_name('pull-ff-cache-oracle-test.py')
    record_take = runpy.run_path(str(source))['record_take']
    scratch = source.parents[1]/'target/tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='cache-evidence-test-', dir=scratch) as temp:
        for fails in (False, True):
            target = Path(temp)/('failure' if fails else 'success')
            private = []

            def take(root):
                private.append(root)
                assert stat.S_IMODE(root.stat().st_mode) == 0o700
                assert root.is_relative_to(target/'tmp')
                d = root/'clean'
                (d/'work/.git').mkdir(parents=True)
                (d/'work/.git/config').write_text('private fixture')
                (root/'gitconfig').write_text('private environment')
                (d/'before.index').write_bytes(b'index witness')
                if fails:
                    (d/'stderr').write_text('partial witness\n')
                    raise ValueError('deliberate fixture failure')
                (d/'state.json').write_text('{}\n')
                (root/'summary.json').write_text('{}\n')

            previous_umask = os.umask(0o077)
            try:
                try:
                    record_take(target, None, take)
                except ValueError as error:
                    assert fails and str(error) == 'deliberate fixture failure'
                else:
                    assert not fails
            finally:
                os.umask(previous_umask)
            assert len(private) == 1 and not private[0].exists()
            upload = target/'runs'
            [take_dir] = (upload/'pull-ff-cache-oracle').iterdir()
            check_upload(upload)
            actual = {p.relative_to(take_dir).as_posix() for p in take_dir.rglob('*')}
            want = {'clean', 'clean/before.index'}
            want |= {'failure.txt', 'clean/stderr'} if fails else {'summary.json', 'clean/state.json'}
            assert actual == want, (actual, want)
            assert (take_dir/'clean/before.index').read_bytes() == b'index witness'
            if fails:
                assert 'deliberate fixture failure' in (take_dir/'failure.txt').read_text()
                assert (take_dir/'clean/stderr').read_text() == 'partial witness\n'
            print(f'PASS pull-ff-cache-upload-{target.name}')


if __name__ == '__main__':
    main()
