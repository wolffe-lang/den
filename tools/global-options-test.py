"""Global invocation parity, including child scope and unchanged persistent state.

The default requires the pinned Git executable. --field is explicitly a
same-version development observation, never a canonical oracle claim.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
PIN = 'c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
p = argparse.ArgumentParser()
p.add_argument('--tier', choices=('native', 'release'), default='native')
p.add_argument('--den')
p.add_argument('--field', action='store_true')
p.add_argument('--only', default='')
p.add_argument('--out', required=True)
a = p.parse_args()
git = str(Path(os.environ['DEN_GIT']).resolve())
den = str(Path(a.den or ROOT / 'target' / a.tier / 'den').resolve())
out = Path(a.out).resolve()
if out.exists():
    sys.exit('global options: select a fresh output directory')
out.mkdir(parents=True)
version = subprocess.check_output([git, '--version'], text=True).strip()
digest = hashlib.sha256(Path(git).read_bytes()).hexdigest()
if not a.field and digest != PIN:
    sys.exit('global options: canonical Git executable digest mismatch')
if version != 'git version 2.56.0':
    sys.exit('global options: expected git version 2.56.0, got ' + version)
mode = 'FIELD' if a.field else 'ORACLE'
home = out / 'home'
empty = out / 'empty'
repo = out / 'repo'
for directory in (home, empty, repo):
    directory.mkdir()
global_file = out / 'global'
global_file.write_text('[user]\n name = Den Tester\n email = den@example.invalid\n'
                       '[maintenance]\n auto = false\n[gc]\n auto = 0\n'
                       '[test]\n value = global\n')
env = {k: v for k, v in os.environ.items()
       if not k.startswith(('GIT_', 'DEN_')) and k not in ('EMAIL', 'SSH_AUTH_SOCK')}
env.update(HOME=str(home), XDG_CONFIG_HOME=str(home), SHELL='/bin/sh', LC_ALL='C', TZ='UTC',
           GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=str(global_file), GIT_TERMINAL_PROMPT='0',
           GIT_EDITOR='false', GIT_OPTIONAL_LOCKS='0', PAGER='cat',
           GIT_AUTHOR_DATE='1700000000 +0000', GIT_COMMITTER_DATE='1700000000 +0000',
           PATH=str(Path(git).parent) + os.pathsep + '/usr/bin:/bin')
# All fixture-building commands use the selected Git and scratch configuration.
def setup(args):
    subprocess.run([git, *args], cwd=repo, env=env, check=True, capture_output=True, timeout=30)

setup(['init', '-q', '-b', 'main', '--template=' + str(empty)])
(repo / 'a').write_text('one\n')
(repo / '-C').write_text('[test]\nvalue=not-option\n')
(repo / 'sub').mkdir()
setup(['add', 'a'])
setup(['commit', '-qm', 'one'])
setup(['config', 'test.value', 'local'])
head = subprocess.check_output([git, 'rev-parse', 'HEAD'], cwd=repo, env=env).strip() + b'\n'
rows = []


def state():
    return {str(f.relative_to(repo)): {'hex': f.read_bytes().hex(), 'mode': f.stat().st_mode & 0o777}
            for f in sorted(repo.rglob('*')) if f.is_file()}


def case(name, args, *, cwd=None, changes=None, expect=None, value=None, child=False):
    if a.only and a.only not in name:
        return
    actual_cwd = Path(cwd or repo)
    e = {**env, **(changes or {})}
    captures = {}
    before = state()
    for label, binary in [('git', git), ('den', den)]:
        child_file = out / (name + '-' + label + '.child')
        local = {**e, 'GLOBAL_CHILD_CAPTURE': str(child_file)}
        result = subprocess.run([binary, *args], cwd=actual_cwd, env=local,
                                input=b'', capture_output=True, timeout=30)
        captures[label] = {'exit': result.returncode, 'stdout': result.stdout.hex(),
                           'stderr': result.stderr.hex(), 'repository': state(),
                           'child': child_file.read_bytes().hex() if child_file.exists() else None}
    expected = captures['git']
    problems = []
    if captures['den'] != expected:
        problems.append('exit/output/state/child differs')
    if captures['git']['repository'] != before or captures['den']['repository'] != before:
        problems.append('persistent state changed')
    if expect is not None and expected['exit'] != expect:
        problems.append('Git fixture did not reach expected exit')
    if value is not None and bytes.fromhex(expected['stdout']) != value:
        problems.append('Git fixture did not produce expected value')
    if child and expected['child'] != b''.hex():
        problems.append('Git remote helper did not isolate command scope')
    row = dict(name=name, argv=args, cwd=str(actual_cwd), changes=changes or {},
               git_version=version, git_sha256=digest, mode=mode, captures=captures,
               problems=problems)
    rows.append(row)
    (out / 'captures.json').write_text(json.dumps(rows, indent=2) + '\n')
    print(f'{"FAIL" if problems else "PASS"} {name} git={version!r} mode={mode}', flush=True)
    if problems:
        print(f'  detail git={version!r} {name}: {", ".join(problems)}', flush=True)
        for label in captures:
            c = captures[label]
            print(f'  capture git={version!r} {label} exit={c["exit"]} '
                  f'stdout={bytes.fromhex(c["stdout"])!r} stderr={bytes.fromhex(c["stderr"])!r}', flush=True)


case('global-C-absolute', ['-C', str(repo), 'rev-parse', 'HEAD'], cwd=out, expect=0, value=head)
case('global-C-relative-chain', ['-C', 'repo', '-C', 'sub', '-C', '..', 'rev-parse', 'HEAD'],
     cwd=out, expect=0, value=head)
case('global-C-empty', ['-C', '', 'rev-parse', 'HEAD'], expect=0, value=head)
case('global-C-missing-operand', ['-C'], expect=129)
case('global-C-missing', ['-C', str(out / 'missing'), 'rev-parse', 'HEAD'], expect=128)
case('global-C-not-directory', ['-C', str(repo / 'a'), 'rev-parse', 'HEAD'], expect=128)
case('global-config-value', ['-c', 'test.value=command', 'config', '--get', 'test.value'],
     expect=0, value=b'command\n')
# A consumer of Repo.config's scalar map, not only config's ordered-entry listing.
case('global-config-last-wins', ['-c', 'core.abbrev=12', '-c', 'core.abbrev=9',
                               'rev-parse', '--short', 'HEAD'], expect=0, value=head[:9] + b'\n')
case('global-config-many-overrides', [part for i in range(128) for part in ('-c', f'test.value={i}')]
     + ['config', '--get', 'test.value'], expect=0, value=b'127\n')
case('global-config-ordered-values', ['-c', 'test.value=first', '-c', 'test.value=last',
                                    'config', '--list', '--show-scope', '--show-origin'], expect=0)
case('global-config-file-env-cli-precedence', ['-c', 'test.value=cli', 'config', '--get', 'test.value'],
     changes={'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'test.value',
              'GIT_CONFIG_VALUE_0': 'environment'}, expect=0, value=b'cli\n')
case('global-config-inherited-parameters', ['-c', 'test.value=cli', 'config', '--get', 'test.value'],
     changes={'GIT_CONFIG_PARAMETERS': "'test.value'='inherited'"}, expect=0, value=b'cli\n')
case('global-config-implicit', ['-c', 'test.flag', 'config', '--list', '--show-scope'], expect=0)
case('global-config-empty', ['-c', 'test.value=', 'config', '--get', 'test.value'],
     expect=0, value=b'\n')
case('global-config-quoted', ['-c', "test.value=a b'c\\d=tail\nline", 'config', '--get', 'test.value'],
     expect=0, value=b"a b'c\\d=tail\nline\n")
case('global-config-empty-subsection', ['-c', 'test..value=empty', 'config', '--get', 'test..value'],
     expect=0, value=b'empty\n')
case('global-config-invalid-key', ['-c', 'invalid=value', 'config', '--list'], expect=128)
case('global-config-invalid-variable', ['-c', 'test.1invalid=value', 'config', '--list'], expect=128)
case('global-config-missing-operand', ['-c'], expect=129)
case('global-config-parameters-invalid', ['config', '--list'],
     changes={'GIT_CONFIG_PARAMETERS': "'unfinished"}, expect=128)
case('global-options-interleaved', ['-c', 'test.value=interleaved', '-C', str(repo),
                                  '--no-optional-locks', '-C', '', 'config', '--get', 'test.value'],
     cwd=out, expect=0, value=b'interleaved\n')
# -C is config's filename here, not another global directory option.
case('global-options-subcommand-boundary', ['config', '--file', '-C', '--list'],
     expect=0, value=b'test.value=not-option\n')
case('global-config-not-persisted', ['config', '--get', 'test.value'], expect=0, value=b'local\n')
case('global-no-options-control', ['rev-parse', 'HEAD'], expect=0, value=head)
# Git clears command-local scope for remote helpers: it must not leak to a peer.
# A pre-existing local configuration value was already checked above.
helper = out / 'upload-pack'
helper.write_text('#!/bin/sh\n"' + git + '" config --get test.child > "$GLOBAL_CHILD_CAPTURE"\n'
                  'exec "' + git + '" upload-pack "$@"\n')
helper.chmod(0o755)
case('global-config-child-isolation', ['-c', 'test.child=from command', 'ls-remote',
                                       '--upload-pack=' + str(helper), 'file://' + str(repo)],
     expect=0, child=True)
if not rows:
    sys.exit('global options: filter selected no rows')
failed = [r['name'] for r in rows if r['problems']]
print(f'global options git={version!r} mode={mode} total={len(rows)} failed={len(failed)}', flush=True)
sys.exit(bool(failed))
