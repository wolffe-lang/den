#!/usr/bin/env python3
"""The three Linux jobs together must still cover the original gate."""
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RECORDER = ROOT / 'tools/gate-record'
SHARED = {'fetch-toolchain', 'fetch-oracle', 'fixture-maintenance', 'corpus'}
MOVED = {'newest-wolf', 'static'}
INTEGRATION = {'progress', 'wire', 'http', 'housekeeping', 'submodule'}
RUNTIME_SHARED = {'fetch-toolchain', 'fetch-oracle', 'fixture-maintenance', 'build', 'evidence-modes'}


def listing(*args):
    proc = subprocess.run([RECORDER, *args, '--list'], cwd=ROOT, check=True, capture_output=True, text=True)
    rows = [line.split('\t', 1) for line in proc.stdout.splitlines()]
    assert len(rows) == len(dict(rows))
    return {name: shlex.split(argv) for name, argv in rows}


class Distribution(unittest.TestCase):
    def test_workflows(self):
        for workflow, command in [('ci.yml', 'tools/gate'), ('release-gate.yml', 'tools/gate-record')]:
            text = (ROOT / '.github/workflows' / workflow).read_text().split('\njobs:\n', 1)[1]
            jobs = dict(re.findall(r'^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)', text, re.M | re.S))
            for job, part in [('linux', 'runtime'), ('integration', 'integration'), ('distribution', 'distribution')]:
                self.assertIn(job, jobs)
                self.assertIn(f'      - {job}\n', jobs['tier'])
                body = jobs[job]
                self.assertIn('    needs: plan\n', body)
                self.assertNotIn('continue-on-error:', body)
                self.assertIn('    timeout-minutes: 240\n', body)
                self.assertIn('      - uses: actions/checkout@v4', body)
                self.assertIn("contains(fromJSON(needs.plan.outputs.jobs || '[]'), '%s')" % job, body)
                self.assertIn('        if: ${{ !cancelled() }}\n        uses: actions/upload-artifact@v4', body)
                self.assertEqual(body.count('DEN_CI_GATE_PART:'), 1)
                self.assertIn(f'DEN_CI_GATE_PART: {part}\n        run: tools/in-container {command}\n', body)
                self.assertIn('tools/oracle-image --cache', body)
                self.assertIn('name: ' + job + '-evidence', body)
            self.assertIn('run: python3 -I ci/local-gate-test.py', jobs['plan'])
            self.assertIn('run: python3 ci/tiers.py verdict', jobs['tier'])
            if workflow == 'release-gate.yml':
                self.assertIn("needs.tier.result == 'success'", jobs['complete'])
            # evidence-modes reads the linux-evidence block for both runtimes.
            def paths(job):
                return jobs[job].split(f'name: {job}-evidence\n          path: |\n')[1].strip()
            self.assertEqual(paths('linux'), paths('integration'))
            self.assertIn('target/runs', paths('integration'))
            self.assertIn('    name: linux x86-64 (integration)\n', jobs['integration'])
            self.assertIn('    name: linux x86-64 (distribution)\n', jobs['distribution'])
            self.assertIn('target/dist/sums.txt', jobs['distribution'])
            self.assertNotIn('target/dist/sums.txt', jobs['linux'])

    def test_exact_leaf_union(self):
        complete = listing()
        runtime = listing('--ci-runtime')
        integration = listing('--ci-integration')
        builds = listing('--ci-distribution')
        self.assertEqual(set(builds), SHARED | MOVED)
        old_runtime = set(complete) - MOVED
        self.assertEqual(set(runtime) | set(integration), old_runtime)
        self.assertEqual(set(runtime) & set(integration), RUNTIME_SHARED)
        self.assertEqual(set(integration), RUNTIME_SHARED | INTEGRATION)
        self.assertEqual(set(runtime), old_runtime - INTEGRATION)
        self.assertEqual(old_runtime & set(builds), SHARED)
        for part in (runtime, integration, builds):
            self.assertEqual(list(part.items()), [(k, v) for k, v in complete.items() if k in part])
        self.assertEqual(builds['newest-wolf'], ['tools/check-newest-wolf'])
        self.assertEqual(builds['static'], ['tools/mkden', 'target/dist'])
        self.assertEqual((ROOT / 'tools/mkden').read_text().splitlines().count('tools/build --static'), 2)
        self.assertIn('--release --no-cache --deny-warnings', (ROOT / 'tools/build').read_text())
        direct = (ROOT / 'tools/gate').read_text()
        check = ' '.join(complete['fixture-maintenance'])
        self.assertEqual(direct.splitlines().count(check), 1)
        self.assertLess(direct.index('export DEN_GIT'), direct.index(check))
        self.assertLess(direct.index(check), direct.index('tools/build --all'))
        for part in (runtime, integration, builds):
            names = list(part)
            self.assertLess(names.index('fetch-oracle'), names.index('fixture-maintenance'))
        for name in MOVED | INTEGRATION:
            self.assertEqual(direct.splitlines().count(' '.join(complete[name])), 1)

    def test_timed_execution_matches_selection(self):
        # Exercise the real dispatch loop without running a compiler or a peer.
        for role in ('--ci-runtime', '--ci-integration', '--ci-distribution'):
            with self.subTest(role), tempfile.TemporaryDirectory() as tmp:
                tools = Path(tmp) / 'tools'
                tools.mkdir()
                shutil.copy2(RECORDER, tools)
                driver = tools / 'fixture'
                driver.write_text('#!/bin/sh\nexit 0\n')
                driver.chmod(0o700)
                proc = subprocess.run([tools / 'gate-record', role], cwd=tmp, capture_output=True,
                                      text=True, env=dict(os.environ, DEN_GATE_LEAF_RUNNER=str(driver)))
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                expected = list(listing(role))
                self.assertEqual(re.findall(r'(?m)^START (.+)$', proc.stdout), expected)
                self.assertEqual(re.findall(r'(?m)^END (\S+) exit=0 secs=\d+$', proc.stdout), expected)

    def test_timed_runtime_failure(self):
        for part, command, name in [('runtime', 'tools/check-merge', 'merge'),
                                    ('integration', 'tools/check-http', 'http')]:
            with self.subTest(part), tempfile.TemporaryDirectory() as tmp:
                tools = Path(tmp) / 'tools'
                tools.mkdir()
                shutil.copy2(RECORDER, tools)
                driver = tools / 'fixture'
                driver.write_text(f'#!/bin/sh\nif [ "$1" = {command} ]; then exit 39; fi\nexit 0\n')
                driver.chmod(0o700)
                role = '--ci-' + part
                proc = subprocess.run([tools / 'gate-record', role], cwd=tmp, capture_output=True,
                                      text=True, env=dict(os.environ, DEN_GATE_LEAF_RUNNER=str(driver)))
                self.assertEqual(proc.returncode, 39, proc.stdout + proc.stderr)
                expected = list(listing(role))
                prefix = expected[:expected.index(name) + 1]
                self.assertEqual(re.findall(r'(?m)^START (.+)$', proc.stdout), prefix)
                self.assertEqual(re.findall(r'(?m)^END (\S+) exit=(\d+) secs=\d+$', proc.stdout),
                                 [(leaf, '39' if leaf == name else '0') for leaf in prefix])

    def test_container_routes(self):
        # Exercise the wrapper's real argv forwarding without a container or network.
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp) / 'tools'
            tools.mkdir()
            shutil.copy2(ROOT / 'tools/in-container', tools)
            (tools / 'oracle-image').write_text('print("test-image")\n')
            engine = tools / 'engine'
            engine.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            engine.chmod(0o700)
            for cmd in ('tools/gate', 'tools/gate-record'):
                for part in ('', 'runtime', 'integration', 'distribution', 'invalid'):
                    env = dict(os.environ, DEN_ENGINE=str(engine), DEN_CI_GATE_PART=part, GITHUB_ACTIONS='true')
                    proc = subprocess.run([tools / 'in-container', cmd], env=env, capture_output=True, text=True)
                    if part == 'invalid':
                        self.assertNotEqual(proc.returncode, 0)
                        continue
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    expected = ['tools/gate-record' if part else cmd]
                    if part:
                        expected.append('--ci-' + part)
                    self.assertEqual(proc.stdout.splitlines()[-len(expected):], expected)

    def test_static_failure_reaches_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / 'fixture'
            driver.write_text('#!/bin/sh\nif [ "$1" = tools/mkden ]; then exit 37; fi\nexit 0\n')
            driver.chmod(0o700)
            # Keep the deliberately failing static log out of real job evidence.
            tools = Path(tmp) / 'tools'
            tools.mkdir()
            shutil.copy2(RECORDER, tools)
            proc = subprocess.run([tools / 'gate-record', '--ci-distribution'], capture_output=True, text=True,
                                  env=dict(os.environ, DEN_GATE_LEAF_RUNNER=str(driver)), cwd=tmp)
            self.assertEqual(proc.returncode, 37, proc.stdout + proc.stderr)
            self.assertRegex(proc.stdout, r'(?m)^END newest-wolf exit=0 secs=\d+$')
            self.assertRegex(proc.stdout, r'(?m)^END static exit=37 secs=\d+$')
            self.assertNotIn('START wire', proc.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
