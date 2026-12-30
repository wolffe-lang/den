#!/usr/bin/env python3
"""Inventory fixture copies and observe real Git children without changing Git's config.

The early gate checks the inventory and trace detector. A fixture proof runs
one existing program with --observe; the trace belongs to that program, not
an isolated imitation of its Git setup. --require-launcher additionally checks
that Git roots use the launcher and owned receivers have fixture settings.
Predictions before suppressing work: corpus, and the attribute-config and
text-attributes seeds, start maintenance.
A foreground child is still a fixture failure: joining avoids a race but does
not establish that fixture preparation starts no automatic work.
"""
import argparse
import ast
from collections import Counter
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
INVENTORY = ROOT / 'tests/fixture-maintenance.json'
LAUNCH_AUDIT = runpy.run_path(str(ROOT / 'tools/fixture-git-audit.py'))
LAUNCH_DEBT = ROOT / 'tests/fixture-git-raw.json'
# An identity probe must report on the real binary, not on an adapter.
IDENTITY_PROBE = ('--version', 'version')


def inventory():
    """Every direct shutil.copytree consumer, including extensionless Python tools."""
    names = set()
    for path in (ROOT / 'tools').iterdir():
        if not path.is_file() or path == HERE:
            continue
        text = path.read_text(errors='replace')
        if 'shutil.copytree' not in text:
            continue
        tree = ast.parse(text, filename=str(path))
        if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and isinstance(node.func.value, ast.Name) and node.func.value.id == 'shutil'
               and node.func.attr == 'copytree' for node in ast.walk(tree)):
            names.add(path.name)
    return names


def command(argv):
    """Return the automatic Git subcommand, never matching commit messages."""
    if not argv:
        return None
    first = os.path.basename(argv[0])
    if first in ('git-maintenance', 'git-gc'):
        first, args = first[4:], argv[1:]
    elif first == 'git':
        args = argv[1:]
        while args and (args[0] in ('-c', '-C') or args[0].startswith('--config-env=')):
            args = args[2:] if args[0] in ('-c', '-C') else args[1:]
        if not args:
            return None
        first, args = args[0], args[1:]
    else:
        return None
    if first == 'maintenance' and args and args[0] == 'run' and '--auto' in args[1:]:
        return 'maintenance'
    if first == 'gc' and '--auto' in args:
        return 'gc'
    return None


def inspect(path):
    starts, children = 0, Counter()
    if path.exists():
        with path.open(encoding='utf-8', errors='replace') as lines:
            for line in lines:
                event = json.loads(line)
                if event.get('event') == 'start':
                    starts += 1
                elif event.get('event') == 'child_start':
                    argv = event.get('argv', [])
                    kind = command(argv)
                    if kind:
                        children[kind, '--detach' in argv] += 1
    return starts, children


def inspect_all(paths):
    starts, children = 0, Counter()
    for path in paths:
        count, found = inspect(path)
        starts += count
        children.update(found)
    return starts, children


def exit_status(value):
    # bool is an int in Python, but JSON writes it as true or false. Match the
    # process exit status even for tools that use sys.exit(not all(rows)).
    return int(value) if isinstance(value, int) else int(value is not None)


def self_test():
    assert [exit_status(x) for x in (None, False, True, 3, 'error')] == [0, 0, 1, 3, 1]
    with tempfile.TemporaryDirectory(prefix='fixture-trace-test-') as temporary:
        trace = Path(temporary) / 'trace'
        rows = [dict(event='start', argv=['git', 'commit']),
                dict(event='child_start', argv=['git', 'maintenance', 'run', '--auto', '--detach']),
                dict(event='child_start', argv=['/opt/git/bin/git', '-c', 'x.y=z', 'maintenance', 'run', '--auto', '--no-detach']),
                dict(event='child_start', argv=['git-gc', '--auto']),
                dict(event='child_start', argv=['git', 'maintenance', 'run', '--task=commit-graph']),
                dict(event='child_start', argv=['git', 'gc']),
                dict(event='child_start', argv=['git', 'commit', '-m', 'maintenance run --auto'])]
        trace.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        assert inspect(trace) == (1, {('maintenance', True): 1, ('maintenance', False): 1, ('gc', False): 1})
        assert inspect(trace.with_name('missing')) == (0, {})
        trace.write_text(json.dumps(rows[0]) + '\n')
        assert inspect(trace) == (1, {})
    print('PASS fixture-maintenance-self-test trace distinguishes automatic, manual, and missing children', flush=True)


def census(held):
    found = inventory()
    listed = set(held['copy_tools'])
    errors = []
    if len(listed) != len(held['copy_tools']):
        errors.append('inventory repeats a tool')
    for name in sorted(found - listed):
        errors.append('unclassified copy tool ' + name)
    for name in sorted(listed - found):
        errors.append('obsolete copy tool ' + name)
    runtime = held['runtime_census']
    if len(set(runtime)) != len(runtime):
        errors.append('runtime census repeats a tool')
    for name in sorted((set(runtime) | set(held['settled_consumers'])) - found):
        errors.append('trace case is not a copy tool ' + name)
    for name, reason in sorted(held['settled_consumers'].items()):
        if not reason.strip():
            errors.append('missing settled-copy reason ' + name)
    probes = {key.split(':', 1)[0] for key in (*held['trace_probes'], *held.get('read_only_services', {}))}
    for name in sorted(set(held['producers']) | probes | set(held['no_git'])):
        if not (ROOT / 'tools' / name).is_file():
            errors.append('missing tool ' + name)
    for error in errors:
        print('FAIL fixture-maintenance-census ' + error, flush=True)
    if not errors:
        print(f'PASS fixture-maintenance-census {len(found)} copy tools; {len(held["producers"])} shared producers', flush=True)
    return not errors


def launcher_contracts():
    """Exercise the launcher contracts under a TMPDIR whose path has a symlink."""
    clean = True
    with tempfile.TemporaryDirectory(prefix='fixture-launcher-contracts-') as scratch:
        actual = Path(scratch).resolve() / 'physical'
        actual.mkdir()
        linked = actual.with_name('linked')
        linked.symlink_to(actual, target_is_directory=True)
        env = dict(os.environ, TMPDIR=str(linked), SHELL='/bin/sh')
        for test in ('fixture-git-test.py', 'fixture-git-audit-test.py'):
            result = subprocess.run([sys.executable, '-I', str(ROOT / 'tools' / test)], env=env)
            print(f'{"PASS" if not result.returncode else "FAIL"} linked TMPDIR {test}', flush=True)
            clean = not result.returncode and clean
    return clean


def source_boundary():
    held = json.loads(LAUNCH_DEBT.read_text())
    found = LAUNCH_AUDIT['source_inventory'](ROOT / 'tools')
    wrong = list(LAUNCH_AUDIT['source_changes'](found, held))
    for witness in wrong:
        print(f'FAIL fixture-git-source {witness}', flush=True)
    if not wrong:
        print(f'PASS fixture-git-source {len(held)} tools with recorded launch paths', flush=True)
    return not wrong


def run_observed(held, tool, args, output, report_only, require_launcher=False):
    """Inject tracing only in exec environments, after callers build overrides."""
    tool = tool.resolve(strict=True)
    if tool.parent != ROOT / 'tools':
        raise ValueError('only tools in this checkout can be observed')
    output = output.resolve()
    if not output.parent.is_dir() or output.exists():
        raise ValueError('the summary must be a new file in an existing directory')
    launches = []
    saved_process, saved_argv = subprocess.Popen, sys.argv

    def read_local(repo):
        """Use real Git on an owned gitdir, outside the process being measured."""
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        env['GIT_CONFIG_NOSYSTEM'] = '1'
        pin = os.environ['DEN_GIT']
        argv = [pin, '--git-dir', str(repo), 'config', '--local', '--no-includes', '--null', '--list']
        with saved_process(argv, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as probe:
            try:
                output, _ = probe.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                probe.kill()
                probe.communicate()
                return {}
            if probe.returncode:
                return {}
        values = {}
        for item in output.decode('utf-8', 'replace').split('\0'):
            key, sep, value = item.partition('\n')
            if sep:
                values[key] = value
        return values

    def audit_receivers(entry):
        return LAUNCH_AUDIT['audit_receivers'](entry['path'], entry['cwd'], ROOT / 'target', read_local)

    with tempfile.TemporaryDirectory(prefix='fixture-git-', dir=output.parent) as temporary:
        directory = Path(temporary)

        class Traced(saved_process):
            def __init__(self, argv, *pos, **kw):
                env = dict(os.environ if kw.get('env') is None else kw['env'])
                explicit = env.get('GIT_TRACE2_EVENT')
                path = (directory / str(len(launches))) if explicit is None else Path(explicit)
                if explicit is None:
                    env['GIT_TRACE2_EVENT'] = str(path)
                if require_launcher:
                    # Observe effective Git config. This lists keys to trace; it
                    # does not set their values on the producer or receiver.
                    env['GIT_TRACE2_CONFIG_PARAMS'] = ','.join(('core.bare', *LAUNCH_AUDIT['SETTINGS']))
                if explicit is None or require_launcher:
                    kw['env'] = env
                stack = [f for f in reversed(traceback.extract_stack()[:-1])
                         if Path(f.filename).parent == tool.parent and Path(f.filename) != HERE]
                scope = stack[0] if stack else None
                where = f'{Path(scope.filename).name}:{scope.lineno}' if scope else tool.name
                contract = None
                if explicit is not None or 'GIT_TRACE' in env:
                    contract = next((held['trace_probes'][key] for f in stack
                                     if (key := f'{Path(f.filename).name}:{f.name}') in held['trace_probes']), None)
                self.observation = dict(site=where, path=path, private=explicit is not None,
                                        contract=contract, argv=argv, observed=None, receivers=None,
                                        cwd=Path(kw.get('cwd') or os.getcwd()).resolve())
                launches.append(self.observation)
                super().__init__(argv, *pos, **kw)

            def wait(self, *pos, **kw):
                code = super().wait(*pos, **kw)
                entry = self.observation
                if entry['private'] and entry['observed'] is None and entry['path'].is_absolute():
                    # These probes may delete the trace just after subprocess.run.
                    entry['observed'] = inspect(entry['path'])
                if require_launcher and not entry['contract'] and entry['receivers'] is None and entry['path'].is_file():
                    # The fixture may remove the receiver on return from run().
                    entry['receivers'] = audit_receivers(entry)
                return code

        code = 0
        try:
            subprocess.Popen = Traced
            sys.argv = [str(tool), *args]
            runpy.run_path(str(tool), run_name='__main__')
        except SystemExit as exc:
            if exc.code is not None and not isinstance(exc.code, int):
                print(exc.code, file=sys.stderr)
            code = exit_status(exc.code)
        except Exception:
            traceback.print_exc()
            code = 1
        finally:
            subprocess.Popen, sys.argv = saved_process, saved_argv

        by_site = {}
        starts = 0
        probes = []
        problems = []
        boundary = Counter()
        receivers, local_reads = 0, 0
        for entry in launches:
            where, path = entry['site'], entry['path']
            count, children = entry['observed'] if entry['observed'] is not None else inspect(path)
            starts += count
            contract = entry['contract']
            if require_launcher and not contract and count and path.is_file():
                pin = os.environ['DEN_GIT']
                _, unsafe = LAUNCH_AUDIT['trace_launches'](path, pin)
                for argv in unsafe:
                    subcommand = LAUNCH_AUDIT['subcommand'](argv)
                    if subcommand not in IDENTITY_PROBE:
                        boundary[where, f'raw fixture Git launch ({subcommand or "unknown command"})'] += 1
                seen, reads, unready = entry['receivers'] or audit_receivers(entry)
                receivers += seen
                local_reads += reads
                if unready:
                    boundary[where, f'owned Git receiver missing {", ".join(unready)}'] += 1
            if contract and count:
                mode = contract['mode']
                if mode == 'by-setup-flag':
                    settings = [value for value in entry['argv'] if isinstance(value, str)
                                and value.startswith('maintenance.auto=')]
                    mode = 'joined' if settings and settings[-1] == 'maintenance.auto=true' else 'none'
                ok = (bool(children) and not any(detached for _, detached in children)
                      if mode == 'joined' else not children)
                probes.append(dict(site=where, reason=contract['reason'], mode=mode,
                                   starts=count, children=sum(children.values()), passed=ok))
                if not ok:
                    problems.append(f'{where}: trace probe expected {mode}, found {sum(children.values())} child(ren)')
            elif entry['private']:
                problems.append(f'{where}: unclassified or empty private trace')
            elif children:
                by_site.setdefault(where, Counter()).update(children)
        for (where, reason), count in sorted(boundary.items()):
            problems.append(f'{where}: {reason} ({count})')
        details = [{'site': where, 'kind': kind, 'detached': detached, 'count': count}
                   for where, children in sorted(by_site.items())
                   for (kind, detached), count in sorted(children.items())]
        for row in details:
            problems.append(f'{row["site"]}: {row["count"]} automatic {row["kind"]} child(ren); detach={row["detached"]}')
        if not starts and tool.name not in held['no_git']:
            problems.append('no Git start in the observer trace')
        data = dict(tool=tool.name, exit=code, launches=len(launches), git_starts=starts,
                    automatic_children=details, trace_probes=probes, problems=problems,
                    git_receivers=receivers, receiver_local_reads=local_reads)
        output.write_text(json.dumps(data, indent=2) + '\n')
    for problem in problems:
        print(f'FAIL fixture-maintenance {tool.name} {problem}', flush=True)
    if not code and not problems:
        print(f'PASS fixture-maintenance {tool.name} git_starts={starts} automatic_children=0', flush=True)
    return code or (1 if problems and not report_only else 0)


def corpus_probe():
    """Exercise the real shared launcher on the smallest history it builds."""
    fixture = runpy.run_path(str(ROOT / 'tools/corpus.py'))['git']
    with tempfile.TemporaryDirectory(prefix='fixture-corpus-probe-') as temporary:
        work = Path(temporary)
        trace = work / 'trace.jsonl'
        repo = work / 'repo'
        repo.mkdir()
        fixture(repo, 'init', '-q', '-b', 'main', '--template=')
        old = os.environ.get('GIT_TRACE2_EVENT')
        try:
            os.environ['GIT_TRACE2_EVENT'] = str(trace)
            fixture(repo, 'commit', '-q', '--allow-empty', '-m', 'fixture trace probe')
        finally:
            if old is None:
                os.environ.pop('GIT_TRACE2_EVENT', None)
            else:
                os.environ['GIT_TRACE2_EVENT'] = old
        starts, children = inspect(trace)
    if not starts or children:
        print(f'FAIL fixture-maintenance corpus.py git_starts={starts} automatic_children={sum(children.values())}', flush=True)
        return False
    print(f'PASS fixture-maintenance corpus.py git_starts={starts} automatic_children=0', flush=True)
    return True


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    actions = arg.add_mutually_exclusive_group()
    actions.add_argument('--self-test', action='store_true')
    actions.add_argument('--probe-corpus', action='store_true')
    actions.add_argument('--audit-source', action='store_true')
    actions.add_argument('--check-launcher-contracts', action='store_true')
    actions.add_argument('--observe', type=Path, metavar='SUMMARY')
    arg.add_argument('--report-only', action='store_true')
    arg.add_argument('--require-launcher', action='store_true')
    arg.add_argument('tool', nargs='?', type=Path)
    arg.add_argument('args', nargs=argparse.REMAINDER)
    a = arg.parse_args()
    held = json.loads(INVENTORY.read_text())
    if a.observe:
        if a.tool is None:
            arg.error('--observe needs a tool path')
        return run_observed(held, a.tool, a.args, a.observe, a.report_only, a.require_launcher)
    if a.tool or a.report_only or a.require_launcher:
        arg.error('tool, --require-launcher and --report-only are observer arguments')
    if a.audit_source:
        return int(not source_boundary())
    if a.check_launcher_contracts:
        return int(not launcher_contracts())
    self_test()
    if a.self_test:
        return 0
    clean = census(held)
    clean = source_boundary() and clean
    if a.probe_corpus:
        clean = launcher_contracts() and clean
        clean = corpus_probe() and clean
    return int(not clean)


if __name__ == '__main__':
    sys.exit(main())
