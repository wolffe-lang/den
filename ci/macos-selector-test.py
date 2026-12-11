#!/usr/bin/env python3
"""Check that the macOS field leg is nightly, not a PR gate."""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
workflow = (ROOT / '.github/workflows/ci.yml').read_text()

def block(name):
    match = re.search(r'^  ' + re.escape(name) + r':\s*\n(.*?)(?=^  [\w-]+:\s*$|\Z)', workflow, re.M | re.S)
    assert match, name
    return match.group(1)

field = block('macos')
tier = block('tier')
checks = {
    'den-field-selector-pr-nightly': "if: ${{ github.event_name != 'pull_request' && contains(fromJSON(needs.plan.outputs.jobs || '[]'), 'macos') }}" in field,
    'den-field-selector-gate-unchanged': '      - plan\n      - plan-test\n      - linux\n' in tier and '      - macos\n' not in tier,
    'den-field-selector-setup-failures-visible': 'name: record field result' in field and 'steps.checkout.outcome' in field and 'steps.git.outcome' in field and 'steps.field.outcome' in field,
    'den-field-selector-nightly-visible': 'needs: tier' in block('nightly-red') and "github.event_name == 'schedule'" in block('nightly-red'),
}
for name, ok in checks.items():
    print(('PASS ' if ok else 'FAIL ') + name)
sys.exit(not all(checks.values()))
