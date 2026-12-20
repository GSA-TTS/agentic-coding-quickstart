"""Exercise real packing of a synthetic SDK tree; never execute native code."""

import hashlib
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from acq_py.sdk_selection import verify_layout
from test_sdk_payload_builder import builder, files

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('defect', ['none', 'missing', 'digest', 'config'])
def test_sdk_pack_and_unpacked_layout(tmp_path, defect):
    tree = tmp_path / 'tree'
    (tree / 'py-acq/runtime').mkdir(parents=True)
    (tree / 'py-acq/src/acq_py').mkdir(parents=True)
    (tree / 'acq').write_text('fixture')
    wheels = tmp_path / 'wheels'
    wheels.mkdir()
    (wheels / 'fixture.whl').write_bytes(b'fixture')
    (wheels / 'SHA256SUMS').write_text('fixture')
    payload = files()
    payload['microsandbox/_bundled/lib/libkrunfw.so.5.6.1'] = b'firmware'
    digest = builder.write_payload(payload, tree / 'py-acq/sdk') if defect != 'missing' else '1' * 64
    (tree / 'py-acq/sdk-config.json').write_text('{}' if defect != 'config' else '{"home":"other"}')
    (tree / 'py-acq/sdk-config.json').chmod(0o600)
    if defect == 'digest':
        digest = '0' * 64
    (tree / 'py-acq/src/acq_py/_build_info.py').write_text(
        f'SDK_PLATFORM = "linux-aarch64"\nSDK_MANIFEST_SHA256 = "{digest}"\n')
    out = tmp_path / 'dist'
    result = subprocess.run(['sh', str(ROOT / 'scripts/assemble-release'), 'linux-aarch64',
        '/unused/runtime', hashlib.sha256(b'fixture').hexdigest(), str(wheels), str(out),
        '--pack', str(tree)], env={**os.environ, 'ACQ_REQUIRE_SDK': '1'},
        capture_output=True, text=True, timeout=20)
    if defect != 'none':
        assert result.returncode != 0
        assert not (out / 'acq-linux-aarch64.tar.gz').exists()
        return
    assert result.returncode == 0, result.stderr
    installed = tmp_path / 'installed'
    installed.mkdir()
    with tarfile.open(out / 'acq-linux-aarch64.tar.gz') as archive:
        archive.extractall(installed, filter='data')
    assert verify_layout(installed / 'py-acq', digest, 'linux-aarch64').manifest_sha256 == digest
