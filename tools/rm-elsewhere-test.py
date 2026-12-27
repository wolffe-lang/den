#!/usr/bin/env python3
"""`rm` of one file while something is wrong elsewhere in the work tree, or with the file itself, beside Git.

  rm-far-*   the trouble is in another directory: an attributes file den does not
             support, a directory or file that may not be read, a fifo, a missing
             or edited file. Git removes the file; so must den, with the same output.
  rm-near-*  the trouble is the file's own: its attributes, its directory, what now
             stands at its path. Where Git keeps the file den must keep it too.

The exit, both outputs, the index entries and whether the file is left must be
Git's. KNOWN lists the rows where den says something else, bound to its words:
it may refuse where Git removes, and never removes where Git refuses. A run by
root gives the commands to an unprivileged user, whom modes can stop."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
NOT_YET = 'den: not yet implemented: '
STALE = 'echo near/a > near/a; '
FAR = {
    'control': ':',
    'filter': "echo '* filter=lfs' > far/.gitattributes",
    'encoding': "echo '* working-tree-encoding=UTF-16' > far/.gitattributes",
    'text': "echo '* ident text eol=crlf' > far/.gitattributes",
    'macro': "printf '[attr]big -text\\n* big\\n' > far/.gitattributes",
    'attributes-link': 'ln -s x far/.gitattributes',
    'attributes-directory': 'mkdir far/.gitattributes',
    'unreadable-directory': 'chmod 000 far',
    'unreadable-file': 'chmod 000 far/x',
    'fifo': 'rm far/x; mkfifo far/x',
    'missing': 'rm far/x',
    'edited': 'echo changed > far/x',
}
NEAR = {
    'filter-stale': STALE + "echo '* filter=lfs' > near/.gitattributes",
    'macro': "printf '[attr]big -text\\n* big\\n' > near/.gitattributes",
    'macro-stale': STALE + "printf '[attr]big -text\\n* big\\n' > near/.gitattributes",
    'attributes-link-stale': STALE + 'ln -s b near/.gitattributes',
    'ident-stale': STALE + "echo '* ident' > near/.gitattributes",
    'text-crlf': "printf 'near/a\\r\\n' > near/a; echo '* text' > near/.gitattributes",
    'unreadable-directory': 'chmod 000 near',
    'directory-link': 'mv near real; ln -s real near',
    'directory-file': 'rm -r near; echo f > near',
    'directory-gone': 'rm -r near',
    'now-directory': 'rm near/a; mkdir near/a; echo k > near/a/keep',
    'now-link': 'rm near/a; ln -s b near/a',
    'now-fifo': 'rm near/a; mkfifo near/a',
    'unreadable': 'chmod 000 near/a',
    'unreadable-stale': STALE + 'chmod 000 near/a',
    'mode': 'chmod 755 near/a',
}
KNOWN = {
    'near-macro-stale': (2, NOT_YET + 'worktree attributes: macro definition\n'),
    'near-attributes-link-stale': (2, NOT_YET + 'worktree attributes: not a regular file\n'),
    'near-ident-stale': (2, NOT_YET + 'worktree attributes: ident at near/a\n'),
    'near-text-crlf': (2, NOT_YET + 'worktree attributes: text at near/a (CR-LF conversion)\n'),
    'near-unreadable-directory': (2, NOT_YET + 'worktree tracked path near/a: Permission denied\n'),
    'near-directory-link': (128, "fatal: cannot remove 'near/a': unsafe parent\n"),
    'near-now-directory': (128, "fatal: cannot remove 'near/a': is a directory\n"),
    'near-now-fifo': (2, NOT_YET + 'worktree file kind 4 at near/a\n'),
    'near-unreadable-stale': (128, 'fatal: denied\n'),
}


def drop():
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


def run(cwd, *argv, check=True):
    p = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                       preexec_fn=drop if os.geteuid() == 0 else None)
    assert not check or p.returncode == 0, (argv, p.stderr[-300:])
    return p


def settle(repo, name):
    """Write name's change time into its index entry, as a refresh would if it could read the file.

    A chmod moves that time, so without this the entry is stale unless both fell in one second."""
    index = repo / '.git/index'
    raw = bytearray(index.read_bytes()[:-20])
    assert raw[:8] == b'DIRC\0\0\0\2' and raw.count(name + b'\0') == 1, 'index'
    at = raw.index(name + b'\0') - 62
    when = os.lstat(repo / os.fsdecode(name)).st_ctime_ns
    raw[at:at + 8] = struct.pack('>II', when // 10**9, when % 10**9)
    index.write_bytes(bytes(raw) + hashlib.sha1(raw).digest())


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--tier', default='native')
    a.add_argument('--den')
    a = a.parse_args()
    git, den = os.environ['DEN_GIT'], str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
    top = ROOT / 'target' / f'rm-elsewhere-{a.tier}'
    if top.exists():
        run(top.parent, 'chmod', '-R', 'u+rwx', str(top), check=False)
        shutil.rmtree(top)
    top.mkdir(parents=True)
    top.chmod(0o755)
    if os.geteuid() == 0:
        os.chown(top, 65534, 65534)
    run(top, git, 'init', '-q', '-b', 'main', 'seed')
    run(top / 'seed', 'sh', '-c', 'mkdir near far; for f in near/a near/b far/x far/y; do echo $f > $f; done; '
        'touch -t 202001010000 near/* far/*')
    run(top / 'seed', git, 'add', '.')
    run(top / 'seed', git, 'commit', '-qm', 'base')
    work, failures = top / 'work', 0
    rows = [('far-' + k, v) for k, v in FAR.items()] + [('near-' + k, v) for k, v in NEAR.items()]
    for name, trouble in rows:
        seen = []
        for program in (git, den):
            run(top, 'cp', '-Rp', 'seed', 'work')
            run(work, git, 'update-index', '-q', '--refresh')
            run(work, 'sh', '-c', trouble)
            if name == 'near-unreadable':
                settle(work, b'near/a')
            p = run(work, program, 'rm', 'near/a', check=False)
            run(work, 'chmod', '-R', 'u+rwx', '.', check=False)
            seen.append(dict(exit=p.returncode, stdout=p.stdout.decode(), stderr=p.stderr.decode(),
                             entries=run(work, git, 'ls-files', '-s').stdout,
                             gone=not os.path.lexists(work / 'near/a'), lock=(work / '.git/index.lock').exists()))
            run(top, 'rm', '-rf', 'work')
        want, got = seen
        differs = [k for k in want if want[k] != got[k]]
        kept = len(got['entries'].splitlines()) == 4
        if name in KNOWN:
            ok = bool(differs) and (got['exit'], got['stderr']) == KNOWN[name] and kept == (got['exit'] != 0) and not got['lock']
        else:
            ok = not differs
        # Whatever else a row says, den never removes a file Git keeps.
        ok = ok and (kept or len(want['entries'].splitlines()) == 3)
        failures += not ok
        print('PASS' if ok else 'FAIL', f'rm-{name}', f"git exit {want['exit']}, den exit {got['exit']}",
              'known' if name in KNOWN else '', f'differs {differs} {got["stderr"][:140]!r}' if not ok else '', flush=True)
    print(f'rm-elsewhere: {len(rows)} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
