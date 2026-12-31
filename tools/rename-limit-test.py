#!/usr/bin/env python3
"""The rename limit is Git's own rule, and no other count stops a search for renames.

    tools/env python3 -I tools/rename-limit-test.py --tier native|release [--binary DEN]

Git compares the files left without a counterpart while their pairs do not exceed
the square of diff.renameLimit (1,000 unless configured). Past it only equal ids
and base names that one file on each side has are paired, and diff, show and log
say so on standard error; status and commit say nothing. Every row holds den's
exit status, output, messages and, for a commit, its tree to Git's.

  small-*   limits of 1 to 5 over a few files: which files count, what still pairs
  option-*  -l, diff.renameLimit, status.renameLimit and values Git refuses
  scale-*   1,000 and 1,001 files a side, 500 against 2,001, and 2,500 files moved
            to another directory with a line added
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def text(i, more=''):
    return ''.join(f'{i} {k}\n' for k in range(9)) + more


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows, self.count = str(den), os.environ['DEN_GIT'], out, [], 0
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)

    def run(self, tool, args, repo):
        p = subprocess.run([tool, *args], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        return p.returncode, p.stdout, p.stderr

    def good(self, repo, *args):
        status, out, err = self.run(self.git, args, repo)
        assert status == 0, (args, err)
        return out

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, '' if ok else json.dumps(detail)[:700], flush=True)

    def repo(self, old, new):
        """One commit of `old`, and `new` staged over it; a value is a body or ('link', target)."""
        self.count += 1
        repo = self.out / f'r{self.count}'
        repo.mkdir()
        self.good(repo, 'init', '-q')
        self.put(repo, old)
        self.good(repo, 'add', '-A')
        self.good(repo, 'commit', '-qm', 'one')
        for name in old:
            (repo / name).unlink()
        self.put(repo, new)
        self.good(repo, 'add', '-A')
        return repo

    @staticmethod
    def put(repo, files):
        for name, value in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(value, tuple):
                path.symlink_to(value[1])
            else:
                path.write_text(value)

    def same(self, name, repo, args, messages=True):
        want, got = self.run(self.git, args, repo), self.run(self.den, args, repo)
        ok = want[:2] == got[:2] and (not messages or want[2] == got[2])
        self.note(name, ok, git=[want[0], want[1][:200].decode(), want[2].decode()], den=[got[0], got[1][:200].decode(), got[2].decode()])

    def commit(self, name, repo):
        seen = []
        for tool in (self.git, self.den):
            copy = self.out / 'copy'
            shutil.rmtree(copy, ignore_errors=True)
            shutil.copytree(repo, copy, symlinks=True)
            status, out, err = self.run(tool, ['commit', '-m', 'two'], copy)
            seen.append((status, out, err, self.good(copy, 'rev-parse', 'HEAD^{tree}')))
        self.note(name, seen[0] == seen[1], git=[seen[0][0], seen[0][1][:200].decode(), seen[0][2].decode()],
                  den=[seen[1][0], seen[1][1][:200].decode(), seen[1][2].decode()])

    def small(self):
        four = self.repo({f'old/f{i}': text(i) for i in range(4)}, {f'new/g{i}': text(i, 'x\n') for i in range(4)})
        named = self.repo({f'old/f{i}': text(i) for i in range(5)},
                          {f'new/{"f" if i < 3 else "h"}{i}': text(i, 'x\n') for i in range(5)})
        exact = self.repo({f'old/f{i}': text(i) for i in range(6)},
                          {f'new/g{i}': text(i, '' if i < 3 else 'x\n') for i in range(6)})
        uneven = self.repo({f'old/f{i}': text(i) for i in range(2)}, {f'new/g{i}': text(i, 'x\n') for i in range(8)})
        linked = self.repo({**{f'old/f{i}': text(i) for i in range(3)}, 'old/l0': ('link', 'a'), 'old/l1': ('link', 'b')},
                           {f'new/g{i}': text(i, 'x\n') for i in range(3)})
        copied = self.repo({'keep': 'k\n' * 9, 'other': 'o\n'}, {'keep': 'k\n' * 10, 'other': 'o\n', **{f'c{i}': 'k\n' * 9 + f'{i}\n' for i in range(3)}})
        for label, repo, limits in (('four', four, (3, 4, 5, 0, -1)), ('named', named, (1, 2)), ('exact', exact, (2, 3)),
                                    ('uneven', uneven, (3, 4)), ('linked', linked, (3, 4))):
            for limit in limits:
                self.good(repo, 'config', 'diff.renameLimit', str(limit))
                self.same(f'small-{label}-{limit}-diff', repo, ['diff', '--cached', '--name-status'])
                self.same(f'small-{label}-{limit}-status', repo, ['status', '--short'])
        # A shared base name pairs by itself only when enough of the file is the same.
        for alike in (66, 72, 74, 75, 76, 80):
            def body(name, keep):
                return ''.join(f'{name}{i:03}\n' if i < keep else f'N{i:03}\n' for i in range(100))
            repo = self.repo({f'old/{n}': body(n, 100) for n in 'za'}, {f'new/{n}': body(n, alike) for n in 'za'})
            self.same(f'small-alike-{alike}', repo, ['diff', '--cached', '-l1', '--name-status'])
        self.good(uneven, 'config', 'diff.renameLimit', '3')
        for label, args in (('stat', ['--stat']), ('patch', ['-p']), ('quiet', ['--quiet']), ('reversed', ['-R', '--name-status'])):
            self.same(f'small-uneven-{label}', uneven, ['diff', '--cached', *args])
        self.same('small-uneven-porcelain-v2', uneven, ['status', '--porcelain=v2'])
        self.commit('small-uneven-commit', uneven)
        for limit in (1, 2):
            self.same(f'small-copies-{limit}', copied, ['diff', '--cached', '-C', f'-l{limit}', '--name-status'])
        self.good(uneven, 'commit', '-qm', 'two')
        self.same('small-show', uneven, ['show', '--stat'])
        self.same('small-log', uneven, ['log', '--oneline', '--stat', '-1'])
        for label, args in (('joined', ['-l9']), ('apart', ['-l', '9']), ('none', ['-l0']), ('unit', ['-l1k']), ('low', ['-l2'])):
            self.same(f'option-{label}', uneven, ['diff', *args, '--name-status', 'HEAD~1', 'HEAD'])
        self.good(four, 'config', 'diff.renameLimit', '2')
        self.good(four, 'config', 'status.renameLimit', '9')
        self.same('option-status-own', four, ['status', '--short'])
        self.good(four, 'config', 'diff.renameLimit', 'x')
        status, out, err = self.run(self.den, ['diff', '--cached'], four)
        self.note('option-refused', status == 128 and out == b'' and b"bad numeric config value 'x' for 'diff.renamelimit'" in err,
                  status=status, err=err.decode())

    def scale(self):
        for old, new in ((1000, 1000), (1001, 1001), (500, 2001)):
            repo = self.repo({f'old/f{i}': text(i) for i in range(old)}, {f'new/g{i}': text(i, 'x\n') for i in range(new)})
            self.same(f'scale-{old}-{new}-diff', repo, ['diff', '--cached', '--name-status'])
            self.same(f'scale-{old}-{new}-status', repo, ['status', '--short'])
            self.commit(f'scale-{old}-{new}-commit', repo)
            shutil.rmtree(repo)
        repo = self.repo({f'old/f{i}': text(i) for i in range(2500)}, {f'new/f{i}': text(i, 'x\n') for i in range(2500)})
        self.same('scale-moved-diff', repo, ['diff', '--cached', '--stat'])
        self.same('scale-moved-status', repo, ['status'])
        self.commit('scale-moved-commit', repo)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/rename-limit-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.small()
    rows.scale()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/rename-limit-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'rename-limit ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
