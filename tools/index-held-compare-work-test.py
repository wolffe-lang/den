#!/usr/bin/env python3
"""Comparing a held index against .git/index streams chunks instead of copying the whole file.

index.kept_or_parsed and index.file_holds used to call repository.read_bytes to
allocate and copy the entire index file byte by byte into a buffer before
comparing it with the held bytes. A separately compiled copy counts
repository.read_bytes calls inside kept_or_parsed and file_holds beside the
pinned Git 2.56.0.

  hcomp-work-pick      zero whole-file read_bytes copies in kept_or_parsed/file_holds on clean pick
  hcomp-work-revert    zero whole-file read_bytes copies in kept_or_parsed/file_holds on clean revert
  hcomp-work-merge     zero whole-file read_bytes copies in kept_or_parsed/file_holds on clean merge
  hcomp-mismatch-size  replaced index with different size falls back to second read with parse
  hcomp-mismatch-same  replaced index with same size falls back to second read with parse
  hcomp-missing        removed index before lock returns empty index cleanly without crashing
  hcomp-state-*        complete state equals Git's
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

    enter('index/storage.lu', 'kept_or_parsed', '    eprint("HCOMP enter")\n    defer eprint("HCOMP exit")\n')
    enter('index/storage.lu', 'file_holds', '    eprint("HCOMP enter")\n    defer eprint("HCOMP exit")\n')
    enter('repository/repository.lu', 'read_bytes', '    eprint("HCOMP read_bytes")\n')
    enter('index/index.lu', 'parse_counted', '    eprint("HCOMP parse")\n')

    pick = src / 'refcmd/pick.lu'
    s = pick.read_text()
    needle = '    var parses = 0\n    var tx = index_start_from('
    assert s.count(needle) == 1
    seam = (
        '    let hcomp = env_get("DEN_HCOMP_TEST") else ""\n'
        '    if hcomp == "replace" { fs_rename("pending", "{ctx.repo.gitdir}/index")? }\n'
        '    if hcomp == "remove" { fs.remove("{ctx.repo.gitdir}/index")? }\n'
    )
    pick.write_text(s.replace(needle, seam + needle, 1))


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
        os.environ['DEN_HCOMP_TEST'] = seam
        got = oracle['capture']([den, *args], repo, index_proof=True)
        os.environ['DEN_HCOMP_TEST'] = ''
        err, depth, held_reads, parses = bytearray(), 0, 0, 0
        for line in bytes.fromhex(got['stderr']).splitlines(keepends=True):
            if line.startswith(b'HCOMP '):
                tag = line[6:].strip().decode()
                if tag == 'enter':
                    depth += 1
                elif tag == 'exit':
                    depth -= 1
                elif tag == 'read_bytes' and depth > 0:
                    held_reads += 1
                elif tag == 'parse':
                    parses += 1
            else:
                err.extend(line)
        got['stderr'] = err.hex()
        return got, held_reads, parses, bytes(err)

    cases = (
        ('pick', ['cherry-pick', 'side']),
        ('revert', ['revert', '--no-edit', 'HEAD']),
        ('merge', ['merge', '--no-ff', '--no-edit', '-m', 'joined', 'side']),
    )
    for name, args in cases:
        expected = oracle['capture']([git, *args], prepare('git-' + name), index_proof=True)
        assert expected['status'] == 0, (name, expected['stderr'])
        got, held_reads, parses, err = act(prepare('den-' + name), args)
        report('hcomp-work-' + name, held_reads == 0, f'held_reads={held_reads}; want 0')
        report(
            'hcomp-state-' + name,
            oracle['equivalent'](expected, got, 'index-stat-proven'),
            f'exit={got["status"]} {err[:160]!r}',
        )

    # Mismatch with different file size (v4 index): must parse from second read.
    repo = prepare('mismatch-size')
    old_raw = (repo / '.git/index').read_bytes()
    run(repo, 'update-index', '--index-version=4')
    v4_raw = (repo / '.git/index').read_bytes()
    assert len(v4_raw) != len(old_raw)
    (repo / 'pending').write_bytes(v4_raw)
    (repo / '.git/index').write_bytes(old_raw)
    got, held_reads, parses, err = act(repo, ['cherry-pick', 'side'], 'replace')
    ok = got['status'] == 0 and held_reads == 1 and parses >= 2 and run(repo, 'show', 'HEAD:d0/a') == b'incoming\n'
    report('hcomp-mismatch-size', ok, f'exit={got["status"]} held_reads={held_reads} parses={parses} {err[:120]!r}')

    # Mismatch with identical file size (flipped stat nanosecond bit, re-checksummed).
    repo = prepare('mismatch-same')
    old_raw = (repo / '.git/index').read_bytes()
    alt = bytearray(old_raw)
    alt[19] ^= 1
    alt[-20:] = hashlib.sha1(alt[:-20]).digest()
    assert len(alt) == len(old_raw) and bytes(alt) != old_raw
    (repo / 'pending').write_bytes(bytes(alt))
    got, held_reads, parses, err = act(repo, ['cherry-pick', 'side'], 'replace')
    ok = got['status'] == 0 and held_reads == 1 and parses >= 2 and run(repo, 'show', 'HEAD:d0/a') == b'incoming\n'
    report('hcomp-mismatch-same', ok, f'exit={got["status"]} held_reads={held_reads} parses={parses} {err[:120]!r}')

    # Missing index at lock: returns empty index without parsing or leaving lock.
    repo = prepare('missing')
    old_head = run(repo, 'rev-parse', 'HEAD')
    got, held_reads, parses, err = act(repo, ['cherry-pick', 'side'], 'remove')
    ok = (
        got['status'] == 128
        and held_reads == 0
        and run(repo, 'rev-parse', 'HEAD') == old_head
        and not (repo / '.git/index.lock').exists()
    )
    report('hcomp-missing', ok, f'exit={got["status"]} held_reads={held_reads} {err[:120]!r}')

    print(f'index-held-compare-work: {count} rows, {len(failed)} failures {failed}; zero skips', flush=True)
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
