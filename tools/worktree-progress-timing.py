#!/usr/bin/env python3
"""Add a handful of phase timestamps to a private test snapshot, never the shipped program.

Each mark is `name monotonic_ns wall_ms`. The monotonic reading counts from an
anchor private to the process, so it only measures spans inside the child. The
wall clock is the one reading the test runner shares with the child; it places
a mark on the runner's own receipt timeline."""
from pathlib import Path
import re
import sys

MARK = '''
fn progress_fixture_mark(name: str) {
    let path = env_get("DEN_TEST_PROGRESS_TIMING") else |_| { return }
    let now = time.monotonic_ns()
    let wall = time.unix_ms()
    fs.append_text(path, "{name} {now} {wall}\\n") else |_| {}
}
'''


def replace(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def before(text, anchor, name):
    indent = anchor[:len(anchor) - len(anchor.lstrip())]
    return replace(text, anchor, indent + f'progress_fixture_mark("{name}")\n' + anchor)


def around(text, line, name):
    indent = line[:len(line) - len(line.lstrip())]
    return replace(text, line, indent + f'progress_fixture_mark("{name}-begin")\n' + line +
                   '\n' + indent + f'progress_fixture_mark("{name}-end")')


def call(text, prefix, name):
    parts = re.findall(r'^    ' + prefix + r'\([^?]+?\)\?', text, re.M)
    assert len(parts) == 1, (prefix, parts)
    return around(text, parts[0], name)


def overlay(root):
    p = root / 'src/worktree/scan.lu'
    text = replace(p.read_text(), 'use std.fs\n', 'use std.fs\nuse std.time\n')
    anchor = '    let mark = warnings.len\n'
    text = replace(text, anchor, '    progress_fixture_mark("walk-begin")\n'
                   '    defer progress_fixture_mark("walk-end")\n    var timing_read_seen = false\n' + anchor)
    anchor = '                    file = read_file(ctx, file.path, prior)?'
    text = replace(text, anchor, '                    if !timing_read_seen {\n'
                   '                        progress_fixture_mark("walk-first-read")\n'
                   '                        timing_read_seen = true\n                    }\n' + anchor)
    p.write_text(text + MARK)
    p = root / 'src/worktree/commands.lu'
    text = call(p.read_text(), r'let plan = plan_stage_paths', 'add-stage')
    text = around(text, '    if !options.dry_run && plan.changed.len > 0 {\n'
                  '        let edits = index.stage_edited_terminal(mut tx.value, plan.staged, plan.removed)?\n'
                  '        settle_young(ctx, mut tx)\n'
                  '        index.commit_edited_terminal(mut tx, edits)?\n'
                  '    }', 'add-index')
    p.write_text(text)
    p = root / 'src/stash/command.lu'
    text = replace(p.read_text(), 'use std.fs\n', 'use std.fs\nuse std.time\n')
    text = around(text, '    let scan = worktree.scan_index_with_warnings(ctx, refresh.value, false, mut warnings)?', 'stash-scan')
    text = around(text, '    commit.refresh_index(mut refresh.value, scan.files)?\n    worktree.commit_index(ctx, mut refresh)?', 'stash-index')
    text = call(text, r'let entry = construct_counted', 'stash-objects')
    text = before(text, '    publish(ctx, entry) else |e| match e {', 'stash-ref-begin')
    text = before(text, '    let tree = copy scan.head_entries', 'stash-ref-end')
    text = before(text, '    worktree.transition(ctx, mut tx.value, tree, "hard")?', 'stash-reset-begin')
    text = before(text, '    orig_head(ctx, entry.head)?', 'stash-reset-end')
    p.write_text(text + MARK)
    p = root / 'src/stash/snapshot.lu'
    text = call(p.read_text(), r'let index_tree = write_trees', 'stash-index-tree')
    text = call(text, r'let work_tree = write_trees', 'stash-work-tree')
    text = before(text, '    let index_commit = object.write_object(', 'stash-index-commit-begin')
    text = before(text, '    // W records the worktree', 'stash-index-commit-end')
    text = before(text, '    let worktree_commit = object.write_object(', 'stash-work-commit-begin')
    text = before(text, '    Snapshot {\n        head: copy head.commits[0],', 'stash-work-commit-end')
    p.write_text(text)


if __name__ == '__main__':
    overlay(Path(sys.argv[1]))
