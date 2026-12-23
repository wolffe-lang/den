#!/usr/bin/env python3
"""Replay the two retirement clocks against the real row, including its integrity checks."""
import contextlib
import io
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace


MODULE = runpy.run_path(str(Path(__file__).with_name('progress-test.py')))
Rows = MODULE['Rows']


def replay(span, worker, parent, changed=False):
    rows = Rows.__new__(Rows)
    rows.args = SimpleNamespace(tier='release')
    calls = []
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        folder = repo / '.git/objects/pack'
        folder.mkdir(parents=True)
        for i in range(24):
            (folder / f'{i}.pack').touch()
        rows.maint = lambda name, shape: repo
        rows.objects = lambda p: b'object\n' * (3071 if changed and calls else 3072)
        rows.g = lambda args, cwd: calls.append(args)

        def timed(argv, cwd, tails):
            calls.append(argv)
            tails.update(worker=worker, parent=parent)
            for old in folder.glob('*.pack'):
                old.unlink()
            (folder / 'new.pack').touch()
            return [(0, 6, 3072, 3072), (span, 7, 3072, 3072)], span + max(worker, parent)

        rows.timed = timed
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            rows.repack_retire_span()
        assert calls == [['repack', '--progress', '-a', '-d', '-n'], ['fsck', '--full', '--no-progress']], calls
        return stream.getvalue().splitlines()


def check():
    # Exact trunk observation, then worker longer, equality, and one nanosecond
    # on each side of 8. Classification must not use a rounded display value.
    for span, worker, parent, over in [(2160000, 17088000, 17481000, 1), (1000000, 9000000, 5000000, 1),
                                       (1000000, 8000000, 7000000, 0), (1000000, 7000000, 8000001, 1),
                                       (1000000, 7000000, 7999999, 0)]:
        lines = replay(span, worker, parent)
        selected = max(worker, parent)
        expected = (f'RETIRE-RATIO tier=release packs=24 objects=3072 readback_ns={span} worker_ns={worker} '
                    f'parent_ns={parent} selected_ns={selected} ratio={selected / span:.9f} reference=8 over_limit={over}')
        assert [line for line in lines if line.startswith('RETIRE-RATIO ')] == [expected], lines
        assert any(line.startswith('RETIRE-TAIL tier=release ') for line in lines), lines
    for args in [(0, 100, 100), (2160000, 17088000, 17481000, True)]:
        try:
            replay(*args)
        except AssertionError as exc:
            assert ('objects after the repack' if len(args) == 4 else 'no measurable interval') in str(exc), exc
        else:
            raise AssertionError(('accepted invalid retirement', args))


if __name__ == '__main__':
    try:
        check()
    except AssertionError as exc:
        print('FAIL progress-retire-reading', exc)
        raise SystemExit(1)
    print('PASS progress-retire-reading')
