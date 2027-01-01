#!/usr/bin/env python3
"""What den spends on receiving one large file, as the pinned Git's client pushes it, at two sizes.

    tools/env python3 -I tools/receive-scan-test.py --tier native|release [--binary DEN]

The bytes arrive in pieces, and after each den looks whether the pack is whole. That must cost what the new bytes
cost. Once it inflated the entry again from its first byte each time, and four times the bytes took twelve times the
work.

  time-*          processor time at 8 and 32 MB
  instructions-*  instructions at 4 and 16 MB, where valgrind is at hand
  many-small      2,000 small files, which were never slow, arrive as Git leaves them
  refuse-*        a pack that is cut short, longer than it says, or wrong at its end leaves nothing behind
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
SEED = hashlib.sha256(b'receive').digest()


def body(mib):
    """Bytes that do not compress, the same each time."""
    return b''.join(hashlib.sha256(SEED + i.to_bytes(4, 'big')).digest() for i in range(mib << 15))


class Rows:
    def __init__(self, den, out):
        self.den, self.git, self.out, self.rows, self.serial = str(den), os.environ['DEN_GIT'], out, [], 0
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        self.meter = out / 'minimal-parent'
        subprocess.run(['cc', '-O2', str(ROOT / 'tools/minimal-parent.c'), '-o', str(self.meter)], check=True)

    def good(self, repo, *args):
        p = subprocess.run(FIXTURE['git_argv'](self.git, *map(str, args)), cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        assert p.returncode == 0, (args, p.stderr[-400:])
        return p.stdout.decode('utf8', 'replace').strip()

    def note(self, name, ok, **detail):
        self.rows.append(dict(name=name, ok=ok, **detail))
        print('PASS' if ok else 'FAIL', name, json.dumps(detail)[:400], flush=True)

    def work(self, files):
        self.serial += 1
        repo = self.out / f'work{self.serial}'
        repo.mkdir()
        self.good(repo, 'init', '-q', '-b', 'main')
        for name, data in files.items():
            (repo / name).write_bytes(data)
        self.good(repo, 'add', '-A')
        self.good(repo, 'commit', '-qm', 'files')
        return repo

    def bare(self):
        self.serial += 1
        path = self.out / f'bare{self.serial}'
        FIXTURE['create_receiver'](self.git, path)
        # den's receiver refuses this key.
        self.good(path, 'config', '--unset', 'receive.autogc')
        return path

    def push(self, repo, prefix=(), server=None):
        """Git pushes main to a new repository; the service's status is Git's."""
        target = self.bare()
        service = self.out / 'service'
        service.write_text(f'#!/bin/sh\nexec {shlex.join([*map(str, prefix), server or self.den, "receive-pack"])} "$@"\n')
        service.chmod(0o755)
        p = subprocess.run(FIXTURE['git_argv'](self.git, 'push', '-q', f'--receive-pack={service}', target.as_uri(), 'refs/heads/main:refs/heads/main'),
                           cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
        return p.returncode, p.stderr.decode('utf8', 'replace'), target

    def arrived(self, repo, target):
        refs = self.good(target, 'for-each-ref', '--format=%(refname) %(objectname)') == f"refs/heads/main {self.good(repo, 'rev-parse', 'main')}"
        return refs and subprocess.run(FIXTURE['git_argv'](self.git, 'fsck', '--full'), cwd=target, capture_output=True).returncode == 0

    def grows(self, name, sizes, most, cost):
        seen, sound = [], True
        for mib in sizes:
            repo = self.work({'f': body(mib)})
            spent, err, target = cost(repo)
            if err:
                self.note(name, False, mib=mib, err=err[-200:])
                return
            seen.append(spent)
            sound &= self.arrived(repo, target)
            shutil.rmtree(target)
            shutil.rmtree(repo)
        self.note(name, sound and seen[1] < most * seen[0], cost=seen, ratio=round(seen[1] / seen[0], 2), most=most, sound=sound)

    def time(self, repo):
        report = self.out / 'report'
        status, err, target = self.push(repo, [self.meter, report])
        return sum(map(float, report.read_text().split()[2:4])), status and (err or 'refused'), target

    def instructions(self, repo):
        log = self.out / 'callgrind'
        status, err, target = self.push(repo, ['valgrind', '--tool=callgrind', '--callgrind-out-file=/dev/null', f'--log-file={log}'])
        return int(re.search(r'Collected : (\d+)', log.read_text())[1]), status and (err or 'refused'), target

    def raw(self, pack, tip):
        """A receive-pack conversation by hand: one new ref and the given bytes for a pack."""
        target = self.bare()
        line = f'{"0" * 40} {tip} refs/heads/main\0report-status object-format=sha1 agent=rows\n'.encode()
        p = subprocess.run([self.den, 'receive-pack', str(target)], input=b'%04x' % (len(line) + 4) + line + b'0000' + pack, capture_output=True, timeout=600)
        left = [x.name for x in (target / 'objects').rglob('*') if x.is_file()]
        return p.returncode, (p.stdout[-300:] + p.stderr[-300:]).decode('latin1'), self.good(target, 'for-each-ref'), left

    def refused(self):
        repo = self.work({'f': body(1)})
        tip = self.good(repo, 'rev-parse', 'main')
        pack = subprocess.run(FIXTURE['git_argv'](self.git, 'pack-objects', '--revs', '--stdout', '-q'), cwd=repo, input=b'main\n', capture_output=True, check=True).stdout
        status, said, refs, _ = self.raw(pack, tip)
        self.note('whole-by-hand', status == 0 and 'unpack ok' in said and tip in refs, status=status, said=said[-120:])
        for name, data, want in (('short', pack[:-30000], 'den: wire: truncated\n'), ('longer', pack + b'x', 'den: wire: invalid\n'),
                                 ('last-byte', pack[:-1] + bytes([pack[-1] ^ 1]), 'unpack Unsupported(pack checksum)\n'),
                                 ('middle', pack[:500000] + bytes([pack[500000] ^ 255]) + pack[500001:], 'den: wire: invalid\n')):
            status, said, refs, left = self.raw(data, tip)
            self.note(f'refuse-{name}', want in said and 'unpack ok' not in said and refs == '' and left == [], status=status, said=said[-160:], refs=refs, left=left)

    def all(self):
        self.grows('time-grows-by-bytes', (8, 32), 7, self.time)
        if shutil.which('valgrind'):
            self.grows('instructions-grow-by-bytes', (4, 16), 5, self.instructions)
        else:
            print('SKIP instructions-grow-by-bytes reason=needs-valgrind')
        repo = self.work({f'f{i}': b'%d\n' % i * 20 for i in range(2000)})
        status, err, target = self.push(repo)
        self.note('many-small', status == 0 and self.arrived(repo, target), status=status, err=err[-200:])
        self.refused()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tier', default='native')
    ap.add_argument('--binary')
    a = ap.parse_args()
    out = ROOT / f'target/receive-scan-{a.tier}'
    rows = Rows(Path(a.binary or ROOT / f'target/{a.tier}/den').resolve(), out)
    rows.all()
    failed = [r['name'] for r in rows.rows if not r['ok']]
    (ROOT / f'target/receive-scan-{a.tier}.json').write_text(json.dumps(rows.rows, indent=2) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    print(f'receive-scan ({a.tier}): {len(rows.rows)} rows, {len(failed)} failures {failed}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
