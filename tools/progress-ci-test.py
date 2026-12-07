#!/usr/bin/env python3
"""Progress must be a mandatory portable leaf and a judged native terminal job."""
import json
from pathlib import Path
import re
import runpy
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent

def main():
    workflow = (ROOT / '.github/workflows/ci.yml').read_text()
    gate = (ROOT / 'tools/gate').read_text()
    record = (ROOT / 'tools/gate-record').read_text()
    planner = runpy.run_path(str(ROOT / 'ci/tiers.py'))
    jobs = planner['workflow_jobs']()
    assert 'macos-progress' in jobs, 'no hosted native terminal progress job'
    assert 'macos-progress' not in planner['INFORMATION'], 'terminal rows are information-only'
    block = workflow.split('\n  macos-progress:\n', 1)[1].split('\n  macos:\n', 1)[0]
    assert 'runs-on: macos-latest' in block and 'run: tools/check-progress --native' in block
    assert not re.search(r'^    continue-on-error: true$', block, re.M)
    tier_block = workflow.split('\n  tier:\n', 1)[1].split('\n  nightly-red:\n', 1)[0]
    tier_needs = re.findall(r'^      - ([a-z-]+)$', tier_block, re.M)
    assert 'macos-progress' in tier_needs, 'tier does not judge terminal progress'
    assert 'tools/check-progress' in gate.splitlines(), 'portable gate omits progress'
    assert 'leaf progress tools/check-progress' in record.splitlines(), 'record plan omits progress'
    planned = planner['plan'](SimpleNamespace(event='schedule', action=None, label=None,
        labels=None, jobs=None, paths_from=None, merge=False, head_sha=None, repo=str(ROOT)))
    assert planned['tier'] == 'full' and 'macos-progress' in planned['jobs']
    needs = {'plan': {'result': 'success', 'outputs': {'tier': 'full', 'jobs': json.dumps(planned['jobs'])}}}
    for job in planned['jobs']:
        if job not in planner['INFORMATION']:
            needs[job] = {'result': 'success'}
    assert planner['verdict'](needs) == 0
    needs['macos-progress']['result'] = 'failure'
    assert planner['verdict'](needs) == 1, 'a red terminal job is accepted'
    print('PASS progress-ci-wiring')

if __name__ == '__main__':
    try:
        main()
    except (AssertionError, KeyError, IndexError) as exc:
        print('FAIL progress-ci-wiring', exc)
        raise SystemExit(1)
