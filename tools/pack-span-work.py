"""Count actual codec entries on a marked copy; independently check all resulting bytes."""
import argparse
from collections import Counter
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CAP = runpy.run_path(str(ROOT / 'tools/pack-capacity.py'))
run, check, git = CAP['run'], CAP['check'], CAP['git']


def mark(dest, wolf):
    shutil.copytree(ROOT / 'src', dest / 'src')
    for name, anchor, code in (
            ('inflate', '    if size < 0 || start < 0 || base < 0 || base > st.at',
             '    if st.phase == 0 { eprint("WORK inflate") }'),
            ('deflate', '    if t.heads.len != 32768 || t.links.len != 32768', '    eprint("WORK deflate")')):
        source = dest / f'src/zlib/{name}.lu'
        text = source.read_text()
        check(text.count(anchor) == 1, anchor)
        source.write_text(text.replace(anchor, code + '\n' + anchor))
    subprocess.run([wolf, 'build', '--deny-warnings', 'src/den.lu', '-o', 'marked-den'], cwd=dest, check=True)
    return dest / 'marked-den'


def row(root, marked, den, op, damage):
    source = root / 'source'
    n = CAP['prepare'](source, 'many', 257)
    before = CAP['state'](source)
    folder = Path('.git/objects/pack')
    args = ['pack-objects', '-q', '--window=0', '.git/objects/pack/pack']
    data = b''.join(line[:40].upper() + b' optional path\n' for line in reversed(before[1]))
    data += data.splitlines()[0]  # duplicate without newline
    if op == 'repack':
        args, data = ['repack', '-a', '-d', '-n', '-q'], b''
    if damage:
        p = max((source / folder).glob('*.pack'), key=lambda path: path.stat().st_size)
        raw = bytearray(p.read_bytes())
        if damage == 'short':
            del raw[-21:]
        else:
            raw[-1 if damage == 'trailer' else 16] ^= 1
        p.write_bytes(raw)
    def snapshot(repo):
        return {p.name: p.read_bytes() for p in (repo / folder).iterdir()}
    outcomes = []
    for binary in (den, marked):
        repo = root / binary.name
        shutil.copytree(source, repo)
        rc, out, err = run(binary, repo, *args, data=data)
        work = Counter(line for line in err.splitlines() if line.startswith(b'WORK '))
        err = b''.join(line for line in err.splitlines(True) if not line.startswith(b'WORK '))
        if damage:
            check(rc != 0 and not out and err and b'trap' not in err, (rc, out, err))
            check(snapshot(repo) == snapshot(source), 'corruption mutated storage')
        else:
            check((rc, err) == (0, b''), (rc, err))
            if op == 'writer':
                stem = 'pack-' + out.strip().decode()
                for path in (repo / folder).iterdir():
                    if path.stem != stem:
                        path.unlink()
            idx, = (repo / folder).glob('*.idx')
            git(repo, 'verify-pack', idx)
            check(CAP['state'](repo) == before, 'object inventory changed')
        outcomes.append((rc, out, err, snapshot(repo)))
    check(outcomes[0] == outcomes[1], 'marked and ordinary command differ')
    if not damage:
        print('WORK', op, 'objects', n, 'inflates', work[b'WORK inflate'], 'deflates', work[b'WORK deflate'])
        check(work == Counter({b'WORK inflate': n}), 'expected one decode and no recompression per object')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', required=True, type=Path)
    parser.add_argument('--den', type=Path, default=ROOT / 'target/release/den')
    parser.add_argument('--op', choices=['writer', 'repack'], required=True)
    opt = parser.parse_args()
    failed = False
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as base:
        marked = mark(Path(base), opt.wolf.resolve())
        for damage in ('flip', 'trailer', 'short', ''):
            name = opt.op + '-span-' + (damage or 'work')
            try:
                with tempfile.TemporaryDirectory(dir=base) as scratch:
                    row(Path(scratch), marked, opt.den.resolve(), opt.op, damage)
            except Exception as exc:
                print('FAIL', name, flush=True)
                print(str(exc)[:400], flush=True)
                failed = True
            else:
                print('PASS', name, flush=True)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
