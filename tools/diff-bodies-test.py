#!/usr/bin/env python3
"""A diff over more file bodies than memory should hold at once, against the pinned Git.

    tools/env python3 -I tools/diff-bodies-test.py --tier native|release [--binary DEN]

Twenty files of 8,000,000 bytes change by a line each. Their bodies, 320 MB for
both sides, stopped den at 134,217,728 bytes.

  bodies-*   the output and exit status are Git's, and den's peak resident memory
             stays below 96 MiB: it follows the largest pair, not the sum
  shape-*    renames, copies, type changes and reversed diffs give what they gave
             when every body was held
  before-*   a refusal that a file's attributes cause comes before any output
  damage-*   an object that cannot be read ends the diff with an error, after the
             changes before it, as Git's does
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BELOW = 96 * 1024


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows = str(den), os.environ['DEN_GIT'], out, []
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.parent = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.parent)], check=True)

    def run(self, tool, args, repo):
        report = self.out / 'report'
        p = subprocess.run([str(self.parent), str(report), tool, *map(str, args)], cwd=repo, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=900)
        status, peak = report.read_text().split()[:2]
        return int(status), p.stdout, p.stderr, int(peak)

    def good(self, args, repo):
        status, out, err, _ = self.run(self.git, args, repo)
        assert status == 0, (args, err)
        return out

    def fresh(self, name):
        repo = self.out / name
        repo.mkdir()
        self.good(['init', '-q'], repo)
        return repo

    def commit(self, repo, message):
        self.good(['add', '-A'], repo)
        self.good(['commit', '-qm', message], repo)

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, json.dumps(detail)[:500], flush=True)

    def same(self, name, args, repo, below=None):
        want, got = self.run(self.git, args, repo), self.run(self.den, args, repo)
        ok = want[:2] == got[:2] and (below is None or got[3] < below)
        self.note(name, ok, status=got[0], bytes=len(got[1]), same=want[1] == got[1], git_kib=want[3], den_kib=got[3],
                  err=got[2].decode('utf8', 'replace')[:200])

    def large(self):
        repo = self.fresh('large')
        body = ('x' * 99 + '\n') * 80000
        for i in range(20):
            (repo / f'f{i:02}').write_text(f'{i}\n' + body)
        self.commit(repo, 'one')
        for i in range(20):
            (repo / f'f{i:02}').write_text(f'{i}\n' + body + 'last\n')
        self.same('bodies-worktree', ['diff'], repo, BELOW)
        self.same('bodies-stat', ['diff', '--stat'], repo, BELOW)
        self.same('bodies-exit-code', ['diff', '--quiet'], repo, BELOW)
        self.good(['add', '-A'], repo)
        self.same('bodies-cached', ['diff', '--cached'], repo, BELOW)
        self.good(['commit', '-qm', 'two'], repo)
        self.same('bodies-commits', ['diff', 'HEAD~1', 'HEAD'], repo, BELOW)
        self.same('bodies-reversed', ['diff', '-R', '--numstat', 'HEAD~1', 'HEAD'], repo, BELOW)
        self.same('bodies-log', ['log', '-p', '-1'], repo, BELOW)
        self.same('bodies-show-stat', ['show', '--stat'], repo, BELOW)
        shutil.rmtree(repo)

    def shapes(self):
        repo = self.fresh('shapes')
        text = {name: ''.join(f'{name} {i}\n' for i in range(40)) for name in 'abcdefg'}
        for name, value in text.items():
            (repo / name).write_text(value)
        (repo / 'link').symlink_to('a')
        self.commit(repo, 'one')
        (repo / 'a').rename(repo / 'moved')
        (repo / 'b').rename(repo / 'moved-and-changed')
        with (repo / 'moved-and-changed').open('a') as f:
            f.write('more\n')
        (repo / 'c').unlink()
        (repo / 'c').symlink_to('d')
        (repo / 'link').unlink()
        (repo / 'link').write_text('a file now\n')
        (repo / 'd').write_text(text['d'] + 'tail\n')
        (repo / 'copied').write_text(text['d'])
        (repo / 'e').unlink()
        (repo / 'new').write_text('new\n')
        (repo / 'g').chmod(0o755)
        self.commit(repo, 'two')
        for label, args in [('plain', []), ('stat', ['--stat']), ('stat-patch', ['--stat', '-p']), ('reversed', ['-R']), ('copies', ['-C']),
                            ('no-renames', ['--no-renames']), ('names', ['--name-status']), ('exact', ['-M100%'])]:
            self.same(f'shape-{label}', ['diff', *args, 'HEAD~1', 'HEAD'], repo)
        (repo / 'g').write_text(text['g'] + 'x\n')
        (repo / 'f').unlink()
        self.same('shape-worktree', ['diff'], repo)
        self.same('shape-worktree-names', ['diff', '--name-status'], repo)
        self.same('shape-path', ['diff', '--stat', '--', 'g'], repo)

    def refusals(self):
        repo = self.fresh('refusals')
        for name in 'abc':
            (repo / name).write_text(f'{name}\n')
        self.commit(repo, 'one')
        for name in 'abc':
            (repo / name).write_text(f'{name}\nmore\n')
        self.commit(repo, 'two')
        blob = self.good(['rev-parse', 'HEAD:b'], repo).decode().strip()
        path = repo / '.git/objects' / blob[:2] / blob[2:]
        kept = path.read_bytes()
        path.unlink()
        want, got = self.run(self.git, ['diff', 'HEAD~1', 'HEAD'], repo), self.run(self.den, ['diff', 'HEAD~1', 'HEAD'], repo)
        first = self.good(['diff', 'HEAD~1', 'HEAD', '--', 'a'], repo)
        self.note('damage-missing', got[0] not in (0, 1) and got[1] == first and got[2] != b'' and want[0] != 0, status=got[0],
                  git_status=want[0], bytes=len(got[1]), err=got[2].decode()[:200])
        path.write_bytes(kept)
        (repo / 'c').write_bytes(b'c\r\nmore\r\n')
        (repo / '.gitattributes').write_text('c eol=crlf\n')
        got = self.run(self.den, ['diff', 'HEAD~1', 'HEAD'], repo)
        self.note('before-output', got[0] in (0, 2) and (got[0] == 0 or got[1] == b''), status=got[0], bytes=len(got[1]),
                  err=got[2].decode()[:200])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/diff-bodies-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.shapes()
    rows.refusals()
    rows.large()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/diff-bodies-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'diff-bodies ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
