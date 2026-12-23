#!/usr/bin/env python3
"""The retirement counter must distinguish the original repeated-read bug from identity checks."""
from pathlib import Path
import runpy


def check():
    tool = Path(__file__).with_name('progress-retire-work.py')
    assert tool.is_file(), 'missing retirement work counter'
    measure = runpy.run_path(str(tool))['check_work']
    pair = ['READ 20', 'MATCH new.idx', 'READ 70', 'READ 30', 'MATCH new.pack']
    stamp = 'STAMP new'
    retired = [stamp, stamp, 'DROP a', stamp, 'DROP b']

    def run(readback, removal, final):
        return measure(readback, removal + final, {'a', 'b'}, 'new', 20, 100)

    # A complete pack scan and extra object reads before each removal.
    repeated = ['READ 100', 'SCAN 100', 'READ 7']
    bad = [stamp, *repeated, stamp, 'DROP a', *repeated, stamp, 'DROP b']
    try:
        run(pair, bad, pair)
    except AssertionError as exc:
        assert 'scans=2 bytes=214' in str(exc), exc
    else:
        raise AssertionError('accepted one replacement read per old pack')
    assert run(pair, retired, pair) == (120, 2, 120)
    for args in [(pair, retired[1:], pair), (pair, retired[:-1], pair),
                 (pair, retired[:-1] + ['DROP a'], pair), (pair, retired, pair + pair),
                 (pair, retired, pair[:-1]), (pair, retired + ['READ 1'], pair),
                 (pair, retired[:1] + ['READ 1'] + retired[1:], pair),
                 (pair, ['STAMP other', *retired[1:]], pair), (pair, retired, []),
                 (pair[1:], retired, pair), (pair, retired, ['READ 120', *pair[1:]]),
                 (pair, retired, ['READ 20', 'MATCH foreign.idx', *pair[2:]])]:
        try:
            run(*args)
        except AssertionError:
            continue
        else:
            raise AssertionError(('invalid retirement evidence accepted', args))


if __name__ == '__main__':
    try:
        check()
    except AssertionError as exc:
        print('FAIL progress-retire-counter', exc)
        raise SystemExit(1)
    print('PASS progress-retire-counter')
