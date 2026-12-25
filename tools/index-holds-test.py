#!/usr/bin/env python3
"""worktree.index_holds against Git's own listing (den#465).

Before a merge or a switch writes over a file it asks whether the index's entry
there is HEAD's. The index's cache tree names every directory's tree, so the
answer usually needs no object: each directory above the path is built again from
the entries and those names, and hashed. That may only ever answer yes. Whatever
it cannot prove is looked up in HEAD's trees instead, which decides.

  proof-honest   entries as HEAD has them, and paths both lack: yes, no tree read
  proof-hashes   those asked about entries only: hashed exactly the directories above
  proof-id, proof-mode
                 a staged change the cache tree hides, asked about: no
  proof-aside    the same change, asked about paths in other directories only: yes, no tree read
  proof-root     HEAD's tree is not the one the cache tree names: no, unless HEAD has the entry
  proof-order    the cache tree's directories in another order: HEAD's trees are read, yes
  proof-name     the cache tree gives a directory another tree's name: HEAD's trees are read, yes
  proof-odd      HEAD's tree holds a file mode Git no longer writes beside the path:
                 HEAD's trees are read, yes
"""
import argparse, hashlib, os, pathlib, random, runpy, struct, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
entries_end = runpy.run_path(str(ROOT / 'tools/hidden-edit-test.py'))['entries_end']
NAMES = ('a', 'a.b', 'a-b', 'a0', 'ab', 'b', 'B', '~', 'é', 'a b', 'longer')
ROWS = ('honest', 'hashes', 'id', 'mode', 'aside', 'root', 'order', 'name', 'odd')


def read_record(data, at=0):
    """One cache-tree record and those below it: [name, count, id, children], and where the next starts."""
    end = data.index(b'\0', at)
    line = data.index(b'\n', end)
    count, children = map(int, data[end + 1:line].split())
    stop = line + 1 + (20 if count >= 0 else 0)
    node = [data[at:end], count, data[line + 1:stop], []]
    for _ in range(children):
        child, stop = read_record(data, stop)
        node[3].append(child)
    return node, stop


def write_record(node):
    name, count, tree, children = node
    return name + b'\0%d %d\n' % (count, len(children)) + tree + b''.join(map(write_record, children))


def records(node):
    yield node
    for child in node[3]:
        yield from records(child)


def seal(entries, tree):
    body = entries + b'TREE' + struct.pack('>I', len(tree)) + tree
    return body + hashlib.sha1(body).digest()


def above(path):
    return {path[:cut] for cut in range(len(path)) if path[cut:cut + 1] == b'/'} | {b''}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tier', choices=('native', 'release'), default='native')
    tier = parser.parse_args().tier
    git, probe = os.environ['DEN_GIT'], str(ROOT / f'target/{tier}/index-holds-client')
    pick = random.Random(4650)
    total, wrong = dict.fromkeys(ROWS, 0), dict.fromkeys(ROWS, 0)
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as work:
        work = pathlib.Path(work)
        index = work / '.git/index'

        def run(*words, data=None):
            return subprocess.run([git, *words], cwd=work, input=data, capture_output=True, check=True, timeout=60).stdout

        def ask(row, root, asked, judge):
            """Ask about (positions, lacking paths) pairs; judge says whether one answer is right."""
            text = ''.join(f"{','.join(map(str, at)) or '-'} {','.join(p.hex() for p in lacking) or '-'}\n" for at, lacking in asked)
            (work / 'questions').write_text(text)
            got = subprocess.run([probe, root, 'questions'], cwd=work, capture_output=True, timeout=120)
            lines = got.stdout.decode().splitlines()
            assert got.returncode == 0 and len(lines) == len(asked), (row, got.returncode, got.stderr[:300])
            for one, line in zip(asked, lines):
                holds, hashes, reads = (part.split('=')[1] for part in line.split())
                total[row] += 1
                wrong[row] += not judge(one, holds == 'true', int(hashes), int(reads))

        run('init', '-q', '--template=')
        run('config', 'index.version', '2')
        blobs = [run('hash-object', '-w', '--stdin', data=b'%d\n' % n).decode().strip() for n in range(3)]
        for _ in range(40):
            files = {}
            for _ in range(pick.randrange(2, 60)):
                parts = [pick.choice(NAMES) for _ in range(pick.randrange(1, 5))]
                path = '/'.join(parts)
                if any('/'.join(parts[:n]) in files for n in range(1, len(parts))) or any(name.startswith(path + '/') for name in files):
                    continue
                files[path] = (pick.choice(('100644', '100755', '120000')), pick.choice(blobs))

            def build(files):
                """The index of these files with its cache tree, its paths in order, and the tree."""
                run('read-tree', '--empty')
                run('update-index', '--index-info', data=''.join(f'{mode} {blob}\t{path}\n' for path, (mode, blob) in files.items()).encode())
                root = run('write-tree').decode().strip()
                raw = index.read_bytes()
                return raw, run('ls-files', '-z').split(b'\0')[:-1], root

            honest, paths, root = build(files)
            cut = entries_end(honest)
            assert honest[cut:cut + 4] == b'TREE'
            size = struct.unpack('>I', honest[cut + 4:cut + 8])[0]
            tree = honest[cut + 8:cut + 8 + size]

            def some(among, extra=True):
                at = sorted(pick.sample(among, pick.randrange(1, len(among) + 1)))
                lacking = set()
                for _ in range(pick.randrange(0, 4) if extra else 0):
                    path = '/'.join(pick.choice(NAMES) for _ in range(pick.randrange(1, 5))).encode()
                    if path not in paths:
                        lacking.add(path)
                return at, sorted(lacking)

            every = range(len(paths))
            index.write_bytes(honest)
            ask('honest', root, [some(every) for _ in range(10)], lambda one, holds, hashes, reads: holds and reads == 0)
            ask('hashes', root, [some(every, False) for _ in range(10)],
                lambda one, holds, hashes, reads: holds and hashes == len(set().union(*(above(paths[n]) for n in one[0]))))

            # One entry changed under the cache tree of the index before it.
            changed = pick.choice(every)
            name = paths[changed].decode()
            mode, blob = files[name]
            for row, new in (('id', (mode, pick.choice([b for b in blobs if b != blob]))),
                             ('mode', ('100755' if mode != '100755' else '100644', blob))):
                staged, _, other = build(dict(files, **{name: new}))
                index.write_bytes(seal(staged[:entries_end(staged)], tree))
                asked = [(sorted({changed, *some(every)[0]}), some(every)[1]) for _ in range(5)]
                ask(row, root, asked, lambda one, holds, hashes, reads: not holds)
                here = paths[changed].rpartition(b'/')[0]
                clear = [n for n in every if here not in above(paths[n])]
                if clear:
                    ask('aside', root, [some(clear, False) for _ in range(5)], lambda one, holds, hashes, reads: holds and reads == 0)
                # The index before the change, asked about the tree after it.
                index.write_bytes(honest)
                ask('root', other, [some(every, False) for _ in range(5)], lambda one, holds, hashes, reads: holds == (changed not in one[0]))

            node, stop = read_record(tree)
            assert stop == len(tree) and write_record(node) == tree
            wide = [n for n in records(node) if len(n[3]) > 1]
            if wide:
                for n in wide:
                    n[3].reverse()
                index.write_bytes(seal(honest[:cut], write_record(node)))
                deep = [n for n in every if b'/' in paths[n]]
                ask('order', root, [some(every, False), (deep, [])], lambda one, holds, hashes, reads: holds)
            node, _ = read_record(tree)
            below = [n for n in records(node)][1:]
            if below:
                pick.choice(below)[2] = b'\x11' * 20
                index.write_bytes(seal(honest[:cut], write_record(node)))
                ask('name', root, [(list(every), [])], lambda one, holds, hashes, reads: holds and reads > 0)

            # HEAD's root tree with one file in the old mode 100664, beside the others.
            tops = [n for n in every if b'/' not in paths[n] and files[paths[n].decode()][0] == '100644']
            if tops and len(paths) > 1:
                old = pick.choice(tops)
                raw = run('cat-file', 'tree', root)
                find = b'100644 ' + paths[old] + b'\0'
                assert raw.count(find) == 1
                odd = run('hash-object', '-t', 'tree', '-w', '--stdin', '--literally', data=raw.replace(find, b'100664 ' + paths[old] + b'\0')).decode().strip()
                run('read-tree', odd)
                named = index.read_bytes()
                assert bytes.fromhex(odd) in named and run('ls-files', '-z').split(b'\0')[:-1] == paths
                rest = [n for n in every if n != old]
                ask('odd', odd, [some(rest, False) for _ in range(3)], lambda one, holds, hashes, reads: holds and reads > 0)
    assert all(total.values()), total
    failed = ['proof-' + row for row in ROWS if wrong[row]]
    for row in ROWS:
        print('FAIL' if wrong[row] else 'PASS', f'proof-{row}: {total[row] - wrong[row]} of {total[row]}')
    print(f'index-holds: {len(ROWS)} rows, {len(failed)} failures {failed}; zero skips')
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
