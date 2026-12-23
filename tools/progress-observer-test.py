#!/usr/bin/env python3
"""Coalesced pipe reads must preserve the worker's own phase boundaries."""
from pathlib import Path
import runpy


HERE = Path(__file__).resolve().parent
MODULE = runpy.run_path(str(HERE / 'progress-test.py'))


def check():
    # A whole set received in the same read: a receiver clock cannot time it.
    events = [b'BEGIN 1000', b'EVENT 1001 7 128 -1', b'EVENT 1002 3 128 128',
              b'EVENT 1003 4 128 128', b'EVENT 1004 6 128 128', b'EVENT 1005 7 128 128', b'END 1011']
    assert 'phase_times' in MODULE, 'repack still derives phase times from rendered lines'
    parse = MODULE['phase_times']
    rows, end = parse([(33.0, e) for e in events], 33.0)
    assert [r[1] for r in rows] == [7, 3, 4, 6, 7]
    assert [r[0] for r in rows] == [1, 2, 3, 4, 5] and end == 11
    assert rows[-1][2:] == (128, 128)
    assert parse([(33.0, e) for e in events], 33.125)[1] >= 125000005
    for wrong in [events[:-2] + events[-1:], events[:4] + events[5:],
                  events[:5] + [b'EVENT 1005 7 127 128', events[-1]],
                  events[:5] + [b'EVENT 1005 7 129 129', events[-1]],
                  events[:5] + [b'EVENT 1003 7 128 128', events[-1]],
                  events[:5] + [b'bad record', events[-1]], events[:-1]]:
        try:
            parse([(33.0, e) for e in wrong], 33.0)
        except AssertionError:
            continue
        raise AssertionError(('accepted incomplete or inconsistent repack events', wrong))


if __name__ == '__main__':
    try:
        check()
    except AssertionError as exc:
        print('FAIL progress-repack-observer', exc)
        raise SystemExit(1)
    print('PASS progress-repack-observer')
