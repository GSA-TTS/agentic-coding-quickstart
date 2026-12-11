"""Builder-complete assets and formula-style launch retain frozen payload bytes."""

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from test_preview_publisher import cli, fixture_dist, manifest_tarball

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def test_complete_builder_assets_freeze_verify_and_reach_npm(tmp_path, monkeypatch):
    monkeypatch.setenv('GITHUB_SHA', 'a' * 40)
    dist = fixture_dist(tmp_path)  # Runs the builder's real checksum enumerator.
    names = {line.split('  ', 1)[1] for line in (dist / 'SHA256SUMS').read_text().splitlines()}
    recovery = json.loads((ROOT / 'installer/assets.json').read_text())['recovery']
    assert set(recovery) <= names
    args = ['--version', '5.0.0-rc.0', '--source-sha', 'a' * 40, '--fixture']
    result = cli('freeze', dist, *args)
    assert result.returncode == 0, result.stderr
    assert cli('verify', dist, *args).returncode == 0
    manifest = json.loads((dist / 'preview-manifest.json').read_text())
    assert set(manifest['assets']) == names | {'SHA256SUMS', manifest_tarball(dist)}
    with tarfile.open(dist / manifest_tarball(dist)) as packed:
        assert {f'package/assets/{name}' for name in names} <= set(packed.getnames())
    routes = tmp_path / 'routes'
    assert cli('routes', dist, routes, *args).returncode == 0
    assert json.loads((routes / 'route-manifest.json').read_text())['npm']['sha256'] == manifest['assets'][manifest_tarball(dist)]


@pytest.mark.parametrize('mutation', ['extra', 'missing-recovery'])
def test_builder_asset_set_refuses_extras_and_missing_recovery(tmp_path, monkeypatch, mutation):
    monkeypatch.setenv('GITHUB_SHA', 'a' * 40)
    dist = fixture_dist(tmp_path)
    if mutation == 'extra':
        (dist / 'unexpected').write_text('not enumerated')
    else:
        recovery = json.loads((ROOT / 'installer/assets.json').read_text())['recovery']
        (dist / recovery[0]).unlink()
        sums = dist / 'SHA256SUMS'
        sums.write_text(''.join(line + '\n' for line in sums.read_text().splitlines()
                                if line.split('  ', 1)[1] != recovery[0]))
    result = cli('freeze', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40, '--fixture')
    assert result.returncode != 0
    assert 'complete enumerated asset set' in result.stderr


def formula_install(tmp_path, marker):
    """Apply the generated formula's copy, marker and link steps without Homebrew."""
    from scripts.preview_routes import formula
    root = tmp_path / 'libexec'
    source = root / 'py-acq/src/acq_py'
    source.mkdir(parents=True)
    (source / '__init__.py').write_text('')
    (source / '__main__.py').write_text('print("python fixture")\n')
    shutil.copy2(ROOT / 'acq-python', root / 'acq-python')
    (root / 'acq-python').chmod(0o755)
    archive = tmp_path / 'candidate.tar.gz'
    with tarfile.open(archive, 'w:gz') as packed:
        for name in ('acq-python', 'py-acq'):
            packed.add(root / name, arcname=name)
    assets = dict.fromkeys((f'acq-{p}.tar.gz' for p in ('macos-arm64', 'linux-aarch64', 'linux-x86_64')), 'a' * 64)
    text = formula({'version': '5.0.0-rc.1', 'assets': assets})
    assert 'libexec.install Dir["*", ".[!.]*"]' in text
    if marker:
        match = re.search(r'\(libexec/"([^"]+)"\)\.write ("[^"\n]*")', text)
        assert match, 'formula must create its preview marker at the launcher root'
        (root / match[1]).write_text(json.loads(match[2]))
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'acq-python').symlink_to(root / 'acq-python')
    assert 'shell_output("#{bin}/acq-python version --json")' in text
    return root, archive, bin_dir / 'acq-python'


@pytest.mark.skipif(os.name == 'nt', reason='POSIX Homebrew-style layout')
@pytest.mark.parametrize('marker', [True, False])
def test_formula_launch_preserves_installed_bytes_only_with_preview_marker(tmp_path, marker):
    from scripts.preview_candidate import installed_matches
    root, archive, launch = formula_install(tmp_path, marker)
    installed_matches(archive, root)
    env = {**os.environ, 'ACQ_RUNTIME': sys.executable}
    for name in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX'):
        env.pop(name, None)
    result = subprocess.run([str(launch), 'version', '--json'], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'python' in result.stdout
    if marker:
        installed_matches(archive, root)
        assert not list(root.rglob('*.pyc'))
    else:
        assert list(root.rglob('*.pyc'))
        with pytest.raises(ValueError, match='unexpected installed runtime/source entry'):
            installed_matches(archive, root)
