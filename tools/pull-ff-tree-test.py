"""Count directory reads in the fast-forward comparison and check both full sides.

Use the layout and last twenty edits of ratio-pull-ff without the long history.
Git supplies both endpoints, the expected summary and the final checkout.
Run through tools/env, like the other merge comparisons.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def run(cwd, *argv, data=None):
    return subprocess.run(argv, cwd=cwd, capture_output=True, input=data, check=True, timeout=180).stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', default='native')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    probe = root / 'target' / args.tier / 'mergetree-client'
    den = probe.with_name('den')
    git = os.environ['DEN_GIT']
    failures = []

    def row(name, ok, details):
        print(('PASS ' if ok else 'FAIL ') + name + ' ' + details, flush=True)
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory(dir=root / 'target') as tmp:
        base = Path(tmp)
        work = base / 'source'
        run(base, git, 'init', '-q', '-b', 'main', work)
        stream = bytearray()
        for c in [0, *range(4980, 5000)]:
            stream.extend(f'commit refs/heads/main\ncommitter Den <den@example.invalid> {1700000000+c} +0000\n'
                          'data 4\nmsg\n'.encode())
            for i in (range(12000) if not c else [(c * 7 + k * 131) % 12000 for k in range(3)]):
                path = f'd{i % 1000:03}/s{(i // 1000) % 4}/f{i:05}.txt'
                body = f'{path} revision {c}\n'
                stream.extend(f'M 100644 inline {path}\ndata {len(body)}\n{body}\n'.encode())
            stream.extend(b'\n')
        run(work, git, 'fast-import', '--quiet', data=stream)
        right = run(work, git, 'rev-parse', 'main').strip()
        left = run(work, git, 'rev-parse', 'main~20').strip()

        def endpoints(left, right, count):
            sides = []
            for rev in (left, right):
                files = {}
                for record in run(work, git, 'ls-tree', '-rzl', rev).split(b'\0')[:-1]:
                    meta, path = record.split(b'\t', 1)
                    mode, _, oid, size = meta.split()
                    files[path] = (int(mode, 8), oid, int(size))
                assert len(files) == count
                sides.append(files)
            expected = bytearray()
            for side, other in (sides, sides[::-1]):
                for path, (mode, oid, size) in side.items():
                    n = size if side[path] != other.get(path) else 0
                    expected.extend(b'%d %s %d %s\0' % (mode, oid, n, path))
                expected.extend(b'\0')
            result = subprocess.run([probe, 'endpoints', left, right], cwd=work, capture_output=True, timeout=180)
            return result, expected

        p, expected = endpoints(left, right, 12000)
        row('pull-ff-tree-reads', p.returncode == 0 and p.stderr == b'reads=5302\n',
            f'exit={p.returncode} {p.stderr[-200:]!r} expected 5001 old plus 301 new')
        # Identical subtrees under adjacent names. Directory order treats
        # the slash as part of the name. A renamed directory must not reuse
        # the old prefix, even when its object id did not change. Keep the
        # raw byte name in the tree only, never on the filesystem.
        blob = run(work, git, 'hash-object', '-w', '--stdin', data=b'contents').strip()
        subtree = run(work, git, 'mktree', data=b'100755 blob ' + blob + b'\tx\n').strip()

        def root_with(name):
            records = [b'040000 tree ' + subtree + b'\t' + path + b'\0'
                       for path in [b'a', b'a.b', b'ab', b'\xff', name]]
            return run(work, git, 'mktree', '-z', data=b''.join(records)).strip()

        raw, raw_expected = endpoints(root_with(b'old'), root_with(b'new'), 5)
        row('pull-ff-endpoints', p.returncode == raw.returncode == 0 and p.stdout == expected
            and raw.stdout == raw_expected,
            f'{len(p.stdout)}/{len(expected)} bytes: modes, ids, body lengths and raw paths; '
            f'prefixes={raw.stdout == raw_expected}')
        run(work, git, 'reset', '--hard', '-q', left)
        seed = base / 'seed'
        run(base, git, 'clone', '-q', work.as_uri(), seed)
        run(work, git, 'reset', '--hard', '-q', right)
        for exe in (git, den):
            checkout = base / ('oracle' if exe == git else 'candidate')
            run(base, git, 'clone', '-q', '--no-local', seed, checkout)
            run(checkout, git, 'remote', 'set-url', 'origin', work.as_uri())
            result = subprocess.run([exe, 'pull', '--no-rebase', 'origin', 'main'], cwd=checkout,
                                    capture_output=True, timeout=180)
            state = (result.returncode, result.stdout, result.stderr, run(checkout, git, 'rev-parse', 'HEAD'),
                     run(checkout, git, 'ls-files', '--stage', '-z'),
                     run(checkout, git, 'status', '--porcelain', '-z'))
            if exe == git:
                assert state[0] == 0 and state[3].strip() == right and state[-1] == b''
                oracle = state
            else:
                row('pull-ff-transition', state == oracle,
                    f'exit={state[0]} differences={[i for i in range(len(state)) if state[i] != oracle[i]]}')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
