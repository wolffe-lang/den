#!/usr/bin/env python3
"""Hold the compiler pin to independently retained release identities."""
import argparse
import copy
import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ROOT / 'notes/pins-0.2.44/identity.json'


def differences(pin, expected):
    return [f'{section}.{key}: have {pin.get(section, {}).get(key)!r}, want {value!r}'
            for section, fields in expected.items() for key, value in fields.items()
            if pin.get(section, {}).get(key) != value]


def proof(identity):
    directory = IDENTITY.parent
    reads = [json.loads((directory / f'release-read-{n}.json').read_text()) for n in (1, 2)]
    wanted = identity['sections']['wolf']
    for release in reads:
        assert release['id'] == identity['release_id']
        assert release['tag_name'] == 'v' + wanted['version']
        assets = {x['name']: x['digest'].removeprefix('sha256:') for x in release['assets']}
        for target in ('aarch64-apple-darwin', 'x86_64-unknown-linux-gnu', 'aarch64-unknown-linux-gnu'):
            assert assets[f'wolf-{wanted["version"]}-{target}.tar.gz'] == wanted[target]
            assert identity['sections']['wolf-newest'][target] == wanted[target]
    tag = json.loads((directory / 'tag-object.json').read_text())
    assert tag['sha'] == identity['tag_oid'] and tag['object']['type'] == 'commit'
    assert tag['object']['sha'] == wanted['rev']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pin', type=Path, default=ROOT / 'wolf-toolchain.toml')
    parser.add_argument('--selftest', action='store_true')
    args = parser.parse_args()
    try:
        identity = json.loads(IDENTITY.read_text())
        proof(identity)
        expected = identity['sections']
        if args.selftest:
            assert not differences(expected, expected)
            tested = 0
            for section, fields in expected.items():
                for key in fields:
                    changed = copy.deepcopy(expected)
                    changed[section][key] = 'wrong'
                    assert len(differences(changed, expected)) == 1
                    changed[section].pop(key)
                    assert len(differences(changed, expected)) == 1
                    tested += 2
            print(f'PASS toolchain-release-identity-selftest {tested} mismatched/missing fields rejected; zero skips')
            return 0
        sections = runpy.run_path(str(ROOT / 'tools/toolchain-pins-test.py'))['sections']
        wrong = differences(sections(args.pin), expected)
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as error:
        print(f'FAIL toolchain-release-identity-proof: {type(error).__name__}: {error}', flush=True)
        return 2
    print(('FAIL ' if wrong else 'PASS ') + 'toolchain-release-identity-0244: ' +
          ('; '.join(wrong) if wrong else 'compiler, bundled std, archives and newest identity agree'), flush=True)
    return int(bool(wrong))


if __name__ == '__main__':
    raise SystemExit(main())
