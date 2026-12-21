"""The 4,096 modified-path commit must fit within five times Git's peak RSS."""
import json
import os
from pathlib import Path
import runpy
import shutil
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROWS = runpy.run_path(str(ROOT/'tools/summary-paths.py'))
GIT = os.environ['DEN_GIT']


def main():
    output = ROOT/'target/runs/commit-summary-memory.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        parent, report = root/'parent', root/'usage'
        subprocess.run(['cc', '-O2', ROOT/'tools/minimal-parent.c', '-o', parent], check=True)
        subprocess.run([parent, report, shutil.which('true')], check=True)
        floor = report.read_text().split()
        assert floor[0] == '0'
        seed, args = ROWS['fixture'](root, 'modified', 4096)
        arms = [('git', GIT), ('den', ROOT/'target/release/den')]
        readings = {name: [] for name, _ in arms}
        expected = None
        for turn in range(4):
            for name, binary in (arms if turn % 2 == 0 else arms[::-1]):
                work = root/'work'
                shutil.copytree(seed, work)
                p = subprocess.run([parent, report, binary, *args], cwd=work, input=b'',
                                   capture_output=True, check=True, timeout=300)
                rc, rss, user, system, wall = report.read_text().split()
                assert rc == '0', (name, rc, p.stderr[:160])
                result = (p.stdout, p.stderr, ROWS['snapshot'](work))
                if expected is None:
                    expected = result
                assert expected == result, (name, turn, 'command or repository differs')
                readings[name].append([float(user) + float(system), int(rss), float(wall)])
                shutil.rmtree(work)
        med = {name: list(map(statistics.median, zip(*samples[1:]))) for name, samples in readings.items()}
        ratios = [a/b for a, b in zip(med['den'], med['git'])]
        data = dict(floor=floor, raw_with_warmup=readings, median=med, ratios=ratios)
        output.write_text(json.dumps(data)+'\n')
        print('commit -a 4096: CPU / peak KiB / elapsed', med, ratios, flush=True)
        ok = all(r <= 5 for r in ratios)
        print(('PASS' if ok else 'FAIL'), 'commit-summary-memory-4096', flush=True)
        return int(not ok)


if __name__ == '__main__':
    raise SystemExit(main())
