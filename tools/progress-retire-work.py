#!/usr/bin/env python3
"""Count replacement reads in an untimed repack of the progress fixture.

Run a marked copy, never the binary used for the wall bound. Count actual
pack reader bytes, completed checksum scans and the two files compared by
check_bytes. The successful identity samples are metadata, not payload reads.
"""
import argparse
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def mark(dest):
    src = dest / 'src'
    shutil.copytree(ROOT / 'src', src)

    def edit(file, anchor, replacement):
        path = src / (file + '.lu')
        text = path.read_text()
        assert text.count(anchor) == 1, (file, anchor)
        path.write_text(text.replace(anchor, replacement))

    def after(file, anchor, code):
        edit(file, anchor, anchor + '\n' + code)

    after('pack/read', '    if bytes.len == 0 { return Unsupported("pack truncated") }',
          '    region sample { let n = bytes.len; eprint("WORK READ {n}") }')
    after('pack/read', '    if !same(hash.final1(take state), trailer) { return Unsupported("pack checksum") }',
          '    eprint("WORK SCAN {size}")')
    after('pack/install', '    }\n    if file_size(fd)? != expected.len { return Unsupported("pack writer changed temporary") }',
          '    eprint("WORK MATCH {path}")')
    after('packcmd/housekeeping', '    stamp_words(mut out, "{stem}.pack", "repack retirement replacement changed")?',
          '    eprint("WORK STAMP {stem}")')
    after('packcmd/housekeeping', '        if fs.exists("{stem}.rev") { fs.remove("{stem}.rev")?; fsync.dir(dir, "ordered")? }',
          '        eprint("WORK DROP {old}")')

    # Log successful underlying syncs, not calls to the policy wrapper.
    for kind, call in [('file', 'fs.sync(mut f)?'), ('descriptor', 'fs_sync(fd)?'), ('dir', 'fs.sync_dir(path)?')]:
        anchor = 'if wanted(class) { ' + call + ' }'
        edit('fsync/fsync', anchor, 'if wanted(class) { ' + call + '; eprint("META SYNC ' + kind + '") }')
    file = 'packcmd/housekeeping'
    loop = '    for old in old_names {'
    edit(file, loop, '    let policy = fsync.mode()\n    eprint("META MODE {policy}")\n' + loop)
    for ext in ('pack', 'idx', 'rev'):
        remove = 'fs.remove("{stem}.' + ext + '")?'
        edit(file, remove, remove + '; eprint("META UNLINK {old}.' + ext + '")')
    after(file, '    fs.remove(journal)?', '    eprint("META JOURNAL")')


def check_metadata(stages, drops, sidecars):
    # The two file syncs and directory sync precede Writing completion.
    # Default packs mode must not issue any ordered sync during retirement.
    publication = ['SYNC file', 'SYNC file', 'SYNC dir']
    assert stages[:2] == [publication, []], ('publication or verification syncs', stages[:2])
    expected = ['MODE packs']
    for name in drops:
        expected.extend(['UNLINK ' + name + '.pack', 'UNLINK ' + name + '.idx'])
        if name in sidecars:
            expected.append('UNLINK ' + name + '.rev')
    expected.append('JOURNAL')
    assert stages[2] == expected, ('retirement removals or syncs', stages[2])
    return len(publication), len(expected) - 2


def check_pair(marks, stem, index_size, pack_size):
    # In each pass both files must be read to the end, in order. A final
    # comparison after the last removal is intentional and must not disappear.
    expected = [('MATCH ' + stem + '.idx', index_size), ('MATCH ' + stem + '.pack', pack_size)]
    actual, count = [], 0
    for mark in marks:
        if mark.startswith('READ '):
            amount = int(mark[5:])
            assert amount > 0, mark
            count += amount
        else:
            actual.append((mark, count))
            count = 0
    assert actual == expected and count == 0, ('replacement comparison', actual[:4], count, expected)
    return index_size + pack_size


def check_work(readback, retired, old, stem, index_size, pack_size):
    before = check_pair(readback, stem, index_size, pack_size)
    drops = [i for i, mark in enumerate(retired) if mark.startswith('DROP ')]
    assert len(drops) == len(old) > 0 and {retired[i][5:] for i in drops} == old, ('removals', drops)
    loop = retired[:drops[-1] + 1]
    # packed_selection checks identity once more after check_retained.
    assert retired[-1] == 'STAMP ' + stem, ('missing final replacement identity', retired[-1])
    after = check_pair(retired[drops[-1] + 1:-1], stem, index_size, pack_size)
    stamps = [mark for mark in loop if not mark.startswith(('READ ', 'SCAN '))]
    # One sample before journalling, then another for each old pair.
    expected = ['STAMP ' + stem]
    for i in drops:
        expected.extend(['STAMP ' + stem, retired[i]])
    assert stamps == expected, ('replacement identity', stamps[:6], len(stamps))
    reads = [int(mark[5:]) for mark in loop if mark.startswith('READ ')]
    scans = [int(mark[5:]) for mark in loop if mark.startswith('SCAN ')]
    assert all(n > 0 for n in reads) and all(n == pack_size for n in scans), 'wrong read size'
    if scans or reads:
        # Distinguish a scan on every removal from a burst of scans on just one.
        full = 0
        for previous, drop in zip([-1, *drops], drops):
            work = loop[previous + 1:drop]
            if work.count(f'SCAN {pack_size}') == 1 and sum(int(m[5:]) for m in work if m.startswith('READ ')) >= pack_size:
                full += 1
        raise AssertionError(f'replacement reread scans={len(scans)} bytes={sum(reads)} '
                             f'pack_bytes={pack_size} full_removals={full}')
    return before, len(drops), after


def measure(rows, probe, module):
    repo = rows.maint('retire-work', 'packs')
    directory = repo / '.git/objects/pack'
    old = {p.stem[5:] for p in directory.glob('pack-*.pack')}
    assert len(old) == module['RETIRE_PACKS'], ('fixture', len(old))
    sidecars = {p.stem[5:] for p in directory.glob('pack-*.rev')}
    assert sidecars <= old, 'orphan reverse index in fixture'
    objects = rows.objects(repo)
    refs = rows.g(['show-ref', '--head'], cwd=repo)
    child = subprocess.run([probe, 'repack', '--progress', '-a', '-d', '-n'], cwd=repo, env=rows.env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
    (rows.root / 'work.stderr').write_bytes(child.stderr)
    assert child.returncode == 0 and not child.stdout, (child.returncode, child.stderr[-500:])
    assert rows.objects(repo) == objects and rows.g(['show-ref', '--head'], cwd=repo) == refs, 'changed inventory'
    rows.g(['fsck', '--full', '--no-progress'], cwd=repo)
    packs = list(directory.glob('*.pack'))
    assert len(packs) == 1 and list(directory.glob('*.idx')) == [packs[0].with_suffix('.idx')], packs
    pack = packs[0]
    assert pack.stem[5:] not in old
    sections, events, stages = [], [], [[], [], []]
    for line in child.stderr.splitlines():
        if line.startswith(b'META '):
            stages[len(sections)].append(line[5:].decode())
        elif line.startswith(b'WORK '):
            if sections:
                sections[-1].append(line[5:].decode())
        else:
            events.append((0, line))
            if line.startswith(b'EVENT ') and line.split()[2:3] in ([b'6'], [b'7']) and line.endswith(b' 3072 3072'):
                sections.append([])
    parsed, _ = module['phase_times'](events, 0)
    assert parsed[-1][3] == len(objects.splitlines()) == 3072 and len(sections) == 2
    drops = [m[5:] for m in sections[1] if m.startswith('DROP ')]
    syncs, removals = check_metadata(stages, drops, sidecars)
    print(f'RETIRE-META tier={rows.args.tier} mode=packs publication_syncs={syncs} retirement_syncs=0 '
          f'old_files={removals} reverse_indexes={len(sidecars)} journals=1', flush=True)
    # Both MATCH and STAMP include the repository's full pack directory.
    stem = str(pack.with_suffix(''))
    before, checks, after = check_work(*sections, old, stem, pack.with_suffix('.idx').stat().st_size,
                                       pack.stat().st_size)
    print(f'RETIRE-WORK readback_bytes={before} initial_identity=1 removal_identities={checks} '
          f'scans=0 bytes=0 retained_bytes={after} final_identity=1 tier={rows.args.tier}', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--wolf', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--git', required=True)
    parser.add_argument('--tier', choices=['native', 'release'], required=True)
    args = parser.parse_args()
    print('RETIRE-CHECK tier=' + args.tier, flush=True)
    module = runpy.run_path(str(ROOT / 'tools/progress-test.py'))
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as tmp:
        dest = Path(tmp)
        mark(dest)
        probe = dest / 'counted-repack'
        flags = ['--release'] if args.tier == 'release' else []
        subprocess.run([args.wolf.resolve(), 'build', *flags, '--deny-warnings',
                        'src/repack_progress_test.lu', '-o', probe], cwd=dest, check=True)
        args.den = probe
        measure(module['Rows'](args), probe, module)


if __name__ == '__main__':
    try:
        main()
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print('FAIL maint-repack-retire-work', exc, flush=True)
        raise SystemExit(1)
    print('PASS maint-repack-retire-work', flush=True)
