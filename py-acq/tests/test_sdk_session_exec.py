"""Actual run_exec routing with synthetic locked admission and worker transport."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from acq_py import fresh_launch, kit_msb, msb, sdk_exec, state
from acq_py.commands import common, sdk_session_exec as route, session


@pytest.fixture
def admission(monkeypatch):
    record = {'agent': 'shell', 'workspace': '/guest space'}
    observed = []
    monkeypatch.setattr(session, '_session_readiness', lambda *args: None)
    monkeypatch.setattr(fresh_launch, 'require_session_backend', lambda: None)
    monkeypatch.setattr(route.lock, 'sandbox_lock', lambda *args: nullcontext())
    monkeypatch.setattr(msb, 'store_shared', lambda: nullcontext())
    monkeypatch.setattr(fresh_launch, 'session_guard_locked', lambda *args: None)
    monkeypatch.setattr(state, 'record_read', lambda *args: record)
    monkeypatch.setattr(common, '_trusted_gate', lambda *args: None)
    monkeypatch.setattr(common, '_recorded_workspaces_failure', lambda *args: None)
    monkeypatch.setattr(fresh_launch, '_inspect', lambda *args:
        dict(created_at='created', active_config={}, status='Running'))
    monkeypatch.setattr(fresh_launch, '_session_instance', lambda *args: 'instance')
    monkeypatch.setattr(fresh_launch, 'resolved_home', lambda *args: '/msb')
    monkeypatch.setattr(session, 'session_env', lambda *args: ['EMAIL=test'])
    monkeypatch.setattr(session.ssh_agent, 'recorded_sock', lambda *args: None)
    monkeypatch.setattr(kit_msb, 'session_env', lambda *args: [])
    monkeypatch.setattr(msb, 'held_read', lambda *args: msb.HeldRecord('vm'))
    monkeypatch.setattr(msb, 'start_directory', lambda *args: None)
    monkeypatch.setattr(session, 'prepare_session', lambda *args: pytest.fail('CLI guest setup'))
    monkeypatch.setattr(fresh_launch, '_acknowledge_foreground', lambda *args, **kwargs:
        pytest.fail('interactive foreground'))
    def exec(name, argv, cwd, env, **kwargs):
        kwargs['recheck']()
        observed.append((name, argv, cwd, env))
        return sdk_exec.ExecResult(23, b'guest stdout\xff', b'guest stderr')
    monkeypatch.setattr(sdk_exec, 'run', exec)
    return record, observed


def test_run_exec_routes_shell_without_fresh_profile(admission, monkeypatch, capfd):
    record, observed = admission
    monkeypatch.setattr(fresh_launch, 'existing_profile', lambda *args: pytest.fail('profile'))
    monkeypatch.setattr(fresh_launch, '_prepare_locked', lambda *args: pytest.fail('prepare'))
    rc = session.run_exec(SimpleNamespace(name='vm', cmd=['printf', 'a b']), True, 'msb')
    out, err = capfd.readouterr()
    assert rc == 23 and json.loads(out)['data']['exit_code'] == 23
    assert 'guest stdout' in err and 'guest stderr' in err
    assert observed == [('vm', ['printf', 'a b'], '/guest space', {'HOME': '/home/agent', 'EMAIL': 'test'})]


def test_missing_host_record_refuses_before_worker(admission, monkeypatch, capfd):
    monkeypatch.setattr(state, 'record_read', lambda *args: None)
    assert session.run_exec(SimpleNamespace(name='vm', cmd=['true']), True, 'msb') != 0
    assert not admission[1]
    assert 'host state record' in capfd.readouterr().out


def test_trust_refusal_precedes_worker(admission, monkeypatch):
    monkeypatch.setattr(common, '_trusted_gate', lambda *args: 1)
    assert session.run_exec(SimpleNamespace(name='vm', cmd=['true']), False, 'msb') == 1
    assert not admission[1]


def test_fresh_profile_prepares_before_exec(admission, monkeypatch, capfd):
    from contextlib import contextmanager
    record, observed = admission
    record['agent'] = 'opencode'
    events = []
    monkeypatch.setattr(fresh_launch, 'existing_profile', lambda *args: events.append('profile'))
    @contextmanager
    def prepare(name):
        events.append('prepare')
        yield lambda: events.append('prepared-check'), '/public/ca.crt'
        events.append('release-ca')
    monkeypatch.setattr(fresh_launch, '_prepare_locked', prepare)
    assert session.run_exec(SimpleNamespace(name='vm', cmd=['true']), False, 'msb') == 23
    assert events == ['profile', 'prepare', 'prepared-check', 'release-ca']
    assert observed[0][3]['SSL_CERT_FILE'] == '/public/ca.crt'
    capfd.readouterr()


def test_changed_host_record_refuses(admission, monkeypatch, capfd):
    count = []
    record, observed = admission
    def read(*args):
        count.append(True)
        return record if len(count) == 1 else {**record, 'workspace': '/changed'}
    monkeypatch.setattr(state, 'record_read', read)
    assert session.run_exec(SimpleNamespace(name='vm', cmd=['true']), True, 'msb') != 0
    assert not observed
    capfd.readouterr()


def test_malformed_generation_emits_single_refusal(admission, monkeypatch, capfd):
    from acq_py import fresh_inputs
    admission[0]['agent'] = 'opencode'
    monkeypatch.setattr(fresh_launch, 'existing_profile', lambda *args: None)
    def malformed(*args):
        raise fresh_inputs.FreshInputsError()
    monkeypatch.setattr(fresh_launch, '_prepare_locked', malformed)
    rc = session.run_exec(SimpleNamespace(name='vm', cmd=['true']), True, 'msb')
    out, err = capfd.readouterr()
    assert rc == 1 and len(out.splitlines()) == 1
    assert json.loads(out)['error']['code'] == 'validation_failed'
    assert 'Traceback' not in out + err and not admission[1]


def test_possible_custom_binding_refused_before_preparation(admission, monkeypatch, capfd):
    admission[0]['agent'] = 'opencode'
    monkeypatch.setattr(kit_msb, 'session_env', lambda *args: ['AUTH_VALUE=synthetic'])
    monkeypatch.setattr(msb, 'held_read', lambda *args: msb.HeldRecord('vm',
        possible_bindings=[dict(env='AUTH_VALUE', service='custom', host='example.test', scope='sandbox')]))
    monkeypatch.setattr(fresh_launch, 'existing_profile', lambda *args: pytest.fail('profile'))
    monkeypatch.setattr(fresh_launch, '_prepare_locked', lambda *args: pytest.fail('prepare'))
    rc = session.run_exec(SimpleNamespace(name='vm', cmd=['true']), True, 'msb')
    out, err = capfd.readouterr()
    assert rc == 1 and json.loads(out)['error']['code'] == 'validation_failed'
    assert 'synthetic' not in out + err and not admission[1]


@pytest.mark.parametrize('kind', ['provider', 'kit', 'attribute'])
def test_profile_error_is_sanitized(admission, monkeypatch, capfd, kind):
    from acq_py import kits, kitspec
    errors = {'provider': kits.ProviderSelectionError, 'kit': kitspec.KitSelectionError,
              'attribute': AttributeError}
    admission[0]['agent'] = 'opencode'
    def malformed(*args):
        raise errors[kind]('private-diagnostic-canary')
    monkeypatch.setattr(fresh_launch, 'existing_profile', malformed)
    assert session.run_exec(SimpleNamespace(name='vm', cmd=['true']), True, 'msb') == 1
    out, err = capfd.readouterr()
    assert len(out.splitlines()) == 1 and json.loads(out)['error']['code'] == 'validation_failed'
    assert 'private-diagnostic-canary' not in out + err and not admission[1]
