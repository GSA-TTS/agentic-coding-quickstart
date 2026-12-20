"""Installed selection and identity inspection stay fail-closed and offline."""

import json
import subprocess
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

from acq_py import sdk_context_runtime as runtime
from acq_py import sdk_guest_preparation as guest
from acq_py import sdk_selection as selection
from acq_py.runtime_preparation import InvocationIdentity, PreparationError


def test_unbuilt_checkout_refuses(monkeypatch):
    monkeypatch.delitem(sys.modules, 'acq_py._build_info', raising=False)
    with pytest.raises(PreparationError, match='no CLI fallback'):
        selection.select_runtime()


def test_installed_template_uses_authenticated_build_identity(monkeypatch):
    monkeypatch.setitem(sys.modules, 'acq_py._build_info', SimpleNamespace(
        SDK_MANIFEST_SHA256='1' * 64, SDK_PLATFORM='linux-aarch64'))
    monkeypatch.setattr(selection.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(selection.platform, 'machine', lambda: 'aarch64')
    seen = []
    def verified(root, digest, target):
        config = runtime.SDKContextRuntimeConfig(str(root / 'sdk'), digest,
            str(root / 'sdk/microsandbox/_bundled/bin/msb'), '', '', '')
        seen.append(config)
        return config
    monkeypatch.setattr(selection, 'verify_layout', verified)
    monkeypatch.setattr(selection, 'require_no_managed_policy', lambda: None)
    config = selection.select_runtime()
    assert config.manifest_sha256 == '1' * 64 and config.home == ''
    assert config.payload_root.endswith('/py-acq/sdk')
    assert config.msb_path.endswith('/microsandbox/_bundled/bin/msb')
    assert seen == [config]


@pytest.mark.parametrize('bad', ['windows-x86_64', 'linux-x86_64'])
def test_wrong_platform_refuses(monkeypatch, bad):
    monkeypatch.setitem(sys.modules, 'acq_py._build_info', SimpleNamespace(
        SDK_MANIFEST_SHA256='1' * 64, SDK_PLATFORM=bad))
    monkeypatch.setattr(selection.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(selection.platform, 'machine', lambda: 'aarch64')
    monkeypatch.setattr(selection, '_payload', lambda config: pytest.fail('wrong platform verified'))
    with pytest.raises(PreparationError):
        selection.select_runtime()


@pytest.mark.parametrize('document', [
    {'ok': True, 'id': '', 'name': 'box', 'status': 'running'},
    {'ok': True, 'id': 'native', 'name': 'other', 'status': 'running'},
    {'ok': True, 'id': 'native', 'name': 'box', 'status': 'stopped'},
    {'ok': False, 'uncertain': True, 'stdout': ''},
])
def test_inspection_protocol_refuses(document, monkeypatch):
    monkeypatch.setattr(guest, '_child', lambda *args: json.dumps(document).encode())
    config = runtime.SDKContextRuntimeConfig('/payload', '1' * 64, '/msb', '/fw', '/home', '/config')
    with pytest.raises(PreparationError):
        guest.inspect_identity(config, 'box')


@pytest.mark.parametrize('after', ['native', 'replacement'])
def test_identity_is_rechecked_before_clearing_quarantine(tmp_path, monkeypatch, after):
    config = runtime.SDKContextRuntimeConfig('/payload', '1' * 64, '/msb', '/fw', '', '/config')
    monkeypatch.setattr(guest, 'runtime_config', lambda: config)
    ids = iter(['native', after])
    monkeypatch.setattr(guest, 'inspect_identity', lambda *args: next(ids))
    events = []
    monkeypatch.setattr(guest, '_persist_quarantine', lambda name: events.append('quarantine'))
    monkeypatch.setattr(guest, '_clear_quarantine', lambda name: events.append('clear'))

    def child(request, selected, timeout):
        assert selected == replace(config, home=str(tmp_path))
        assert json.loads(request)['target_id'] == 'native'
        return b'{"ok":true,"uncertain":false,"stdout":"{\\"sourceOutcome\\":\\"live\\",\\"metadataOutcome\\":\\"not-requested\\"}"}'

    monkeypatch.setattr(guest, '_child', child)
    identity = InvocationIdentity('attempt', 'instance', 'generation', '1' * 64, '2' * 64, '3' * 64)
    if after == 'replacement':
        with pytest.raises(PreparationError):
            guest.run_preparation('box', identity, recheck=lambda: None, target_home=str(tmp_path))
        assert events == ['quarantine']
    else:
        guest.run_preparation('box', identity, recheck=lambda: None, target_home=str(tmp_path))
        assert events == ['quarantine', 'clear']


def test_inspection_worker_flushes_before_immediate_exit():
    program = '''
import io,json,os,sys
from acq_py import sdk_preparation_worker as worker
worker.inspect_target=lambda request: {"ok":True,"id":"native","name":"box","status":"running"}
sys.stdin=io.TextIOWrapper(io.BytesIO(json.dumps({"operation":"inspect","config":{},"name":"box"}).encode()))
os._exit(worker.main())
'''
    result = subprocess.run([sys.executable, '-c', program], capture_output=True, timeout=10)
    assert result.returncode == 0
    assert json.loads(result.stdout)['id'] == 'native'


@pytest.mark.parametrize('defect', ['config', 'executable', 'firmware'])
def test_layout_verifier_rejects_unusable_installed_payload(tmp_path, monkeypatch, defect):
    from test_sdk_payload_builder import builder, files
    payload = files()
    payload['microsandbox/_bundled/lib/libkrunfw.so.5.6.1'] = b'firmware'
    digest = builder.write_payload(payload, tmp_path / 'sdk')
    config = tmp_path / 'sdk-config.json'
    config.write_text('{}')
    config.chmod(0o600)
    if defect == 'config':
        config.write_text('{"home":"elsewhere"}')
    elif defect == 'executable':
        (tmp_path / 'sdk/microsandbox/_bundled/bin/msb').chmod(0o600)
    else:
        (tmp_path / 'sdk/microsandbox/_bundled/lib/libkrunfw.so.5.6.1').unlink()
    with pytest.raises(ValueError):
        selection.verify_layout(tmp_path, digest, 'linux-aarch64')


@pytest.mark.parametrize('value', ['relative/sandboxes/box', '/home/other/box',
                                  '/home/sandboxes/other', '/home/../home/sandboxes/box'])
def test_resolved_home_refuses_bad_layout_even_with_custom_ca(value):
    from acq_py.fresh_launch_profile import resolved_home
    from acq_py.msb import MsbError
    document = {'storage': {'path': value}, 'active_config': {
        'network': {'tls': {'intercept_ca': {'cert_path': '/approved/public.crt'}}}}}
    with pytest.raises(MsbError):
        resolved_home('box', document)


def test_resolved_home_refuses_conflicting_override(tmp_path, monkeypatch):
    from acq_py.fresh_launch_profile import resolved_home
    from acq_py.msb import MsbError
    monkeypatch.setenv('MSB_HOME', str(tmp_path / 'other'))
    with pytest.raises(MsbError):
        resolved_home('box', {'storage': {'path': str(tmp_path / 'sandboxes/box')}})
