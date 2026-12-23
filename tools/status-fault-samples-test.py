#!/usr/bin/env python3
"""Prove the warm-status fault gate retains every sample in run order."""
import contextlib
import io
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import Mock


def check():
    module = runpy.run_path(str(Path(__file__).with_name('status-faults-test.py')))
    measure = module['least_faults']
    assert module['RUNS'] == 9, 'expected nine observations per tool'
    for tool, want in [('den', [451, 453, 450, 455, 452, 450, 451, 452, 454]),
                       ('git', [192, 185, 188, 191, 187, 186, 190, 189, 184])]:
        ticks = iter(n for i, value in enumerate(want) for n in (1000*i, 1000*i + value))
        index = Mock()
        child = SimpleNamespace(returncode=0, stdout=b'expected', stderr=b'')
        measure.__globals__['resource'] = SimpleNamespace(
            RUSAGE_CHILDREN=-1, getrusage=lambda _: SimpleNamespace(ru_minflt=next(ticks)))
        measure.__globals__['subprocess'] = SimpleNamespace(DEVNULL=-3, run=Mock(return_value=child))
        result = measure([tool, 'status', '--porcelain'], '.', index, b'warm', {}, (3,) if tool == 'den' else ())
        assert result[:2] == (min(want), (0, b'expected', b'')), 'minimum or process result changed'
        assert index.write_bytes.call_count == 9
        assert len(result) == 3 and result[2] == want, 'sample order or count lost'
        with contextlib.redirect_stdout(io.StringIO()) as capture:
            module['report_counts']('warm', tool, result[2])
        assert capture.getvalue() == 'FAULT-SAMPLES warm ' + tool + '=' + ','.join(map(str, want)) + '\n', \
            'sample line missing, reordered or truncated'


if __name__ == '__main__':
    try:
        check()
    except AssertionError as exc:
        print('FAIL status-fault-samples', exc)
        raise SystemExit(1)
    print('PASS status-fault-samples')
