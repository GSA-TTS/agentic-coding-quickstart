"""Offline old -> candidate -> old public-launcher rehearsal, not release authority."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from .release_candidate import digest, identity, verify
from .release_host import installed_matches, native_platform
from .release_oracle import load
from .release_progress import run


def executable(name: str) -> str:
    resolver = load().hostexec
    found = resolver.which(name, os.environ.get('PATH', ''))
    if not found or not resolver._is_absolute(found):
        raise ValueError('required tool unavailable on absolute PATH entries')
    return found


def sha256(value: str) -> str:
    if not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('independently recorded lowercase SHA256 required')
    return value


def inputs(old: Path, incoming: Path, old_hash: str, incoming_hash: str,
           installer: Path, installer_hash: str, installer_source: str) -> tuple[dict, dict]:
    previous = verify(old, sha256(old_hash))
    candidate = verify(incoming, sha256(incoming_hash))
    if previous['version'] == candidate['version']:
        raise ValueError('differing versions required; reinstall is not upgrade acceptance')
    if previous['version'] != '5.0.0-rc.3' or int(candidate['version'].rsplit('.', 1)[1]) <= 3:
        raise ValueError('this rehearsal requires RC3 followed by a later candidate')
    identity(candidate['version'], installer_source)
    if installer_source != candidate['source_sha']:
        raise ValueError('switch installer source must be the candidate source identity')
    if digest(installer) != sha256(installer_hash):
        raise ValueError('switch installer digest mismatch')
    if installer_hash in (previous['assets']['install.sh'], previous['assets']['install.ps1']):
        raise ValueError('old installer must never perform either switch')
    return previous, candidate


def private_environment(private: Path, bin_dir: Path) -> dict[str, str]:
    # Do not inherit credentials, implementation overrides, Python paths or installer knobs.
    allowed = {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT',
               'PROCESSOR_ARCHITECTURE', 'PROGRAMFILES', 'PROGRAMFILES(X86)'}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    path = next((v for k, v in env.items() if k.upper() == 'PATH'), '')
    env = {k: v for k, v in env.items() if k.upper() != 'PATH'}
    env['PATH'] = os.pathsep.join([str(bin_dir), *load().hostexec._path_entries(path)])
    homes = {'HOME': 'home', 'USERPROFILE': 'home', 'XDG_CONFIG_HOME': 'config',
             'XDG_DATA_HOME': 'data', 'XDG_STATE_HOME': 'state', 'XDG_CACHE_HOME': 'cache',
             'APPDATA': 'appdata', 'LOCALAPPDATA': 'localappdata', 'MSB_HOME': 'msb',
             'TMPDIR': 'tmp', 'TMP': 'tmp', 'TEMP': 'tmp'}
    for key, relative in homes.items():
        directory = private / relative
        directory.mkdir(exist_ok=True)
        env[key] = str(directory)
    env.update(PYTHONDONTWRITEBYTECODE='1', NoDefaultCurrentDirectoryInExePath='1')
    return env


def install_command(installer: Path, dist: Path, version: str, root: Path,
                    bin_dir: Path, windows: bool, sums_hash: str) -> list[str]:
    sha256(sums_hash)
    if windows:
        return [executable('pwsh'), '-NoLogo', '-NoProfile', '-File', str(installer),
                '-Channel', 'python', '-Version', version, '-Source', str(dist),
                '-InstallDir', str(root), '-Sha256', sums_hash,
                '-Yes', '-NoPrereqCheck', '-NoPath']
    return [executable('sh'), str(installer), '--channel', 'python', '--ref', version,
            '--source', str(dist), '--install-dir', str(root), '--bin-dir', str(bin_dir),
            '--sha256', sums_hash, '--yes', '--no-prereq-check']


def public_commands(root: Path, bin_dir: Path, windows: bool) -> list[tuple[Path, list[str]]]:
    if not windows:
        path = bin_dir / 'acq-python'
        if not path.is_symlink():
            raise ValueError('public POSIX command must be the installed symlink')
        return [(path, [str(path), 'version', '--json'])]
    ps1, cmd = root / 'bin/acq-python.ps1', root / 'bin/acq-python.cmd'
    # Use cwd plus the fixed basename for CMD; no user path is shell-evaluated.
    return [(ps1, [executable('pwsh'), '-NoLogo', '-NoProfile', '-File', str(ps1),
                   'version', '--json']),
            (cmd, [executable('cmd.exe'), '/d', '/c', '.\\acq-python.cmd version --json'])]


def version_identity(stdout: str, candidate: dict) -> dict:
    try:
        envelope = json.loads(stdout)
        if type(envelope['schema_version']) is not int or envelope['schema_version'] != 1:
            raise ValueError('unsupported version response schema')
        if envelope['command'] != 'version':
            raise ValueError('not a version response')
        data = envelope['data']
        observed = {key: data[key] for key in ('impl', 'acq_version', 'source_revision')}
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('public version JSON is malformed') from exc
    if observed != {'impl': 'python', 'acq_version': candidate['version'],
                    'source_revision': candidate['source_sha']}:
        raise ValueError('public version identity differs from selected package')
    return observed


def payload_root(area: Path, archive: Path, marker: str = '') -> Path:
    """Locate retained bytes without assuming the switch installer's version directory name."""
    for source in sorted(area.rglob('py-acq')):
        root = source.parent
        if not root.resolve().is_relative_to(area.resolve()) or source.is_symlink():
            continue
        if marker and not (root / marker).is_file():
            continue
        try:
            installed_matches(archive, root)
        except (ValueError, OSError):
            continue
        return root
    raise ValueError('selected or retained package bytes are missing or modified')


def windows_contract(installer: Path, expected: str, version: str, initial: bool) -> dict[str, bytes]:
    """Read literal templates from independently reviewed pinned source; never evaluate PowerShell."""
    if digest(installer) != sha256(expected):
        raise ValueError('Windows template installer digest mismatch')
    identity(version, '0' * 40)
    source = installer.read_bytes().decode('utf-8-sig')
    names = ['Get-PreviewCmdText', 'Get-PreviewPs1Text']
    if not initial:
        names += ['Get-PreviewDelegateCmdText', 'Get-PreviewVersionPs1Text']
    if any(len(re.findall(r'(?m)^function ' + name + r' \{', source)) != 1 for name in names):
        raise ValueError('ambiguous Windows template definitions')
    cmd = re.search(r"(?m)^function Get-PreviewCmdText \{\r?\n    return (.+)\r?\n\}", source)
    legacy = re.search(r"(?m)^function Get-PreviewPs1Text \{\r?\n    return '([^'\r\n]*)'\r?\n\}", source)
    if not cmd or not legacy:
        raise ValueError('unsupported Windows literal template contract')
    expression = cmd[1].rstrip('\r')
    tokens = expression.split(' + ')
    if any(token != '"`r`n"' and not re.fullmatch(r"'[^'\r\n]*'", token) for token in tokens):
        raise ValueError('unsupported Windows CMD template expression')
    cmd_text = ''.join('\r\n' if token == '"`r`n"' else token[1:-1] for token in tokens)
    ps1 = legacy[1]
    if not initial:
        delegate = "return (Get-PreviewCmdText).Replace('%~dp0..\\acq.ps1', '%~dp0acq-python.ps1')"
        if source.count(delegate) != 1 or cmd_text.count('%~dp0..\\acq.ps1') != 1:
            raise ValueError('unsupported Windows CMD delegation contract')
        body = re.search(r'    return "# acq-preview-version=\$SelectedVersion`r`n" \+ @\'\r?\n'
                         r"(.*?)\r?\n'@\r?\n\}", source, re.DOTALL)
        if not body:
            raise ValueError('unsupported Windows version template contract')
        ps1 = f'# acq-preview-version={version}\r\n' + body[1]
        cmd_text = cmd_text.replace('%~dp0..\\acq.ps1', '%~dp0acq-python.ps1')
    return {'acq-python.ps1': ps1.encode('ascii'), 'acq-python.cmd': cmd_text.encode('ascii')}


def check_windows_commands(root: Path, contract: dict[str, bytes] | None) -> None:
    if contract is None or set(contract) != {'acq-python.ps1', 'acq-python.cmd'}:
        raise ValueError('independently pinned Windows command contract required')
    for name, expected in contract.items():
        path = root / 'bin' / name
        if (path.is_symlink() or path.is_junction() or not path.is_file()
                or path.read_bytes() != expected):
            raise ValueError('Windows public command differs from pinned template')


def windows_payload(root: Path, version: str, initial: bool, contract: dict[str, bytes] | None) -> Path:
    check_windows_commands(root, contract)
    return root if initial else root.with_name(root.name + '.versions') / version


def active_payload(area: Path, root: Path, bin_dir: Path, archive: Path,
                   windows: bool, version: str, initial: bool,
                   contract: dict[str, bytes] | None = None) -> Path:
    if windows:
        selected = windows_payload(root, version, initial, contract)
    else:
        path = bin_dir / 'acq-python'
        if not path.is_symlink():
            raise ValueError('public POSIX command must be the installed symlink')
        selected = path.resolve(strict=True).parent
    if not selected.resolve().is_relative_to(area):
        raise ValueError('public launcher escaped private installation')
    if not windows and path.resolve(strict=True) != selected / 'acq-python':
        raise ValueError('public symlink must select the exact archived acq-python launcher')
    installed_matches(archive, selected)
    return selected


def seed_preservation(private: Path, bin_dir: Path, windows: bool) -> dict:
    # A fixture for the stable command, not evidence of a real Bash distribution.
    stable = private / 'stable'
    stable.mkdir()
    files = {stable / 'acq': b'#!/bin/sh\nprintf "stable-bash-fixture\\n"\n',
             stable / 'acq.cmd': b'@echo stable-bash-fixture\r\n',
             stable / 'acq.ps1': b'Write-Output "stable-bash-fixture"\r\n',
             private / 'home/.profile': b'# synthetic user profile\n',
             private / 'home/.bashrc': b'# synthetic bash configuration\n',
             private / 'config/user-settings': b'user changes: keep these bytes\x00\n'}
    for path, content in files.items():
        path.write_bytes(content)
    (stable / 'acq').chmod(0o755)
    if not windows:
        (bin_dir / 'acq').symlink_to(stable / 'acq')
    else:
        for name in ('acq.cmd', 'acq.ps1'):
            path = bin_dir / name
            files[path] = (stable / name).read_bytes()
            path.write_bytes(files[path])
    paths = [*files, *([] if windows else [bin_dir / 'acq'])]
    return {path: file_snapshot(path) for path in paths}


def file_snapshot(path: Path) -> tuple[int, bytes | str]:
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        return mode, str(path.readlink())
    if not stat.S_ISREG(mode) or path.is_junction():
        raise ValueError('preserved fixture changed type')
    return mode, path.read_bytes()


def preserved(files: dict, bin_dir: Path, private: Path, windows: bool) -> None:
    if any(file_snapshot(path) != snapshot for path, snapshot in files.items()):
        raise ValueError('stable command, profile or unrelated user file changed')
    if not windows and (not (bin_dir / 'acq').is_symlink()
                        or (bin_dir / 'acq').readlink() != private / 'stable/acq'):
        raise ValueError('stable Bash public command changed')


def observe_stable(bin_dir: Path, windows: bool, env: dict) -> None:
    commands = ([[executable('pwsh'), '-NoLogo', '-NoProfile', '-File', str(bin_dir / 'acq.ps1')],
                 [executable('cmd.exe'), '/d', '/c', '.\\acq.cmd']] if windows else
                [[str(bin_dir / 'acq')]])
    for argv in commands:
        result = run(argv, label='Stable command fixture', timeout=60, env=env, cwd=str(bin_dir))
        if result.returncode or result.stdout != 'stable-bash-fixture\n' or result.stderr:
            raise ValueError('stable public command fixture failed')


def check_runtime(payload: Path, windows: bool) -> None:
    """Qualify the bundled route without executing it or allowing PATH fallback."""
    runtime_root = payload / 'py-acq/runtime'
    runtime = runtime_root / ('python.exe' if windows else 'bin/python3')
    # installed_matches already binds any symlinks to the archive. Keep valid
    # supplier links, but require their final target to be a local regular file.
    target = runtime.resolve(strict=True)
    mode = target.stat().st_mode
    if (not target.is_relative_to(runtime_root.resolve()) or not stat.S_ISREG(mode)
            or target.is_junction()):
        raise ValueError('selected bundled runtime must be a local regular file')
    if not windows and (not mode & 0o111 or not os.access(runtime, os.X_OK)):
        raise ValueError('selected bundled runtime is not executable')


def observe(root: Path, bin_dir: Path, windows: bool, candidate: dict,
            env: dict, private: Path, payload: Path, contract: dict[str, bytes] | None = None) -> list[dict]:
    observations = []
    if windows:
        check_windows_commands(root, contract)
    for path, argv in public_commands(root, bin_dir, windows):
        target = path.resolve(strict=True)
        if not target.is_relative_to(private):
            raise ValueError('public launcher escaped private installation')
        if not windows and target != payload.resolve() / 'acq-python':
            raise ValueError('public symlink does not select the verified payload')
        check_runtime(payload, windows)
        result = run(argv, label='Public launcher identity', timeout=60,
                     env=env, cwd=str(path.parent))
        if result.returncode:
            raise ValueError('public launcher failed')
        observations.append({'route': path.name, 'sha256': digest(target),
                             'identity': version_identity(result.stdout, candidate)})
    return observations


def evidence() -> dict:
    return {'schema': 1, 'status': 'incomplete', 'kind': 'local-rehearsal',
            'publication_authorized': False, 'native_artifact_qualification': False,
            'shared_state_rollback': 'not-tested; executable back-out does not reverse state',
            'supplier_or_backend_qualification': 'not-tested', 'transitions': []}


def record_inputs(report: dict, previous: dict, candidate: dict, old_hash: str,
                  incoming_hash: str, installer_hash: str, installer_source: str, native: str) -> None:
    name = 'install.ps1' if native == 'windows-x86_64' else 'install.sh'
    report.update(platform=native, inputs={
        'old': {**previous, 'manifest_sha256': old_hash},
        'candidate': {**candidate, 'manifest_sha256': incoming_hash},
        'initial_installer': {'asset': name, 'sha256': previous['assets'][name],
                              'source_sha': previous['source_sha']},
        'switch_installer': {'sha256': installer_hash, 'source_sha': installer_source,
                              'source_binding': 'operator-recorded; not authenticated here'}})


def record_transition(report: dict, label: str, selected: dict, script: Path,
                      launchers: list[dict], retained: list) -> None:
    report['transitions'].append({'step': label, 'version': selected['version'],
                                  'installer_sha256': digest(script), 'launchers': launchers,
                                  'checksums_sha256': selected['assets']['SHA256SUMS'],
                                  'preservation': 'bytes-type-mode-identical; stable public fixture passed',
                                  'retained_versions': len(retained)})


def exercise(old: Path, incoming: Path, old_hash: str, incoming_hash: str,
             installer: Path, installer_hash: str, installer_source: str, report: dict) -> None:
    previous, candidate = inputs(old, incoming, old_hash, incoming_hash,
                                 installer, installer_hash, installer_source)
    native = native_platform()
    windows = native == 'windows-x86_64'
    name = 'install.ps1' if windows else 'install.sh'
    archive = 'acq-windows-x64.zip' if windows else f'acq-{native}.tar.gz'
    record_inputs(report, previous, candidate, old_hash, incoming_hash,
                  installer_hash, installer_source, native)
    with tempfile.TemporaryDirectory(prefix='acq-upgrade-rehearsal-') as tmp:
        private = Path(tmp).resolve()
        area, bin_dir = private / 'installations', private / 'bin'
        area.mkdir()
        bin_dir.mkdir()
        root = area / 'preview'
        env = private_environment(private, bin_dir)
        files = seed_preservation(private, bin_dir, windows)
        retained = []
        steps = [('old', old, previous, old / name),
                 ('candidate', incoming, candidate, installer),
                 ('back-out', old, previous, installer)]
        for label, dist, selected, script in steps:
            report['phase'] = label
            # Reverify all source assets at each boundary, without editing them.
            inputs(old, incoming, old_hash, incoming_hash, installer, installer_hash, installer_source)
            contract = windows_contract(script, selected['assets'][name] if label == 'old' else installer_hash,
                                        selected['version'], label == 'old') if windows else None
            argv = install_command(script, dist, selected['version'], root, bin_dir,
                                   windows, selected['assets']['SHA256SUMS'])
            result = run(argv, label=f'Install {label}', timeout=300, env=env, cwd=str(private))
            if result.returncode:
                raise ValueError('installer failed; inspect independently before retry')
            active = active_payload(area, root, bin_dir, dist / archive,
                                    windows, selected['version'], label == 'old', contract)
            launchers = observe(root, bin_dir, windows, selected, env, private, active, contract)
            installed_matches(dist / archive, active)
            check_retained(retained, area)
            preserved(files, bin_dir, private, windows)
            observe_stable(bin_dir, windows, env)
            if label != 'back-out':
                retain_fixture(active, dist / archive, label, retained)
            record_transition(report, label, selected, script, launchers, retained)
        inputs(old, incoming, old_hash, incoming_hash, installer, installer_hash, installer_source)
    report['status'] = 'passed-local-rehearsal'


def retain_fixture(root: Path, archive: Path, label: str, retained: list) -> None:
    name = f'acceptance-{label}-user-file.txt'
    path = root / name
    if path.exists():
        raise ValueError('fixture collides with package content')
    path.write_bytes(b'original user content\n')
    content = b'user-modified content retained byte-identically\x00\n'
    path.write_bytes(content)
    retained.append((archive, name, content))


def check_retained(retained: list, area: Path) -> None:
    for archive, name, content in retained:
        root = payload_root(area, archive, name)
        path = root / name
        if path.is_symlink() or path.read_bytes() != content:
            raise ValueError('retained version lost the user-modified file')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old-dist', type=Path, required=True)
    parser.add_argument('--candidate-dist', type=Path, required=True)
    parser.add_argument('--old-manifest-sha256', required=True)
    parser.add_argument('--candidate-manifest-sha256', required=True)
    parser.add_argument('--switch-installer', type=Path, required=True)
    parser.add_argument('--switch-installer-sha256', required=True)
    parser.add_argument('--switch-installer-source', required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    report = evidence()
    old, incoming = args.old_dist.resolve(), args.candidate_dist.resolve()
    output = args.report.resolve()
    if output.is_relative_to(old) or output.is_relative_to(incoming):
        parser.error('report must be outside immutable source assets')
    # Exclusive creation prevents overwriting an earlier observation or input.
    with output.open('x', encoding='utf-8') as stream:
        try:
            exercise(old, incoming, args.old_manifest_sha256, args.candidate_manifest_sha256,
                     args.switch_installer.absolute(), args.switch_installer_sha256,
                     args.switch_installer_source, report)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            report.update(status='failed-local-rehearsal', error_type=type(exc).__name__)
        finally:
            stream.write(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f"{report['status']}; local observation only, not publication authorization")
    return 0 if report['status'] == 'passed-local-rehearsal' else 1


if __name__ == '__main__':
    raise SystemExit(main())
