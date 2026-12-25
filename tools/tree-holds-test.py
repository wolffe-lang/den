#!/usr/bin/env python3
"""worktree.tree_holds against Git's own listing of the same tree (den#465).

It answers whether HEAD's tree holds the entries a merge or a switch is about to
write over, and must read only the directories above those paths. A wrong "yes"
could lose a staged edit; a wrong "no" would only make den read the whole tree,
so no other row would show it. Trees have names that sort differently as files
and as directories (a, a.b, a/, a0), and each question is built from `ls-tree`.

  holds-true     entries as the tree has them, and paths it lacks: yes
  holds-id, -mode, -gone, -there
                 the same with one entry's object or mode changed, one entry the
                 tree lacks, or one path wrongly said to be absent: no
  holds-reads    each "yes" read exactly the directories above its paths
"""
import argparse, os, pathlib, random, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAMES = ('a', 'a.b', 'a-b', 'a0', 'ab', 'b', 'B', '~', 'é', 'a b')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    tier = parser.parse_args().tier
    git, probe = os.environ['DEN_GIT'], str(ROOT / f'target/{tier}/tree-holds-client')
    pick = random.Random(465)
    wrong = dict.fromkeys(('holds-true', 'holds-id', 'holds-mode', 'holds-gone', 'holds-there', 'holds-reads'), 0)
    total = dict(wrong)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as work:
        work = pathlib.Path(work)

        def run(*words, data=None):
            return subprocess.run([git, *words], cwd=work, input=data, capture_output=True, check=True, timeout=60).stdout

        run('init', '-q', '--template=')
        blobs = [run('hash-object', '-w', '--stdin', data=b'%d\n' % n).decode().strip() for n in range(3)]
        for _ in range(60):
            files = {}
            for _ in range(pick.randrange(1, 60)):
                parts = [pick.choice(NAMES) for _ in range(pick.randrange(1, 5))]
                path = '/'.join(parts)
                above = {'/'.join(parts[:n]) for n in range(1, len(parts))}
                if above & files.keys() or any(name.startswith(path + '/') for name in files):
                    continue
                files[path] = (pick.choice(('100644', '100755', '120000')), pick.choice(blobs))
            run('read-tree', '--empty')
            run('update-index', '--index-info', data=''.join(f'{mode} {blob}\t{path}\n' for path, (mode, blob) in files.items()).encode())
            root = run('write-tree').decode().strip()
            listed = {}
            for row in run('ls-tree', '-r', '-z', root).split(b'\0')[:-1]:
                head, path = row.split(b'\t', 1)
                mode, _, blob = head.decode().split()
                listed[path] = (int(mode, 8), blob)
            assert len(listed) == len(files)
            asked, expect = [], []
            for _ in range(20):
                some = {path: listed[path] for path in pick.sample(sorted(listed), pick.randrange(1, len(listed) + 1))}
                for _ in range(pick.randrange(0, 4)):
                    path = '/'.join(pick.choice(NAMES) for _ in range(pick.randrange(1, 5))).encode()
                    if path not in listed:
                        some[path] = (0, '-')
                held = sorted(path for path in some if some[path][0])
                tops = {path[:cut] for path in some for cut in range(len(path)) if path[cut:cut + 1] == b'/'}
                there = {path[:cut] for path in listed for cut in range(len(path)) if path[cut:cut + 1] == b'/'}
                for row in ('holds-true', 'holds-id', 'holds-mode', 'holds-gone', 'holds-there'):
                    now, path = dict(some), pick.choice(held)
                    if row == 'holds-id':
                        now[path] = (now[path][0], pick.choice([blob for blob in blobs if blob != now[path][1]]))
                    elif row == 'holds-mode':
                        now[path] = (0o100755 if now[path][0] != 0o100755 else 0o100644, now[path][1])
                    elif row == 'holds-gone':
                        lacking = path + b'~x'
                        now[lacking] = (0o100644, blobs[0])
                    elif row == 'holds-there':
                        now[path] = (0, '-')
                    asked.append('ask\n' + ''.join(f'{mode} {blob} {path.hex()}\n' for path, (mode, blob) in sorted(now.items())))
                    expect.append((row, 1 + len(tops & there)))
            (work / 'questions').write_text(''.join(asked))
            got = subprocess.run([probe, root, 'questions'], cwd=work, capture_output=True, timeout=120)
            answers = got.stdout.decode().splitlines()
            assert got.returncode == 0 and len(answers) == len(expect), (got.returncode, got.stderr[:300], len(answers))
            for (row, reads), line in zip(expect, answers):
                holds, count = (part.split('=')[1] for part in line.split())
                total[row] += 1
                wrong[row] += holds != ('true' if row == 'holds-true' else 'false')
                if row == 'holds-true':
                    total['holds-reads'] += 1
                    wrong['holds-reads'] += int(count) != reads
    failed = [row for row in wrong if wrong[row]]
    for row in wrong:
        print('FAIL' if wrong[row] else 'PASS', f'{row}: {total[row] - wrong[row]} of {total[row]} as Git lists the tree')
    print(f'tree-holds: {len(wrong)} rows, {len(failed)} failures {failed}; zero skips')
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
