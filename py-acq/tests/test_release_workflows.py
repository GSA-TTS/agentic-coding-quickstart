"""Offline contracts for release publishing and optional signing (ADR-0068)."""
import json
import os
import re
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BUILD = (ROOT / '.github/workflows/build-assets.yml').read_text()
RELEASE = (ROOT / '.github/workflows/release.yml').read_text()


def _steps(text):
    return re.split(r'^      - ', text, flags=re.M)[1:]


def test_python_release_workflow_resolves_optional_source_once():
    text = (ROOT / '.github/workflows/python-release.yml').read_text()
    workflow = yaml.safe_load(text)
    # PyYAML's YAML 1.1 loader treats the unquoted Actions `on` key as True.
    inputs = workflow[True]['workflow_dispatch']['inputs']
    assert inputs['source_sha']['required'] is False
    assert workflow['run-name'] == "Python ${{ inputs.version }} from ${{ inputs.source_sha || 'main tip' }}"
    jobs = workflow['jobs']
    for name, job in jobs.items():
        if name != 'validate':
            assert 'inputs.source_sha' not in json.dumps(job), name
    validate = jobs['validate']
    assert validate['outputs']['source'] == '${{ steps.source.outputs.source }}'
    checkout, resolve, guard = validate['steps'][:3]
    assert checkout['with']['fetch-depth'] == 0
    assert resolve['id'] == 'source'
    assert resolve['env'] == {'REQUESTED_SOURCE': '${{ inputs.source_sha }}'}
    assert resolve['run'] == 'python3 -m scripts.release_candidate resolve-source --source "$REQUESTED_SOURCE"'
    assert guard['env']['SOURCE'] == '${{ steps.source.outputs.source }}'
    assert 'guard --source "$SOURCE"' in guard['run']
    assert jobs['build']['with']['ref'] == '${{ needs.validate.outputs.source }}'
    assert set(jobs['candidate']['needs']) == {'validate', 'build'}
    seal = next(s for s in jobs['candidate']['steps'] if s.get('id') == 'identity')
    assert seal['env']['SOURCE'] == '${{ needs.validate.outputs.source }}'
    assert 'seal --source "$SOURCE"' in seal['run']


def test_signing_is_opt_in_and_never_runs_on_pull_requests():
    for step in _steps(BUILD):
        if 'secrets.' not in step:
            continue
        assert "inputs.sign" in step
        assert "github.event_name != 'pull_request'" in step
        family = 'WINDOWS' if 'AZURE_' in step else 'MACOS'
        assert f"vars.ENABLE_{family}_SIGNING == 'true'" in step
    for step in _steps(RELEASE):
        if 'cosign' in step:
            assert "vars.ENABLE_COSIGN_SIGNING == 'true'" in step
            assert "github.event_name != 'pull_request'" in step
    assert "default: false" in BUILD
    assert "secrets: inherit" not in RELEASE
    assert 'id-token:' not in BUILD
    assert 'contents: write' not in BUILD
    assert 'gh release' not in BUILD
    # Credentials must never be placed in workflow/job env or ordinary build steps.
    before_steps = BUILD[BUILD.index('jobs:'):BUILD.index('    steps:')]
    assert 'secrets.' not in before_steps
    assert 'secrets.' not in BUILD[:BUILD.index('jobs:')]
    for step in _steps(BUILD):
        if 'secrets.' in step:
            assert 'signing' in step.lower() or 'Authenticode' in step
    for family, names in {
        'windows': ['ENDPOINT', 'ACCOUNT', 'CERTIFICATE_PROFILE', 'TENANT_ID', 'CLIENT_ID', 'CLIENT_SECRET'],
        'macos': ['CERTIFICATE_BASE64', 'CERTIFICATE_PASSWORD', 'SIGNING_IDENTITY', 'KEYCHAIN_PASSWORD', 'API_KEY_BASE64', 'API_KEY_ID', 'API_ISSUER'],
    }.items():
        check = next(s for s in _steps(BUILD) if f'id: {family}-signing' in s)
        for name in names:
            assert re.search(r'\[ -n "\$[A-Z_]*' + name + r'" \]', check)
        signing = next(s for s in _steps(BUILD) if f"steps.{family}-signing.outputs.ready == 'true'" in s)
        assert "github.event_name != 'pull_request'" in signing


def test_stable_release_has_no_python_gate_or_preview_asset_dependency():
    jobs = yaml.safe_load(RELEASE)['jobs']
    assert set(jobs) == {'release-please', 'release-tag', 'wheelhouse', 'release-assets'}
    assert "github.ref == 'refs/heads/main'" in jobs['release-please']['if']
    assert "vars.ENABLE_RELEASES == 'true'" in jobs['release-please']['if']
    assert jobs['release-tag']['needs'] == 'release-please'
    assert jobs['wheelhouse']['needs'] == 'release-tag'
    assert jobs['release-assets']['needs'] == ['release-tag', 'wheelhouse']
    assert jobs['release-please']['steps'][-1]['with']['skip-github-release'] is True
    assert jobs['release-tag']['steps'][-1]['with']['skip-github-pull-request'] is True
    for job in (jobs['wheelhouse'], jobs['release-assets']):
        assert "needs.release-tag.outputs.release_created == 'true'" in job['if']
        assert "startsWith(needs.release-tag.outputs.tag_name, 'v4.')" in job['if']
    assert 'qualification.gate' not in RELEASE
    assert 'uses: ./.github/workflows/build-assets.yml' not in RELEASE
    assert 'py-acq/' not in RELEASE


@pytest.mark.parametrize(('ref', 'version', 'manifest', 'accepted'), [
    ('refs/heads/main', '4.2.1', '4.2.1', True),
    ('refs/heads/main', '4.3.0', '4.3.0', True),
    ('refs/heads/main', '5.0.0', '5.0.0', False),
    ('refs/heads/main', '4.3.0', '4.2.1', False),
    ('refs/heads/main', '5.0.0-rc.1', '5.0.0-rc.1', False),
    ('refs/heads/main', '4.3.0-rc.0', '4.3.0-rc.0', False),
    ('refs/heads/preview', '4.2.1', '4.2.1', False),
    ('refs/tags/v5.0.0-rc.1', '4.2.1', '4.2.1', False),
])
def test_stable_release_identity_guard_executes_before_tagging(tmp_path, ref, version, manifest, accepted):
    steps = yaml.safe_load(RELEASE)['jobs']['release-please']['steps']
    guard = next(step for step in steps if step.get('name') == 'Validate stable Bash identity')
    assert steps.index(guard) < next(i for i, s in enumerate(steps) if s.get('id') == 'release')
    (tmp_path / 'package.json').write_text(json.dumps({'version': version}))
    (tmp_path / '.release-please-manifest.json').write_text(json.dumps({'.': manifest}))
    result = subprocess.run(['bash', '-e', '-c', guard['run']], cwd=tmp_path,
                            env={**os.environ, 'GITHUB_REF': ref}, capture_output=True, text=True)
    assert (result.returncode == 0) is accepted, result.stdout + result.stderr


def test_stable_assets_attest_and_upload_bash_install_contract():
    assert 'ref: ${{ needs.release-tag.outputs.tag_name }}' in RELEASE
    assert 'wheelhouse-artifacts' in RELEASE
    assert 'DEFAULT_RELEASE_SHA' in RELEASE
    assert "shutil.make_archive('dist/acq-windows-x64', 'zip', 'dist', 'acq-windows-x64')" in RELEASE
    assert 'provider-input-validator-runtime-windows-x86_64.zip' in RELEASE
    assert RELEASE.index('actions/attest-build-provenance@') < RELEASE.index('gh release upload')
    assert 'dist/SHA256SUMS --clobber' in RELEASE
    platforms = yaml.safe_load(RELEASE)['jobs']['wheelhouse']['strategy']['matrix']['include']
    assert {p['platform'] for p in platforms} == {
        'linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64',
    }
    assert 'scripts/gen-install-assets dist' in BUILD
    assert 'a.get("wheelhouses", [])' in (ROOT / 'scripts/gen-install-assets').read_text()


def test_stable_version_automation_does_not_own_python_preview_versions():
    config = json.loads((ROOT / 'release-please-config.json').read_text())
    paths = [f['path'] for f in config['packages']['.']['extra-files']]
    assert not any(path.startswith('py-acq/') for path in paths)


def test_fixture_builder_is_not_a_publishable_rc_contract():
    assert 'Nonpublished qualification fixture identity' in BUILD
    assert '"version"] + "-rc.0"' in BUILD
    assert 'gh release' not in BUILD
    assert 'contents: write' not in BUILD
    assert 'sign: true' not in RELEASE
    assert 'Tier-3 release gate' in (ROOT / '.github/workflows/tier3-release-gate.yml').read_text()


def test_stable_packaging_executes_offline_without_python_preview_payload(tmp_path):
    for name in ('install.sh', 'install.ps1', 'acq', 'acq.cmd', 'acq.ps1',
                 'LICENSE', 'README.md', 'package.json'):
        shutil.copy2(ROOT / name, tmp_path / name)
    shutil.copytree(ROOT / 'acq.backends', tmp_path / 'acq.backends')
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for path in [ROOT / 'scripts/setup-provider-input-validator', ROOT / 'scripts/build-uninstaller',
                 *ROOT.glob('scripts/provider-input-validator-requirements*.txt')]:
        shutil.copy2(path, scripts / path.name)
    platforms = ('linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64')
    payload = tmp_path / 'fixture-wheelhouse'
    payload.mkdir()
    (payload / 'fixture.whl').write_bytes(b'offline fixture')
    (payload / 'SHA256SUMS').write_text('fixture checksum\n')
    for platform in platforms:
        artifact = tmp_path / f'wheelhouse-artifacts/provider-input-validator-wheelhouse-{platform}'
        artifact.mkdir(parents=True)
        with tarfile.open(artifact / f'provider-input-validator-wheelhouse-{platform}.tar.gz', 'w:gz') as tf:
            tf.add(payload, arcname='.')
    runtime = tmp_path / 'wheelhouse-artifacts/provider-input-validator-runtime-windows-x86_64'
    runtime.mkdir()
    (runtime / 'provider-input-validator-runtime-windows-x86_64.zip').write_bytes(b'fixture runtime')
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    subprocess.run(['git', '-C', str(tmp_path), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(tmp_path), '-c', 'commit.gpgsign=false',
                    '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture'], check=True)
    steps = yaml.safe_load(RELEASE)['jobs']['release-assets']['steps']
    build = next(step for step in steps if step.get('name') == 'Build release assets')
    subprocess.run(['bash', '-e', '-c', build['run']], cwd=tmp_path, check=True)
    dist = tmp_path / 'dist'
    subprocess.run(['sha256sum', '-c', 'SHA256SUMS'], cwd=dist, check=True)
    with zipfile.ZipFile(dist / 'acq-windows-x64.zip') as archive:
        names = archive.namelist()
        assert not any('py-acq/' in name or 'acq-python' in name for name in names)
        assert 'acq-windows-x64/scripts/provider-input-validator-runtime-windows-x86_64.zip' in names
        assert 'acq-windows-x64/scripts/provider-input-validator-wheelhouse/windows-x86_64/fixture.whl' in names
        assert archive.read('acq-windows-x64/acq.ps1') == (ROOT / 'acq.ps1').read_bytes()
    assert len((dist / 'SHA256SUMS').read_text().splitlines()) == 8
    assert (dist / 'uninstall.command').is_file()
    assert not any('macos-x86_64' in path.name for path in dist.iterdir())


def test_stable_wheelhouse_retains_supported_matrix_and_hash_contract():
    job = yaml.safe_load(RELEASE)['jobs']['wheelhouse']
    tuples = {(p['platform'], p['runner'], p['pip_platform'], p['lock'], p['python_versions'])
              for p in job['strategy']['matrix']['include']}
    assert tuples == {
        ('linux-x86_64', 'ubuntu-24.04', 'manylinux_2_17_x86_64',
         'scripts/provider-input-validator-requirements-linux.txt', '312'),
        ('linux-aarch64', 'ubuntu-24.04-arm', 'manylinux_2_17_aarch64',
         'scripts/provider-input-validator-requirements-linux.txt', '312'),
        ('macos-arm64', 'macos-15', 'macosx_11_0_arm64',
         'scripts/provider-input-validator-requirements-macos.txt', '312 313 314'),
        ('windows-x86_64', 'windows-2022', 'win_amd64',
         'scripts/provider-input-validator-requirements-windows.txt', '312'),
    }
    build = next(s for s in job['steps'] if s.get('name') == 'Build exact wheelhouse')
    assert '--require-hashes' in build['run']
    assert '> SHA256SUMS' in build['run']
    runtime = next(s for s in job['steps'] if s.get('name') == 'Build Windows embedded validator runtime')
    assert runtime['if'] == "${{ matrix.platform == 'windows-x86_64' }}"
    assert runtime['env'] == {
        'PYTHON_EMBED_URL': 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',
        'PYTHON_EMBED_SHA256': '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3',
    }
    assert '[ "$actual" = "$PYTHON_EMBED_SHA256" ]' in runtime['run']
    assert '--no-index --find-links wheelhouse --require-hashes' in runtime['run']
    upload = next(s for s in job['steps'] if s.get('with', {}).get('name') ==
                  'provider-input-validator-runtime-windows-x86_64')
    assert upload['if'] == runtime['if']
    assert upload['with']['path'] == 'provider-input-validator-runtime-windows-x86_64.zip'
    assert upload['with']['if-no-files-found'] == 'error'


def test_stable_release_credentials_permissions_and_attestations_are_bounded():
    workflow = yaml.safe_load(RELEASE)
    assert workflow['permissions'] == {}
    jobs = workflow['jobs']
    assert jobs['release-please']['permissions'] == {'contents': 'write', 'pull-requests': 'write'}
    assert jobs['release-tag']['permissions'] == {
        'contents': 'write', 'pull-requests': 'write', 'issues': 'write',
    }
    assert jobs['wheelhouse']['permissions'] == {'contents': 'read'}
    for job in jobs.values():
        for step in job['steps']:
            if step.get('uses', '').startswith('actions/checkout@'):
                assert step['with']['persist-credentials'] is False
            if step.get('uses', '').startswith('googleapis/release-please-action@'):
                assert step['with']['token'] == '${{ secrets.RELEASE_PLEASE_TOKEN || github.token }}'
    steps = jobs['release-assets']['steps']
    attest = next(s for s in steps if s.get('uses', '').startswith('actions/attest-build-provenance@'))
    expected = ['dist/install.sh', 'dist/install.ps1', 'dist/uninstall.command', 'dist/acq-windows-x64.zip',
                'dist/SHA256SUMS', 'dist/provider-input-validator-wheelhouse-*.tar.gz']
    assert attest['with']['subject-path'].splitlines() == expected
    upload = next(s for s in steps if s.get('name') == 'Upload release assets')
    assert set(re.findall(r'dist/[\w.*-]+', upload['run'])) == set(expected)


def test_sign_then_pack_then_hash_and_checkout_release_ref():
    # Every checkout builds or checks the release ref, never the triggering commit.
    checkouts = BUILD.count('uses: actions/checkout@')
    assert checkouts == 4
    assert BUILD.count('ref: ${{ inputs.ref || github.ref }}') == checkouts
    assert BUILD.index('--stage release-tree') < BUILD.index('Authenticode PowerShell files')
    assert BUILD.index('Authenticode PowerShell files') < BUILD.index('--pack release-tree')
    assert BUILD.index('codesign --force') < BUILD.index('notarytool submit') < BUILD.index('--pack release-tree')
    assert BUILD.index('--pack release-tree') < BUILD.index('scripts/gen-install-assets dist')
    assert 'cp release-tree/install.ps1 dist/install.ps1' in BUILD
    cleanup = next(s for s in _steps(BUILD) if s.startswith('name: Clean up'))
    assert 'always()' in cleanup


def test_actions_are_pinned_with_versions_and_permissions_are_scoped():
    for text in (BUILD, RELEASE):
        for line in text.splitlines():
            if 'uses:' not in line or 'uses: ./' in line:
                continue
            assert re.search(r'uses: [\w/-]+@[a-f0-9]{40} # v\d', line), line
    publish = RELEASE.split('  release-assets:\n', 1)[1]
    assert set(re.findall(r'^      ([\w-]+): write$', publish, re.M)) == {
        'contents', 'id-token', 'attestations',
    }
    assert RELEASE.count('id-token: write') == 1
    assert RELEASE.count('attestations: write') == 1
