#!/usr/bin/env python3
"""Repositories in which Git keeps a multi-pack-index or a bitmap: den reads them, and leaves none behind that names a pack it removed (den#559).

Git writes the files here, never this test. The forms:

  plain, bitmap        multi-pack-index write, and with --bitmap
  layers, layers-bitmap  the same with --incremental, twice: a directory multi-pack-index.d
  pack-bitmap          repack -b: a bitmap beside one pack
  geometric            maintenance run --task=geometric-repack, the task Git's own maintenance runs

  midx-<command>-<form>   one command in copies, beside Git: exit, both outputs, and what the repository holds after
  midx-repack-<form>      den's repack -adn: no pack, index or bitmap of the old ones is left, and Git finds nothing wrong
  midx-cut-<form>-<n>     the same repack, stopped after its record, or after the first pack is gone: what is there then is
                          whole to Git but for the pack's own index, and the next repack ends it
  midx-lost-<n>           a pack whose own index is not there is refused by name, whatever else lists it
  midx-harm-<n>           a damaged file, or one that names a pack that is not there: den fsck does not call it sound,
                          and log still lists the history, also where Git gives up"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
git_argv = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))['git_argv']
MORE = 'echo 9 > f9; "$G" add .; "$G" commit -qm 9; "$G" repack -dq; '
FORMS = {
    'plain': '"$G" multi-pack-index write', 'bitmap': '"$G" multi-pack-index write --bitmap',
    'layers': '"$G" multi-pack-index write --incremental; ' + MORE + '"$G" multi-pack-index write --incremental',
    'layers-bitmap': '"$G" multi-pack-index write --incremental --bitmap; ' + MORE + '"$G" multi-pack-index write --incremental --bitmap',
    'pack-bitmap': '"$G" repack -adbq; ' + MORE, 'geometric': '"$G" maintenance run --task=geometric-repack',
}
MADE = {'plain': 'multi-pack-index', 'bitmap': 'multi-pack-index-*.bitmap', 'layers': 'multi-pack-index.d/*-chain', 'layers-bitmap': 'multi-pack-index.d/*.bitmap',
        'pack-bitmap': 'pack-*.bitmap', 'geometric': 'multi-pack-index'}
COMMANDS = {
    'status': 'status --porcelain', 'log': 'log --format=%H', 'diff': 'diff HEAD~2', 'show': 'show --stat HEAD~', 'cat-file': 'cat-file -p HEAD~2', 'rev-parse': 'rev-parse HEAD~2^{tree}',
    'fsck': 'fsck --full', 'count': 'count-objects -v', 'add': 'add new', 'commit': 'commit -qam x', 'stash': 'stash -q', 'checkout': 'checkout -q HEAD~2', 'reset': 'reset -q --hard HEAD~2',
    'merge': 'merge -q side', 'prune-packed': 'prune-packed', 'clone': 'clone -q . ../beside', 'fetch': 'fetch -q other', 'push': 'push -q bare main',
}
SEED = r'''new() { "$G" init -q -b main "$1"; "$G" -C "$1" config maintenance.auto false; "$G" -C "$1" config gc.auto 0; }
new seed; cd seed
for i in 1 2 3; do echo $i > f$i; echo $i > same; "$G" add .; "$G" commit -qm $i; "$G" repack -dq; done
"$G" branch side; "$G" remote add other ../other; "$G" remote add bare ../bare; cd ..
"$G" clone -q -c maintenance.auto=false seed other; cd other; "$G" checkout -q side; echo s > s; "$G" add s; "$G" commit -qm s'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', default='native')
    p.add_argument('--den')
    p.add_argument('--client')
    a = p.parse_args()
    git = os.environ['DEN_GIT']
    den, client = (str(Path(given or ROOT / 'target' / a.tier / name).resolve()) for given, name in ((a.den, 'den'), (a.client, 'housekeeping-client')))
    top = ROOT / 'target' / f'midx-{a.tier}'
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)
    rows = failed = 0

    def run(cwd, *argv, check=True):
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, G=git, GIT_EDITOR='true'))
        assert not check or r.returncode == 0, (argv, r.stderr[-600:])
        return r

    def report(name, good, detail=''):
        nonlocal rows, failed
        rows, failed = rows + 1, failed + (not good)
        print('PASS' if good else 'FAIL', name, '' if good else detail, flush=True)

    def fresh(form):
        for name in ('work', 'beside', 'bare'):
            if (top / name).exists():
                shutil.rmtree(top / name)
        run(top, 'cp', '-Rp', form, 'work')
        run(top, git, 'init', '-q', '--bare', '-b', 'main', 'bare')
        return top / 'work'

    def holds(work):
        """Refs, index, work tree and the names of all objects, not how they are kept."""
        out = [run(work, git, *words.split(), check=False).stdout for words in (
            'for-each-ref', 'ls-files -s', 'status --porcelain', 'cat-file --batch-all-objects --batch-check', 'rev-parse HEAD')]
        for other, words in (('beside', 'for-each-ref'), ('bare', 'for-each-ref')):
            out.append(run(top / other, git, *words.split(), check=False).stdout if (top / other).exists() else b'')
        return out

    def pack_files(work):
        d = work / '.git/objects/pack'
        return sorted(str(x.relative_to(d)) for x in d.rglob('*') if x.is_file())

    def sound(work):
        said = [run(work, git, *words, check=False) for words in (('fsck', '--full', '--no-dangling'), ('multi-pack-index', 'verify'))]
        return [(r.returncode, r.stdout + r.stderr) for r in said if r.returncode or r.stdout + r.stderr]

    run(top, 'sh', '-ec', SEED)
    for form, script in FORMS.items():
        run(top, 'cp', '-Rp', 'seed', form)
        run(top / form, 'sh', '-ec', script)
        assert list((top / form / '.git/objects/pack').glob(MADE[form])), form
        (top / form / 'same').write_text('edited\n')
        (top / form / 'new').write_text('new\n')
        for name, words in COMMANDS.items():
            seen = []
            for tool in (git, den):
                work = fresh(form)
                if name == 'merge':
                    run(work, git, 'checkout', '-q', '-f', '-b', 'mine', 'side~')
                r = run(work, tool, *words.split(), check=False)
                seen.append((r.returncode, r.stdout, r.stderr, holds(work)))
            report(f'midx-{name}-{form}', seen[0] == seen[1], f'Git {seen[0][:3]} den {seen[1][:3]}, holds the same: {seen[0][3] == seen[1][3]}')

        work = fresh(form)
        run(work, git, 'checkout', '-q', '-f', 'HEAD')
        before, old = holds(work), pack_files(work)
        r = run(work, den, 'repack', '-a', '-d', '-n', '-q', check=False)
        now = pack_files(work)
        # Where all was in one pack already nothing is retired, and what lists that pack may stay, as with Git.
        left = [x for x in now if not x.startswith('pack-') or x.endswith('.bitmap')]
        alone = sum(x.endswith('.pack') for x in old) == 1 and set(old) == set(now)
        report(f'midx-repack-{form}', r.returncode == 0 and holds(work) == before and not sound(work) and sum(x.endswith('.pack') for x in now) == 1 and (alone or not left),
               (r.returncode, r.stderr, now, sound(work)))
        if form == 'geometric':
            continue
        for seam in ('after-retirement-record', 'after-pack-removal'):
            work = fresh(form)
            run(work, git, 'checkout', '-q', '-f', 'HEAD')
            before = holds(work)
            cut = run(work, client, str(work / '.git'), 'repack', seam, check=False)
            there = pack_files(work)
            packs = {x[:-5] for x in there if x.endswith('.pack')}
            # Stopped before a pack went, a file that lists the packs may still be there: they are too.
            lists = [x for x in there if not x.startswith('pack-')]
            whole = sound(work) == [] if seam == 'after-retirement-record' else not lists and holds(work) == before
            again = run(work, den, 'repack', '-a', '-d', '-n', '-q', check=False)
            end = pack_files(work)
            report(f'midx-cut-{form}-{seam}', cut.returncode != 0 and len(packs) > 1 and whole and again.returncode == 0 and holds(work) == before and not sound(work)
                   and sum(x.endswith('.pack') for x in end) == 1 and not [x for x in end if not x.startswith('pack-') or x.endswith('.bitmap')],
                   (cut.returncode, there, whole, again.returncode, again.stderr, end, sound(work)))

    for form in ('plain', 'layers'):
        work = fresh(form)
        first = run(work, git, 'rev-list', '--max-parents=0', 'HEAD').stdout.decode().strip()
        for idx in (work / '.git/objects/pack').glob('*.idx'):
            with open(idx, 'rb') as listed:
                names = subprocess.run(git_argv(git, 'show-index'), stdin=listed, capture_output=True, check=True, text=True).stdout
            if first in names:
                idx.unlink()
        r = run(work, den, 'cat-file', '-p', first, check=False)
        report(f'midx-lost-{form}', (r.returncode, r.stdout, r.stderr) == (128, b'', f'fatal: cannot read object {first}: pack missing index\n'.encode()), (r.returncode, r.stdout, r.stderr))

    for name, form, pattern, change in (
            ('plain', 'plain', 'multi-pack-index', 'byte'), ('empty', 'plain', 'multi-pack-index', 'empty'), ('bitmap', 'bitmap', 'multi-pack-index-*.bitmap', 'byte'),
            ('layer', 'layers', 'multi-pack-index.d/*.midx', 'byte'), ('chain', 'layers', 'multi-pack-index.d/*-chain', 'layer'), ('pack-bitmap', 'pack-bitmap', 'pack-*.bitmap', 'byte'),
            ('gone', 'plain', 'pack-*.pack', 'gone')):
        work = fresh(form)
        run(work, git, 'checkout', '-q', '-f', 'HEAD')
        history = run(work, git, 'log', '--format=%H').stdout
        f = sorted((work / '.git/objects/pack').glob(pattern))[0]
        f.chmod(0o644)
        data = bytearray(f.read_bytes())
        if change == 'byte':
            data[len(data) // 2] ^= 1
            f.write_bytes(data)
        elif change == 'empty':
            f.write_bytes(b'')
        elif change == 'layer':
            next(f.parent.glob('*.midx')).unlink()
        else:
            # The objects are kept, loose: only the list is wrong now.
            body = f.read_bytes()
            for x in f.parent.glob(f.stem + '.*'):
                x.unlink()
            subprocess.run(git_argv(git, 'unpack-objects', '-q'), input=body, cwd=work, check=True, capture_output=True)
        theirs = run(work, git, 'fsck', '--full', check=False)
        r = run(work, den, 'fsck', '--full', check=False)
        log = run(work, den, 'log', '--format=%H', check=False)
        report(f'midx-harm-{name}', (theirs.returncode != 0 or theirs.stderr != b'') and r.returncode != 0 and (log.returncode, log.stdout) == (0, history),
               f'Git fsck {theirs.returncode} {theirs.stderr[:200]}, den {r.returncode} {r.stderr[:200]}, log {log.returncode} {log.stderr[:200]}')
    print(f'midx {a.tier}: {rows - failed} of {rows} rows')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
