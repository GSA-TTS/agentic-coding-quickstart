"""Offline payload construction never imports or activates a native SDK."""

import hashlib
import importlib.util
import json
import stat
import zipfile
from pathlib import Path

import pytest

from acq_py import sdk_context_runtime as runtime

SPEC = importlib.util.spec_from_file_location(
    'build_sdk_payload', Path(__file__).resolve().parents[2] / 'scripts/build_sdk_payload.py')
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def wheel(tmp_path, members, *, mode=None):
    path = tmp_path / 'test.whl'
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in members:
            if mode is None:
                archive.writestr(name, data)
            else:
                info = zipfile.ZipInfo(name)
                info.external_attr = mode << 16
                archive.writestr(info, data)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('name', [
    '../escape', '/escape', 'microsandbox/../escape', 'other/file',
    'microsandbox/x.pth', 'microsandbox/x.pyc', 'microsandbox/a\\b',
])
def test_unsafe_wheel_paths_refused(tmp_path, name):
    path, digest = wheel(tmp_path, [(name, b'x')])
    with pytest.raises(ValueError):
        builder.wheel_members(path, digest)


@pytest.mark.parametrize('mode', [stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o600])
def test_special_wheel_members_refused(tmp_path, mode):
    path, digest = wheel(tmp_path, [('microsandbox/x', b'x')], mode=mode)
    with pytest.raises(ValueError):
        builder.wheel_members(path, digest)


def test_hash_mismatch_refuses_before_output(tmp_path):
    path, _ = wheel(tmp_path, [('microsandbox/x', b'x')])
    with pytest.raises(ValueError, match='hash'):
        builder.wheel_members(path, '0' * 64)


def test_extraction_uses_authenticated_bytes_not_reopened_path(tmp_path, monkeypatch):
    path, digest = wheel(tmp_path, [('microsandbox/x', b'approved')])
    read_bytes = Path.read_bytes

    def replaced_after_read(self):
        raw = read_bytes(self)
        if self == path:
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('microsandbox/x', b'unapproved')
        return raw

    monkeypatch.setattr(Path, 'read_bytes', replaced_after_read)
    assert builder.wheel_members(path, digest)['microsandbox/x'] == b'approved'


def test_wheel_symlink_refused(tmp_path):
    path, digest = wheel(tmp_path, [('microsandbox/x', b'x')])
    link = tmp_path / 'alias.whl'
    link.symlink_to(path)
    with pytest.raises(ValueError):
        builder.wheel_members(link, digest)


def test_oversized_member_refused(tmp_path, monkeypatch):
    path, digest = wheel(tmp_path, [('microsandbox/x', b'123')])
    monkeypatch.setattr(runtime, 'MAX_FILE', 2)
    with pytest.raises(ValueError):
        builder.wheel_members(path, digest)


def test_duplicate_members_refused(tmp_path):
    with pytest.warns(UserWarning, match='Duplicate'):
        path, digest = wheel(tmp_path, [('microsandbox/x', b'a'), ('microsandbox/x', b'b')])
    with pytest.raises(ValueError, match='duplicate'):
        builder.wheel_members(path, digest)


def files():
    return {
        'microsandbox/__init__.py': b'raise AssertionError("never import")',
        'microsandbox_core/__init__.py': b'raise AssertionError("never import")',
        f'{runtime.DIST_INFO}/METADATA':
            b'Name: microsandbox\nVersion: 0.8.4\nRequires-Dist: microsandbox-core==0.8.4\n',
        f'{runtime.CORE_DIST_INFO}/METADATA': b'Name: microsandbox-core\nVersion: 0.8.4\n',
        'microsandbox/_bundled/bin/msb': b'fake binary',
    }


def test_manifest_verifies_then_detects_tampering(tmp_path):
    payload = files()
    builder.validate_packages(payload)
    root = tmp_path / 'payload'
    digest = builder.write_payload(payload, root)
    config = runtime.SDKContextRuntimeConfig(str(root), digest, '', '', '', '')
    assert runtime._payload(config)[1] == set(payload)
    manifest = json.loads((root / runtime.MANIFEST).read_text())
    assert manifest['files']['microsandbox/_bundled/bin/msb']['size'] == 11
    assert (root / 'microsandbox/_bundled/bin/msb').stat().st_mode & 0o100
    (root / 'microsandbox/__init__.py').write_bytes(b'tampered')
    with pytest.raises(ValueError):
        runtime._payload(config)


def test_output_must_be_new(tmp_path):
    with pytest.raises(FileExistsError):
        builder.write_payload(files(), tmp_path)


@pytest.mark.parametrize('change', ['dependency', 'version', 'missing'])
def test_unreviewed_closure_refused(change):
    payload = files()
    key = f'{runtime.CORE_DIST_INFO}/METADATA'
    if change == 'dependency':
        payload[key] += b'Requires-Dist: another-package\n'
    elif change == 'version':
        payload[key] = payload[key].replace(b'0.8.4', b'0.8.5')
    else:
        del payload[key]
    with pytest.raises(ValueError):
        builder.validate_packages(payload)


@pytest.mark.parametrize('header,value', [
    ('Name', 'microsandbox-core'), ('Name', 'unexpected'),
    ('Version', '0.8.4'), ('Version', '0.8.5'),
])
def test_duplicate_metadata_headers_refused(header, value):
    payload = files()
    payload[f'{runtime.CORE_DIST_INFO}/METADATA'] += f'{header}: {value}\n'.encode()
    with pytest.raises(ValueError, match='metadata'):
        builder.validate_packages(payload)


def test_pins_and_locks_agree():
    pins = json.loads(builder.PINS.read_text())
    for platform, pin in pins['platforms'].items():
        lock = builder.PINS.with_name(f'sdk-requirements-{platform}.txt').read_text()
        assert pin['sha256'] in lock and pins['core']['sha256'] in lock
        assert 'microsandbox==0.8.4' in lock and 'microsandbox-core==0.8.4' in lock
