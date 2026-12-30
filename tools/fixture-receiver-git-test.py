#!/usr/bin/env python3
"""A real Git receiver and its configuration, as the launcher observes it."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
fixture = runpy.run_path(str(ROOT / 'tools/fixture-git.py'))
audit = runpy.run_path(str(ROOT / 'tools/fixture-git-audit.py'))
git = os.environ['DEN_GIT']


def test():
    (ROOT / 'target').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fixture-real-receiver-', dir=ROOT / 'target') as scratch:
        owned = Path(scratch)
        source = owned / 'source'
        source.mkdir()
        target = fixture['create_receiver'](git, owned / 'remote.git')
        trace = owned / 'push.jsonl'

        def send(*args, trace_path=None):
            env = dict(os.environ)
            if trace_path is not None:
                env.update(GIT_TRACE2_EVENT=str(trace_path), GIT_TRACE2_CONFIG_PARAMS='core.bare,gc.auto,maintenance.auto,receive.autogc')
            subprocess.run(fixture['git_argv'](git, *args), cwd=source, env=env, check=True, capture_output=True)

        def read_config(path):
            command = fixture['git_argv'](git, '--git-dir', str(path), 'config', '--local', '--no-includes', '--null', '--list')
            raw = subprocess.check_output(command, cwd=owned)
            return dict(item.split('\n', 1) for item in raw.decode().split('\0') if item)

        send('init', '-q', '-b', 'main')
        send('commit', '-q', '--allow-empty', '-m', 'fixture')
        send('push', '-q', target.as_uri(), 'HEAD:refs/heads/main', trace_path=trace)
        events = [json.loads(line) for line in trace.read_text().splitlines()]
        receivers = [e for e in events if e.get('event') == 'start' and audit['subcommand'](e.get('argv', [])) == 'receive-pack']
        assert len(receivers) == 1 and receivers[0]['argv'][-1].strip("'") == str(target), receivers
        local = read_config(target)
        assert local['core.bare'] == 'true' and not audit['receiver_problems'](local), local
        # The service may report a different startup context. Keep the real
        # receiver argv but demonstrate that its own config decides the result.
        sid = receivers[0]['sid']
        events.append(dict(event='def_param', sid=sid, scope='local', param='core.bare', value='false'))
        trace.write_text(''.join(json.dumps(e) + '\n' for e in events))
        outcome = audit['audit_receivers'](trace, source, owned, read_config)
        assert outcome == (1, 1, []), ('constructor-created bare receiver refused', outcome)
        subprocess.run(fixture['git_argv'](git, 'config', '--local', '--unset', 'receive.autogc'), cwd=target, check=True)
        outcome = audit['audit_receivers'](trace, source, owned, read_config)
        assert outcome == (1, 1, ['receive.autogc']), ('missing real receiver config was not named', outcome)


if __name__ == '__main__':
    test()
    print('PASS real fixture receiver: on-disk bare config wins; missing receive.autogc is named', flush=True)
