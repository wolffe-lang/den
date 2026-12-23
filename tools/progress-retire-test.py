#!/usr/bin/env python3
"""The retirement counter must distinguish the original repeated-read bug from identity checks."""
from pathlib import Path
import runpy


def check():
    tool = Path(__file__).with_name('progress-retire-work.py')
    assert tool.is_file(), 'missing retirement work counter'
    measure = runpy.run_path(str(tool))['check_work']
    pack = Path('/repo with spaces/.git/objects/pack/new.pack')
    pair = ['READ 20', 'MATCH ' + str(pack.with_suffix('.idx')), 'READ 70', 'READ 30', 'MATCH ' + str(pack)]
    stamp = 'STAMP ' + str(pack.with_suffix(''))
    final = [*pair, stamp]
    retired = [stamp, stamp, 'DROP a', stamp, 'DROP b']

    def run(readback, removal, last):
        return measure(readback, removal + last, {'a', 'b'}, str(pack.with_suffix('')), 20, 100)

    # A complete pack scan and extra object reads before each removal.
    repeated = ['READ 100', 'SCAN 100', 'READ 7']
    bad = [stamp, *repeated, stamp, 'DROP a', *repeated, stamp, 'DROP b']
    for removal, full in [(bad, 2), ([stamp, *repeated, *repeated, stamp, 'DROP a', stamp, 'DROP b'], 0)]:
        try:
            run(pair, removal, final)
        except AssertionError as exc:
            assert str(exc) == f'replacement reread scans=2 bytes=214 pack_bytes=100 full_removals={full}', exc
        else:
            raise AssertionError('accepted repeated replacement reads')
    assert run(pair, retired, final) == (120, 2, 120)
    for args in [(pair, retired[1:], final), (pair, retired[:-1], final),
                 (pair, retired[:-1] + ['DROP a'], final), (pair, retired, pair + final),
                 (pair, retired, final[:-1]), (pair, retired + ['READ 1'], final),
                 (pair, retired[:1] + ['READ 1'] + retired[1:], final),
                 (pair, ['STAMP other', *retired[1:]], final), (pair, retired, []),
                 (pair[1:], retired, final), (pair, retired, ['READ 120', *final[1:]]),
                 (pair, retired, ['READ 20', 'MATCH /wrong/new.idx', *final[2:]]),
                 (pair, retired, [*pair, 'STAMP /wrong/new']), (pair, retired, [*final, stamp]),
                 (pair, retired, [stamp, *pair])]:
        try:
            run(*args)
        except AssertionError:
            continue
        else:
            raise AssertionError(('invalid retirement evidence accepted', args))


def metadata():
    counter = runpy.run_path(str(Path(__file__).with_name('progress-retire-work.py')))
    assert 'check_metadata' in counter, 'missing sync and removal counts'
    check_meta = counter['check_metadata']
    writes = ['SYNC file', 'SYNC file', 'SYNC dir']
    removals = ['MODE packs', 'UNLINK a.pack', 'UNLINK a.idx', 'UNLINK a.rev',
                'UNLINK b.pack', 'UNLINK b.idx', 'JOURNAL']
    assert check_meta([writes, [], removals], ['a', 'b'], {'a'}) == (3, 5)
    for wrong in [[writes[1:], [], removals], [writes, ['SYNC dir'], removals],
                  [writes, [], removals + ['SYNC file']], [writes, [], removals[:-1]],
                  [writes, [], removals[:3] + removals[4:]], [writes, [], removals + ['UNLINK b.rev']],
                  [writes, [], ['MODE ordered', *removals[1:]]], [writes, [], removals[::-1]]]:
        try:
            check_meta(wrong, ['a', 'b'], {'a'})
        except AssertionError:
            continue
        raise AssertionError(('accepted wrong sync or removal evidence', wrong))


if __name__ == '__main__':
    try:
        check()
        metadata()
    except AssertionError as exc:
        print('FAIL progress-retire-counter', exc)
        raise SystemExit(1)
    print('PASS progress-retire-counter')
