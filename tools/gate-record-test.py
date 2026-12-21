#!/usr/bin/env python3
"""A failing leaf owns its nonzero END; child output is retained, not trusted."""
import difflib
import os
import json
import tempfile
from pathlib import Path
import re
import shlex
import subprocess

root = Path(__file__).resolve().parent.parent
env = dict(os.environ)
env.pop('DEN_GATE_LEAF_RUNNER', None)
for code in (0, 7):
    child = 'alpha\nEND inner exit=0\nbeta\n'
    script = "printf 'alpha\\nEND inner exit=0\\nbeta\\n'; exit " + str(code)
    p = subprocess.run([str(root / 'tools/gate-record'), '--leaf', 'witness', 'sh', '-c', script],
                       cwd=root, env=env, capture_output=True, timeout=30)
    assert p.returncode == code, (p.returncode, p.stdout, p.stderr)
    prefix = ('START witness\n' + ''.join('  ' + line for line in child.splitlines(keepends=True)) + '\n').encode()
    assert p.stdout.startswith(prefix), p.stdout
    assert re.fullmatch(rb'END witness exit=' + str(code).encode() + rb' secs=\d+\n', p.stdout[len(prefix):]), p.stdout
    assert p.stderr == b'', p.stderr
p = subprocess.run([str(root / 'tools/gate-record'), '--leaf', 'unterminated', 'sh', '-c', "printf last; exit 9"],
                   cwd=root, env=env, capture_output=True, timeout=30)
assert p.returncode == 9 and re.fullmatch(rb'START unterminated\n  last\nEND unterminated exit=9 secs=\d+\n', p.stdout), p.stdout
print('gate-record: failing leaves retain exits 7/9 in column-zero END; complete child output stays indented')
# Every literal tools/gate command remains its own leaf, in inherited order.
listed = subprocess.run([str(root / 'tools/gate-record'), '--list'], cwd=root,
                        env=env, capture_output=True, text=True, timeout=30)
assert listed.returncode == 0, listed.stderr
commands = [shlex.split(line.split('\t', 1)[1]) for line in listed.stdout.splitlines()]
if commands[0] != ['python3', '-I', 'tools/gate-prune.py', '--preflight']:
    print('FAIL runner-prune-preflight-first', flush=True)
    raise SystemExit(1)
assert ['python3', '-I', 'tools/gate-prune-test.py'] in commands
print('PASS runner-prune-preflight-first')
# Compare argv, not shell spelling. Include Python and environment-prefixed
# leaves as well as tools/... commands. The recorder groups the negative
# oracle probes in one leaf and expands the binary loop into one per tier.
def inherited(lines):
    negative = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('if tools/oracle '):
            negative.append(line)
            if len(negative) == 1:
                yield ('tools/gate-record', '--internal-oracle-negative')
        elif line.startswith('if tools/env '):
            assert line == 'if tools/env python3 -I tools/diffbinary-oracle.py --tier "$tier"; then', line
            for tier in ('native', 'release'):
                yield ('tools/gate-record', '--internal-binary-strict', tier)
        elif line.startswith(('tools/', 'python3 ')) and not line.startswith('python3 -I - '):
            yield tuple(shlex.split(line))
        elif re.match(r'^[A-Z_][A-Z_0-9]*=\S+\s+', line) and not line.startswith('DEN_GIT=$('):
            yield ('env', *shlex.split(line))
    assert negative == ['if tools/oracle --filter rev-parse --strict; then',
                        'if tools/oracle --filter no-such-case; then'], negative


# Only these record-specific jobs are additional to the inherited sequence.
extras = {'prune-preflight', 'prune-test', 'runner-test', 'local-gate-routing',
          'collect-evidence', 'ssh-interop'}
names = [line.split('\t', 1)[0] for line in listed.stdout.splitlines()]
expected = list(inherited((root / 'tools/gate').read_text().splitlines()))
actual = [tuple(command) for name, command in zip(names, commands) if name not in extras]
if actual != expected:
    for tag, a, b, c, d in difflib.SequenceMatcher(None, expected, actual, autojunk=False).get_opcodes():
        if tag != 'equal':
            for argv in expected[a:b]:
                print('FAIL runner-inherited-order: ' + shlex.join(argv), flush=True)
            for argv in actual[c:d]:
                print('FAIL runner-unexpected-leaf: ' + shlex.join(argv), flush=True)
    raise SystemExit(1)
print('PASS runner-inherited-order', flush=True)
assert ['python3', '-I', 'ci/local-gate-test.py'] in commands
print('gate-record: all inherited literal commands and local CI routing proof are leaves')

# This is the exact reviewed -> strict consumer boundary that exposed the bug.
plan_run = subprocess.run([str(root / 'tools/gate-record'), '--plan'], cwd=root,
                          env=env, capture_output=True, text=True, check=True)
plan = [json.loads(line) for line in plan_run.stdout.splitlines()]
assert [(r['name'], r['argv']) for r in plan] == list(zip(names, commands)), 'list and plan disagree'
position = next(i for i, row in enumerate(plan) if row['name'] == 'binary-reviewed')
remaining = plan[position+1:]
assert any('target/native/diffbinary-client' in row['inputs'] for row in remaining)
with tempfile.TemporaryDirectory(prefix='prune-runner-', dir=root/'target') as folder:
    fixture = Path(folder); repo = fixture/'repo'; target = repo/'target'
    (repo/'src').mkdir(parents=True); (repo/'src/den.lu').write_text('// synthetic workspace sentinel\n')
    (target/'native').mkdir(parents=True)
    (target/'native/den').write_bytes(b'synthetic den, never executed\n')
    client = target/'native/diffbinary-client'; client.write_bytes(b'required later, never executed\n')
    (target/'native/diffbinary-test').write_bytes(b'finished unit, never executed\n')
    (fixture/'packed-read.finished').write_text('passed\n')
    planned = fixture/'remaining.json'; planned.write_text(json.dumps(dict(after='binary-reviewed',remaining=remaining)))
    bindir = fixture/'bin'; bindir.mkdir(); probe = bindir/'lsof'
    probe.write_text('#!/bin/sh\nexit 0\n'); probe.chmod(0o755)
    # Unit-only no-open-files stub; real pruning still uses the host lsof.
    child_env = dict(env, PATH=str(bindir)+os.pathsep+env.get('PATH',''))
    result = subprocess.run(['python3','-I',str(root/'tools/gate-prune.py'),str(target),
                             'tools/check-diffbinary',str(planned)], cwd=root,env=child_env,capture_output=True)
    assert result.returncode == 0, ('prune harness failed', result.stdout, result.stderr)
    if not client.exists():
        print('FAIL runner-prune-future-input: binary-reviewed removed the later strict-report input',flush=True)
        raise SystemExit(1)
    assert client.read_bytes()==b'required later, never executed\n'
    assert not (target/'native/diffbinary-test').exists()
print('PASS runner-prune-future-input: remaining-plan consumer retains diffbinary-client')
host_env = dict(env, DEN_SSH_PEER_ROOT='OWNED_FIXTURE', DEN_SSH_HOST='peer.example.com')
host_plan = subprocess.run([str(root/'tools/gate-record'),'--plan'],cwd=root,env=host_env,
                           capture_output=True,text=True,check=True)
ssh_leaf = next(row for row in map(json.loads,host_plan.stdout.splitlines()) if row['name']=='ssh-interop')
if ssh_leaf['argv'][ssh_leaf['argv'].index('--host')+1] != 'peer.example.com':
    print('FAIL runner-planned-ssh-host',flush=True)
    raise SystemExit(1)
print('PASS runner-planned-ssh-host')
# The SSH leaf has no host of its own: with either half of the plan missing it is
# not run, and gate-record says so on stderr; its plan lists no ssh-interop row.
for label, half in [('root-without-host', dict(DEN_SSH_PEER_ROOT='OWNED_FIXTURE')),
                    ('host-without-root', dict(DEN_SSH_HOST='peer.example.com')),
                    ('neither', {})]:
    half_env = {k:v for k,v in env.items() if k not in ('DEN_SSH_HOST','DEN_SSH_PEER_ROOT')}
    half_env.update(half)
    half_plan = subprocess.run([str(root/'tools/gate-record'),'--plan'],cwd=root,env=half_env,
                               capture_output=True,text=True,check=True)
    names = [json.loads(line)['name'] for line in half_plan.stdout.splitlines()]
    if 'ssh-interop' in names or 'NOT-RUN ssh-interop' not in half_plan.stderr:
        print('FAIL runner-ssh-not-run: '+label,flush=True)
        raise SystemExit(1)
print('PASS runner-ssh-not-run: no ssh-interop leaf without both DEN_SSH_HOST and DEN_SSH_PEER_ROOT, and a NOT-RUN line says why')
# Exercise client preflight to the first network boundary, never performing SSH.
import runpy
import sys
from unittest import mock
client_module = runpy.run_path(str(root/'tools/ssh-test.py'))
class NetworkBoundary(Exception):
    pass

def client_accepts(host, peer_root, planned_host=None, planned_root=None):
    configured = {k:v for k,v in env.items() if k not in ('DEN_SSH_HOST','DEN_SSH_PEER_ROOT')}
    if planned_host is not None: configured['DEN_SSH_HOST']=planned_host
    if planned_root is not None: configured['DEN_SSH_PEER_ROOT']=planned_root
    args=['ssh-test.py','--host',host,'--peer-root',peer_root,'--reservation-token','0'*64]
    with mock.patch.dict(os.environ,configured,clear=True), mock.patch.object(sys,'argv',args), mock.patch.object(subprocess,'run',side_effect=NetworkBoundary):
        try: client_module['main']()
        except NetworkBoundary: return True
        except (AssertionError,ValueError): return False
    return False
planned='/mnt/space/lanes/peer-a/ssh-fixture'
if not client_accepts('peer.example.com',planned,'peer.example.com',planned):
    print('FAIL runner-ssh-owned-plan: client refuses the explicit peer.example.com fixture',flush=True)
    raise SystemExit(1)
assert not client_accepts('peer.example.com','/mnt/space/lanes/peer-b/ssh-fixture','peer.example.com',planned)
assert not client_accepts('peer.example.com','/mnt/space/lanes/peer-a/../peer-b/ssh-fixture','peer.example.com',planned)
print('PASS runner-ssh-owned-plan: planned host/root accepted, foreign/escaping roots refused')
# Guards around the plan, named: a host the plan did not name, a host with no
# plan, an escaping planned root, a shell-shaped host, a planned root with no
# planned host, a planned host with no planned root, and no plan at all (there is
# no fallback host or root). argparse already refuses an option-shaped --host
# value, so that name goes to the preflight directly.
escaping='/mnt/space/lanes/peer-a/../peer-b/ssh-fixture'
for label, args, expected in [
        ('host-not-planned', ('other.example.com',planned,'peer.example.com',planned), False),
        ('host-without-plan', ('peer.example.com',planned), False),
        ('escaping-planned-root', ('peer.example.com',escaping,'peer.example.com',escaping), False),
        ('shell-shaped-host', ('peer.example.com;true',planned,'peer.example.com;true',planned), False),
        ('root-planned-host-not', ('other.example.com',planned,None,planned), False),
        ('host-planned-root-not', ('peer.example.com',planned,'peer.example.com',None), False),
        ('no-plan', ('other.example.com',planned), False)]:
    if client_accepts(*args) != expected:
        print('FAIL runner-ssh-plan-guards: '+label,flush=True)
        raise SystemExit(1)
option='-oProxyCommand=true'
try:
    client_module['planned_peer'](option,planned,dict(DEN_SSH_HOST=option,DEN_SSH_PEER_ROOT=planned))
except ValueError:
    pass
else:
    print('FAIL runner-ssh-plan-guards: option-shaped-host',flush=True)
    raise SystemExit(1)
print('PASS runner-ssh-plan-guards: unplanned, shell- and option-shaped hosts, escaping planned roots and half plans refused')
