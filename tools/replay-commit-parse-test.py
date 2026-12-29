#!/usr/bin/env python3
"""Direct replay commits reuse the held index and summary reads no second index.

commit.dispatch used to parse .git/index again through index.begin_matching even
when the bytes matched what pick_replay/revert_replay just wrote, and
summary_diff_policies called worktree.read_index(ctx) to parse the index yet
again. A separately compiled copy counts index.parse_counted calls inside
commit.dispatch beside the pinned Git 2.56.0.

  cparse-work-pick      zero index parses inside commit.dispatch on clean pick
  cparse-work-revert    zero index parses inside commit.dispatch on clean revert
  cparse-work-commit    one index parse inside ordinary commit (summary parses 0)
  cparse-work-attr      ordinary commit with .gitattributes binary driver parses 1
  cparse-late-index     replaced index before commit still parses and commits cleanly
  cparse-state-*        complete state equals Git's
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATHS = ['d0/a', 'd1/b'] + [f'd{i % 8}/s{i % 3}/f{i}' for i in range(46)]


def mark(dst):
    src = shutil.copytree(ROOT / 'src', dst)

    def enter(path, name, extra):
        f = src / path
        s = f.read_text()
        sig = 'fn ' + name + '('
        assert s.count(sig) == 1, (path, name)
        at = s.index(' {\n', s.index(sig)) + 3
        f.write_text(s[:at] + extra + s[at:])

    enter('index/index.lu', 'parse_counted', '    eprint("CPARSE parse")\n')
    enter(
        'commit/command.lu',
        'dispatch',
        '    eprint("CPARSE commit_begin")\n'
        '    if (env_get("DEN_CPARSE_TEST") else "") == "late" {\n'
        '        fs_rename("pending", ".git/index")?\n'
        '    }\n',
    )


def rows(git, den, root):
    oracle = runpy.run_path(str(ROOT / 'tools/oracle.py'))
    failed, count = [], 0
    os.environ['GIT_MERGE_AUTOEDIT'] = 'no'

    def run(repo, *args):
        return subprocess.run([git, *args], cwd=repo, capture_output=True, check=True, timeout=60).stdout

    def report(name, ok, detail):
        nonlocal count
        count += 1
        if not ok:
            failed.append(name)
        print('PASS' if ok else 'FAIL', name, detail, flush=True)

    seed = root / 'seed'
    seed.mkdir()
    run(seed, 'init', '-q', '--template=', '-b', 'main')
    run(seed, 'config', 'maintenance.auto', 'false')
    run(seed, 'config', 'gc.auto', '0')
    run(seed, 'config', 'index.version', '2')
    for path in PATHS:
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(f'{path} original\n')
    run(seed, 'add', '.')
    run(seed, 'commit', '-qm', 'base')
    run(seed, 'checkout', '-qb', 'side')
    (seed / 'd0/a').write_text('incoming\n')
    run(seed, 'commit', '-qam', 'side')
    run(seed, 'checkout', '-q', 'main')
    (seed / 'd1/b').write_text('local\n')
    run(seed, 'commit', '-qam', 'local')

    def prepare(name):
        repo = root / name
        if repo.exists():
            shutil.rmtree(repo)
        shutil.copytree(seed, repo, symlinks=True)
        for path in PATHS:
            os.utime(repo / path, (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'update-index', '--refresh')
        run(repo, 'write-tree')
        assert run(repo, 'status', '--porcelain') == b''
        return repo

    def act(repo, args, seam=''):
        os.environ['DEN_CPARSE_TEST'] = seam
        got = oracle['capture']([den, *args], repo, index_proof=True)
        os.environ['DEN_CPARSE_TEST'] = ''
        err, in_commit, commit_parses = bytearray(), False, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'CPARSE '):
                tag = line[7:].strip().decode()
                if tag == 'commit_begin':
                    in_commit = True
                elif tag == 'parse' and in_commit:
                    commit_parses += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, commit_parses, bytes(err)

    for name, args in (('pick', ['cherry-pick', 'side']), ('revert', ['revert', '--no-edit', 'HEAD'])):
        expected = oracle['capture']([git, *args], prepare('git-' + name), index_proof=True)
        assert expected['status'] == 0, (name, expected['stderr'])
        got, parses, err = act(prepare('den-' + name), args)
        report('cparse-work-' + name, parses == 0, f'commit_parses={parses}; want 0')
        report(
            'cparse-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    seed_attr = root / 'seed-attr'
    shutil.copytree(seed, seed_attr, symlinks=True)
    (seed_attr / '.gitattributes').write_text('*.bin -diff\n')
    (seed_attr / 'd0/data.bin').write_text('first\n')
    run(seed_attr, 'add', '.gitattributes', 'd0/data.bin')
    run(seed_attr, 'commit', '-qm', 'add attr')
    (seed_attr / '.gitattributes').unlink()
    (seed_attr / 'd0/data.bin').write_text('second\n')
    for path in PATHS + ['d0/data.bin']:
        os.utime(seed_attr / path, (1600000000, 1600000000), follow_symlinks=False)
    run(seed_attr, 'add', 'd0/data.bin')

    def prep_ordinary(name, with_attr):
        if with_attr:
            repo = root / name
            if repo.exists():
                shutil.rmtree(repo)
            shutil.copytree(seed_attr, repo, symlinks=True)
            for path in PATHS + ['d0/data.bin']:
                os.utime(repo / path, (1600000000, 1600000000), follow_symlinks=False)
            return repo
        repo = prepare(name)
        (repo / 'd0/a').write_text('staged ordinary change\n')
        os.utime(repo / 'd0/a', (1600000000, 1600000000), follow_symlinks=False)
        run(repo, 'add', 'd0/a')
        return repo

    for label, with_attr in (('commit', False), ('attr', True)):
        args = ['commit', '-m', 'ordinary']
        expected = oracle['capture']([git, *args], prep_ordinary('git-' + label, with_attr), index_proof=True)
        assert expected['status'] == 0, (label, expected['stderr'])
        got, parses, err = act(prep_ordinary('den-' + label, with_attr), args)
        report('cparse-work-' + label, parses == 1, f'commit_parses={parses}; want 1')
        report(
            'cparse-state-' + label,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    other = prepare('other')
    run(other, 'cherry-pick', 'side')
    (other / 'd2/s2/f2').write_bytes(b'staged late\n')
    run(other, 'add', 'd2/s2/f2')
    repo = prepare('late')
    subprocess.run([git, 'hash-object', '-w', '--stdin'], cwd=repo, input=b'staged late\n', capture_output=True, check=True)
    (repo / 'pending').write_bytes((other / '.git/index').read_bytes())
    got, parses, err = act(repo, ['cherry-pick', 'side'], 'late')
    ok = (
        got['status'] == 0
        and parses >= 1
        and run(repo, 'show', 'HEAD:d2/s2/f2') == b'staged late\n'
        and run(repo, 'show', 'HEAD:d0/a') == b'incoming\n'
    )
    report('cparse-late-index', ok, f'exit={got["status"]} commit_parses={parses} {err[:160]!r}')

    print(f'replay-commit-parse: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
    return int(bool(failed) or count != 9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wolf', required=True)
    args = ap.parse_args()
    git = os.environ['DEN_GIT']
    runpy.run_path(str(ROOT / 'tools/work-oracle.py'))['require_git'](git)
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as td:
        temp = Path(td)
        mark(temp / 'src')
        subprocess.run([args.wolf, 'build', '--deny-warnings', temp / 'src/den.lu', '-o', temp / 'den'], check=True)
        return rows(git, temp / 'den', temp)


if __name__ == '__main__':
    raise SystemExit(main())
