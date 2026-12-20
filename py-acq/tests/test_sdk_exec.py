"""Synthetic bounded exec evidence, never native qualification."""

import asyncio
import base64
import json
from types import SimpleNamespace

import pytest

from acq_py import sdk_exec, sdk_guest_preparation, sdk_preparation as sdk
from acq_py import sdk_exec_worker as worker
from acq_py.runtime_preparation import PreparationError
from sdk_preparation_helpers import Handle, Kind, Sandbox, exited, output, started
from sdk_preparation_helpers import types as types


def test_opaque_argv_cwd_and_byte_streams(monkeypatch):
    async def scenario():
        sandbox = Sandbox(Handle([started(), output(b'\xff\x00'),
            output([128, 10], Kind.STDERR), exited(17), None]))
        sandbox.id, sandbox.name = 'native', 'vm'
        async def get(name):
            return sandbox
        async def ping():
            return None
        sandbox.ping = ping
        loaded = SimpleNamespace(config=SimpleNamespace(home='/home/msb'),
            context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
        monkeypatch.setattr(worker, 'require_loaded_context', lambda loaded: None)
        state = sdk.CleanupState()
        result = await worker.execute_context(loaded, 'vm', 'native', '/home/msb',
            ['printf', '$(host-command)', 'a b'], '/guest space', {'EMAIL': 'test'}, state,
            timeout=0.5)
        assert result['exit_code'] == 17
        assert base64.b64decode(result['stdout']) == b'\xff\x00'
        assert base64.b64decode(result['stderr']) == b'\x80\n'
        assert sandbox.calls[0][:2] == ('printf', ['$(host-command)', 'a b'])
        assert sandbox.calls[0][2]['cwd'] == '/guest space'
        assert sandbox.calls[0][2]['user'] == 'agent'
        assert sandbox.calls[0][2]['tty'] is False
        assert state == sdk.CleanupState(True, True, True, True, False)
    asyncio.run(scenario())


@pytest.fixture
def parent(monkeypatch):
    from acq_py.sdk_context_runtime import SDKContextRuntimeConfig
    config = SDKContextRuntimeConfig('/payload', '1'*64, '/payload/msb', '/payload/fw',
                                     '/home/msb', '/config')
    events = []
    monkeypatch.setattr(sdk_guest_preparation, 'runtime_config', lambda: config)
    monkeypatch.setattr(sdk_guest_preparation, 'inspect_identity',
        lambda *args: events.append('inspect') or 'native')
    monkeypatch.setattr(sdk_guest_preparation, '_persist_quarantine',
        lambda *args: events.append('quarantine'))
    monkeypatch.setattr(sdk_guest_preparation, '_clear_quarantine',
        lambda *args: events.append('clear'))
    monkeypatch.setattr(sdk_exec.kit_msb, 'hc_has', lambda *args: False)
    return config, events


def reply(**kwargs):
    return json.dumps(dict(ok=True, uncertain=False, started=True, terminal=True,
        closed=True, exit_code=19, stdout='AP8=', stderr='gAo=', **kwargs)).encode()


def test_parent_rechecks_then_clears(parent, monkeypatch):
    config, events = parent
    def child(request, config, timeout, **kwargs):
        assert events[-1] == 'quarantine'
        doc = json.loads(request)
        assert doc['operation'] == 'exec' and doc['argv'] == ['printf', 'a b']
        assert kwargs['max_output_bytes'] > 4096
        return reply()
    monkeypatch.setattr(sdk_guest_preparation, '_child', child)
    result = sdk_exec.run('vm', ['printf', 'a b'], '/guest', {},
        target_home=config.home, recheck=lambda: events.append('check'))
    assert result == sdk_exec.ExecResult(19, b'\x00\xff', b'\x80\n')
    assert events[-4:] == ['check', 'inspect', 'check', 'clear']


@pytest.mark.parametrize('failure', ['cancel', 'bad', 'oversized', 'identity'])
def test_parent_uncertainty_retains(parent, monkeypatch, failure):
    config, events = parent
    def child(*args, **kwargs):
        if failure == 'cancel':
            raise KeyboardInterrupt
        if failure == 'bad':
            return b'{"ok":true}'
        if failure == 'oversized':
            return b'x' * (sdk_exec.MAX_REPLY_BYTES + 1)
        monkeypatch.setattr(sdk_guest_preparation, 'inspect_identity', lambda *args: 'replacement')
        return reply()
    monkeypatch.setattr(sdk_guest_preparation, '_child', child)
    with pytest.raises(KeyboardInterrupt if failure == 'cancel' else PreparationError):
        sdk_exec.run('vm', ['true'], '/guest', {}, target_home=config.home, recheck=lambda: None)
    assert 'quarantine' in events and 'clear' not in events


@pytest.mark.parametrize('events', [[output(b'x'), exited(), None],
    [started(), exited(), output(b'x'), None], [started(), None],
    [started(), output(b'x' * (sdk_exec.MAX_OUTPUT_BYTES + 1)), exited(), None]])
def test_bad_events_do_not_authorize_success(events):
    async def scenario():
        stream = worker.ExecStream(Kind, sdk_exec.MAX_OUTPUT_BYTES, sdk.CleanupState())
        with pytest.raises(PreparationError):
            await sdk._execute(stream, Sandbox(Handle(events)), ('true',), {}, None, .1, .1)
    asyncio.run(scenario())


def test_credentials_never_enter_request(parent, monkeypatch):
    config, events = parent
    monkeypatch.setattr(sdk_guest_preparation, '_child', lambda *a, **k: pytest.fail('dispatch'))
    with pytest.raises(PreparationError):
        sdk_exec.run('vm', ['true'], '/guest', {'USAI_API_KEY': 'synthetic'},
            target_home=config.home, recheck=lambda: None)
    assert 'quarantine' not in events


@pytest.mark.parametrize('program', ['import time; time.sleep(60)',
    "import sys; sys.stdout.write('x'*10000); sys.stdout.flush()"])
def test_exec_child_deadline_or_protocol_cap_reaps(monkeypatch, program):
    import subprocess
    import sys
    from acq_py.sdk_context_runtime import SDKContextRuntimeConfig
    original = subprocess.Popen
    children = []
    def spawn(argv, **kwargs):
        assert set(kwargs['env']) == {'MSB_PATH', 'MSB_LIBKRUNFW_PATH', 'MSB_HOME',
            'MSB_CONFIG_PATH', 'HOME', 'LANG'}
        child = original([sys.executable, '-c', program], **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(sdk_guest_preparation.subprocess, 'Popen', spawn)
    config = SDKContextRuntimeConfig('/payload', '1'*64, '/payload/msb', '/payload/fw',
                                     '/msb', '/config')
    with pytest.raises(PreparationError):
        sdk_guest_preparation._child(b'{}', config, .1, max_output_bytes=5000)
    assert children[0].returncode is not None
    assert children[0].stdin.closed and children[0].stdout.closed


def test_missing_installed_sdk_never_uses_host_exec():
    with pytest.raises(PreparationError, match='no CLI fallback'):
        sdk_exec.run('vm', ['true'], '/guest', {}, target_home='/msb',
                     recheck=lambda: pytest.fail('unselected'))


def test_worker_replacement_before_dispatch(monkeypatch):
    async def scenario():
        sandbox = Sandbox(Handle([]))
        sandbox.id, sandbox.name = 'replacement', 'vm'
        async def get(name):
            return sandbox
        loaded = SimpleNamespace(config=SimpleNamespace(home='/msb'),
            context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
        monkeypatch.setattr(worker, 'require_loaded_context', lambda loaded: None)
        with pytest.raises(sdk.ChangedInstance):
            await worker.execute_context(loaded, 'vm', 'native', '/msb', ['true'],
                '/guest', {}, sdk.CleanupState(), timeout=.1)
        assert not sandbox.calls
    asyncio.run(scenario())


def test_cancelled_stream_attempt_kills_and_observes_terminal():
    from sdk_preparation_helpers import BLOCK
    async def scenario():
        handle = Handle([started(), BLOCK], kill_events=[exited(-9), None])
        stream = worker.ExecStream(Kind, sdk_exec.MAX_OUTPUT_BYTES, sdk.CleanupState())
        task = asyncio.create_task(sdk._execute(stream, Sandbox(handle), ('true',),
                                               {}, None, .5, .2, cwd='/guest'))
        await handle.blocked.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert handle.kills == 1 and handle.max_receivers == 1
        assert stream.state.confirmed_terminal and stream.state.closed
    asyncio.run(scenario())


def test_fixed_worker_operation_rejects_extra_fields(monkeypatch):
    from acq_py import sdk_preparation_worker
    monkeypatch.setattr(sdk_preparation_worker.sdk_context_runtime, 'load_private_sdk_context',
        lambda *args: pytest.fail('native loader'))
    with pytest.raises(ValueError):
        sdk_preparation_worker.exec_target({'operation': 'exec', 'host_command': 'bad'},
                                           sdk.CleanupState())


@pytest.mark.parametrize('changes', [{'started': False}, {'terminal': False}, {'closed': False},
    {'uncertain': True}, {'exit_code': True}, {'stdout': '!'}, {'stderr': []}])
def test_parent_rejects_malformed_terminal_fields(changes):
    doc = json.loads(reply())
    doc.update(changes)
    with pytest.raises(PreparationError):
        sdk_exec._result(json.dumps(doc).encode())


def test_subprocess_exec_protocol_exceeds_shared_preparation_cap(parent, monkeypatch):
    import subprocess
    import sys
    config, events = parent
    original = subprocess.Popen
    children = []
    doc = json.loads(reply())
    doc['stdout'] = base64.b64encode(b'x' * 6000).decode()
    program = f'import sys; sys.stdin.buffer.read(); print({json.dumps(doc)!r})'
    def spawn(argv, **kwargs):
        child = original([sys.executable, '-c', program], **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(sdk_guest_preparation.subprocess, 'Popen', spawn)
    result = sdk_exec.run('vm', ['true'], '/guest', {}, target_home=config.home,
                          recheck=lambda: events.append('check'))
    assert result.stdout == b'x' * 6000 and result.exit_code == 19
    assert events[-1] == 'clear'
    assert children[0].returncode == 0 and children[0].stdout.closed
