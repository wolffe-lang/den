#!/usr/bin/env python3
"""The local date styles of log and show, beside Git, in zones that are not UTC.

`--date=local`, every `-local` style and `log.date` set to one show each date in the zone den's commit already
records: TZ, or /etc/localtime when TZ is unset, with the offset in force at that date.

  local-date-ZONE-STYLE   `log --pretty=fuller --date=STYLE` over commits in winter, in summer, one second either
                          side of both 2024 changes of the US rule, long ago and far ahead
  local-date-VERB-ZONE    the same zone through show, an annotated tag, a user format and log.date
  local-date-edge-ZONE-STYLE  a second either side of 1970 and of 2100 in local time, outside which Git shows the
                          offset as +0000; the last years a date can hold; and a date Git cannot read
  local-date-unset-STYLE  TZ and TZDIR unset
  local-date-refused      a TZ value den does not read as the C library does is refused by name

No row needs the network or the machine's own zone: rules are spelled in TZ, and named zones are the files of
tests/zones. For the unset rows a run by root on Linux, as in the gate, starts both programs inside a small tree
whose /etc/localtime is tests/zones/America/New_York (chroot). Elsewhere they use the machine's own zone, and fail
if that is UTC, because UTC would hide the fault they are for."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ZONES = ROOT / 'tests/zones'
STYLES = ('local', 'default-local', 'iso-local', 'iso-strict-local', 'rfc-local', 'short-local', 'raw-local', 'unix-local')
RULE = 'EST5EDT,M3.2.0,M11.1.0'
NAMED = {'rule': RULE, 'east': 'CET-1CEST,M3.5.0,M10.5.0/3', 'half': 'IST-5:30', 'seconds': 'LMT0:44:30', 'name': 'America/New_York',
         'colon': ':Asia/Kolkata', 'path': ':' + str(ZONES / 'Australia/Lord_Howe'), 'missing': 'Missing/Zone', 'utc': 'UTC', 'empty': ''}
# Seconds and stored zone: winter, summer, both changes of the US rule, 2001 and 2100.
DATES = [(1700000000, '+0000'), (1720000000, '+0530'), (1710053999, '-0500'), (1710054000, '-0800'), (1730613599, '+0000'),
         (1730613600, '+1245'), (1000000000, '-0330'), (4102444800, '+0000')]
EDGES = [0, 3600, 2669, 2670, 17999, 18000, 4102424999, 4102425000, 4102447469, 4102447470, 4102462799, 4102462800, 99999999999,
         67767976233532799, 67767976233550000, 9223372036854775807, 9223372036854775808]
SECONDS = 120


def chrooted(tree):
    def enter():
        os.chroot(tree)
        os.chdir('/repo')
    return enter


class Tools:
    def __init__(self, git, den):
        self.git, self.den, self.tree = git, den, None

    def run(self, program, cwd, words, zone):
        env = {k: v for k, v in os.environ.items() if k not in ('TZ', 'TZDIR')}
        env.update({k: v for k, v in zone.items() if v is not None})
        enter = None
        if self.tree:
            program, enter, cwd = '/bin/' + ('git' if program == self.git else 'den'), chrooted(self.tree), None
            env.update(HOME='/repo', GIT_EXEC_PATH='/bin')
        p = subprocess.run([program, *words], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=SECONDS, preexec_fn=enter)
        return p.returncode, p.stdout, p.stderr


def git(a, repo, *words, data=None):
    p = subprocess.run([a.git, *words], cwd=repo, input=data, capture_output=True, timeout=SECONDS)
    assert p.returncode == 0, (words, p.stderr[-300:])
    return p.stdout


def repository(a, name, dates):
    repo = a.work / name
    repo.mkdir()
    git(a, repo, 'init', '-q', '-b', 'main')
    for key, value in (('gc.auto', '0'), ('maintenance.auto', 'false')):
        git(a, repo, 'config', key, value)
    out = []
    for i, (seconds, zone) in enumerate(dates):
        other = dates[(i + 1) % len(dates)]
        out.append(f'commit refs/heads/main\nauthor A <a@example.invalid> {seconds} {zone}\n'
                   f'committer C <c@example.invalid> {other[0]} {other[1]}\ndata 2\nc{i}\n')
    out.append(f'tag note\nfrom refs/heads/main\ntagger T <t@example.invalid> {dates[0][0]} {dates[0][1]}\ndata 2\nt\n')
    git(a, repo, 'fast-import', '--quiet', data=''.join(out).encode())
    git(a, repo, 'read-tree', 'HEAD')
    return repo


def edges(a):
    """Commits whose dates fast-import would refuse, written as objects."""
    repo = repository(a, 'edges', DATES[:1])
    tree, parent = git(a, repo, 'rev-parse', 'HEAD^{tree}').decode().strip(), git(a, repo, 'rev-parse', 'HEAD').decode().strip()
    for seconds in EDGES:
        text = f'tree {tree}\nparent {parent}\nauthor A <a@example.invalid> {seconds} -0700\ncommitter C <c@example.invalid> 1700000000 +0000\n\n{seconds}\n'
        parent = git(a, repo, 'hash-object', '-t', 'commit', '-w', '--literally', '--stdin', data=text.encode()).decode().strip()
    git(a, repo, 'update-ref', 'refs/heads/main', parent)
    return repo


def small_tree(a, repo):
    """A root that holds the two programs, the libraries they load, the repository and a zone that is not UTC."""
    tree = a.work / 'tree'
    for folder in ('bin', 'etc', 'dev'):
        (tree / folder).mkdir(parents=True)
    shutil.copytree(repo, tree / 'repo')
    shutil.copyfile(ZONES / 'America/New_York', tree / 'etc/localtime')
    (tree / 'dev/null').write_bytes(b'')
    for name, program in (('git', a.git), ('den', a.den)):
        shutil.copy2(program, tree / 'bin' / name)
        listed = subprocess.run(['ldd', program], capture_output=True, text=True).stdout
        for library in re.findall(r'(/\S+) \(0x', listed):
            to = tree / library.lstrip('/')
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(os.path.realpath(library), to)
    return tree


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('native', 'release'), default='native')
    p.add_argument('--den', type=Path)
    a = p.parse_args()
    a.git, a.den = os.environ['DEN_GIT'], str((a.den or ROOT / 'target' / a.tier / 'den').resolve())
    a.work = ROOT / 'target' / f'local-date-{a.tier}'
    shutil.rmtree(a.work, ignore_errors=True)
    a.work.mkdir(parents=True)
    tools, count, failures = Tools(a.git, a.den), 0, 0

    def row(name, ok, note=''):
        nonlocal count, failures
        count += 1
        failures += not ok
        print('PASS' if ok else 'FAIL', name, note, flush=True)

    def same(name, repo, words, zone):
        want, got = (tools.run(x, repo, words, zone) for x in (a.git, a.den))
        assert want[0] == 0, (name, want)
        first = next((f'Git {x[:70]!r} den {y[:70]!r}' for x, y in zip(want[1].split(b'\n'), got[1].split(b'\n')) if x != y), '')
        row(name, got == want, '' if got == want else f'exit {want[0]} and {got[0]}; {first} {got[2][:110]!r}')
        return want

    repo = repository(a, 'dates', DATES)
    edge = edges(a)
    fuller = lambda style: ['log', '--pretty=fuller', '--date=' + style]
    shown = {}
    for label, value in NAMED.items():
        zone = {'TZ': value, 'TZDIR': str(ZONES)}
        for style in STYLES:
            shown[label, style] = same(f'local-date-{label}-{style}', repo, fuller(style), zone)
    assert shown['rule', 'iso-local'][1] != shown['utc', 'iso-local'][1], 'the zone does not reach Git'
    for label in ('rule', 'east', 'name'):
        zone = {'TZ': NAMED[label], 'TZDIR': str(ZONES)}
        same(f'local-date-show-{label}', repo, ['show', '-s', '--date=iso-local', 'HEAD'], zone)
        same(f'local-date-tag-{label}', repo, ['show', '-s', '--date=iso-local', 'note'], zone)
        same(f'local-date-format-{label}', repo, ['log', '--date=iso-local', '--format=%ad|%cd|%aI|%ai|%as'], zone)
        git(a, repo, 'config', 'log.date', 'local')
        same(f'local-date-config-{label}', repo, ['log'], zone)
        git(a, repo, 'config', '--unset', 'log.date')
    for label in ('rule', 'half', 'seconds', 'utc'):
        for style in STYLES:
            same(f'local-date-edge-{label}-{style}', edge, fuller(style), {'TZ': NAMED[label]})
    bad = 'EST5EDT,M13.1.0,M11.1.0'
    code, out, err = tools.run(a.den, repo, ['log', '--date=local'], {'TZ': bad})
    row('local-date-refused', code != 0 and not out and f'local timezone {bad}'.encode() in err, f'exit {code} {err[:110]!r}')
    if sys.platform.startswith('linux') and os.geteuid() == 0:
        tools.tree = small_tree(a, repo)
    first = tools.run(a.git, repo, ['log', '-1', '--date=raw-local', '--format=%ad'], {})
    assert first[0] == 0, first
    away = not first[1].endswith(b' +0000\n')
    print('unset rows:', 'inside a tree of their own' if tools.tree else "the machine's own zone", 'which is', 'not UTC' if away else 'UTC')
    for style in STYLES:
        if away:
            same(f'local-date-unset-{style}', repo, fuller(style), {})
        else:
            row(f'local-date-unset-{style}', False, 'the local zone is UTC here, so this row would show nothing')
    print(f'local-date: {count} rows, {failures} failures; zero skips')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
