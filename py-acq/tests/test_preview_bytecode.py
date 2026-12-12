"""Bytecode suppression belongs to frozen previews, not ordinary launchers."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _snapshot(root):
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob('*') if path.is_file()}


@pytest.mark.skipif(os.name == 'nt', reason='POSIX launchers')
@pytest.mark.parametrize('seam', ['launcher', 'dispatcher-launcher', 'dispatcher-fallback'])
@pytest.mark.parametrize('receipt', [None, '.acq-python-preview-receipt', '.acq-python-preview-receipt.json'])
@pytest.mark.parametrize('readonly', [False, True])
def test_launcher_only_suppresses_bytecode_in_hashed_preview(tmp_path, seam, receipt, readonly):
    root = tmp_path / 'installed'
    package = root / 'py-acq/src/acq_py'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('')
    (package / '__main__.py').write_text(
        'import json,sys\nprint(json.dumps({"version": "fixture", '
        '"no_bytecode": sys.dont_write_bytecode, "argv": sys.orig_argv[1:]}))\n')
    if seam != 'dispatcher-fallback':
        shutil.copy2(ROOT / 'acq-python', root / 'acq-python')
    if seam != 'launcher':
        shutil.copy2(ROOT / 'acq', root / 'acq')
        shutil.copytree(ROOT / 'acq.backends', root / 'acq.backends')
    if receipt:
        (root / receipt).write_text('preview fixture\n')
    before = _snapshot(root)
    if readonly:
        for path in root.rglob('*'):
            path.chmod(path.stat().st_mode & ~0o222)
    env = {**os.environ, 'ACQ_RUNTIME': sys.executable, 'ACQ_IMPL': 'python'}
    env.pop('PYTHONDONTWRITEBYTECODE', None)
    env.pop('PYTHONPYCACHEPREFIX', None)
    command = [str(root / 'acq-python')] if seam == 'launcher' else ['bash', str(root / 'acq')]
    try:
        for _ in range(2):
            result = subprocess.run([*command, 'version', '--json'], env=env, cwd=tmp_path,
                                    capture_output=True, text=True, timeout=30)
            assert result.returncode == 0, result.stderr
            data = json.loads(result.stdout)
            assert data['version'] == 'fixture'
            assert data['no_bytecode'] is bool(receipt)
            assert data['argv'] == ['-P', '-m', 'acq_py', 'version', '--json']
        if receipt:
            assert not list(root.rglob('__pycache__'))
            assert _snapshot(root) == before
        elif not readonly:
            assert list(package.rglob('*.pyc')), 'ordinary installs should use their warm cache'
    finally:
        for path in root.rglob('*'):
            path.chmod(path.stat().st_mode | 0o200)


def test_windows_bytecode_scope_and_environment_restoration_contract():
    source = (ROOT / 'acq.ps1').read_text()
    assert "$argumentLine = '-P -m acq_py'" in source
    assert '& $acqPythonExe -P -m acq_py @args' in source
    assert "if ($acqFrozenPreview) { $probeFlags += '-B' }" in source
    assert "'PYTHONDONTWRITEBYTECODE'" in source.split('try {', 1)[0]
    assert "$acqFrozenPreview = Test-Path -LiteralPath (Join-Path $acqImplRepoRoot '.acq-python-preview-receipt.json') -PathType Leaf" in source
    condition = 'if ($acqFrozenPreview) {'
    assert condition + "\n        $env:PYTHONDONTWRITEBYTECODE = '1'\n    }" in source
