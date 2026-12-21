"""Read padded whole objects and OFS deltas with Git and den on the same bytes."""
import argparse
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
CAP = runpy.run_path(str(HERE / 'pack-capacity.py'))
ENTRY = runpy.run_path(str(HERE / 'pack-entry-test.py'))
GIT, GRAPH = CAP['GIT'], CAP['GRAPH']
git, run, check = CAP['git'], CAP['run'], CAP['check']


def fixture(repo):
    GRAPH['init'](repo)
    folder = repo / '.git/objects/pack'
    objects = CAP['blob_graph']([3000, 3001, 3002])
    GRAPH['write_pair'](folder, objects)
    tip = GRAPH['sha'](GRAPH['canonical'](*objects[-1])).hex()
    (repo / '.git/refs/heads/main').write_text(tip + '\n')
    git(repo, 'repack', '-a', '-d', '-n', '-q', '-f')
    idx, = folder.glob('*.idx')
    base = ENTRY['Pack'](idx.with_suffix('.pack').read_bytes(), idx.read_bytes())
    check(any(base.span(i)[0] == 6 for i in base.order), 'Git did not emit an offset delta')
    for p in folder.iterdir():
        p.unlink()
    return base


def test(repo, den, base, width):
    if width == 'size':
        slot = base.order[-1]
        kind, _, start, end = base.span(slot)
        head = ENTRY['entry_header'](kind, (512 << 20) + 1)
        pack, idx = base.rewrite(slot, head + base.pack[start:end])
    else:
        pack, idx = base.padded(width)
    stem = repo / '.git/objects/pack' / ('pack-' + pack[-20:].hex())
    index = stem.with_suffix('.idx')
    payload = stem.with_suffix('.pack')
    payload.write_bytes(pack)
    index.write_bytes(idx)
    try:
        args = ['verify-pack', '-v', str(index)]
        if width == 'size':
            # A size claim, not a large body. Do not ask Git to allocate it.
            rc, _, err = run(den, repo, *args, bounded=CAP['os'].uname().sysname == 'Linux')
            check(rc == 2 and b'limit: a pack object larger than 536870912 bytes' in err, (rc, err))
        elif width >= 10:
            g, d = run(GIT, repo, *args), run(den, repo, *args)
            # The pinned Git 2.56.0 reports width overflow, not the older
            # field Git's generic bad-header message and object name.
            expected = (1, (str(payload) + ': bad\n').encode(),
                        b'fatal: object size too large for this platform\n')
            check(g == expected and d == g, (g, d))
        else:
            for command in [args, ['fsck', '--full']] + [['cat-file', '-p', name] for name in base.names]:
                g, d = run(GIT, repo, *command), run(den, repo, *command)
                check(g[0] == 0 and g == d, (command[0], g[0], g[2][:180], d[0], d[2][:180]))
        check(index.read_bytes() == idx and payload.read_bytes() == pack, 'mutated pack pair')
    finally:
        index.unlink()
        payload.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--den', type=Path, required=True)
    opt = parser.parse_args()
    failed = 0
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d) / 'repo'
        base = fixture(repo)
        for width in (4, 5, 6, 7, 8, 9, 10, 32, 'size'):
            name = 'pack-header-' + str(width)
            try:
                test(repo, opt.den.resolve(), base, width)
            except Exception as exc:
                print('FAIL', name, flush=True)
                print(str(exc)[:600], flush=True)
                failed += 1
            else:
                print('PASS', name, flush=True)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
