#!/usr/bin/env python3
"""ci/oracle-image-test.py: the oracle image's own proof (python3 only).

tools/oracle-image restores the image every Linux gate leaf runs in, or
fetches its inputs (tools/oracle-inputs) and builds it from
ci/oracle.Containerfile with no network, within bounds, and holds it to
ci/oracle-packages.lock. These rows drive it against a stand-in engine and
inputs already in place, so nothing is built or fetched:

  recipe     the image's tag is its recipe, and the recipe changes with the
             Containerfile, with a file it copies in, with the inputs lock
             (which stands for the inputs it copies in) and with the builder;
             a copied-in file that is missing is refused by name; inputs not
             yet fetched are not.
  inputs     a build fetches the inputs first and builds with no network; a
             fetch that fails ends the step with exit 75 and no build; a
             restored image fetches nothing.
  stall      a build that stops answering is ended at its per-try bound,
             tried again, and the last try ends in FETCH-FAILURE naming the
             archive and the time the tries took, exit 75, inside the sum of
             the bounds.
  fetch      a package fetch that fails (an HTTP 503) is retried, and named
             when every try fails; a fetch that recovers on the next try
             builds.
  recipe-error  a build that fails for any other reason is not retried and
             exits 1.
  restored   a cached archive holding this recipe's image is used as it is:
             no build.
  stale      a cached archive holding another recipe's image is refused and
             a build runs; a cached image whose packages differ from the lock
             is refused and rebuilt; a built image that differs fails by name;
             a missing lock is a failure, never a pass.
  wiring     the workflow's cache key is the recipe; the image step comes
             before every gate leaf, its timeout covers the sum of the
             bounds (the inputs' fetch budget among them) and sits under the
             job's; the workflow sets no bound of
             its own; tools/in-container builds nothing itself.
"""
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/oracle-image'
FETCHER = ROOT / 'tools/oracle-inputs'
INPUTS_CONTAINERFILE = ('FROM docker.io/library/ubuntu:24.04@sha256:' + '0' * 64 +
                        '\nCOPY inputs/debs/ /pins/debs/\nRUN true\n')
DEB = 'x_1.0-1_amd64.deb'
DEB_BYTES = b'a stand-in package\n'
# A source no row may reach: every fetch here is the cache or refused at once.
NOWHERE = 'http://127.0.0.1:9/'

STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys, time
state = pathlib.Path(os.environ['STUB_STATE'])
images = state / 'images'
images.mkdir(parents=True, exist_ok=True)
args = sys.argv[1:]
with open(state / 'calls', 'a') as f:
    f.write(' '.join(args) + '\n')
def image_file(tag):
    return images / tag.replace('/', '_').replace(':', '@')
if args[:2] == ['image', 'inspect']:
    sys.exit(0 if image_file(args[2]).is_file() else 1)
if args[:2] == ['image', 'rm']:
    image_file(args[-1]).unlink(missing_ok=True)
    sys.exit(0)
if args[0] == 'build':
    tries = state / 'tries'
    n = int(tries.read_text()) if tries.is_file() else 0
    tries.write_text(str(n + 1))
    modes = os.environ['STUB_BUILD'].split(',')
    mode = modes[min(n, len(modes) - 1)]
    tag = args[args.index('-t') + 1]
    if mode == 'stall':
        print('#6 0.52 Get:4 https://snapshot.ubuntu.com/ubuntu/20261201T000000Z noble-security InRelease', flush=True)
        time.sleep(3600)
    if mode == 'fetch503':
        print('#6 11.66 Err:4 https://snapshot.ubuntu.com/ubuntu/20261201T000000Z noble-security InRelease')
        print('#6 11.66   503  Service Unavailable [IP: 185.125.189.36 443]')
        print("#6 11.68 E: Package 'ca-certificates' has no installation candidate")
        sys.exit(1)
    if mode == 'recipe-error':
        print('#6 3.01 E: Unable to locate package nonesuch')
        sys.exit(1)
    packages = pathlib.Path(os.environ['STUB_PACKAGES']).read_text()
    image_file(tag).write_text(json.dumps({'tag': tag, 'packages': packages}))
    print('#6 9.26 Get:1 https://snapshot.ubuntu.com/ubuntu/20261201T000000Z noble InRelease [256 kB]')
    sys.exit(0)
if args[0] == 'save':
    tag = args[-1]
    pathlib.Path(args[args.index('-o') + 1]).write_text(image_file(tag).read_text())
    sys.exit(0)
if args[0] == 'load':
    data = json.loads(pathlib.Path(args[args.index('-i') + 1]).read_text())
    image_file(data['tag']).write_text(json.dumps(data))
    print('Loaded image: ' + data['tag'])
    sys.exit(0)
if args[0] == 'run':
    tag = [a for a in args if a.startswith('localhost/')][0]
    data = json.loads(image_file(tag).read_text())
    print('not-installed gone-package\t')
    for line in data['packages'].splitlines():
        print('installed ' + line)
    sys.exit(0)
sys.exit('stub engine: unknown call ' + ' '.join(args))
'''

LOCKED = 'base-files\t13ubuntu10.3\nca-certificates\t20261130ubuntu0.24.04.1\nlibc6:amd64\t2.39-0ubuntu8.12\n'


class Rig:
    """A scratch root (ci/oracle.Containerfile, the lock, tools/oracle-image) and a stand-in engine."""

    def __init__(self, case, containerfile='FROM docker.io/library/ubuntu:24.04@sha256:' + '0' * 64 + '\nRUN true\n',
                 lock=LOCKED, packages=LOCKED):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='den-oracle-image-test.'))
        case.addCleanup(shutil.rmtree, self.dir, True)
        self.root = self.dir / 'root'
        (self.root / 'ci').mkdir(parents=True)
        (self.root / 'tools').mkdir()
        (self.root / 'ci/oracle.Containerfile').write_text(containerfile)
        if lock is not None:
            (self.root / 'ci/oracle-packages.lock').write_text('# a comment line\n' + lock)
        if TOOL.is_file():
            shutil.copy2(TOOL, self.root / 'tools/oracle-image')
        if FETCHER.is_file():
            shutil.copy2(FETCHER, self.root / 'tools/oracle-inputs')
        uri = NOWHERE + 'ubuntu/20261201T000000Z/pool/main/x/x/' + DEB
        (self.root / 'ci/oracle-inputs.lock').write_text('# a test lock\noracle %s %s %d SHA512:%s\n' % (
            uri, DEB, len(DEB_BYTES), hashlib.sha512(DEB_BYTES).hexdigest()))
        (self.root / 'ci/inputs/debs').mkdir(parents=True)
        (self.root / 'ci/inputs/debs' / DEB).write_bytes(DEB_BYTES)
        self.state = self.dir / 'state'
        self.state.mkdir()
        self.engine = self.dir / 'engine'
        self.engine.write_text(STUB)
        self.engine.chmod(self.engine.stat().st_mode | stat.S_IXUSR)
        (self.dir / 'packages').write_text(packages)
        self.cache = self.dir / 'cache'

    def run(self, *args, build='ok', seconds='2', pauses='0 0', attempts='3', timeout=120):
        env = dict(os.environ, DEN_ENGINE=str(self.engine), DEN_CPUS='0', STUB_STATE=str(self.state),
                   STUB_BUILD=build, STUB_PACKAGES=str(self.dir / 'packages'),
                   DEN_ORACLE_ATTEMPTS=attempts, DEN_ORACLE_ATTEMPT_SECONDS=seconds, DEN_ORACLE_PAUSES=pauses,
                   ORACLE_INPUTS_LIBRARIAN=NOWHERE, ORACLE_INPUTS_ARCHIVE=NOWHERE, ORACLE_INPUTS_PAUSE='0',
                   ORACLE_INPUTS_BUDGET='30', ORACLE_INPUTS_FILE_SECONDS='2')
        started = time.monotonic()
        p = subprocess.run([sys.executable, '-I', str(self.root / 'tools/oracle-image'), '--root', str(self.root)]
                           + list(args), env=env, capture_output=True, text=True, timeout=timeout)
        p.seconds = time.monotonic() - started
        return p

    def build_calls(self):
        calls = self.state / 'calls'
        return [line for line in calls.read_text().splitlines() if line.startswith('build ')] if calls.is_file() else []

    def builds(self):
        calls = self.state / 'calls'
        return sum(1 for line in calls.read_text().splitlines() if line.startswith('build ')) if calls.is_file() else 0

    def tag(self):
        return self.run('--tag').stdout.strip()

    def cached(self, tag, packages=LOCKED):
        self.cache.mkdir(exist_ok=True)
        (self.cache / 'oracle-image.tar').write_text(json.dumps({'tag': tag, 'packages': packages}))


def blocks(text):
    jobs = text.split('\njobs:\n', 1)[1]
    return dict(re.findall(r'^  ([A-Za-z0-9_-]+):\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)', jobs, re.M | re.S))


def steps(body):
    return re.split(r'\n(?=      - )', body)


class OracleImage(unittest.TestCase):
    def test_recipe_is_the_tag_and_covers_the_inputs(self):
        rig = Rig(self)
        first = rig.tag()
        self.assertRegex(first, r'^localhost/den-oracle:[0-9a-f]{16}$', 'recipe-tag')
        recipe = rig.run('--recipe').stdout.strip()
        self.assertEqual(first.rsplit(':', 1)[1], recipe[:16], 'recipe-tag is the recipe')
        (rig.root / 'ci/oracle.Containerfile').write_text('FROM x\nRUN false\n')
        second = rig.tag()
        self.assertNotEqual(first, second, 'recipe-containerfile')
        (rig.root / 'ci/oracle.Containerfile').write_text('FROM x\nCOPY pins/a.deb /pins/\nRUN false\n')
        refused = rig.run('--tag')
        self.assertNotEqual(refused.returncode, 0, 'recipe-copy-missing')
        self.assertIn('pins/a.deb', refused.stdout + refused.stderr, 'recipe-copy-missing names it')
        (rig.root / 'ci/pins').mkdir()
        (rig.root / 'ci/pins/a.deb').write_bytes(b'one')
        third = rig.tag()
        (rig.root / 'ci/pins/a.deb').write_bytes(b'two')
        self.assertNotEqual(third, rig.tag(), 'recipe-copy-bytes')
        before = rig.tag()
        with open(rig.root / 'tools/oracle-image', 'a') as f:
            f.write('\n# a builder change\n')
        self.assertNotEqual(before, rig.tag(), 'recipe-builder')

    def test_recipe_stands_the_inputs_lock_for_the_inputs(self):
        rig = Rig(self, containerfile=INPUTS_CONTAINERFILE)
        shutil.rmtree(rig.root / 'ci/inputs')
        first = rig.run('--tag')
        self.assertEqual(first.returncode, 0, 'recipe-inputs-not-yet-fetched\n' + first.stdout + first.stderr)
        with open(rig.root / 'ci/oracle-inputs.lock', 'a') as f:
            f.write('# another line\n')
        self.assertNotEqual(first.stdout.strip(), rig.tag(), 'recipe-inputs-lock')

    def test_build_fetches_its_inputs_first_with_no_network(self):
        rig = Rig(self, containerfile=INPUTS_CONTAINERFILE)
        p = rig.run()
        self.assertEqual(p.returncode, 0, 'inputs-build\n' + p.stdout[-2000:] + p.stderr[-2000:])
        self.assertIn('FETCH OK', p.stdout, 'inputs-fetched')
        self.assertLess(p.stdout.index('FETCH OK'), p.stdout.index('building'), 'inputs-fetched-before-the-build')
        calls = rig.build_calls()
        self.assertEqual(len(calls), 1, 'inputs-one-build')
        self.assertIn(' --network none ', calls[0] + ' ', 'inputs-build-has-no-network')

    def test_inputs_fetch_failure_ends_before_a_build(self):
        rig = Rig(self, containerfile=INPUTS_CONTAINERFILE)
        (rig.root / 'ci/inputs/debs' / DEB).unlink()
        p = rig.run()
        self.assertEqual(p.returncode, 75, 'inputs-fetch-failure-exit-75\n' + p.stdout[-2000:] + p.stderr[-2000:])
        self.assertIn('FETCH-FAILURE oracle-inputs: ' + DEB, p.stdout, 'inputs-fetch-failure-named')
        self.assertEqual(rig.builds(), 0, 'inputs-fetch-failure-no-build')

    def test_stalled_build_ends_named_within_its_bounds(self):
        rig = Rig(self)
        p = rig.run(build='stall', seconds='2', attempts='3', pauses='1 1')
        self.assertEqual(p.returncode, 75, 'stall-exit-75\n' + p.stdout[-2000:])
        self.assertIn('FETCH-FAILURE snapshot.ubuntu.com', p.stdout, 'stall-named')
        self.assertRegex(p.stdout, r'did not answer: 3 tries in \d+ s, each bounded at 2 s', 'stall-names-the-time')
        self.assertEqual(rig.builds(), 3, 'stall-three-tries')
        self.assertLess(p.seconds, 3 * 2 + 2 + 30, 'stall-within-bounds')

    def test_failed_fetch_is_retried_then_named(self):
        rig = Rig(self)
        p = rig.run(build='fetch503')
        self.assertEqual(p.returncode, 75, 'fetch-exit-75\n' + p.stdout[-2000:])
        self.assertEqual(rig.builds(), 3, 'fetch-three-tries')
        self.assertIn('FETCH-FAILURE snapshot.ubuntu.com', p.stdout, 'fetch-named')
        self.assertIn('503', p.stdout, 'fetch-names-the-answer')
        rig = Rig(self)
        p = rig.run(build='fetch503,ok')
        self.assertEqual(p.returncode, 0, 'fetch-recovers\n' + p.stdout[-2000:])
        self.assertEqual(rig.builds(), 2, 'fetch-recovers-on-try-two')

    def test_other_build_failure_is_not_retried(self):
        rig = Rig(self)
        p = rig.run(build='recipe-error')
        self.assertEqual(p.returncode, 1, 'recipe-error-exit-1\n' + p.stdout[-2000:])
        self.assertEqual(rig.builds(), 1, 'recipe-error-one-try')
        self.assertNotIn('FETCH-FAILURE', p.stdout, 'recipe-error-not-a-fetch')

    def test_restored_image_is_used_without_a_build(self):
        rig = Rig(self, containerfile=INPUTS_CONTAINERFILE)
        rig.cached(rig.tag())
        p = rig.run('--cache', str(rig.cache), build='stall')
        self.assertEqual(p.returncode, 0, 'restored\n' + p.stdout[-2000:])
        self.assertEqual(rig.builds(), 0, 'restored-no-build')
        self.assertNotIn('FETCH OK', p.stdout, 'restored-fetches-nothing')
        self.assertFalse((rig.cache / 'oracle-image.tar').exists(), 'restored-archive-dropped-after-load')

    def test_stale_cache_is_refused(self):
        rig = Rig(self)
        rig.cached('localhost/den-oracle:' + '0' * 16)
        p = rig.run('--cache', str(rig.cache))
        self.assertEqual(p.returncode, 0, 'stale-other-recipe\n' + p.stdout[-2000:])
        self.assertIn('REFUSED the cached archive', p.stdout, 'stale-other-recipe-refused')
        self.assertEqual(rig.builds(), 1, 'stale-other-recipe-builds')
        self.assertTrue((rig.cache / 'oracle-image.tar').is_file(), 'stale-other-recipe-saves-the-new-image')
        rig = Rig(self)
        rig.cached(rig.tag(), packages=LOCKED.replace('8.12', '8.9'))
        p = rig.run('--cache', str(rig.cache))
        self.assertEqual(p.returncode, 0, 'stale-packages\n' + p.stdout[-2000:])
        self.assertIn('REFUSED the cache image', p.stdout, 'stale-packages-refused')
        self.assertEqual(rig.builds(), 1, 'stale-packages-rebuilds')

    def test_lock_holds_a_built_image(self):
        rig = Rig(self, packages=LOCKED.replace('8.12', '8.13'))
        p = rig.run()
        self.assertEqual(p.returncode, 1, 'lock-differs-exit-1\n' + p.stdout[-2000:])
        self.assertIn('FAIL oracle-image-lock', p.stdout, 'lock-differs-named')
        self.assertIn('2.39-0ubuntu8.13', p.stdout, 'lock-differs-shows-the-package')
        rig = Rig(self, lock=None)
        p = rig.run()
        self.assertEqual(p.returncode, 1, 'lock-missing-exit-1\n' + p.stdout[-2000:])
        self.assertIn('oracle-packages.lock is missing', p.stdout, 'lock-missing-named')
        p = rig.run('--write-lock')
        self.assertEqual(p.returncode, 0, 'lock-write\n' + p.stdout[-2000:])
        self.assertEqual(rig.run().returncode, 0, 'lock-written-holds')

    def test_the_repository_lock_is_a_closure(self):
        lock = (ROOT / 'ci/oracle-packages.lock').read_text().splitlines()
        rows = [line for line in lock if line and not line.startswith('#')]
        self.assertEqual(rows, sorted(rows), 'repo-lock-sorted')
        self.assertTrue(all(re.match(r'^[a-z0-9][a-z0-9+.-]*(:[a-z0-9]+)?\t\S+$', r) for r in rows), 'repo-lock-shape')
        for name in ('git', 'clang', 'rustc', 'cargo', 'python3', 'ca-certificates', 'libc6:amd64'):
            self.assertTrue(any(r.split('\t')[0] == name for r in rows), 'repo-lock-names ' + name)

    def test_workflow_wiring(self):
        for name in ('ci.yml', 'release-gate.yml'):
            text = (ROOT / '.github/workflows' / name).read_text()
            self.assertNotIn('DEN_ORACLE_', text, 'wiring-no-bound-overrides ' + name)
            linux = blocks(text)['linux']
            job_minutes = int(re.search(r'^    timeout-minutes: (\d+)$', linux, re.M)[1])
            parts = steps(linux)
            recipe = [i for i, s in enumerate(parts) if 'tools/oracle-image --recipe' in s]
            restore = [i for i, s in enumerate(parts) if 'actions/cache/restore@' in s and 'oracle-recipe' in s]
            image = [i for i, s in enumerate(parts) if re.search(r'run: python3 -I tools/oracle-image --cache', s)]
            gate = [i for i, s in enumerate(parts) if 'tools/in-container tools/gate' in s]
            self.assertTrue(recipe and restore and image and gate, 'wiring-steps ' + name)
            self.assertTrue(recipe[0] < restore[0] < image[0] < gate[0], 'wiring-order ' + name)
            m = re.search(r'^        timeout-minutes: (\d+)$', parts[image[0]], re.M)
            self.assertTrue(m, 'wiring-image-step-bounded ' + name)
            worst = int(re.search(r'worst=(\d+)', subprocess.run(
                [sys.executable, '-I', str(TOOL), '--bounds'], capture_output=True, text=True,
                env={k: v for k, v in os.environ.items()
                     if not k.startswith(('DEN_ORACLE_', 'ORACLE_INPUTS_'))}).stdout)[1])
            bounds = subprocess.run([sys.executable, '-I', str(TOOL), '--bounds'], capture_output=True, text=True,
                                    env={k: v for k, v in os.environ.items()
                                         if not k.startswith(('DEN_ORACLE_', 'ORACLE_INPUTS_'))}).stdout
            self.assertRegex(bounds, r'\bfetch=1800\b', 'wiring-bounds-count-the-fetch ' + name)
            self.assertLess(worst + 300, int(m[1]) * 60, 'wiring-step-covers-the-bounds ' + name)
            self.assertLess(int(m[1]) + 120, job_minutes, 'wiring-step-under-the-job ' + name)
            self.assertIn('${{ steps.oracle-recipe.outputs.key }}', parts[restore[0]], 'wiring-key-is-the-recipe ' + name)

    def test_in_container_builds_nothing_itself(self):
        text = (ROOT / 'tools/in-container').read_text()
        self.assertNotRegex(text, r'"\$engine" build', 'in-container-no-own-build')
        self.assertIn('tools/oracle-image', text, 'in-container-uses-the-builder')


if __name__ == '__main__':
    unittest.main(verbosity=2)
