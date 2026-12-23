#!/usr/bin/env python3
"""One evaluation of a failing replay, including sequence preflight.

Inject failures only in the compiled test copy. An error is not permission
to read a different input a second time to reconstruct its diagnostic.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAMES = ('pick', 'preflight', 'revert', 'scan', 'precommit')


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)
    for name, file, fn in (('pick', 'pick', 'replay_plan_kept'), ('preflight', 'pick', 'replay_plan_kept'),
                           ('revert', 'revert', 'revert_plan'), ('scan', 'pick', 'replay_scan'),
                           ('precommit', 'pick', 'index_root')):
        p = src / 'refcmd' / (file + '.lu')
        text = p.read_text()
        signature = 'fn ' + fn + '('
        assert text.count(signature) == 1
        start = text.index(' {\n', text.index(signature)) + 3
        fault = 'return io' if name in ('scan', 'precommit') else 'return Unsupported("replay diagnostic {proof}")'
        value = '    let proof = "' + name + '"\n' if name not in ('scan', 'precommit') else ''
        code = (f'    if (env_get("DEN_FAIL_REPLAY") else "") == "{name}" {{\n' + value +
                f'        eprint("ATTEMPT {name}")\n        {fault}\n    }}\n')
        p.write_text(text[:start] + code + text[start:])


def rows(git, den, root):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    seed = root / 'seed'
    seed.mkdir()

    def g(*args):
        return subprocess.run([git, *args], cwd=seed, capture_output=True, check=True, timeout=60).stdout

    g('init', '-q', '--template=', '-b', 'main')
    (seed / 'a').write_text('base\n')
    (seed / 'b').write_text('base\n')
    g('add', '.'); g('commit', '-qm', 'base')
    g('checkout', '-qb', 'side'); (seed / 'a').write_text('side\n'); g('commit', '-qam', 'side')
    g('checkout', '-q', 'main'); (seed / 'b').write_text('ours\n'); g('commit', '-qam', 'local')
    bad = []
    for name in NAMES:
        repo = root / name
        shutil.copytree(seed, repo)
        if name == 'scan':
            (repo / '.gitattributes').write_text('# exercise the full scan\n')
        os.environ['DEN_FAIL_REPLAY'] = name
        args = ['revert', '--no-edit', 'HEAD'] if name == 'revert' else ['cherry-pick', 'side']
        if name == 'preflight':
            args.append('main')
        before = oracle['snapshot'](repo), oracle['worktree_snapshot'](repo)
        q = subprocess.run([den, *args], cwd=repo, capture_output=True, timeout=60)
        attempt = ('ATTEMPT ' + name + '\n').encode()
        count = q.stderr.count(attempt)
        diagnostic = q.stderr.replace(attempt, b'')
        ok = count == 1 and not (repo / '.git/index.lock').exists()
        if name in ('scan', 'precommit'):
            ok &= q.returncode == 128 and diagnostic == b'fatal: io\n'
        else:
            ok &= q.returncode == 2 and diagnostic == f'den: not yet implemented: replay diagnostic {name}\n'.encode()
        if name != 'precommit':
            ok &= before == (oracle['snapshot'](repo), oracle['worktree_snapshot'](repo))
        else:
            ok &= (repo / '.git/CHERRY_PICK_HEAD').exists() and (repo / 'a').read_bytes() == b'side\n'
        if not ok:
            bad.append(name)
        print('PASS' if ok else 'FAIL', 'replay-error-' + name, f'calls={count} exit={q.returncode}', diagnostic, flush=True)
    print(f'replay-error: {len(NAMES)} rows, {len(bad)} failures; zero skips')
    return int(bool(bad))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True)
    args = parser.parse_args()
    git = os.environ['DEN_GIT']
    assert hashlib.sha256(Path(git).read_bytes()).hexdigest() == 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as td:
        temp = Path(td)
        mark(temp / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', temp / 'src/den.lu', '-o', temp / 'den'], check=True)
        return rows(git, temp / 'den', temp)


if __name__ == '__main__':
    raise SystemExit(main())
