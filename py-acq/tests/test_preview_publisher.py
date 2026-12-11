"""Frozen publisher CLI contracts; all rc.0 data here is fixture-only."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def fixture_builder_revision(monkeypatch):
    """Explicit synthetic dispatch identity for these unpublished fixture assets."""
    monkeypatch.setenv('GITHUB_SHA', 'a' * 40)


def cli(*args, cwd=ROOT, env=None):
    command = [sys.executable, '-m', 'scripts.preview_publisher']
    if args[0] == 'freeze':
        # Synthetic checkout identity, never real build or qualification evidence.
        command = [sys.executable, '-c',
                   'from scripts import preview_publisher as p; '
                   'p.git = lambda *args: "a" * 40; raise SystemExit(p.main())']
    return subprocess.run(
        [*command, *map(str, args)],
        cwd=cwd, env=env or os.environ, capture_output=True, text=True,
    )


def fixture_dist(tmp_path):
    dist = tmp_path / 'dist'
    dist.mkdir()
    spec = json.loads((ROOT / 'installer/assets.json').read_text())
    names = ['install.sh', 'install.ps1', spec['provenance'],
             *(p['archive'] for p in spec['platforms'].values()), *spec['wheelhouses']]
    for name in names:
        (dist / name).write_bytes(b'fixture-only bytes\n')
    provenance = {'acq': {'acq_version': '5.0.0-rc.0', 'source_revision': 'a' * 40},
                  'runtimes': {p: {'version': '3.14.10'} for p in spec['platforms']}}
    (dist / 'provenance.json').write_text(json.dumps(provenance))
    (dist / 'SHA256SUMS').write_text(''.join(
        f'{hashlib.sha256((dist / name).read_bytes()).hexdigest()}  {name}\n'
        for name in sorted(names)))
    return dist


def npm_fixture_env(tmp_path, home):
    """Return the minimal tool path npm needs to run package lifecycle scripts."""
    resolved = {name: shutil.which(name) for name in ('sh', 'node', 'npm', 'git')}
    assert all(resolved.values()), 'npm fixture requires sh, node, npm, and git'
    tools = {name: Path(path) for name, path in resolved.items()}
    return {
        'HOME': str(home),
        'PATH': os.pathsep.join(dict.fromkeys(str(path.parent) for path in tools.values())),
        'npm_config_cache': str(tmp_path / 'npm-cache'),
    }, tools


def npm_debug_tail(tmp_path, prefix=None, env=None):
    """Describe the npm failure context so a hosted-only failure is diagnosable."""
    out = ['\n--- npm failure context ---']
    if env is not None:
        out.append('PATH=' + env.get('PATH', ''))
        for tool in ('sh', 'node', 'npm', 'git'):
            out.append(f'which {tool}: {shutil.which(tool, path=env.get("PATH", ""))}')
    if prefix is not None:
        pkg = prefix / 'lib' / 'node_modules' / '@gsa-tts' / 'agentic-coding-quickstart'
        out.append(f'package dir exists={pkg.exists()} is_symlink={pkg.is_symlink()} '
                   f'realpath={os.path.realpath(pkg)}')
    for log in sorted((tmp_path / 'npm-cache' / '_logs').glob('*-debug-*.log')):
        keep = [line for line in log.read_text(errors='replace').splitlines()
                if any(word in line for word in ('error', 'ENOENT', 'spawn', 'argv', 'run ', 'cwd', 'link', 'exit'))]
        out.append(f'--- {log.name} ---')
        out.extend(keep[:60])
    return '\n'.join(out)


def npm_install(prefix, package, env):
    return subprocess.run([
        'npm', 'install', '--global', '--prefix', str(prefix), '--ignore-scripts=false',
        '--install-links=true',
        '--no-audit', '--no-fund', package,
    ], env=env, capture_output=True, text=True, timeout=90)


def test_freeze_and_verify_fixture_bytes_without_publishing(tmp_path):
    dist = fixture_dist(tmp_path)
    result = cli('freeze', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
                 '--fixture', '--no-publish')
    assert result.returncode == 0, result.stderr
    manifest = json.loads((dist / 'preview-manifest.json').read_text())
    assert manifest['fixture'] is True
    assert manifest['source_sha'] == 'a' * 40
    assert manifest['version'] == '5.0.0-rc.0'
    assert manifest['assets']['install.sh'] == '8fd99f42f30a48a2c8849f2c233427bb54808b64121aa13b9124dc383f754baa'
    assert cli('verify', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0


@pytest.mark.parametrize('mutation', ['hash', 'extra', 'source', 'fixture', 'collision'])
def test_frozen_candidate_refuses_changed_bytes_identity_and_collisions(tmp_path, mutation):
    dist = fixture_dist(tmp_path)
    assert cli('freeze', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    args = ['verify', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40, '--fixture']
    if mutation == 'hash':
        (dist / 'install.sh').write_text('changed')
    elif mutation == 'extra':
        (dist / 'unlisted').write_text('extra')
    elif mutation == 'source':
        args[-2] = 'b' * 40
    elif mutation == 'fixture':
        args.remove('--fixture')
    else:
        args[0] = 'freeze'
    assert cli(*args).returncode != 0


@pytest.mark.parametrize('ref', ['refs/heads/main', 'refs/heads/migration/python-cross-platform'])
def test_source_guard_refuses_wrong_sha_or_non_main_dispatch(ref):
    result = cli('source-guard', '--source-sha', 'a' * 40, '--ref', ref)
    assert result.returncode != 0


def test_routes_generate_separate_formula_and_nondefault_npm_package(tmp_path):
    dist = fixture_dist(tmp_path)
    assert cli('freeze', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    output = tmp_path / 'routes'
    result = cli('routes', dist, output, '--version', '5.0.0-rc.0',
                 '--source-sha', 'a' * 40, '--fixture')
    assert result.returncode == 0, result.stderr
    package = json.loads((output / 'npm/package.json').read_text())
    assert package['name'] == '@gsa-tts/agentic-coding-quickstart'
    assert package['private'] is True
    assert 'publishConfig' not in package
    assert package['version'] == '5.0.0-rc.0'
    assert package['bin'] == {'acq-python': 'launch.cjs'}
    assert 'dependencies' not in package
    assert set(p.name for p in (output / 'npm/assets').iterdir()) == set(p.name for p in dist.iterdir())
    formula = (output / 'acq-python.rb').read_text()
    assert 'class AcqPython < Formula' in formula
    assert 'bin.install_symlink libexec/"acq-python"' in formula
    assert '/v5.0.0-rc.0/' in formula
    assert 'latest' not in formula
    assert cli('routes', dist, output, '--version', '5.0.0-rc.0',
               '--source-sha', 'a' * 40, '--fixture').returncode != 0


@pytest.mark.parametrize('confirmation', ['', 'publish', 'publish 5.0.0-rc.0'])
def test_publication_gate_never_accepts_fixture_or_missing_confirmation(tmp_path, confirmation):
    dist = fixture_dist(tmp_path)
    assert cli('freeze', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    result = cli('publish-gate', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
                 '--confirmation', confirmation, '--manifest-sha256', 'b' * 64)
    assert result.returncode != 0


def test_workflow_only_manual_and_frozen_publish_has_explicit_protected_gate():
    import yaml
    text = (ROOT / '.github/workflows/python-preview.yml').read_text()
    doc = yaml.safe_load(text)
    assert set(doc.get('on', doc.get(True))) == {'workflow_dispatch'}
    assert doc['permissions'] == {}
    publish = doc['jobs']['publish']
    assert publish['permissions'] == {'contents': 'write', 'actions': 'read', 'attestations': 'read'}
    assert doc['jobs']['validate']['permissions'] == {'contents': 'read'}
    assert doc['jobs']['build']['permissions'] == {'contents': 'read'}
    assert doc['jobs']['freeze']['permissions'] == {
        'contents': 'read', 'id-token': 'write', 'attestations': 'write',
    }
    assert publish['environment'] == 'python-preview-publish'
    assert "inputs.publish == true" in publish['if']
    assert "vars.ENABLE_PYTHON_PREVIEW_PUBLISH == 'true'" in publish['if']
    assert '--prerelease --latest=false' in text
    assert '--clobber' not in text
    assert 'npm publish' not in text
    assert 'PREVIEW_NPM_TOKEN' not in text
    assert 'publish-gate' in text
    assert text.index('publish-gate') < text.index('scripts.preview_packaging publish')
    assert 'inputs.frozen_run' in text
    assert 'PREVIEW_AUTHORIZED_MANIFEST_SHA256' in text


def test_packaging_bundle_installs_exact_preview_root_without_main_changes(tmp_path):
    dist = fixture_dist(tmp_path)
    assert cli('freeze', dist, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    routes = tmp_path / 'routes'
    assert cli('routes', dist, routes, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    binding = json.loads((routes / 'packaging.json').read_text())
    assert binding['source_sha'] == 'a' * 40
    assert binding['tag'] == 'v5.0.0-rc.0-npm'
    clone = tmp_path / 'clone'
    subprocess.run(['git', 'clone', str(routes / 'preview-npm.bundle'), str(clone)], check=True)
    assert subprocess.check_output(['git', '-C', str(clone), 'rev-parse', 'HEAD'], text=True).strip() == binding['commit']
    assert json.loads((clone / 'package.json').read_text())['bin'] == {'acq-python': 'launch.cjs'}
    assert 'acq' not in json.loads((clone / 'package.json').read_text())['bin']
    result = subprocess.run(['npm', 'pack', '--ignore-scripts', '--json'], cwd=clone,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    files = {f['path'] for f in json.loads(result.stdout)[0]['files']}
    assert 'assets/preview-manifest.json' in files
    assert 'launch.cjs' in files
    assert json.loads((ROOT / 'package.json').read_text())['bin'] == {'acq': 'acq'}


def test_npm_guard_refuses_existing_stable_prefix_before_invoking_npm(tmp_path):
    prefix = tmp_path / 'stable'
    prefix.mkdir()
    (prefix / 'acq').write_text('stable unchanged')
    result = subprocess.run(['node', str(ROOT / 'scripts/preview-npm-install.cjs'),
                             str(prefix), 'a' * 40], capture_output=True, text=True)
    assert result.returncode != 0
    assert (prefix / 'acq').read_text() == 'stable unchanged'
    assert {p.name for p in prefix.iterdir()} == {'acq'}


def test_npm_guard_copies_git_preparation_package_instead_of_linking_cache(tmp_path):
    tools = tmp_path / 'tools'
    tools.mkdir()
    npm = tools / 'npm'
    npm.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    npm.chmod(0o755)
    prefix = tmp_path / 'preview'
    sha = 'a' * 40
    result = subprocess.run([
        shutil.which('node'), str(ROOT / 'scripts/preview-npm-install.cjs'), str(prefix), sha,
    ], env={'PATH': str(tools)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        'install', '--global', '--ignore-scripts=false', '--prefix', str(prefix),
        '--install-links=true',
        f'git+https://github.com/GSA-TTS/agentic-coding-quickstart.git#{sha}',
    ]
    assert prefix.is_dir()


def test_workflow_embedded_python_compiles_and_explicit_version_reaches_builder():
    import re

    import yaml
    text = (ROOT / '.github/workflows/build-assets.yml').read_text()
    for block in re.findall(r"<<'PY'\n(.*?)\n          PY", text, re.S):
        code = '\n'.join(line[10:] for line in block.splitlines())
        compile(code, '<workflow-python>', 'exec')
    doc = yaml.safe_load(text)
    assert doc.get('on', doc.get(True))['workflow_call']['inputs']['version']['default'] == ''
    assert doc['env']['ACQ_PREVIEW_VERSION'] == '${{ inputs.version }}'


@pytest.mark.parametrize('mutation', ['', 'manifest', 'routes', 'evidence', 'policy', 'confirmation', 'blocked'])
def test_real_rc_authorization_checks_every_binding(tmp_path, monkeypatch, mutation):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from scripts import preview_publish_gate as gate
    dist = fixture_dist(tmp_path)
    prov = json.loads((dist / 'provenance.json').read_text())
    prov['acq']['acq_version'] = '5.0.0-rc.1'
    (dist / 'provenance.json').write_text(json.dumps(prov))
    names = [p.name for p in dist.iterdir() if p.name != 'SHA256SUMS']
    (dist / 'SHA256SUMS').write_text(''.join(
        f'{hashlib.sha256((dist / name).read_bytes()).hexdigest()}  {name}\n' for name in sorted(names)))
    assert cli('freeze', dist, '--version', '5.0.0-rc.1', '--source-sha', 'a' * 40).returncode == 0
    routes = tmp_path / 'routes'
    assert cli('routes', dist, routes, '--version', '5.0.0-rc.1', '--source-sha', 'a' * 40).returncode == 0
    md = gate.digest(dist / 'preview-manifest.json')
    rd = gate.digest(routes / 'route-manifest.json')
    observation = {'results': dict.fromkeys(('install', 'upgrade', 'backout', 'bash_preserved',
                                            'offline', 'package_identity'), 'PASS'),
                   'native_host': 'fixture host, not real evidence', 'transcript_sha256': 'c' * 64,
                   'recorded_at': datetime.now(UTC).isoformat()}
    cells = {f'{r}/{p}': observation for r, platforms in {
        'installer': ['linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64'],
        'npm': ['linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64'],
        'homebrew': ['linux-x86_64', 'linux-aarch64', 'macos-arm64'],
    }.items() for p in platforms}
    evidence = {'source_sha': 'a' * 40, 'manifest_sha256': md, 'routes_sha256': rd,
                'native_routes': cells, 'signing_policy': 'attestation-only'}
    if mutation == 'blocked':
        observation['results']['offline'] = 'BLOCKED'
    ep = tmp_path / 'evidence.json'
    ep.write_text(json.dumps(evidence))
    monkeypatch.setattr(gate, 'source_guard', lambda *a: ep.read_bytes())
    monkeypatch.setattr(gate, 'validate_tier3', lambda *a: None)
    for key, value in {'PREVIEW_AUTHORIZED_MANIFEST_SHA256': md,
                       'PREVIEW_AUTHORIZED_ROUTES_SHA256': rd,
                       'PREVIEW_AUTHORIZED_EVIDENCE_SHA256': gate.digest(ep),
                       'PREVIEW_APPROVED_SIGNING_POLICY': 'attestation-only'}.items():
        monkeypatch.setenv(key, value)
    args = SimpleNamespace(version='5.0.0-rc.1', source_sha='a' * 40, dist=dist, routes=routes,
                           evidence=ep, manifest_sha256=md, confirmation='publish 5.0.0-rc.1', ledger=None)
    if mutation in ('manifest', 'routes', 'evidence'):
        key = {'manifest': 'MANIFEST', 'routes': 'ROUTES', 'evidence': 'EVIDENCE'}[mutation]
        monkeypatch.setenv(f'PREVIEW_AUTHORIZED_{key}_SHA256', 'd' * 64)
    if mutation == 'policy':
        monkeypatch.setenv('PREVIEW_APPROVED_SIGNING_POLICY', 'platform-signed')
    if mutation == 'confirmation':
        args.confirmation = 'publish'
    if mutation:
        with pytest.raises(ValueError):
            gate.authorize(args)
    else:
        gate.authorize(args)


def test_green_tier3_for_other_bytes_is_refused(monkeypatch):
    from types import SimpleNamespace

    import scripts.preview_publish_gate as publish_gate
    from qualification import gate, ledger
    from scripts.preview_publish_gate import validate_tier3
    monkeypatch.setattr(publish_gate.subprocess, 'check_output', lambda *a, **kw: b'source archive')
    monkeypatch.setattr(publish_gate, 'validate_candidate_runs', lambda *a: None)
    entry = SimpleNamespace(backend_version='0.7.7', transcript_sha256='c' * 64,
                            rev='a' * 40, artifact_sha256='b' * 64)
    monkeypatch.setattr(ledger, 'load_ledger', lambda path: None)
    monkeypatch.setattr(ledger, 'latest_entry', lambda *a: entry)
    monkeypatch.setattr(gate, 'evaluate', lambda *a, **kw: [
        SimpleNamespace(backend='msb', platform='linux-x86_64', status='qualified')])
    candidate = {'source_sha': 'a' * 40, 'assets': {'acq-linux-x86_64.tar.gz': 'd' * 64},
                 'patterns_revision': 'e' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
    cell = {'status': 'PASS', 'source_sha': 'a' * 40,
            'backend_version': '0.7.7', 'transcript_sha256': 'c' * 64,
            'patterns_revision': 'e' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
    with pytest.raises(ValueError, match='frozen candidate'):
        validate_tier3({'tier3': {'msb/linux-x86_64': cell}}, candidate, None)
    entry.artifact_sha256 = hashlib.sha256(b'source archive').hexdigest()
    validate_tier3({'tier3': {'msb/linux-x86_64': cell}}, candidate, None)


def test_candidate_recorder_and_verifier_share_exact_harness_transcript(tmp_path, monkeypatch):
    import tarfile
    from types import SimpleNamespace

    from scripts import preview_candidate
    from scripts.preview_publish_gate import validate_candidate_runs
    dist = fixture_dist(tmp_path)
    root = tmp_path / 'installed'
    runtime = root / 'py-acq/runtime/bin/python3'
    runtime.parent.mkdir(parents=True)
    runtime.write_text('#!/bin/sh\necho fixture\n')
    runtime.chmod(0o755)
    with tarfile.open(dist / 'acq-linux-aarch64.tar.gz', 'w:gz') as archive:
        archive.add(runtime, arcname='py-acq/runtime/bin/python3')
    candidate = {'source_sha': 'a' * 40, 'patterns_revision': 'b' * 40,
                 'harness_revision': 'a' * 40, 'runtimes': {},
                 'assets': {'acq-linux-aarch64.tar.gz': hashlib.sha256(
                     (dist / 'acq-linux-aarch64.tar.gz').read_bytes()).hexdigest()}}
    monkeypatch.setattr(preview_candidate, 'verify', lambda *a: candidate)
    (dist / 'preview-manifest.json').write_text('fixture')
    monkeypatch.setattr(preview_candidate.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(preview_candidate.platform, 'machine', lambda: 'aarch64')
    monkeypatch.setattr(preview_candidate.subprocess, 'check_output', lambda *a, **kw: json.dumps(
        {'data': {'acq_version': '5.0.0-rc.1', 'source_revision': 'a' * 40}}))
    args = SimpleNamespace(dist=dist, installed=root, output=tmp_path / 'transcript.json',
                           version='5.0.0-rc.1', source_sha='a' * 40, manifest_sha256='',
                           platform='linux-aarch64', hypervisor='kvm', backend='msb',
                           backend_version='0.7.7', image='fixture', operation='sandbox',
                           argv=['--', 'ls'], timeout=10)
    assert preview_candidate.run(args) == 0
    doc = json.loads(args.output.read_text())
    evidence = {'manifest_sha256': doc['preview_binding']['manifest_sha256'],
                'tier3': {'msb/linux-aarch64': {'backend_version': '0.7.7'}},
                'candidate_runs': {'msb/linux-aarch64': {}}}
    for operation in ('sandbox', 'inference', 'substitution'):
        copy = json.loads(json.dumps(doc))
        copy['preview_binding']['operation'] = operation
        from qualification.model import canonical_transcript_bytes
        evidence['candidate_runs']['msb/linux-aarch64'][operation] = {
            'transcript': copy, 'sha256': hashlib.sha256(canonical_transcript_bytes(copy)).hexdigest()}
    status = SimpleNamespace(backend='msb', platform='linux-aarch64')
    validate_candidate_runs(evidence, status, candidate, 'acq-linux-aarch64.tar.gz')
    candidate['assets']['acq-linux-aarch64.tar.gz'] = 'd' * 64
    with pytest.raises(ValueError, match='identity mismatch'):
        validate_candidate_runs(evidence, status, candidate, 'acq-linux-aarch64.tar.gz')


def test_candidate_parser_preserves_operation_flags_after_separator(monkeypatch):
    from scripts import preview_candidate
    captured = []
    monkeypatch.setattr(preview_candidate, 'run', lambda args: captured.append(args) or 0)
    monkeypatch.setattr(sys, 'argv', ['preview_candidate', 'dist', '--installed', 'root',
        '--output', 'out', '--version', '5.0.0-rc.1', '--source-sha', 'a' * 40,
        '--manifest-sha256', 'b' * 64, '--platform', 'linux-aarch64', '--backend', 'msb',
        '--backend-version', '0.7.7', '--hypervisor', 'kvm', '--image', 'image',
        '--operation', 'sandbox', '--', 'ls', '--json'])
    assert preview_candidate.main() == 0
    assert captured[0].argv == ['ls', '--json']
    assert captured[0].installed == Path('root')


def test_candidate_symlink_mutation_rejected_before_execution(tmp_path):
    import tarfile

    from scripts.preview_candidate import installed_matches
    root = tmp_path / 'root'
    binary = root / 'py-acq/runtime/bin/python3.14'
    binary.parent.mkdir(parents=True)
    binary.write_text('verified payload')
    link = binary.with_name('python3')
    link.symlink_to('python3.14')
    archive = tmp_path / 'candidate.tar.gz'
    with tarfile.open(archive, 'w:gz') as packed:
        packed.add(root / 'py-acq', arcname='py-acq')
    installed_matches(archive, root)
    extra = root / 'py-acq/src/json'
    extra.parent.mkdir(parents=True)
    extra.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='unexpected installed'):
        installed_matches(archive, root)
    extra.unlink()
    link.unlink()
    link.symlink_to('/usr/bin/python3')
    with pytest.raises(ValueError, match='symlink differs'):
        installed_matches(archive, root)


def test_npm_git_fixture_lifecycle_install_launch_upgrade_backout(tmp_path):
    from test_install import _make_release
    release = _make_release(tmp_path / 'build')
    import tarfile
    stage = tmp_path / 'build/stage'
    for rel in ('acq', 'acq-python', 'py-acq/runtime/bin/python3'):
        (stage / rel).chmod(0o755)
    for archive_path in release.glob('acq-*.tar.gz'):
        with tarfile.open(archive_path, 'w:gz') as archive:
            for file in sorted(stage.rglob('*')):
                if file.is_file():
                    archive.add(file, arcname=file.relative_to(stage).as_posix())
    spec = json.loads((ROOT / 'installer/assets.json').read_text())
    for name in ['acq-windows-x64.zip', *spec['wheelhouses']]:
        (release / name).write_bytes(b'fixture-only unused host asset')
    for name in ('install.sh', 'install.ps1'):
        shutil.copyfile(ROOT / name, release / name)
    (release / 'provenance.json').write_text(json.dumps({
        'acq': {'acq_version': '5.0.0-rc.0', 'source_revision': 'a' * 40},
        'runtimes': {p: {'version': 'fixture-only'} for p in spec['platforms']}}))
    names = [p.name for p in release.iterdir() if p.name != 'SHA256SUMS']
    (release / 'SHA256SUMS').write_text(''.join(
        f'{hashlib.sha256((release / n).read_bytes()).hexdigest()}  {n}\n' for n in sorted(names)))
    assert cli('freeze', release, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    routes = tmp_path / 'routes'
    assert cli('routes', release, routes, '--version', '5.0.0-rc.0', '--source-sha', 'a' * 40,
               '--fixture').returncode == 0
    repo = tmp_path / 'package-repo'
    subprocess.run(['git', 'clone', str(routes / 'preview-npm.bundle'), str(repo)], check=True)
    sha = json.loads((routes / 'packaging.json').read_text())['commit']
    stable = tmp_path / 'stable'
    stable.mkdir()
    (stable / 'acq').write_text('Bash preserved')
    home = tmp_path / 'home'
    home.mkdir()
    env, tools = npm_fixture_env(tmp_path, home)
    assert Path(shutil.which('sh', path=env['PATH'])) == tools['sh']
    without_sh = tmp_path / 'without-sh-bin'
    without_sh.mkdir()
    for name in ('node', 'npm'):
        (without_sh / name).symlink_to(tools[name])
    failed = npm_install(tmp_path / 'without-sh', f'file:{repo}',
                         {**env, 'PATH': str(without_sh)})
    assert failed.returncode != 0
    assert 'spawn sh ENOENT' in failed.stderr
    for prefix in (tmp_path / 'preview-one', tmp_path / 'preview-two'):
        result = npm_install(prefix, f'git+file://{repo}#{sha}', env)
        assert result.returncode == 0, result.stderr + npm_debug_tail(tmp_path, prefix, env)
        package_dir = prefix / 'lib/node_modules/@gsa-tts/agentic-coding-quickstart'
        assert package_dir.is_dir()
        assert not package_dir.is_symlink(), 'installed package must outlive npm cache cleanup'
        launch = subprocess.run([str(prefix / 'bin/acq-python')], capture_output=True, text=True)
        assert launch.returncode == 0, launch.stderr
        assert launch.stdout.strip() == 'acq-python test launcher'
    result = subprocess.run(['npm', 'uninstall', '--global', '--prefix', str(tmp_path / 'preview-two'),
        '--no-audit', '--no-fund', '@gsa-tts/agentic-coding-quickstart'], env=env,
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / 'preview-one/bin/acq-python').exists()
    assert (stable / 'acq').read_text() == 'Bash preserved'
