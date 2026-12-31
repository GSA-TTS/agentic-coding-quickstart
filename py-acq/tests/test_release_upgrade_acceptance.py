"""Offline runner fixtures; these tests do not qualify native release artifacts."""

import io
import json
import os
import platform
import re
import shlex
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts import release_candidate as candidate  # noqa: E402
from scripts import release_upgrade_acceptance as upgrade  # noqa: E402

# Tiny executable packages exercise subprocesses, switches and public symlinks.
# They are deliberately not supplier runtimes or attestations of release assets.
INSTALLER = '''#!/bin/sh
set -eu
sums=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --channel) [ "$2" = python ]; shift 2 ;;
    --source) source=$2; shift 2 ;;
    --ref) version=$2; shift 2 ;;
    --install-dir) root=$2; shift 2 ;;
    --bin-dir) bin=$2; shift 2 ;;
    --sha256) sums=$2; shift 2 ;;
    --yes|--no-prereq-check) shift ;;
    *) exit 2 ;;
  esac
done
[ -n "$sums" ]
[ "$sums" = "$(sha256sum "$source/SHA256SUMS" | cut -d ' ' -f 1)" ]
CHECK_VERSION
target=$root
if [ -d "$root" ] || [ -d "$root.versions" ]; then target="$root.versions/$version"; fi
if [ ! -d "$target" ]; then
  mkdir -p "$target"
  tar -xzf "$source/ARCHIVE" -C "$target"
fi
mkdir -p "$bin"
ln -sf "$target/acq-python" "$bin/acq-python"
'''


def package(parent, version, source, installer=None, real_launcher=False):
    dist = parent / version
    dist.mkdir()
    for name in candidate.asset_names() - {'SHA256SUMS'}:
        (dist / name).write_text('synthetic fixture\n')
    data = {'schema_version': 1, 'command': 'version', 'data': {
        'impl': 'python', 'acq_version': version, 'source_revision': source}}
    launcher = '#!/bin/sh\n[ "$1" = version ] && [ "$2" = --json ] || exit 2\n'
    launcher += "printf '%s\\n' '" + json.dumps(data) + "'\n"
    runtime = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n'.encode()
    content = {'acq-python': launcher.encode(), 'acq': b'#!/bin/sh\nexit 0\n',
               'acq.backends/common.sh': b'# synthetic backend\n',
               'py-acq/runtime/bin/python3': runtime,
               'py-acq/src/acq_py/__init__.py': b'# synthetic source\n',
               'wheelhouse/fixture.txt': b'not a supplier wheel\n'}
    if real_launcher:
        content['acq-python'] = (ROOT / 'acq-python').read_bytes()
        content['py-acq/src/acq_py/__main__.py'] = (
            'import json\nprint(json.dumps(' + repr(data) + '))\n').encode()
    for name in candidate.asset_names():
        if name.startswith('acq-') and name.endswith('.tar.gz'):
            with tarfile.open(dist / name, 'w:gz') as archive:
                for relative, raw in content.items():
                    item = tarfile.TarInfo(relative)
                    item.size = len(raw)
                    item.mode = 0o755 if relative in ('acq', 'acq-python',
                                                     'py-acq/runtime/bin/python3') else 0o644
                    archive.addfile(item, io.BytesIO(raw))
    (dist / 'provenance.json').write_text(json.dumps({'acq': {
        'acq_version': version, 'source_revision': source}}))
    native = f'linux-{platform.machine()}'
    text = INSTALLER.replace('ARCHIVE', f'acq-{native}.tar.gz')
    text = text.replace('CHECK_VERSION', f'[ ! -d "$root" ]\n[ "$version" = {version} ]')
    (dist / 'install.sh').write_bytes(installer.read_bytes() if installer else text.encode())
    (dist / 'SHA256SUMS').write_text(''.join(
        f'{candidate.digest(dist / name)}  {name}\n'
        for name in sorted(candidate.asset_names() - {'SHA256SUMS'})))
    candidate.seal(dist, version, source, '123', '1')
    return dist, candidate.digest(dist / candidate.MANIFEST)


@pytest.fixture
def pair(tmp_path):
    old, old_hash = package(tmp_path, '5.0.0-rc.3', 'a' * 40)
    incoming, incoming_hash = package(tmp_path, '5.0.0-rc.4', 'b' * 40)
    installer = tmp_path / 'reviewed-switch.sh'
    text = INSTALLER.replace('ARCHIVE', f'acq-linux-{platform.machine()}.tar.gz')
    installer.write_text(text.replace('CHECK_VERSION', '# explicit version selects target'))
    return [old, incoming, old_hash, incoming_hash, installer,
            candidate.digest(installer), 'b' * 40]


@pytest.mark.parametrize('index,value', [(2, ''), (3, '0' * 64), (5, '0' * 64),
                                        (6, 'a' * 40), (6, 'fake-source')])
def test_inputs_refuse_missing_pins_wrong_digest_or_source(pair, index, value):
    pair[index] = value
    with pytest.raises(ValueError):
        upgrade.inputs(*pair)


def test_same_version_is_not_cross_version_acceptance(pair):
    pair[1], pair[3] = pair[0], pair[2]
    with pytest.raises(ValueError, match='differing versions'):
        upgrade.inputs(*pair)


def test_reverse_candidate_order_is_not_rc3_upgrade(pair):
    pair[0], pair[1], pair[2], pair[3] = pair[1], pair[0], pair[3], pair[2]
    with pytest.raises(ValueError, match='RC3 followed by a later'):
        upgrade.inputs(*pair)


def test_candidate_asset_tampering_is_not_just_a_manifest_check(pair):
    (pair[1] / 'install.ps1').write_text('tampered fixture')
    with pytest.raises(ValueError, match='candidate hash mismatch'):
        upgrade.inputs(*pair)


def test_old_installer_must_not_be_used_for_rollback(pair):
    pair[4] = pair[0] / 'install.sh'
    pair[5] = candidate.digest(pair[4])
    with pytest.raises(ValueError, match='old installer'):
        upgrade.inputs(*pair)


@pytest.mark.parametrize('key,value', [('impl', 'bash'), ('acq_version', '5.0.0-rc.3'),
                                      ('source_revision', 'a' * 40)])
def test_public_identity_cannot_echo_wrong_package(key, value):
    selected = {'version': '5.0.0-rc.4', 'source_sha': 'b' * 40}
    data = {'impl': 'python', 'acq_version': selected['version'],
            'source_revision': selected['source_sha']}
    data[key] = value
    with pytest.raises(ValueError, match='identity differs'):
        upgrade.version_identity(json.dumps({'schema_version': 1, 'command': 'version',
                                             'data': data}), selected)


@pytest.mark.parametrize('schema', [None, 0, 2, '1', 1.0, True])
def test_public_identity_requires_supported_integer_schema(schema):
    selected = {'version': '5.0.0-rc.4', 'source_sha': 'b' * 40}
    envelope = {'command': 'version', 'data': {
        'impl': 'python', 'acq_version': selected['version'],
        'source_revision': selected['source_sha']}}
    if schema is not None:
        envelope['schema_version'] = schema
    with pytest.raises(ValueError, match='malformed'):
        upgrade.version_identity(json.dumps(envelope), selected)


def test_public_identity_accepts_supported_schema_and_additive_fields():
    selected = {'version': '5.0.0-rc.4', 'source_sha': 'b' * 40}
    data = {'impl': 'python', 'acq_version': selected['version'],
            'source_revision': selected['source_sha']}
    assert upgrade.version_identity(json.dumps({
        'schema_version': 1, 'command': 'version', 'data': data, 'extra': 'allowed'}), selected) == data


def test_environment_does_not_share_user_state_or_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv('ACQ_RUNTIME', '/foreign/runtime')
    monkeypatch.setenv('PYTHONPATH', '/foreign/python')
    monkeypatch.setenv('GITHUB_TOKEN', 'synthetic-test-value')
    monkeypatch.setenv('ACQ_INSTALL_SOURCE', 'https://example.invalid')
    env = upgrade.private_environment(tmp_path, tmp_path / 'bin')
    assert not {'ACQ_RUNTIME', 'PYTHONPATH', 'GITHUB_TOKEN', 'ACQ_INSTALL_SOURCE'} & env.keys()
    for key in ('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'XDG_CONFIG_HOME',
                'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME', 'MSB_HOME', 'TEMP'):
        assert Path(env[key]).is_relative_to(tmp_path)


def test_windows_commands_use_both_actual_public_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(upgrade, 'executable', lambda name: '/reviewed-tools/' + name)
    root, bin_dir = tmp_path / 'preview', tmp_path / 'bin'
    argv = upgrade.install_command(tmp_path / 'switch.ps1', tmp_path / 'old',
                                   '5.0.0-rc.3', root, bin_dir, True, 'c' * 64)
    assert argv == ['/reviewed-tools/pwsh', '-NoLogo', '-NoProfile', '-File',
                    str(tmp_path / 'switch.ps1'), '-Channel', 'python', '-Version',
                    '5.0.0-rc.3', '-Source', str(tmp_path / 'old'), '-InstallDir',
                    str(root), '-Sha256', 'c' * 64, '-Yes', '-NoPrereqCheck', '-NoPath']
    assert '[switch]$NoPath' in (ROOT / 'install.ps1').read_text()
    commands = upgrade.public_commands(root, bin_dir, True)
    assert commands == [
        (root / 'bin/acq-python.ps1', ['/reviewed-tools/pwsh', '-NoLogo', '-NoProfile',
         '-File', str(root / 'bin/acq-python.ps1'), 'version', '--json']),
        (root / 'bin/acq-python.cmd', ['/reviewed-tools/cmd.exe', '/d', '/c',
                                     '.\\acq-python.cmd version --json'])]
    assert not any('python.exe' in arg or 'runpy' in arg for _, argv in commands for arg in argv)


def test_posix_public_regular_file_is_not_installed_symlink(tmp_path):
    (tmp_path / 'acq-python').write_text('foreign command')
    with pytest.raises(ValueError, match='symlink'):
        upgrade.public_commands(tmp_path, tmp_path, False)


def test_public_symlink_cannot_escape_private_installation(tmp_path):
    area, bin_dir = tmp_path / 'installations', tmp_path / 'bin'
    area.mkdir()
    bin_dir.mkdir()
    foreign = tmp_path / 'foreign-command'
    foreign.write_text('synthetic foreign command')
    (bin_dir / 'acq-python').symlink_to(foreign)
    with pytest.raises(ValueError, match='escaped'):
        upgrade.active_payload(area, area / 'preview', bin_dir,
                               tmp_path / 'unused.tar.gz', False, '5.0.0-rc.4', False)


def test_windows_payload_requires_whole_ps1_and_cmd_contract(tmp_path):
    root = tmp_path / 'preview'
    (root / 'bin').mkdir(parents=True)
    selector = root / 'bin/acq-python.ps1'
    script = ROOT / 'install.ps1'
    contract = upgrade.windows_contract(script, candidate.digest(script), '5.0.0-rc.3', True)
    for name, content in contract.items():
        (root / 'bin' / name).write_bytes(content)
    assert upgrade.windows_payload(root, '5.0.0-rc.3', True, contract) == root
    # A pinned expected template is independent of the installed bytes under test.
    contract = {'acq-python.ps1': b'# acq-preview-version=5.0.0-rc.4\r\nreviewed fixture body',
                'acq-python.cmd': b'@echo reviewed fixture route\r\n'}
    for name, content in contract.items():
        (root / 'bin' / name).write_bytes(content)
    assert upgrade.windows_payload(root, '5.0.0-rc.4', False, contract) == (
        tmp_path / 'preview.versions/5.0.0-rc.4')
    selector.write_bytes(b'# acq-preview-version=5.0.0-rc.4\r\nwrong body')
    with pytest.raises(ValueError, match='differs from pinned template'):
        upgrade.windows_payload(root, '5.0.0-rc.4', False, contract)
    selector.write_bytes(contract['acq-python.ps1'])
    (root / 'bin/acq-python.cmd').write_bytes(b'@echo wrong route\r\n')
    with pytest.raises(ValueError, match='differs from pinned template'):
        upgrade.windows_payload(root, '5.0.0-rc.4', False, contract)
    with pytest.raises(ValueError, match='contract required'):
        upgrade.windows_payload(root, '5.0.0-rc.4', False, None)


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_windows_template_extraction_is_static_and_preserves_bytes(tmp_path, newline):
    # Real legacy templates plus SYNTHETIC version helpers: this is parser
    # coverage, not parity with an external switch installer or native execution.
    script = tmp_path / 'installer.ps1'
    source = (ROOT / 'install.ps1').read_text()
    templates = []
    for name in ('Get-PreviewCmdText', 'Get-PreviewPs1Text'):
        matches = re.findall(r'(?ms)^function ' + name + r' \{.*?(?=^function |\Z)', source)
        assert len(matches) == 1
        templates.append(matches[0])
    base = '\n'.join(templates)
    base += '''
function Get-PreviewDelegateCmdText {
    return (Get-PreviewCmdText).Replace('%~dp0..\\acq.ps1', '%~dp0acq-python.ps1')
}
function Get-PreviewVersionPs1Text {
    return "# acq-preview-version=$SelectedVersion`r`n" + @'
$root = (Split-Path -Parent $PSScriptRoot) + '.versions'
& (Join-Path (Join-Path $root $version) 'acq-python.ps1') @args
'@
}
'''
    script.write_bytes(base.replace('\n', newline).encode())
    pin = candidate.digest(script)
    contract = upgrade.windows_contract(script, pin, '5.0.0-rc.4', False)
    expected = ("$root = (Split-Path -Parent $PSScriptRoot) + '.versions'" + newline
                + "& (Join-Path (Join-Path $root $version) 'acq-python.ps1') @args")
    assert contract['acq-python.ps1'] == b'# acq-preview-version=5.0.0-rc.4\r\n' + expected.encode()
    assert b'%~dp0acq-python.ps1' in contract['acq-python.cmd']
    assert b'%~dp0..\\acq.ps1' not in contract['acq-python.cmd']
    duplicate = tmp_path / 'duplicate.ps1'
    duplicate.write_bytes(script.read_bytes() + b'\nfunction Get-PreviewVersionPs1Text {\n}\n')
    with pytest.raises(ValueError, match='ambiguous Windows template definitions'):
        upgrade.windows_contract(duplicate, candidate.digest(duplicate), '5.0.0-rc.4', False)
    script.write_bytes(script.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='digest mismatch'):
        upgrade.windows_contract(script, pin, '5.0.0-rc.4', False)


@pytest.mark.parametrize('name', ['sh', 'pwsh', 'cmd.exe'])
def test_tools_ignore_empty_relative_and_current_directory_shadows(tmp_path, monkeypatch, name):
    resolver = upgrade.load().hostexec
    filename = name + '.exe' if os.name == 'nt' and not name.endswith('.exe') else name
    trusted = tmp_path / 'trusted'
    relative = tmp_path / 'relative'
    trusted.mkdir()
    relative.mkdir()
    for directory in (tmp_path, relative, trusted):
        path = directory / filename
        path.write_bytes(b'synthetic executable fixture')
        path.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH', os.pathsep.join(['', '.', 'relative', str(trusted)]))
    assert upgrade.executable(name) == str(trusted / filename)
    monkeypatch.setenv('PATH', os.pathsep.join(['', '.', 'relative']))
    with pytest.raises(ValueError, match='absolute PATH'):
        upgrade.executable(name)
    monkeypatch.setattr(resolver, 'which', lambda *args: 'relative/tool')
    with pytest.raises(ValueError, match='absolute PATH'):
        upgrade.executable(name)


def test_preservation_detects_modified_stable_and_profile(tmp_path):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    upgrade.private_environment(tmp_path, bin_dir)
    files = upgrade.seed_preservation(tmp_path, bin_dir, False)
    upgrade.preserved(files, bin_dir, tmp_path, False)
    (tmp_path / 'home/.profile').write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        upgrade.preserved(files, bin_dir, tmp_path, False)


def test_preservation_rejects_fixture_type_change(tmp_path):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    upgrade.private_environment(tmp_path, bin_dir)
    files = upgrade.seed_preservation(tmp_path, bin_dir, False)
    profile = tmp_path / 'home/.profile'
    profile.unlink()
    profile.mkdir()
    with pytest.raises(ValueError, match='changed type'):
        upgrade.preserved(files, bin_dir, tmp_path, False)


LINUX = platform.system() == 'Linux' and platform.machine() in ('x86_64', 'aarch64')


@pytest.mark.skipif(not LINUX or sys.version_info < (3, 12),
                    reason='real POSIX launcher requires Linux fixture and Python >=3.12')
def test_real_launcher_path_fallback_cannot_hide_nonexecutable_runtime(tmp_path, monkeypatch):
    dist, _ = package(tmp_path, '5.0.0-rc.3', 'a' * 40, real_launcher=True)
    private, tools = tmp_path / 'private', tmp_path / 'tools'
    private.mkdir()
    tools.mkdir()
    (tools / 'python3').symlink_to(sys.executable)
    monkeypatch.setenv('PATH', str(tools) + os.pathsep + os.environ.get('PATH', ''))
    root, bin_dir = private / 'preview', private / 'bin'
    bin_dir.mkdir()
    env = upgrade.private_environment(private, bin_dir)
    files = upgrade.seed_preservation(private, bin_dir, False)
    argv = upgrade.install_command(dist / 'install.sh', dist, '5.0.0-rc.3', root,
                                   bin_dir, False, candidate.digest(dist / 'SHA256SUMS'))
    result = upgrade.run(argv, label='Real launcher fixture install', timeout=60,
                         env=env, cwd=str(private))
    assert result.returncode == 0
    selected = candidate.verify(dist)
    archive = dist / f'acq-linux-{platform.machine()}.tar.gz'
    payload = upgrade.active_payload(private, root, bin_dir, archive, False,
                                     selected['version'], True)
    assert upgrade.observe(root, bin_dir, False, selected, env, private, payload)
    runtime = payload / 'py-acq/runtime/bin/python3'
    runtime.chmod(runtime.stat().st_mode & ~0o111)
    upgrade.installed_matches(archive, payload)  # Byte checks alone miss this change.
    _, command = upgrade.public_commands(root, bin_dir, False)[0]
    fallback = upgrade.run(command, label='Healthy PATH fallback fixture', timeout=60,
                           env=env, cwd=str(bin_dir))
    assert fallback.returncode == 0
    assert upgrade.version_identity(fallback.stdout, selected)['impl'] == 'python'
    before = {path: upgrade.file_snapshot(path) for path in tmp_path.rglob('*')
              if path.is_symlink() or path.is_file()}
    def forbidden(*args, **kwargs):
        pytest.fail('nonexecutable bundled runtime must be refused before public execution')
    monkeypatch.setattr(upgrade, 'run', forbidden)
    with pytest.raises(ValueError, match='bundled runtime is not executable'):
        upgrade.observe(root, bin_dir, False, selected, env, private, payload)
    assert before == {path: upgrade.file_snapshot(path) for path in tmp_path.rglob('*')
                      if path.is_symlink() or path.is_file()}
    upgrade.preserved(files, bin_dir, private, False)
    assert runtime.stat().st_mode & 0o111 == 0


@pytest.mark.skipif(os.name == 'nt', reason='POSIX archive runtime symlink and execute modes')
def test_runtime_accepts_archive_verified_local_executable_symlink(tmp_path):
    payload, archive = tmp_path / 'payload', tmp_path / 'runtime.tar.gz'
    runtime_dir = payload / 'py-acq/runtime/bin'
    runtime_dir.mkdir(parents=True)
    target = runtime_dir / 'python3.12'
    target.write_bytes(b'synthetic runtime; not executed')
    target.chmod(0o755)
    (runtime_dir / 'python3').symlink_to('python3.12')
    with tarfile.open(archive, 'w:gz') as packed:
        packed.add(payload / 'py-acq', arcname='py-acq')
    upgrade.installed_matches(archive, payload)
    upgrade.check_runtime(payload, False)


@pytest.mark.parametrize('windows', [False, True])
def test_runtime_refuses_directory_type(tmp_path, windows):
    runtime = tmp_path / 'py-acq/runtime' / ('python.exe' if windows else 'bin/python3')
    runtime.mkdir(parents=True)
    with pytest.raises(ValueError, match='local regular file'):
        upgrade.check_runtime(tmp_path, windows)


def test_runtime_requires_executable_access_even_with_execute_bits(tmp_path, monkeypatch):
    runtime = tmp_path / 'py-acq/runtime/bin/python3'
    runtime.parent.mkdir(parents=True)
    runtime.write_bytes(b'not executed')
    runtime.chmod(0o755)
    monkeypatch.setattr(upgrade.os, 'access', lambda path, mode: False)
    with pytest.raises(ValueError, match='bundled runtime is not executable'):
        upgrade.check_runtime(tmp_path, False)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX symlink fixture')
def test_runtime_refuses_target_outside_runtime_tree(tmp_path):
    runtime_dir = tmp_path / 'py-acq/runtime/bin'
    runtime_dir.mkdir(parents=True)
    foreign = tmp_path / 'foreign-python'
    foreign.write_bytes(b'not executed')
    foreign.chmod(0o755)
    (runtime_dir / 'python3').symlink_to(foreign)
    with pytest.raises(ValueError, match='local regular file'):
        upgrade.check_runtime(tmp_path, False)


@pytest.mark.skipif(not LINUX, reason='real POSIX installer with synthetic Linux package')
def test_real_repository_installer_accepts_constructed_command_and_checksum_pin(tmp_path):
    dist, _ = package(tmp_path, '5.0.0-rc.3', 'a' * 40, ROOT / 'install.sh')
    private = tmp_path / 'private'
    private.mkdir()
    root, bin_dir = private / 'preview', private / 'bin'
    env = upgrade.private_environment(private, bin_dir)
    argv = upgrade.install_command(dist / 'install.sh', dist, '5.0.0-rc.3', root,
                                   bin_dir, False, candidate.digest(dist / 'SHA256SUMS'))
    bad = list(argv)
    bad[bad.index('--sha256') + 1] = '0' * 64
    rejected = upgrade.run(bad, label='Wrong pin fixture', timeout=60, env=env, cwd=str(private))
    assert rejected.returncode != 0
    assert 'SHA256SUMS pin mismatch' in rejected.stderr
    result = upgrade.run(argv, label='Real installer fixture', timeout=60, env=env, cwd=str(private))
    assert result.returncode == 0
    selected = candidate.verify(dist)
    payload = upgrade.active_payload(private, root, bin_dir, dist / f'acq-linux-{platform.machine()}.tar.gz',
                                     False, selected['version'], True)
    assert upgrade.observe(root, bin_dir, False, selected, env, private, payload)


@pytest.mark.skipif(not LINUX, reason='reviewed POSIX switch installer integration')
def test_explicitly_pinned_real_switch_installer_round_trip(tmp_path):
    supplied = os.environ.get('RELEASE_TEST_UPGRADE_INSTALLER')
    if not supplied:
        pytest.skip('primary must supply reviewed switch installer and independent digest')
    installer = Path(supplied).absolute()
    expected = upgrade.sha256(os.environ.get('RELEASE_TEST_UPGRADE_INSTALLER_SHA256', ''))
    assert candidate.digest(installer) == expected
    old, old_hash = package(tmp_path, '5.0.0-rc.3', 'a' * 40, ROOT / 'install.sh')
    incoming, incoming_hash = package(tmp_path, '5.0.0-rc.4', 'b' * 40, installer)
    report = upgrade.evidence()
    upgrade.exercise(old, incoming, old_hash, incoming_hash, installer, expected, 'b' * 40, report)
    assert report['status'] == 'passed-local-rehearsal'
    assert [step['version'] for step in report['transitions']] == [
        '5.0.0-rc.3', '5.0.0-rc.4', '5.0.0-rc.3']
    assert not report['native_artifact_qualification']


@pytest.mark.skipif(not LINUX, reason='fixture and real POSIX parsers')
def test_both_parsers_reject_invented_switch_flag(pair, tmp_path):
    env = upgrade.private_environment(tmp_path, tmp_path / 'bin')
    for script in (pair[4], ROOT / 'install.sh'):
        result = upgrade.run([upgrade.executable('sh'), str(script), '--channel', 'python',
                              '--ref', '5.0.0-rc.4', '--switch-preview'],
                             label='Unknown argument fixture', timeout=30, env=env, cwd=str(tmp_path))
        assert result.returncode != 0


def test_progress_captures_both_child_streams_without_printing_them(capsys):
    result = upgrade.run([sys.executable, '-c',
                          'import sys; print("fixture-stdout"); print("fixture-stderr", file=sys.stderr)'],
                         label='Output capture fixture', timeout=10)
    assert 'fixture-stdout' in result.stdout and 'fixture-stderr' in result.stderr
    captured = capsys.readouterr()
    assert 'fixture-stdout' not in captured.out + captured.err
    assert 'fixture-stderr' not in captured.out + captured.err


@pytest.mark.skipif(not LINUX, reason='executable fake Linux packages, not Windows qualification')
def test_real_subprocess_old_candidate_old_preserves_versions_and_sources(pair):
    before = {p: p.read_bytes() for dist in pair[:2] for p in dist.iterdir()}
    report = upgrade.evidence()
    upgrade.exercise(*pair, report)
    assert report['status'] == 'passed-local-rehearsal'
    assert [step['version'] for step in report['transitions']] == [
        '5.0.0-rc.3', '5.0.0-rc.4', '5.0.0-rc.3']
    assert [step['installer_sha256'] for step in report['transitions']] == [
        candidate.digest(pair[0] / 'install.sh'), pair[5], pair[5]]
    assert [step['checksums_sha256'] for step in report['transitions']] == [
        candidate.digest(dist / 'SHA256SUMS') for dist in (pair[0], pair[1], pair[0])]
    assert all(step['launchers'][0]['route'] == 'acq-python' for step in report['transitions'])
    assert all(step['preservation'].endswith('stable public fixture passed')
               for step in report['transitions'])
    assert report['transitions'][-1]['retained_versions'] == 2
    assert all(p.read_bytes() == content for p, content in before.items())
    assert report['publication_authorized'] is False
    assert report['native_artifact_qualification'] is False
    assert report['shared_state_rollback'].startswith('not-tested')
    assert report['supplier_or_backend_qualification'] == 'not-tested'
    assert str(pair[0].parent) not in json.dumps(report)


@pytest.mark.skipif(not LINUX, reason='executable fake Linux packages')
def test_runner_fails_if_external_installer_refuses_rollback(pair):
    # Initial installation and forward switch work; using a forward-only installer
    # for the back-out must fail instead of recording a third success.
    text = pair[4].read_text().replace('# explicit version selects target',
                                     '[ "$version" != 5.0.0-rc.3 ]')
    pair[4].write_text(text)
    pair[5] = candidate.digest(pair[4])
    report = upgrade.evidence()
    with pytest.raises(ValueError, match='installer failed'):
        upgrade.exercise(*pair, report)
    assert len(report['transitions']) == 2
    assert report['status'] == 'incomplete'


@pytest.mark.skipif(not LINUX, reason='executable fake Linux packages')
def test_runner_detects_discarded_retained_user_changes(pair):
    text = pair[4].read_text().replace('mkdir -p "$bin"',
        'find "${root%/*}" -name "acceptance-*-user-file.txt" -exec rm {} \\;\nmkdir -p "$bin"')
    pair[4].write_text(text)
    pair[5] = candidate.digest(pair[4])
    with pytest.raises(ValueError, match='missing or modified'):
        upgrade.exercise(*pair, upgrade.evidence())


@pytest.mark.skipif(not LINUX, reason='POSIX extra-launcher and mode regression fixtures')
@pytest.mark.parametrize('change,message', [
    ('cp "$target/acq-python" "$target/identity-only"\n'
     'ln -sf "$target/identity-only" "$bin/acq-python"', 'exact archived'),
    ('chmod a-x "$bin/acq"', 'user file changed'),
])
def test_installer_cannot_substitute_sibling_or_remove_stable_execute_bit(pair, change, message):
    # The genuine archive payload remains intact. The extra launcher emits the
    # correct identity, and chmod changes no bytes; neither may count as success.
    pair[4].write_text(pair[4].read_text() + '\n' + change + '\n')
    pair[5] = candidate.digest(pair[4])
    report = upgrade.evidence()
    with pytest.raises(ValueError, match=message):
        upgrade.exercise(*pair, report)
    assert len(report['transitions']) == 1
    assert report['status'] == 'incomplete'


def test_observe_refuses_unarchived_sibling_before_execution(tmp_path, monkeypatch):
    payload, bin_dir = tmp_path / 'payload', tmp_path / 'bin'
    payload.mkdir()
    bin_dir.mkdir()
    (payload / 'acq-python').write_bytes(b'archived launcher')
    (payload / 'identity-only').write_bytes(b'unarchived launcher')
    (bin_dir / 'acq-python').symlink_to(payload / 'identity-only')
    def forbidden(*args, **kwargs):
        pytest.fail('unarchived sibling must not execute')
    monkeypatch.setattr(upgrade, 'run', forbidden)
    with pytest.raises(ValueError, match='does not select'):
        upgrade.observe(tmp_path, bin_dir, False, {}, {}, tmp_path, payload)


@pytest.mark.parametrize('name', ['acq-python.ps1', 'acq-python.cmd'])
def test_windows_observation_refuses_changed_body_before_execution(tmp_path, monkeypatch, name):
    (tmp_path / 'bin').mkdir()
    contract = {'acq-python.ps1': b'# acq-preview-version=5.0.0-rc.4\r\nreviewed body',
                'acq-python.cmd': b'@echo reviewed route\r\n'}
    for filename, content in contract.items():
        (tmp_path / 'bin' / filename).write_bytes(content)
    with (tmp_path / 'bin' / name).open('ab') as stream:
        stream.write(b'\r\nchanged route with identical identity output')
    def forbidden(*args, **kwargs):
        pytest.fail('unverified Windows command must not execute')
    monkeypatch.setattr(upgrade, 'run', forbidden)
    with pytest.raises(ValueError, match='differs from pinned template'):
        upgrade.observe(tmp_path, tmp_path / 'bin', True, {}, {}, tmp_path, tmp_path, contract)


@pytest.mark.parametrize('stream,code', [('unexpected\n', 0), ('stable-bash-fixture\n', 7)])
def test_stable_public_fixture_requires_expected_output_and_success(tmp_path, monkeypatch, stream, code):
    import subprocess
    calls = []
    def observed(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, code, stream, '')
    monkeypatch.setattr(upgrade, 'run', observed)
    with pytest.raises(ValueError, match='stable public command fixture failed'):
        upgrade.observe_stable(tmp_path, False, {'PATH': str(tmp_path)})
    assert calls == [[str(tmp_path / 'acq')]]


def test_cli_retains_sanitized_failure_not_success(pair, tmp_path, monkeypatch):
    report = tmp_path / 'observation.json'
    monkeypatch.setattr(sys, 'argv', ['release_upgrade_acceptance',
        '--old-dist', str(pair[0]), '--candidate-dist', str(pair[1]),
        '--old-manifest-sha256', pair[2], '--candidate-manifest-sha256', pair[3],
        '--switch-installer', str(pair[4]), '--switch-installer-sha256', '0' * 64,
        '--switch-installer-source', pair[6], '--report', str(report)])
    assert upgrade.main() == 1
    data = json.loads(report.read_text())
    assert data['status'] == 'failed-local-rehearsal'
    assert data['error_type'] == 'ValueError'
    assert not data['transitions']
    assert not data['publication_authorized']
    assert not data['native_artifact_qualification']
    assert str(tmp_path) not in report.read_text()
    with pytest.raises(FileExistsError):
        upgrade.main()
