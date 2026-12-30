"""Source and Trace2 witnesses for the fixture Git entry point."""
import ast
from collections import Counter
import json
import os
from pathlib import Path
import re
import runpy
import shlex

POLICY = runpy.run_path(str(Path(__file__).with_name('fixture-git.py')))
FLAGS = POLICY['FLAGS']
SETTINGS = dict((*POLICY['POLICY'], POLICY['QUIET_RECEIVER'][-2:]))
SUBPROCESS = {'run', 'Popen', 'call', 'check_call', 'check_output'}
EXEC = {'execv', 'execve', 'execvp', 'execvpe'}


def string(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ''


def names(target):
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from names(item)


def python_hits(path, text):
    tree = ast.parse(text, filename=path)
    statements = list(ast.walk(tree))
    modules = {'subprocess', 'os'}
    imports = set()
    for node in statements:
        if isinstance(node, ast.Import):
            modules.update(part.asname or part.name for part in node.names if part.name in modules)
        if isinstance(node, ast.ImportFrom) and node.module in ('subprocess', 'os'):
            imports.update(part.asname or part.name for part in node.names if part.name in SUBPROCESS | EXEC)

    bindings = {}
    for node in statements:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for name in names(target):
                    bindings.setdefault(name, []).append(node.value)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            for name in names(node.target):
                bindings.setdefault(name, []).append(node.value)

    def git(value, seen=()):
        if os.path.basename(string(value)) in ('git', 'git-receive-pack', 'git-upload-pack'):
            return True
        if isinstance(value, ast.Name) and value.id not in seen:
            return any(git(item, (*seen, value.id)) for item in bindings.get(value.id, ()))
        if isinstance(value, ast.Subscript) and string(value.slice) == 'DEN_GIT':
            return True
        if isinstance(value, ast.Call):
            if any(string(arg) == 'DEN_GIT' for arg in value.args):
                return True
            if isinstance(value.func, ast.Name) and value.func.id in ('Path', 'str', 'fspath') and value.args:
                return git(value.args[0], seen)
            if isinstance(value.func, ast.Attribute) and value.func.attr in ('resolve', 'absolute'):
                return git(value.func.value, seen)
        if isinstance(value, ast.BoolOp):
            return any(git(item, seen) for item in value.values)
        return False

    def command(value, seen=()):
        if git(value):
            return 'dynamic'
        if isinstance(value, (ast.List, ast.Tuple)) and value.elts and git(value.elts[0]):
            return (string(value.elts[1]) if len(value.elts) > 1 else '') or 'dynamic'
        if isinstance(value, ast.Name) and value.id not in seen:
            return next((kind for item in bindings.get(value.id, ())
                         if (kind := command(item, (*seen, value.id)))), '')
        return ''

    hits = set()
    for node in statements:
        if not isinstance(node, ast.Call) or not node.args:
            continue
        fun = node.func
        launches = (isinstance(fun, ast.Name) and fun.id in imports
                    or isinstance(fun, ast.Attribute) and isinstance(fun.value, ast.Name)
                    and fun.value.id in modules and fun.attr in SUBPROCESS | EXEC
                    or isinstance(fun, ast.Subscript) and string(fun.slice) == 'capture')
        if launches and (kind := command(node.args[0])):
            hits.add((node.lineno, kind))
    return sorted(hits)


def source_hits(path, text):
    """Find literal/raw starts; generated shell and dynamic identities also need traces."""
    if path.endswith('.py') or re.match(r'#!.*python', text):
        return python_hits(path, text)
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        if words and words[0] in ('exec', 'command'):
            words.pop(0)
        if words and (words[0] in ('$DEN_GIT', '${DEN_GIT}', 'git', 'git-receive-pack', 'git-upload-pack')
                      or os.path.basename(words[0]) == 'git'):
            hits.append((n, words[1] if len(words) > 1 else 'dynamic'))
    return hits


def source_inventory(tools):
    """Keep each outstanding path/count, not a blanket exemption for its file."""
    outstanding = {}
    for path in sorted(tools.iterdir()):
        if not path.is_file():
            continue
        text = path.read_text(errors='replace')
        if path.suffix != '.py' and not text.startswith('#!'):
            continue
        found = source_hits(path.name, text)
        if found:
            outstanding[path.name] = dict(sorted(Counter(kind for _, kind in found).items()))
    return outstanding


def source_changes(found, held):
    """Report changes either way, so fixed launch paths leave the inventory."""
    for tool in sorted(set(found) | set(held)):
        live = found.get(tool, {})
        previous = held.get(tool, {})
        for kind in sorted(set(live) | set(previous)):
            now, then = live.get(kind, 0), previous.get(kind, 0)
            if now != then:
                yield f'{tool}: {kind} raw launches, recorded {then}, found {now}'


def trace_launches(path, git):
    """Only top-level pinned Git; a recursive child inherits its parent's policy."""
    starts = 0
    unsafe = []
    with path.open(encoding='utf-8', errors='replace') as records:
        for line in records:
            event = json.loads(line)
            argv = event.get('argv', [])
            if event.get('event') != 'start' or not argv or '/' in event['sid']:
                continue
            if argv[0] != git and os.path.basename(argv[0]) != 'git':
                continue
            starts += 1
            if tuple(argv[1:1 + len(FLAGS)]) != FLAGS:
                unsafe.append(argv)
    return starts, unsafe


def subcommand(argv):
    if not argv:
        return ''
    name = os.path.basename(argv[0])
    if name in ('git-receive-pack', 'git-upload-pack'):
        return name.removeprefix('git-')
    if name != 'git':
        return ''
    index = 1
    while index < len(argv):
        value = argv[index]
        if value in ('-C', '-c', '--config-env', '--git-dir', '--work-tree'):
            index += 2
        elif value.startswith('--') and value != '--version':
            index += 1
        else:
            return value
    return ''


def receiver_events(path):
    """Read the actual service command and any local Trace2 parameters."""
    receivers = {}
    values = {}
    with path.open(encoding='utf-8', errors='replace') as records:
        for line in records:
            event = json.loads(line)
            sid = event.get('sid')
            if event.get('event') == 'start':
                argv = event.get('argv', [])
                if subcommand(argv) == 'receive-pack':
                    receivers[sid] = argv[-1]
            elif event.get('event') == 'def_param' and event.get('scope') == 'local':
                values.setdefault(sid, {})[event['param']] = event['value']
    return [(target, values.get(sid, {})) for sid, target in receivers.items()]


def trace_receivers(path):
    return [(target, receiver_problems(values)) for target, values in receiver_events(path)]


def audit_receivers(trace, cwd, owned, read_local):
    """Verify actual bare receivers, with an on-disk check for omitted events."""
    count, reads, problems = 0, 0, []
    for raw, values in receiver_events(trace):
        count += 1
        # The shell form is a single quoted path; a literal path with spaces
        # arrives as one argv word and must not be split.
        if raw.startswith("'") and raw.endswith("'"):
            raw, = shlex.split(raw)
        target = (cwd / raw).resolve()
        if not target.is_relative_to(owned.resolve()) or target == owned.resolve():
            problems.append('outside owned fixtures')
            continue
        # Some service launches produce start events without local def_param
        # events. Read the very repository that appeared in the service's argv,
        # never the source worktree, and do not replace a value Git did report.
        if any(key not in values for key in (*SETTINGS, 'core.bare')):
            local = read_local(target)
            if local.get('core.bare') != 'true':
                problems.append('not bare')
                continue
            reads += 1
            values = {**local, **values}
        if values.get('core.bare') != 'true':
            problems.append('not bare')
            continue
        problems.extend(receiver_problems(values))
    return count, reads, problems


def receiver_problems(values):
    return [key for key, want in SETTINGS.items() if values.get(key) != want]
