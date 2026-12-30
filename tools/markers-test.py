#!/usr/bin/env python3
"""markers-test: every tool that counts den's work in a marked copy of the source still marks it, and in the same places.

Such a tool copies src/, finds places in it by their text, and puts counters there. When the source moves on, a marker
can raise, which stops a gate hours in; or find nothing, or another place, and then a count is wrong and nobody is told.
This check runs each marker alone on the tree, in seconds: compilers and Git are replaced by a stub that answers
success. What it inserts must be what tests/markers.json holds: the lines, and for each the file and the function it
stands in.

    python3 -I tools/markers-test.py              the gate
    python3 -I tools/markers-test.py --record     write tests/markers.json from this tree, to be read in review

A marker is a function of a tool named mark, marked, mark_..., instrument, plant or stage, in a file that names .lu
files. A new one fails until it is recorded, and so does a record without its marker. Before the tree, a self-test
holds the verdict itself: a marker that raises, one that inserts nothing, one that inserts into another function, one
too many and one too few must each be named, and a sound one must pass.

What it does not see: a marker of another name, a line that moved within its function, and whether the marked source
compiles. The tools find that themselves.
"""
import collections
import difflib
import inspect
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HELD = 'tests/markers.json'
NAMED = re.compile(r'(?m)^def (marked|mark(?:_\w+)?|instrument|plant|stage)\(')
FUNCTION = re.compile(r'\s*(?:pub )?fn (\w+)')
CALLS = ('run', 'check_call', 'check_output', 'call')


class Answered:
    """What a stubbed command returns: success, and no output."""
    returncode = 0

    def __init__(self, text):
        self.stdout = self.stderr = '' if text else b''

    def check_returncode(self):
        pass


def stub(*argv, **options):
    return Answered(options.get('text') or options.get('universal_newlines'))


def inserted(before, after):
    """The lines of after that before lacks, each with the function it stands in."""
    old, new, found = before.splitlines(), after.splitlines(), []
    for tag, _, _, first, last in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag in ('insert', 'replace'):
            for at in range(first, last):
                inside = next((m[1] for m in map(FUNCTION.match, reversed(new[:at + 1])) if m), '-')
                if new[at].strip():
                    found.append([inside, new[at].strip()])
    return found


def markers(root):
    for tool in sorted((root / 'tools').glob('*.py')):
        text = tool.read_text()
        if tool.name != Path(__file__).name and '.lu' in text:
            for name in NAMED.findall(text):
                yield tool, name


def run(root, tool, name, scratch):
    """{file: [[function, line], ...]} for one marker on root's src/."""
    function = runpy.run_path(str(tool), run_name='marker')[name]
    copy = scratch / 'copy'
    needed = [p for p in inspect.signature(function).parameters.values() if p.default is p.empty]
    if needed[0].name.startswith('src'):
        shutil.copytree(root / 'src', copy)
    kept = {call: getattr(subprocess, call) for call in CALLS}
    try:
        for call in CALLS:
            setattr(subprocess, call, stub)
        try:
            function(copy, *['true'] * (len(needed) - 1))
        except FileNotFoundError:
            # Some want their directory made, others make it.
            if copy.exists():
                raise
            copy.mkdir()
            function(copy, *['true'] * (len(needed) - 1))
    finally:
        for call in CALLS:
            setattr(subprocess, call, kept[call])
    sources = {str(p.relative_to(root / 'src')): p for p in (root / 'src').rglob('*.lu')}
    base = copy / 'src' if (copy / 'src').is_dir() else copy
    found = {}
    for path in sorted(base.rglob('*.lu')):
        rel = str(path.relative_to(base))
        old = sources[rel].read_text() if rel in sources else ''
        lines = inserted(old, path.read_text()) if old != path.read_text() else []
        if lines:
            found[rel] = lines
    return found


def verdict(got, held):
    """What is wrong with a marker that inserted got, where held is recorded; '' when nothing is."""
    if isinstance(got, str):
        return got
    if not got:
        return 'inserts nothing'
    if held is None:
        return 'is not recorded: read what it inserts, then --record'
    count = lambda all_: collections.Counter((f, *line) for f in all_ for line in all_[f])
    have, want = count(got), count(held)
    more, less = sorted((have - want).elements()), sorted((want - have).elements())
    if less:
        file, inside, line = less[0]
        other = next((h for h in more if h[2] == line), None)
        if other:
            return 'inserts %r into %s of %s, not %s of %s' % (line[:80], other[1], other[0], inside, file)
        return 'no longer inserts %r into %s of %s' % (line[:80], inside, file)
    if more:
        return 'inserts %d lines, not %d: also %r into %s of %s' % (
            sum(have.values()), sum(want.values()), more[0][2][:80], more[0][1], more[0][0])
    return ''


def judge(root, held, record=False):
    """(what every marker inserts, [(marker, what is wrong)]) for root."""
    made, wrong = {}, []
    os.environ.setdefault('DEN_GIT', shutil.which('true') or '/usr/bin/true')
    for tool, name in markers(root):
        key = '%s %s' % (tool.name, name)
        with tempfile.TemporaryDirectory() as scratch:
            try:
                got = run(root, tool, name, Path(scratch))
            except (Exception, SystemExit) as error:
                got = '%s: %s' % (type(error).__name__, ' '.join(str(error).split())[:200])
        if not isinstance(got, str):
            made[key] = got
        said = verdict(got, got if record and got else held.get(key))
        if said:
            wrong.append((key, said))
    wrong += [(key, 'is recorded, but there is no such marker') for key in held if key not in dict(wrong) and key not in made and not record]
    return made, wrong


def written(made):
    """The record, a line of it for each line inserted."""
    files = lambda one: ',\n'.join('  %s: [\n%s\n  ]' % (json.dumps(f), ',\n'.join('   ' + json.dumps(line) for line in one[f])) for f in sorted(one))
    return '{\n' + ',\n'.join(' %s: {\n%s\n }' % (json.dumps(key), files(made[key])) for key in sorted(made)) + '\n}\n'


def self_test():
    """Each way a marker can fail is named, on a tree of two functions and one tool."""
    source = 'fn first() {\n    let a = 1\n}\n\nfn second() {\n    let b = 2\n}\n'
    tool = ("from pathlib import Path\nimport shutil\nROOT = Path(__file__).resolve().parents[1]\n\n\ndef mark(dst):\n"
            "    tree = Path(shutil.copytree(ROOT / 'src', dst))\n    path = tree / 'one.lu'\n    text = path.read_text()\n%s"
            "    path.write_text(text.replace('    let a = 1\\n', '    count()\\n    let a = 1\\n'))\n    return tree\n")
    plain, strict = tool % '', tool % "    assert 'let a = 1' in text, 'no place to count'\n"
    cases = [('', source, plain),
             ('inserts nothing', source.replace('let a = 1', 'let a = 3'), plain),
             ('AssertionError: no place to count', source.replace('let a = 1', 'let a = 3'), strict),
             ('into second of one.lu, not first', source.replace('let a = 1', 'let a = 3').replace('let b = 2', 'let a = 1'), plain),
             ('inserts 2 lines, not 1', source.replace('let b = 2', 'let a = 1'), plain),
             ('no longer inserts', source, plain.replace('count()', 'tally()'))]
    held = {'one-test.py mark': {'one.lu': [['first', 'count()']]}}
    for want, text, script in cases:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for path, data in (('src/one.lu', text), ('tools/one-test.py', script)):
                (root / path).parent.mkdir(exist_ok=True)
                (root / path).write_text(data)
            _, wrong = judge(root, held)
            unknown = judge(root, {})[1]
        said = wrong[0][1] if wrong else ''
        if len(wrong) != bool(want) or want not in said:
            return 'wanted %r, said %r' % (want, said)
        if not want and (len(unknown) != 1 or 'not recorded' not in unknown[0][1]):
            return 'a marker without a record passed'
    return ''


def main():
    said = self_test()
    if said:
        print('FAIL markers-self-test: ' + said)
        return 1
    record, path = '--record' in sys.argv[1:], ROOT / HELD
    held = json.loads(path.read_text()) if path.exists() else {}
    made, wrong = judge(ROOT, held, record)
    for key, said in wrong:
        print('FAIL markers %s: %s' % (key, said))
    if record and not wrong:
        path.write_text(written(made))
        print('recorded %d markers in %s' % (len(made), HELD))
    if wrong:
        return 1
    print('PASS markers: %d markers insert %d lines where they are recorded; self-test named five breaks' % (
        len(made), sum(len(lines) for files in made.values() for lines in files.values())))
    return 0


if __name__ == '__main__':
    sys.exit(main())
