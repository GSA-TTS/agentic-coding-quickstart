"""Pre-lifecycle npm guard, with offline local tarballs and explicit digest custody."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / 'scripts/preview-npm-install.cjs'
NAME = '@gsa-tts/agentic-coding-quickstart'


@pytest.fixture
def package(tmp_path):
    pkg = {'name': NAME, 'version': '5.0.0-rc.1', 'private': True,
           'bin': {'acq-python': 'launch.cjs'},
           'scripts': {'postinstall': 'node lifecycle.cjs'}}
    archive = tmp_path / 'fixture.tgz'

    def seal(changes=None):
        content = {**pkg, **(changes or {})}
        with tarfile.open(archive, 'w:gz') as packed:
            for name, data in {'package.json': json.dumps(content).encode(),
                               'launch.cjs': b'#!/usr/bin/env node\nconsole.log("fixture")',
                               'lifecycle.cjs': b'require("fs").writeFileSync("lifecycle-ran", "yes");'}.items():
                member = tarfile.TarInfo(f'package/{name}')
                member.size = len(data)
                member.mode = 0o755
                packed.addfile(member, io.BytesIO(data))
        manifest = {'schema': 1, 'fixture': False, 'version': pkg['version'],
                    'builder_revision': 'a' * 40, 'harness_revision': 'a' * 40,
                    'ledger_only_delta': False,
                    'source_sha': 'a' * 40, 'npm': {'name': NAME, 'version': pkg['version'],
                    'tarball': f'acq-python-preview-{pkg["version"]}.tgz'},
                    'assets': {f'acq-python-preview-{pkg["version"]}.tgz':
                               hashlib.sha256(archive.read_bytes()).hexdigest()}}
        path = tmp_path / 'manifest.json'
        path.write_text(json.dumps(manifest))
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    manifest, digest = seal()
    tools = tmp_path / 'tools'
    tools.mkdir()
    marker = tmp_path / 'npm-ran'
    npm = tools / 'npm'
    npm.write_text(f'#!/bin/sh\ntest -d "$4" || exit 99\nprintf "%s\\n" "$@" > "{marker}"\n')
    npm.chmod(0o755)
    gh = tools / 'gh'
    gh.write_text('#!/bin/sh\nexit 1\n')
    gh.chmod(0o755)
    return archive, manifest, digest, tools, marker, seal


def invoke(package, prefix, script=GUARD, offline=True):
    archive, manifest, digest, tools, _, _ = package
    return subprocess.run([shutil.which('node'), str(script), str(prefix), str(archive),
                           str(manifest), digest, *(['--digest-only'] if offline else [])],
                          env={**os.environ, 'PATH': str(tools)}, capture_output=True, text=True)


@pytest.mark.parametrize('mutation', ['digest', 'manifest', 'name', 'version', 'private', 'bin',
                                    'dependencies', 'occupied', 'attestation', 'missing-gh'])
def test_refusal_before_npm(package, tmp_path, mutation):
    archive, manifest, digest, tools, marker, seal = package
    prefix = tmp_path / 'preview'
    if mutation == 'digest':
        archive.write_bytes(archive.read_bytes() + b'changed')
    elif mutation == 'manifest':
        manifest.write_text('{}')
    elif mutation in ('name', 'version', 'private', 'bin', 'dependencies'):
        manifest, digest = seal({mutation: {'name': 'other', 'version': '5.0.0-rc.2',
                                            'private': False, 'bin': {'acq': 'launch.cjs'},
                                            'dependencies': {'external': '1.0.0'}}[mutation]})
        package = archive, manifest, digest, tools, marker, seal
    elif mutation == 'occupied':
        prefix.mkdir()
        (prefix / 'stable').write_text('unchanged')
    elif mutation == 'missing-gh':
        (tools / 'gh').unlink()
    result = invoke(package, prefix, offline=mutation not in ('attestation', 'missing-gh'))
    assert result.returncode != 0, result.stdout
    assert not marker.exists(), 'npm must never run before verification'
    if mutation == 'occupied':
        assert (prefix / 'stable').read_text() == 'unchanged'


def test_verified_install_is_separate_and_records_ownership(package, tmp_path):
    stable = tmp_path / 'stable'
    stable.mkdir()
    (stable / 'acq').write_text('stable unchanged')
    prefix = tmp_path / 'preview'
    result = invoke(package, prefix)
    assert result.returncode == 0, result.stderr
    args = package[4].read_text().splitlines()
    assert args == ['install', '--global', '--prefix', str(prefix), '--ignore-scripts=false',
                    '--offline', '--no-audit', '--no-fund', str(prefix / '.acq-preview-verified.tgz')]
    receipt = json.loads((prefix / '.acq-preview-owner.json').read_text())
    assert receipt['package'] == NAME and receipt['manifest_sha256'] == package[2]
    assert receipt['verification'] == 'digest-only'
    assert (stable / 'acq').read_text() == 'stable unchanged'
    assert 'OFFLINE DIGEST-ONLY' in result.stderr


def test_attestations_verify_copied_manifest_and_tarball_before_npm(package, tmp_path):
    tools = package[3]
    log = tmp_path / 'gh-log'
    (tools / 'gh').write_text(f'#!/bin/sh\ntest ! -e "{package[4]}" || exit 99\nprintf "%s\\n" "$@" >> "{log}"\n')
    prefix = tmp_path / 'preview'
    result = invoke(package, prefix, offline=False)
    assert result.returncode == 0, result.stderr
    text = log.read_text()
    assert str(prefix / '.acq-preview-manifest.json') in text
    assert str(prefix / '.acq-preview-verified.tgz') in text
    assert text.count('--source-digest\n' + 'a' * 40) == 2
    assert text.count('GSA-TTS/agentic-coding-quickstart/.github/workflows/python-preview.yml') == 2
    assert package[4].exists()


@pytest.mark.parametrize('guard', ['digest', 'manifest', 'identity', 'prefix', 'attestation'])
def test_preinstall_guard_mutations_detected(package, tmp_path, guard):
    source = GUARD.read_text()
    old, new = {
        'digest': ("digest(bytes) !== expected", 'false'),
        'manifest': ("digest(manifestBytes) !== authorizedDigest", 'false'),
        'identity': ("pkg?.name !== packageName", 'false'),
        'prefix': ("fs.mkdirSync(prefix, {recursive: false})", "fs.mkdirSync(prefix, {recursive: true})"),
        'attestation': ("} else {\n  for (const subject", "} else if (false) {\n  for (const subject"),
    }[guard]
    assert old in source
    script = tmp_path / 'mutant.cjs'
    script.write_text(source.replace(old, new, 1))
    archive, manifest, digest, tools, marker, seal = package
    if guard == 'digest':
        data = json.loads(manifest.read_text())
        data['assets'][data['npm']['tarball']] = 'b' * 64
        manifest.write_text(json.dumps(data))
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        package = archive, manifest, digest, tools, marker, seal
    elif guard == 'manifest':
        manifest.write_text(manifest.read_text() + '\n')
    elif guard == 'identity':
        manifest, digest = seal({'name': 'other'})
        package = archive, manifest, digest, tools, marker, seal
    prefix = tmp_path / 'preview'
    if guard == 'prefix':
        prefix.mkdir()
    result = invoke(package, prefix, script, offline=guard != 'attestation')
    assert result.returncode == 0, result.stderr
    assert marker.exists(), 'mutant wrongly invokes npm: the refusal test would catch it'


@pytest.mark.skipif(shutil.which('npm') is None, reason='real npm unavailable')
def test_real_npm_offline_lifecycle_after_verified_install(package, tmp_path):
    tools = package[3]
    (tools / 'npm').unlink()
    for name in ('npm', 'node', 'sh'):
        (tools / name).symlink_to(shutil.which(name))
    prefix = tmp_path / 'preview'
    result = invoke(package, prefix)
    assert result.returncode == 0, result.stderr
    installed = prefix / 'lib/node_modules/@gsa-tts/agentic-coding-quickstart'
    assert (installed / 'lifecycle-ran').read_text() == 'yes'
    assert (prefix / 'bin/acq-python').exists()
