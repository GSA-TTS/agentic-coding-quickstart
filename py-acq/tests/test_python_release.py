"""Offline tests of the draft release seam, not live release qualification."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts import release_candidate as candidate
from scripts import release_installers as installers
from scripts import release_publish as publisher
from scripts.release_progress import run


def make_candidate(tmp_path, monkeypatch):
    dist = tmp_path / 'dist'
    dist.mkdir()
    for name in candidate.asset_names() - {'SHA256SUMS'}:
        (dist / name).write_text(name)
    (dist / 'provenance.json').write_text(json.dumps({
        'acq': {'acq_version': '5.0.0-rc.1', 'source_revision': 'a' * 40}}))
    sums = ''.join(f'{candidate.digest(dist / name)}  {name}\n'
                   for name in sorted(candidate.asset_names() - {'SHA256SUMS'}))
    (dist / 'SHA256SUMS').write_text(sums)
    return dist


def test_seal_and_verify_exact_enumeration(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    data = candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    assert candidate.verify(dist, candidate.digest(dist / candidate.MANIFEST)) == data
    (dist / 'unwanted').write_text('unexpected')
    with pytest.raises(ValueError, match='unexpected'):
        candidate.verify(dist)


@pytest.mark.parametrize('version', ['5.0.0', '5.0.0-rc.0', '4.4.0', '5.0.0-rc.01', 'x;echo'])
def test_initial_preview_identity_refuses_other_channels(version):
    with pytest.raises(ValueError):
        candidate.identity(version, 'a' * 40)


@pytest.mark.parametrize('change', ['hash', 'symlink', 'manifest', 'missing'])
def test_substituted_candidate_fails(tmp_path, monkeypatch, change):
    dist = make_candidate(tmp_path, monkeypatch)
    candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    expected = candidate.digest(dist / candidate.MANIFEST)
    if change == 'hash':
        (dist / 'install.sh').write_text('changed')
    elif change == 'symlink':
        (dist / 'install.sh').unlink()
        (dist / 'install.sh').symlink_to(dist / 'install.ps1')
    elif change == 'missing':
        (dist / 'install.sh').unlink()
    else:
        (dist / candidate.MANIFEST).write_text('{}')
    with pytest.raises(ValueError):
        candidate.verify(dist, expected)


def test_duplicate_checksum_refused(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    with (dist / 'SHA256SUMS').open('a') as stream:
        stream.write((dist / 'SHA256SUMS').read_text().splitlines()[0] + '\n')
    with pytest.raises(ValueError, match='checksums'):
        candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')


def test_generated_installers_pin_archives_and_preserve_checkout(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    before = (ROOT / 'install.sh').read_bytes()
    installers.generate(dist, '5.0.0-rc.1', 'a' * 40)
    sh = (dist / 'install.sh').read_text()
    ps = (dist / 'install.ps1').read_text()
    assert 'acq_channel="${ACQ_INSTALL_CHANNEL-python}"' in sh
    assert 'DEFAULT_VERSION="5.0.0-rc.1"' in sh
    assert 'embedded archive hash mismatch' in sh
    verifier = before.decode().split('verify_attestation() {', 1)[1].split('\n}\n', 1)[0]
    assert verifier in sh
    assert '--format json --jq' in verifier
    assert 'verificationResult.signature.certificate' in verifier
    assert 'Verification succeeded' not in verifier
    assert 'Embedded archive hash mismatch' in ps
    assert ps.index('Embedded archive hash mismatch') > ps.index('$SumsName = "SHA256SUMS"')
    assert (ROOT / 'install.sh').read_bytes() == before
    subprocess.run(['sh', '-n', str(dist / 'install.sh')], check=True)


def test_generated_windows_installer_preserves_contained_candidate_probe(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    installers.generate(dist, '5.0.0-rc.1', 'a' * 40)
    source = (ROOT / 'install.ps1').read_text()
    generated = (dist / 'install.ps1').read_text()
    start, end = 'function Initialize-PreviewProbe {', 'function Test-PreviewVersionFiles {'
    probe = source.split(start, 1)[1].split(end, 1)[0]
    assert generated.split(start, 1)[1].split(end, 1)[0] == probe
    for required in ('CreateJobObjectW(IntPtr.Zero, null)', 'KillOnClose = 0x2000',
                     'new IntPtr(0x2000D)', 'new IntPtr(0x20002)',
                     'Suspended | ExtendedStartup', 'ResumeThread(process.Thread)',
                     'PeekNamedPipe', 'Math.Min(available, (uint)Quantum)',
                     'StreamLimit = 65536', 'clock.ElapsedMilliseconds >= 30000',
                     'clock.ElapsedMilliseconds < 5000', 'TerminateJobObject(job, 1)',
                     'EmptyJob() && output.Eof && error.Eof', 'cleanup unconfirmed',
                     'SingleObject($output)', '$reports.Count -ne 1'):
        assert required in probe
    for forbidden in ('ReadToEnd', '.Kill()', 'AssignProcessToJobObject', 'StepJob',
                      'CREATE_BREAKAWAY_FROM_JOB'):
        assert forbidden not in probe
    wrapper = probe.split('function Test-PreviewCandidateLauncher {', 1)[1]
    assert wrapper.index('try {') < wrapper.index('[Environment]::SetEnvironmentVariable')
    assert 'foreach ($name in $saved.Keys)' in wrapper
    activation = source.split('function Install-PreviewVersion {', 1)[1].split('\nfunction ', 1)[0]
    assert activation.index('Test-PreviewCandidateLauncher $destination') < activation.index('Set-PreviewOwnedShim')


@pytest.mark.parametrize('fault', ['none', 'pipe-setup', 'attribute-init', 'job-attribute',
                                 'handle-attribute', 'creation', 'resume', 'timeout',
                                 'cleanup-unconfirmed', 'missing-job-close'])
def test_windows_native_fault_fixture_transforms_checkout_and_generated_equally(tmp_path, monkeypatch, fault):
    # This is only source-shape evidence. Windows tests compile and execute the
    # same transformed source against Win32; no native pass is inferred here.
    from test_preview_windows import _instrumented_probe_source
    dist = make_candidate(tmp_path, monkeypatch)
    before = (ROOT / 'install.ps1').read_bytes()
    installers.generate(dist, '5.0.0-rc.1', 'a' * 40)
    source = _instrumented_probe_source(ROOT / 'install.ps1', fault)
    assert source == _instrumented_probe_source(dist / 'install.ps1', fault)
    assert 'namespace AcqProbeFixture {' in source
    assert 'clock.ElapsedMilliseconds >= 30000' in source
    assert 'clock.ElapsedMilliseconds < 5000' in source
    assert 'new IntPtr(0x2000D)' in source
    assert 'Suspended | ExtendedStartup' in source
    assert 'FixtureAllocations++' in source and 'FixtureAllocations--' in source
    assert 'FixtureLists++' in source and 'FixtureLists--' in source
    assert 'bool CleanupCore()' in source and 'string ObserveCore(Stopwatch clock)' in source
    assert (ROOT / 'install.ps1').read_bytes() == before
    assert b'FixtureAllocations' not in before


def test_windows_missing_job_close_control_changes_only_disposal():
    from test_preview_windows import _instrumented_probe_source
    normal = _instrumented_probe_source(ROOT / 'install.ps1', 'cleanup-unconfirmed')
    mutation = _instrumented_probe_source(ROOT / 'install.ps1', 'missing-job-close')
    assert normal.count('Close(ref job);') == 1
    assert mutation == normal.replace('Close(ref job);', '// fixture mutation: omit job close', 1)
    assert 'TerminateJobObject(IntPtr.Zero, 1);' in mutation


@pytest.mark.parametrize('fault', ['cmd-held-stdout', 'cmd-closed', 'cmd-grandchild',
                                 'cmd-nonzero-descendant', 'boundary-stdout-65536',
                                 'boundary-stdout-65537', 'boundary-stderr-65536',
                                 'boundary-stderr-65537'])
def test_windows_probe_fixture_programs_parse_without_execution(tmp_path, fault):
    from test_preview_windows import _probe_fixture_main
    body = _probe_fixture_main({'impl': 'python', 'acq_version': '5.0.0-rc.3',
                                'source_revision': '3' * 40}, fault, tmp_path)
    compile(body, '<native-probe-fixture>', 'exec')
    if fault.startswith('cmd-'):
        assert "os.environ.get('ACQ_FIXTURE_CMD_FAULT')" in body
        assert 'ps1-succeeded' in body
    else:
        assert '.buffer.write(payload)' in body


@pytest.fixture
def synthetic_upgrade_runtime(tmp_path):
    runtime = tmp_path / 'runtime'
    contents = {'python.exe': b'MZ\x00fixture\xff', 'python314.dll': b'fixture DLL\x00',
                'Lib/encodings/__init__.py': b'# fixture stdlib\n',
                'DLLs/nested/fixture.pyd': bytes(range(256))}
    for name, body in contents.items():
        path = runtime / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return runtime, contents


def _upgrade_zip_contents(archive):
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == len(set(z.namelist())), 'duplicate archive path'
        assert all(info.compress_type == zipfile.ZIP_DEFLATED for info in z.infolist())
        return {name: z.read(name) for name in z.namelist()}


def test_windows_upgrade_runtime_compressed_once_and_copied_per_release(
        tmp_path, monkeypatch, synthetic_upgrade_runtime):
    from test_preview_windows import _UPGRADE_NEW, _UPGRADE_OLD, _upgrade_release, _upgrade_runtime_archive
    runtime, contents = synthetic_upgrade_runtime
    writes = []
    original = zipfile.ZipFile.write

    def record_write(self, filename, arcname=None, *args, **kwargs):
        writes.append((arcname, self.compression))
        return original(self, filename, arcname, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, 'write', record_write)
    template = _upgrade_runtime_archive(runtime, tmp_path / 'runtime.zip')
    before = template.read_bytes()
    expected = {'py-acq/runtime/' + name: body for name, body in contents.items()}
    assert _upgrade_zip_contents(template) == expected
    releases = []
    for version in (_UPGRADE_OLD, _UPGRADE_NEW):
        release = _upgrade_release(tmp_path, template, version)
        releases.append(release)
        actual = _upgrade_zip_contents(release / 'acq-windows-x64.zip')
        assert {name: actual[name] for name in expected} == expected
        assert actual['py-acq/runtime/fixture-release.txt'] == version.encode()
        assert actual['py-acq/src/acq_py/__init__.py'] == f'__version__ = "{version}"\n'.encode()
        assert (release / 'SHA256SUMS').read_text() == ''.join(
            f'{candidate.digest(release / name)}  {name}\n'
            for name in ('acq-windows-x64.zip', 'provenance.json'))
    case = tmp_path / 'adverse case'
    case.mkdir()
    adverse = _upgrade_release(case, template, _UPGRADE_NEW,
                               fault='cmd-closed', fixture_directory=case)
    adverse_files = _upgrade_zip_contents(adverse / 'acq-windows-x64.zip')
    assert {name: adverse_files[name] for name in expected} == expected
    assert b'ACQ_FIXTURE_CMD_FAULT=1' in adverse_files['acq-python.cmd']
    assert repr(str(case / 'ps1-succeeded')).encode() in adverse_files['py-acq/src/acq_py/__main__.py']
    assert sorted(writes) == sorted((name, zipfile.ZIP_DEFLATED) for name in expected)
    # Appending to a case archive must affect neither a sibling case nor the cache.
    sibling = (releases[1] / 'acq-windows-x64.zip').read_bytes()
    with zipfile.ZipFile(releases[0] / 'acq-windows-x64.zip', 'a') as z:
        z.writestr('case-only.txt', b'mutated case')
    assert (releases[1] / 'acq-windows-x64.zip').read_bytes() == sibling
    assert template.read_bytes() == before
    assert {p.relative_to(runtime).as_posix(): p.read_bytes()
            for p in runtime.rglob('*') if p.is_file()} == contents


@pytest.mark.parametrize('fault', [None, 'launcher', 'identity', 'valid', 'held-stdout',
                                 'closed', 'grandchild', 'nonzero-descendant', 'stdout',
                                 'stderr', 'malformed', 'multi', 'array', 'cmd-report',
                                 'cmd-held-stdout', 'cmd-closed', 'cmd-grandchild',
                                 'cmd-nonzero-descendant', 'boundary-stdout-65536',
                                 'boundary-stdout-65537', 'boundary-stderr-65536',
                                 'boundary-stderr-65537'])
def test_windows_upgrade_cached_variants_match_directory_source(
        tmp_path, synthetic_upgrade_runtime, fault):
    from test_preview_windows import _UPGRADE_NEW, _upgrade_release, _upgrade_runtime_archive
    runtime, _ = synthetic_upgrade_runtime
    template = _upgrade_runtime_archive(runtime, tmp_path / 'runtime.zip')
    before = template.read_bytes()
    # Preserve both ordinary upgrade fixtures and the per-case lifetime programs.
    directory = None if fault in (None, 'launcher', 'identity') else tmp_path / 'case with spaces'
    releases = []
    for label, source in (('uncached', runtime), ('cached', template)):
        base = tmp_path / label
        base.mkdir()
        releases.append(_upgrade_release(base, source, _UPGRADE_NEW,
                                        fault=fault, fixture_directory=directory))
    uncached, cached = releases
    actual = _upgrade_zip_contents(cached / 'acq-windows-x64.zip')
    assert actual == _upgrade_zip_contents(uncached / 'acq-windows-x64.zip')
    assert (cached / 'provenance.json').read_bytes() == (uncached / 'provenance.json').read_bytes()
    assert json.loads((cached / 'provenance.json').read_text()) == {
        'schema': 1, 'acq': {'acq_version': _UPGRADE_NEW, 'source_revision': '3' * 40}}
    main = actual['py-acq/src/acq_py/__main__.py']
    compile(main, '<cached-upgrade-fixture>', 'exec')
    if fault in ('held-stdout', 'closed', 'grandchild', 'nonzero-descendant'):
        assert repr(str(directory / 'descendant-ready')).encode() in main
    if fault == 'identity':
        assert ('0' * 40).encode() in main and ('3' * 40).encode() not in main
    assert actual['acq-python.ps1'] == (
        b'exit 19\n' if fault == 'launcher' else (ROOT / 'acq-python.ps1').read_bytes())
    assert (cached / 'SHA256SUMS').read_text() == ''.join(
        f'{candidate.digest(cached / name)}  {name}\n'
        for name in ('acq-windows-x64.zip', 'provenance.json'))
    assert template.read_bytes() == before


def test_windows_upgrade_runtime_cache_refuses_case_version_marker(tmp_path, synthetic_upgrade_runtime):
    from test_preview_windows import _upgrade_runtime_archive
    runtime, _ = synthetic_upgrade_runtime
    (runtime / 'fixture-release.txt').write_text('must not duplicate the case marker')
    template = tmp_path / 'runtime.zip'
    with pytest.raises(AssertionError, match='reserved fixture version marker'):
        _upgrade_runtime_archive(runtime, template)
    assert not template.exists()


def test_windows_upgrade_cached_release_extracts_fresh_legacy_trees(
        tmp_path, synthetic_upgrade_runtime):
    from test_preview_windows import _UPGRADE_OLD, _upgrade_legacy, _upgrade_release, _upgrade_runtime_archive
    runtime, _ = synthetic_upgrade_runtime
    template = _upgrade_runtime_archive(runtime, tmp_path / 'runtime.zip')
    before = template.read_bytes()
    release = _upgrade_release(tmp_path, template, _UPGRADE_OLD)
    archive_before = (release / 'acq-windows-x64.zip').read_bytes()
    roots = [_upgrade_legacy(tmp_path / label, release) for label in ('first', 'second')]
    (roots[0] / 'py-acq/runtime/python.exe').write_bytes(b'case mutation')
    assert (roots[1] / 'py-acq/runtime/python.exe').read_bytes() == (runtime / 'python.exe').read_bytes()
    assert (release / 'acq-windows-x64.zip').read_bytes() == archive_before
    assert template.read_bytes() == before


def test_publish_wrong_attempt_never_writes(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    monkeypatch.setenv('GITHUB_REPOSITORY', candidate.REPOSITORY)
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    monkeypatch.setenv('GITHUB_RUN_ID', '123')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '2')
    with pytest.raises(ValueError, match='original main run'):
        publisher.publish(dist, candidate.digest(dist / candidate.MANIFEST))


def test_progress_does_not_print_captured_output(capsys):
    result = run([sys.executable, '-c', 'print("sensitive-output")'], label='probe', timeout=5)
    assert result.returncode == 0 and 'sensitive-output' in result.stdout
    assert 'sensitive-output' not in capsys.readouterr().out


def test_progress_timeout_is_not_success():
    with pytest.raises(TimeoutError):
        run([sys.executable, '-c', 'import time; time.sleep(10)'], label='probe', timeout=.05)


def test_workflow_required_approval_no_legacy_protocol():
    import yaml
    workflow = yaml.safe_load((ROOT / candidate.WORKFLOW).read_text())
    jobs = workflow['jobs']
    assert jobs['publish']['environment'] == 'python-release-approval'
    assert set(jobs['publish']['needs']) == {'validate', 'candidate', 'acceptance', 'review', 'attest'}
    assert 'frozen_run' not in (ROOT / candidate.WORKFLOW).read_text()
    assert jobs['build']['permissions'] == {'contents': 'read'}
    assert jobs['acceptance']['permissions'] == {'contents': 'read'}
    assert jobs['publish']['permissions'] == {
        'contents': 'write', 'actions': 'read', 'id-token': 'write',
    }
    assert all('Refuse publication' not in step.get('name', '') for step in jobs['publish']['steps'])
    assert any(step.get('uses', '').startswith('sigstore/cosign-installer@')
               for step in jobs['publish']['steps'])
    assert "github.ref == 'refs/heads/main'" in jobs['publish']['if']
    assert jobs['candidate']['permissions'] == {'contents': 'read'}
    assert 'id-token' not in jobs['test-complete'].get('permissions', {})
    guarded = "needs.validate.outputs.mode == 'release' && github.ref == 'refs/heads/main'"
    for name in ('attest', 'publish'):
        assert guarded in jobs[name]['if']
    for name, job in jobs.items():
        if name not in {'attest', 'publish'}:
            granted = job.get('permissions') or {}
            assert isinstance(granted, dict)
            assert granted.get('id-token') != 'write' and granted.get('contents') != 'write', name
    assert jobs['attest']['permissions'] == {
        'contents': 'read', 'id-token': 'write', 'attestations': 'write'}


def _publish_environment(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY', candidate.REPOSITORY)
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    monkeypatch.setenv('GITHUB_RUN_ID', '123')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '1')


def test_publish_signs_and_verifies_before_draft_creation(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    _publish_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(publisher, 'github_absent', lambda endpoint: None)
    monkeypatch.setattr(publisher, 'executable', lambda name: name)
    monkeypatch.setattr(publisher, 'downloaded_assets', lambda *args: calls.append(['downloaded']))
    monkeypatch.setattr(publisher.subprocess, 'run', lambda argv, **kwargs:
                        calls.append(argv) or subprocess.CompletedProcess(argv, 0))
    monkeypatch.setattr(publisher.subprocess, 'check_output', lambda *args, **kwargs:
                        json.dumps({'isDraft': False, 'isPrerelease': True,
                                    'url': 'https://example.invalid/release', 'targetCommitish': 'a' * 40}))
    publisher.publish(dist, candidate.digest(dist / candidate.MANIFEST))
    sign = next(i for i, call in enumerate(calls) if 'sign-blob' in call)
    verify = next(i for i, call in enumerate(calls) if 'verify-blob' in call)
    draft = next(i for i, call in enumerate(calls) if call[1:3] == ['release', 'create'])
    upload = next(call for call in calls if len(call) > 2 and call[1:3] == ['release', 'upload'])
    assert sign < verify < draft
    assert '--certificate-identity' in calls[verify]
    assert calls[verify][calls[verify].index('--certificate-identity') + 1] == publisher.IDENTITY
    assert calls[verify][calls[verify].index('--certificate-oidc-issuer') + 1] == publisher.ISSUER
    assert any(path.endswith('SHA256SUMS.sigstore.json') for path in upload)


@pytest.mark.parametrize('failing', ['sign-blob', 'verify-blob'])
def test_signing_failure_prevents_release_creation(tmp_path, monkeypatch, failing):
    dist = make_candidate(tmp_path, monkeypatch)
    candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    _publish_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(publisher, 'github_absent', lambda endpoint: None)
    monkeypatch.setattr(publisher, 'executable', lambda name: name)
    def fail(argv, **kwargs):
        calls.append(argv)
        if failing in argv:
            raise subprocess.CalledProcessError(1, argv)
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(publisher.subprocess, 'run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        publisher.publish(dist, candidate.digest(dist / candidate.MANIFEST))
    assert not any(call[1:3] == ['release', 'create'] for call in calls)


def test_downloaded_bundle_failure_keeps_release_draft(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    _publish_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(publisher, 'github_absent', lambda endpoint: None)
    monkeypatch.setattr(publisher, 'executable', lambda name: name)
    monkeypatch.setattr(publisher, 'downloaded_assets', lambda *args:
                        (_ for _ in ()).throw(subprocess.CalledProcessError(1, ['cosign'])))
    monkeypatch.setattr(publisher.subprocess, 'run', lambda argv, **kwargs:
                        calls.append(argv) or subprocess.CompletedProcess(argv, 0))
    with pytest.raises(subprocess.CalledProcessError):
        publisher.publish(dist, candidate.digest(dist / candidate.MANIFEST))
    assert any(call[1:3] == ['release', 'create'] for call in calls)
    assert not any(call[1:3] == ['release', 'edit'] for call in calls)


@pytest.mark.parametrize('failure', ['edit', 'view-error', 'view-garbage', 'view-empty-object',
                                     'view-array', 'view-wrong-types', 'still-draft'])
def test_undraft_failures_say_release_may_be_public(monkeypatch, failure):
    monkeypatch.setattr(publisher, 'REPOSITORY', 'owner/repo')

    def run(argv, **kwargs):
        if failure == 'edit':
            raise subprocess.TimeoutExpired(argv, 1)
        return subprocess.CompletedProcess(argv, 0)

    def view(argv, **kwargs):
        if failure == 'view-error':
            raise subprocess.CalledProcessError(1, argv)
        if failure == 'view-garbage':
            return 'not json'
        if failure == 'view-empty-object':
            return '{}'
        if failure == 'view-array':
            return '[]'
        if failure == 'view-wrong-types':
            return json.dumps({'isDraft': 'no', 'isPrerelease': 1, 'url': None})
        return json.dumps({'isDraft': True, 'isPrerelease': True, 'url': 'u', 'targetCommitish': 'x'})
    monkeypatch.setattr(publisher.subprocess, 'run', run)
    monkeypatch.setattr(publisher.subprocess, 'check_output', view)
    if failure == 'still-draft':
        assert publisher.undraft(['gh', 'release'], 'v5.0.0-rc.1')['isDraft']
        return
    with pytest.raises(ValueError, match='may already be public'):
        publisher.undraft(['gh', 'release'], 'v5.0.0-rc.1')


@pytest.mark.parametrize('ref,ancestor,expected', [
    ('refs/heads/main', True, 'release'), ('refs/heads/main', False, 'test'),
    ('refs/heads/feature', True, 'test'), ('refs/heads/feature', False, 'test')])
def test_automatic_mode_requires_main_workflow_and_main_source(ref, ancestor, expected):
    assert candidate.classify('a' * 40, ref, ancestor) == expected


def test_host_report_has_no_substitution_gate():
    text = (ROOT / 'scripts/release_host.py').read_text()
    assert "checks['substitution']" not in text
    assert 'trusted upstream behavior' in text
    assert 'NOT publication approval' in text


def test_host_defaults_to_required_msb_baseline():
    text = (ROOT / 'scripts/release_host.py').read_text()
    assert "backends = args.backend or ['msb']" in text


def test_extensionless_oracle_loads_and_invokes_seam(monkeypatch):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_entry
    module = load()
    assert callable(module.main) and callable(module._spawn)
    monkeypatch.setattr(module, 'main', lambda args: 2 if args == ['--backend', 'msb'] else 1)
    assert oracle_entry(Path('/unused'), ['unused'], 'msb') == 2


def test_manifest_extra_fields_cannot_enter_report(tmp_path, monkeypatch):
    dist = make_candidate(tmp_path, monkeypatch)
    data = candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    data['arbitrary'] = '``` malicious content'
    (dist / candidate.MANIFEST).write_text(json.dumps(data))
    with pytest.raises(ValueError, match='unexpected candidate manifest fields'):
        candidate.verify(dist)


def test_submission_does_not_reread_mutable_report(tmp_path, monkeypatch):
    from scripts.release_host import submit
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr('builtins.input', lambda prompt: 'y')
    path = tmp_path / 'report.json'
    path.write_text('secret modified contents')
    observed = []
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kw:
                        observed.append(argv) or subprocess.CompletedProcess(argv, 0))
    report = {'outcome': 'BLOCKED', 'platform': 'linux-x86_64',
              'candidate': {'run_id': '123'}}
    submit('742', path, report)
    assert 'secret modified contents' not in observed[0][-1]
    assert 'BLOCKED' in observed[0][-1]


def test_submit_requires_interactive_consent(tmp_path, monkeypatch):
    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: False)
    with pytest.raises(ValueError, match='submission requires interactive consent; non-interactive'):
        release_host.submit('742', tmp_path / 'report.json', {})


def test_host_issue_requires_consent_before_host_tests(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: False)
    calls = []
    monkeypatch.setattr(release_host, 'native_platform', lambda: 'linux-x86_64')
    monkeypatch.setattr(release_host, 'retrieve', lambda *args: calls.append('retrieve'))
    monkeypatch.setattr(release_host, 'install', lambda *args: calls.append('install'))
    monkeypatch.setattr(release_host, 'run', lambda *args, **kwargs: calls.append('run'))
    args = SimpleNamespace(issue='742', dist=None, output=tmp_path / 'new' / 'report.json')
    with pytest.raises(ValueError, match='submission requires interactive consent; non-interactive'):
        release_host.host(args)
    assert calls == []
    assert not args.output.parent.exists()


@pytest.mark.parametrize('outcome,answer,posts', [
    ('PASS', '', True), ('BLOCKED', '', False), ('FAIL', '', False),
    ('BLOCKED', 'y', True), ('FAIL', ' YES ', True), ('PASS', 'n', False),
    ('PASS', 'NO', False), ('PASS', 'maybe', False), ('BLOCKED', 'maybe', False)])
def test_submission_consent_defaults_and_answers(tmp_path, monkeypatch, capsys, outcome, answer, posts):
    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    prompts = []
    monkeypatch.setattr('builtins.input', lambda prompt: prompts.append(prompt) or answer)
    monkeypatch.setattr(release_host, 'executable', lambda name: name)
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kw:
                        calls.append((argv, kw)) or subprocess.CompletedProcess(argv, 0, stdout=''))
    report = {'outcome': outcome, 'platform': 'linux-x86_64', 'candidate': {'run_id': '123'}}
    assert release_host.submit('742', tmp_path / 'report.json', report) is None
    assert bool(calls) is posts
    assert prompts == ['Post this report to issue 742? [Y/n] ']
    output = capsys.readouterr().out
    assert release_host.REPOSITORY in output and 'issue: 742' in output
    assert f'outcome: {outcome}' in output and 'platform: linux-x86_64' in output
    assert 'run id: 123' in output
    assert f"default: {'Yes' if outcome == 'PASS' else 'No'}" in output
    if posts:
        assert calls[0][1]['capture_output'] is True and calls[0][1]['text'] is True
    else:
        assert 'Report kept locally' in output
        assert 'rerunning with --issue alone cannot resubmit it' in output
        assert 'Do not rerun host tests' in output


@pytest.mark.parametrize('stdout,valid', [
    ('https://github.com/GSA-TTS/agentic-coding-quickstart/issues/742#issuecomment-123\n', True),
    ('', False), (None, False), ('odd output', False),
    ('https://github.com/other/repository/issues/742#issuecomment-123', False),
    ('https://github.com/GSA-TTS/agentic-coding-quickstart.evil/issues/742#issuecomment-123', False),
    ('http://github.com/GSA-TTS/agentic-coding-quickstart/issues/742#issuecomment-123', False)])
def test_submission_comment_link(tmp_path, monkeypatch, capsys, stdout, valid):
    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr('builtins.input', lambda prompt: '')
    monkeypatch.setattr(release_host, 'executable', lambda name: name)
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kw:
                        subprocess.CompletedProcess(argv, 0, stdout=stdout))
    report = {'outcome': 'PASS', 'platform': 'linux-x86_64', 'candidate': {'run_id': '123'}}
    release_host.submit('742', tmp_path / 'report.json', report)
    output = capsys.readouterr().out
    if valid:
        assert f'Add this comment link to the approval comment: {stdout.strip()}' in output
    else:
        assert 'Link the posted issue comment manually in the approval comment.' in output
        assert 'Add this comment link' not in output


def test_submission_eof_declines_and_keeps_report(tmp_path, monkeypatch, capsys):
    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    def eof(prompt):
        raise EOFError
    monkeypatch.setattr('builtins.input', eof)
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kw: calls.append(args))
    path = tmp_path / 'report.json'
    path.write_text('retained report')
    report = {'outcome': 'PASS', 'platform': 'linux-x86_64', 'candidate': {'run_id': '123'}}
    release_host.submit('742', path, report)
    assert not calls and path.read_text() == 'retained report'
    assert 'Report kept locally' in capsys.readouterr().out


def test_submission_failure_retains_report(tmp_path, monkeypatch):
    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr('builtins.input', lambda prompt: '')
    monkeypatch.setattr(release_host, 'executable', lambda name: name)
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kw: subprocess.CompletedProcess(argv, 1))
    path = tmp_path / 'report.json'
    path.write_text('retained report')
    report = {'outcome': 'PASS', 'platform': 'linux-x86_64', 'candidate': {'run_id': '123'}}
    with pytest.raises(ValueError, match='report retained locally; comment submission failed, do not rerun host tests'):
        release_host.submit('742', path, report)
    assert path.read_text() == 'retained report'


def test_failure_precedes_blocked():
    from scripts.release_host import outcome
    assert outcome({'msb': {'vmm': 'FAIL', 'inference': 'BLOCKED'}}) == 'FAIL'


def test_unverifiable_process_absence_is_advisory():
    from scripts.release_host import outcome
    assert outcome({'msb': {'virtualization': 'PASS', 'private_state_cleanup': 'PASS',
                            'backend_resource_cleanup': 'PASS', 'cleanup': 'BLOCKED'}}) == 'PASS'
    assert outcome({'msb': {'virtualization': 'PASS', 'backend_resource_cleanup': 'FAIL',
                            'cleanup': 'BLOCKED'}}) == 'FAIL'
    assert outcome({'msb': {'virtualization': 'PASS', 'private_state_cleanup': 'BLOCKED'}}) == 'BLOCKED'


@pytest.mark.parametrize('missing', ['virtualization', 'private_state_cleanup',
                                     'backend_resource_cleanup'])
def test_missing_required_gate_is_blocked(missing):
    from scripts.release_host import outcome
    checks = {'virtualization': 'PASS', 'private_state_cleanup': 'PASS',
              'backend_resource_cleanup': 'PASS'}
    del checks[missing]
    assert outcome({'msb': checks}) == 'BLOCKED'
    assert outcome({}) == 'BLOCKED'


def test_inference_is_advisory_to_required_msb_verdict():
    from scripts.release_host import outcome
    assert outcome({'msb': {'virtualization': 'PASS', 'private_state_cleanup': 'PASS',
                            'backend_resource_cleanup': 'PASS', 'inference': 'BLOCKED'}}) == 'PASS'


def _host_fixture(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts import release_host
    dist = make_candidate(tmp_path, monkeypatch)
    data = candidate.seal(dist, '5.0.0-rc.1', 'a' * 40, '123', '1')
    args = SimpleNamespace(dist=dist, manifest_sha256=candidate.digest(dist / candidate.MANIFEST),
                           issue='', inference=True, backend=['msb'], output=tmp_path / 'report.json',
                           retain_failed_msb_state=False)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(release_host, 'native_platform', lambda: 'linux-x86_64')
    monkeypatch.setattr(release_host, 'install', lambda *args: ['unused'])
    monkeypatch.setattr(release_host, 'installed_matches', lambda *args: None)
    monkeypatch.setattr(release_host, 'run', lambda argv, **kwargs:
                        subprocess.CompletedProcess(argv, 0, 'RELEASE-STATE-CLEANUP PASS\n'
                                                    'RELEASE-MSB-RESOURCE-CLEANUP PASS\n', ''))
    return release_host, args, data


@pytest.mark.parametrize('failure', ['declined', 'noninteractive', 'eof', 'start', 'timeout', 'subprocess'])
def test_advisory_inference_unavailable_preserves_host_report(tmp_path, monkeypatch, capsys, failure):
    release_host, args, data = _host_fixture(tmp_path, monkeypatch)
    if failure in {'declined', 'noninteractive', 'eof'}:
        monkeypatch.setattr(sys.stdin, 'isatty', lambda: failure != 'noninteractive')
        def answer(prompt):
            if failure == 'eof':
                raise EOFError('private exception detail')
            return 'n'
        monkeypatch.setattr('builtins.input', answer)
    else:
        error = {'start': OSError('private exception detail'),
                 'timeout': TimeoutError('private exception detail'),
                 'subprocess': subprocess.CalledProcessError(1, ['private command'],
                                                           output='private output')}[failure]
        def unavailable(*args):
            raise error
        monkeypatch.setattr(release_host, 'inference_check', unavailable)
    assert release_host.host(args) == 0
    report = json.loads(args.output.read_text())
    assert report['candidate'] == data
    assert report['manifest_sha256'] == args.manifest_sha256
    assert report['results']['msb'] == {'virtualization': 'PASS', 'private_state_cleanup': 'PASS',
                                       'backend_resource_cleanup': 'PASS', 'cleanup': 'BLOCKED',
                                       'inference': 'BLOCKED'}
    assert report['outcome'] == 'PASS'
    assert 'private exception' not in args.output.read_text() + capsys.readouterr().out


@pytest.mark.parametrize('error', [KeyboardInterrupt, SystemExit, ValueError, RuntimeError])
def test_host_does_not_hide_interrupts_or_unexpected_inference_errors(tmp_path, monkeypatch, error):
    release_host, args, _ = _host_fixture(tmp_path, monkeypatch)
    def fail(*args):
        raise error
    monkeypatch.setattr(release_host, 'inference_check', fail)
    with pytest.raises(error):
        release_host.host(args)
    assert not args.output.exists()


@pytest.mark.parametrize('step', ['secret', 'create', 'exec'])
def test_inference_step_timeout_preserves_report_and_cleanup(tmp_path, monkeypatch, step):
    release_host, args, _ = _host_fixture(tmp_path, monkeypatch)
    oracle_run = release_host.run
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)
    calls = []
    def run(argv, **kwargs):
        if 'scripts.release_host' in argv:
            return oracle_run(argv, **kwargs)
        calls.append(argv)
        if step in argv:
            raise TimeoutError('private timeout detail')
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', run)
    assert release_host.host(args) == 0
    assert json.loads(args.output.read_text())['results']['msb']['inference'] == 'BLOCKED'
    assert len([argv for argv in calls if 'rm' in argv]) == (0 if step == 'secret' else 1)
    assert 'private timeout' not in args.output.read_text()


@pytest.mark.parametrize('changed', ['candidate', 'installed'])
def test_refused_inference_still_requires_final_byte_checks(tmp_path, monkeypatch, changed):
    release_host, args, _ = _host_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: False)
    if changed == 'candidate':
        original = release_host.verify
        calls = []
        def verify(*values):
            calls.append(values)
            if len(calls) == 2:
                raise ValueError('candidate changed')
            return original(*values)
        monkeypatch.setattr(release_host, 'verify', verify)
    else:
        def installed(*values):
            raise ValueError('installed changed')
        monkeypatch.setattr(release_host, 'installed_matches', installed)
    with pytest.raises(ValueError, match='changed'):
        release_host.host(args)
    assert not args.output.exists()


READY_EVENT = '{"type":"text","timestamp":2,"sessionID":"s","part":{"id":"q","messageID":"m","sessionID":"s","type":"text","text":"READY","time":{}}}'


def test_inference_consent_blocks_noninteractive(monkeypatch):
    from scripts.release_host import inference_consent
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: False)
    with pytest.raises(ValueError, match='non-interactive'):
        inference_consent()


@pytest.mark.parametrize('answer,allowed', [('', True), ('y', True), ('YES', True),
                                             ('n', False), ('no', False), ('maybe', False)])
def test_inference_consent_prompt_is_y_n(monkeypatch, answer, allowed):
    from scripts import release_host
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    prompts = []
    monkeypatch.setattr('builtins.input', lambda prompt='': prompts.append(prompt) or answer)
    if allowed:
        release_host.inference_consent()
    else:
        with pytest.raises(ValueError, match='declined'):
            release_host.inference_consent()
    assert '[Y/n]' in prompts[0] and 'api.gsa.usai.gov' in prompts[0]


def test_inference_keeps_real_msb_home_and_private_acq_state(monkeypatch, tmp_path):
    from scripts import release_host
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)
    monkeypatch.setenv('MSB_HOME', '/real/msb-home')
    seen = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs['env']))
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    private = tmp_path / 'private'
    release_host.inference_check(['candidate-acq'], tmp_path, private)
    create_env = next(env for argv, env in seen if 'create' in argv)
    assert create_env['MSB_HOME'] == '/real/msb-home'
    assert create_env['ACQ_STATE_DIR'] == str(private / 'state')
    assert (private / 'state').is_dir()


def test_inference_create_failure_prints_only_fixed_category(monkeypatch, tmp_path, capsys):
    from scripts import release_host
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)

    def fake_run(argv, **kwargs):
        if 'create' in argv:
            return subprocess.CompletedProcess(
                argv, 1, '{"error":{"code":"validation_failed","message":"/secret/path"}}', '')
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    assert release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private') == 'BLOCKED'
    out = capsys.readouterr().out
    assert 'sandbox create validation failed' in out and '/secret/path' not in out


def test_inference_uses_global_presence_and_private_candidate_state(monkeypatch, tmp_path):
    from scripts import release_host
    calls = []
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        if 'secret' in argv:
            return subprocess.CompletedProcess(argv, 0, '', '')
        if 'exec' in argv:
            return subprocess.CompletedProcess(argv, 0,
                READY_EVENT + '\n', '')
        return subprocess.CompletedProcess(argv, 0, '', '')

    monkeypatch.setattr(release_host, 'run', fake_run)
    assert release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private') == 'PASS'
    secret_argv, secret_kwargs = calls[0]
    assert secret_argv[-4:] == ['secret', 'has', '-g', 'usai']
    create_argv, create_kwargs = calls[1]
    assert secret_kwargs['env'] is not create_kwargs['env']
    assert create_argv[:3] == ['candidate-acq', '--backend', 'msb']
    assert create_kwargs['env']['ACQ_STATE_DIR'].startswith(str(tmp_path / 'private'))
    exec_argv = calls[2][0]
    assert ['opencode', 'run', '--standalone', '--model', 'usai/claude-sonnet-5',
            '--format', 'json'] == exec_argv[exec_argv.index('opencode'):exec_argv.index('opencode') + 7]
    assert 'Reply only with READY. Do not use tools or inspect files.' in exec_argv
    assert calls[-1][0][-2] == 'rm'


def test_inference_removes_nonce_after_create_failure(monkeypatch, tmp_path):
    from scripts import release_host
    calls = []
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1 if 'create' in argv else 0, '', '')

    monkeypatch.setattr(release_host, 'run', fake_run)
    assert release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private') == 'BLOCKED'
    assert calls[-1][-2] == 'rm'


def test_inference_environment_is_allowlisted(monkeypatch):
    from scripts.release_host import inference_base_environment
    monkeypatch.setenv('USAI_API_KEY', 'synthetic-usai')
    monkeypatch.setenv('GITHUB_TOKEN', 'synthetic-github')
    monkeypatch.setenv('GH_TOKEN', 'synthetic-gh')
    monkeypatch.setenv('ACQ_SECRET_STORE_DIR', '/synthetic')
    monkeypatch.setenv('HOME', '/home/synthetic')
    environment = inference_base_environment()
    assert environment['HOME'] == '/home/synthetic'
    assert not {'USAI_API_KEY', 'GITHUB_TOKEN', 'GH_TOKEN', 'ACQ_SECRET_STORE_DIR'} & set(environment)


def test_inference_presence_call_gets_allowlisted_environment(monkeypatch, tmp_path):
    from scripts import release_host
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)
    monkeypatch.setenv('USAI_API_KEY', 'synthetic-usai')
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(kwargs['env'])
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private')
    assert all('USAI_API_KEY' not in environment for environment in seen)


@pytest.mark.parametrize('failing', ['create', 'exec'])
def test_inference_cleans_up_when_a_step_raises(monkeypatch, tmp_path, failing):
    from scripts import release_host
    calls = []
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if failing in argv:
            raise KeyboardInterrupt
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    with pytest.raises(KeyboardInterrupt):
        release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private')
    assert calls[-1][-2] == 'rm'


def test_inference_cleanup_failure_retries_and_blocks(monkeypatch, tmp_path, capsys):
    from scripts import release_host
    calls = []
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if 'rm' in argv:
            raise RuntimeError('synthetic cleanup failure')
        if 'exec' in argv:
            return subprocess.CompletedProcess(
                argv, 0, READY_EVENT + '\n', '')
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    assert release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private') == 'BLOCKED'
    assert [argv[-2] for argv in calls if 'rm' in argv] == ['rm', 'rm']
    assert 'removal not confirmed' in capsys.readouterr().out


def test_inference_cleanup_interrupt_still_retries_and_reports(monkeypatch, tmp_path, capsys):
    from scripts import release_host
    calls = []
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if 'rm' in argv and len([c for c in calls if 'rm' in c]) == 1:
            raise KeyboardInterrupt
        if 'rm' in argv:
            return subprocess.CompletedProcess(argv, 1, '', '')
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    with pytest.raises(KeyboardInterrupt):
        release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private')
    assert [argv[-2] for argv in calls if 'rm' in argv] == ['rm', 'rm']
    assert 'removal not confirmed' in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX descendant supervision')
def test_timeout_bounds_descendant_with_inherited_pipes():
    import time
    start = time.monotonic()
    code = ('import subprocess,sys,time; '
            'subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"]);time.sleep(30)')
    with pytest.raises(TimeoutError):
        run([sys.executable, '-c', code], label='descendant', timeout=.1)
    assert time.monotonic() - start < 5


def test_summary_renders_commands_without_execution(tmp_path):
    import yaml
    workflow = yaml.safe_load((ROOT / candidate.WORKFLOW).read_text())
    script = workflow['jobs']['review']['steps'][0]['run']
    summary = tmp_path / 'summary.md'
    env = dict(__import__('os').environ, GITHUB_STEP_SUMMARY=str(summary),
               GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1', MANIFEST='a' * 64)
    script = 'python() { echo UNINTENDED_EXECUTION; }; export -f python\n' + script
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert result.returncode == 0
    assert 'UNINTENDED_EXECUTION' not in summary.read_text()
    assert '`python -m scripts.release_host --run 123 --output host-acceptance.json --inference`' in summary.read_text()
    assert 'requires interactive consent' in summary.read_text()


def test_recovery_rejects_arbitrary_content():
    from scripts.release_host import recovery_identifiers
    with pytest.raises(ValueError):
        recovery_identifiers('RELEASE-RECOVERY {"secret":"unexpected"}')


def test_missing_sbx_has_actionable_safe_diagnostic():
    from scripts.release_host import oracle_reason
    result = subprocess.CompletedProcess([], 2, '', 'BLOCKED: sbx CLI is not on PATH\n')
    assert oracle_reason('sbx', result) == 'sbx CLI is not on PATH; install sbx on this host and retry.'


def test_oracle_diagnostic_never_streams_arbitrary_output():
    from scripts.release_host import oracle_reason
    result = subprocess.CompletedProcess([], 2, 'private stdout', 'private stderr\n')
    reason = oracle_reason('sbx', result)
    assert 'private' not in reason
    assert 'prerequisites' in reason


def test_actual_missing_backend_oracle_diagnostic(monkeypatch):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_reason
    module = load()
    monkeypatch.setattr(module, 'which', lambda name: None)
    import contextlib
    import io
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        code = module.main(['--backend', 'sbx'])
    assert code == 2
    result = subprocess.CompletedProcess([], code, '', stderr.getvalue())
    assert 'install sbx' in oracle_reason('sbx', result)


def test_oracle_check_categories_do_not_copy_sensitive_details():
    from scripts.release_host import oracle_checks
    checks = oracle_checks('FAIL: create: exit 1\n'
                           'FAIL: guest credential: private token contents\n'
                           'BLOCKED: usai key: private endpoint detail\n'
                           'FAIL: private step: private token\n')
    assert checks == [
        {'check': 'create', 'status': 'FAIL', 'category': 'command returned nonzero'},
        {'check': 'guest credential', 'status': 'FAIL', 'category': 'control assertion failed'},
        {'check': 'usai key', 'status': 'BLOCKED', 'category': 'prerequisite or observation unavailable'}]
    assert 'private' not in json.dumps(checks)


def test_actual_oracle_failure_produces_safe_check_diagnostic():
    from scripts.release_oracle import load
    from scripts.release_host import oracle_checks
    import contextlib
    import io
    module = load()
    cell = module.Cell('sbx', module.make_names('sbx', '12345678'), '/unused', Path('/unused'),
                       None, None, None)
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        assert not cell.check('create', subprocess.CompletedProcess([], 1, 'private output', ''))
    assert oracle_checks(stderr.getvalue())[0]['check'] == 'create'
    assert oracle_checks(stderr.getvalue())[0]['category'] == 'command returned nonzero'


def test_credential_error_codes_are_safe_and_reported():
    from scripts.release_host import credential_error, oracle_checks
    result = subprocess.CompletedProcess([], 1, json.dumps({
        'error': {'code': 'validation_failed', 'message': 'private credential value'}}), '')
    record = credential_error(['--backend', 'sbx', 'provider-credential', 'set', 'test'], result)
    assert record['category'] == 'credential input or endpoint validation failed'
    assert 'private' not in json.dumps(record)
    assert oracle_checks('RELEASE-CHECK ' + json.dumps(record)) == [record]


def test_unknown_credential_errors_are_not_exposed():
    from scripts.release_host import credential_error, oracle_checks
    result = subprocess.CompletedProcess([], 1, '{"error":{"code":"private-token"}}', '')
    assert credential_error(['secret', 'set', 'test'], result) is None
    assert oracle_checks('RELEASE-CHECK {"check":"secret set","status":"FAIL","category":"private"}') == []


def test_deep_or_oversized_diagnostics_do_not_interrupt_checks():
    from scripts.release_host import credential_error, oracle_checks
    for count in (1500, 100000):
        payload = '[' * count + '0' + ']' * count
        result = subprocess.CompletedProcess([], 1, payload, '')
        assert credential_error(['secret', 'set', 'test'], result) is None
        assert oracle_checks('RELEASE-CHECK ' + payload) == []


def test_synthetic_probe_diagnostics_do_not_echo_values():
    from scripts.release_sbx_probe import classify
    assert 'command option' in classify('unknown flag --value-stdin PRIVATE')
    assert 'authentication' in classify('not authenticated PRIVATE')
    assert 'PRIVATE' not in classify('unexpected PRIVATE')


def test_synthetic_probe_uses_stdin_and_removes_only_its_entry(monkeypatch, capsys):
    from scripts import release_sbx_probe as probe
    calls = []
    snapshots = iter([[], ['probe-placeholder'], []])
    monkeypatch.setattr(probe, 'executable', lambda name: '/trusted/sbx')
    monkeypatch.setattr(probe, 'listing', lambda cli, env: next(snapshots))

    def command(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 1 if 'set-custom' in argv else 0, '',
                                           'unknown flag PRIVATE')
    monkeypatch.setattr(subprocess, 'run', command)
    assert probe.probe() == 1
    assert calls[0][0][-1] == '--value-stdin'
    assert calls[0][1]['input'] not in ' '.join(calls[0][0])
    assert calls[1][0] == ['/trusted/sbx', 'secret', 'rm', '--placeholder', 'probe-placeholder', '-f']
    assert calls[1][1]['stdin'] == subprocess.DEVNULL
    assert 'PRIVATE' not in capsys.readouterr().out


def test_probe_rejects_option_shaped_cleanup_placeholder(monkeypatch):
    from scripts import release_sbx_probe as probe
    snapshots = iter([[], ['--all']])
    monkeypatch.setattr(probe, 'executable', lambda name: '/trusted/sbx')
    monkeypatch.setattr(probe, 'listing', lambda cli, env: next(snapshots))
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kw:
                        calls.append(argv) or subprocess.CompletedProcess(argv, 1, '', 'unknown flag'))
    with pytest.raises(ValueError, match='Unsafe'):
        probe.probe()
    assert len(calls) == 1


def test_probe_blocks_nonce_collision_before_write(monkeypatch):
    from scripts import release_sbx_probe as probe
    monkeypatch.setattr(probe, 'executable', lambda name: '/trusted/sbx')
    monkeypatch.setattr(probe, 'listing', lambda cli, env: ['existing'])
    with pytest.raises(ValueError, match='Nonce collision'):
        probe.probe()


def test_candidate_probe_compares_same_isolated_environment(monkeypatch):
    from scripts import release_sbx_probe as probe, release_host, release_oracle
    from types import SimpleNamespace
    calls = []
    isolated = {'XDG_STATE_HOME': '/private/test-state'}
    names = SimpleNamespace(key_env='QUAL_TEST', provider='acq-qual-test', value='synthetic')

    def run_process(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, '', '')
    oracle = SimpleNamespace(isolated_env=lambda root: isolated, make_names=lambda backend: names,
                             run_process=run_process, _install_stop_handlers=lambda: None,
                             _ignore_stop_signals=lambda: {}, _restore_signals=lambda handlers: None)
    monkeypatch.setattr(release_oracle, 'load', lambda: oracle)
    monkeypatch.setattr(release_host, 'retrieve', lambda run, dist: {'source_sha': 'a' * 40})
    monkeypatch.setattr(release_host, 'install', lambda dist, root, candidate:
                        ['/candidate/python', '-B', '-I', '-c', 'original', '/candidate/src'])
    monkeypatch.setattr(probe, 'executable', lambda name: '/trusted/sbx')
    snapshots = iter([[], ['placeholder'], ['placeholder'], [], ['placeholder'], ['placeholder'], []])
    monkeypatch.setattr(probe, 'listing', lambda cli, env, child_env: next(snapshots))
    monkeypatch.setattr(probe, 'cleanup', lambda cli, env, child_env: (next(snapshots), next(snapshots)))
    assert probe.candidate_probe('123') == 0
    assert len(calls) == 2
    assert all(kwargs['env'] is isolated for _, kwargs in calls)
    assert 'provider-credential' in calls[1][0]
    assert all('synthetic' not in ' '.join(argv) for argv, _ in calls)


def test_adapter_trace_rejects_arbitrary_output():
    from scripts.release_sbx_probe import trace_records, traced_command
    assert trace_records('ACQ-PROBE write nonzero\nACQ-PROBE private-value\nprivate stderr') == ['write nonzero']
    command = ['/python', '-B', '-I', '-c', 'original', '/source']
    result = traced_command(command)
    assert command[4] == 'original'
    assert result[5] == '/source'
    compile(result[4], '<trace>', 'exec')


def test_candidate_boundary_trace_accepts_only_fixed_labels():
    from scripts.release_sbx_probe import trace_records
    assert trace_records('ACQ-PROBE binding-record exception\nACQ-PROBE credential-input returned\n'
                         'ACQ-PROBE private-secret entered') == [
                             'binding-record exception', 'credential-input returned']


def test_preview_removal_requires_commands_absent(tmp_path, monkeypatch):
    from scripts import release_acceptance as acceptance
    monkeypatch.setattr(acceptance.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(acceptance, 'executable', lambda name: '/trusted/sh')
    argv_seen = []
    monkeypatch.setattr(acceptance, 'run', lambda argv, **kw:
                        argv_seen.append(argv) or subprocess.CompletedProcess(argv, 0))
    root = tmp_path / 'installed'
    acceptance.remove_preview(tmp_path / 'dist', root, '5.0.0-rc.1')
    assert '--remove-preview' in argv_seen[0]
    command = tmp_path / 'bin/acq-python'
    command.parent.mkdir()
    command.symlink_to(tmp_path / 'missing')
    with pytest.raises(ValueError, match='left a command'):
        acceptance.remove_preview(tmp_path / 'dist', root, '5.0.0-rc.1')


def test_acceptance_retains_windows_backup_before_next_reinstall(tmp_path):
    from scripts.release_acceptance import retain_previous_install
    root = tmp_path / 'installed'
    backup = root.with_name(root.name + '.acq-python-preview-previous')
    backup.mkdir()
    (backup / 'unrelated.txt').write_text('keep')
    retained = retain_previous_install(root, tmp_path)
    assert not backup.exists()
    assert (retained / 'unrelated.txt').read_text() == 'keep'
    assert retained.parent.parent == root.parent


def test_acceptance_backup_reconciliation_refuses_links(tmp_path):
    from scripts.release_acceptance import retain_previous_install
    root = tmp_path / 'installed'
    backup = root.with_name(root.name + '.acq-python-preview-previous')
    backup.symlink_to(tmp_path / 'absent', target_is_directory=True)
    with pytest.raises(ValueError, match='real directory'):
        retain_previous_install(root, tmp_path)


def test_acceptance_reconciliation_refuses_outside_private_root(tmp_path):
    from scripts.release_acceptance import retain_previous_install
    private = tmp_path / 'private'
    private.mkdir()
    root = tmp_path / 'outside'
    backup = root.with_name(root.name + '.acq-python-preview-previous')
    backup.mkdir()
    with pytest.raises(ValueError, match='active private root'):
        retain_previous_install(root, private)
    assert backup.is_dir()


def test_oracle_private_state_cleanup_separate_from_full_cleanup(monkeypatch, tmp_path, capsys):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_entry
    module = load()
    private = tmp_path / 'removed-private-home'
    monkeypatch.setattr(module, 'private_msb_home', lambda: private)

    def run_cell(args):
        module.private_msb_home()
        return 0
    monkeypatch.setattr(module, 'main', run_cell)
    assert oracle_entry(tmp_path, ['unused'], 'msb') == 0
    assert 'RELEASE-STATE-CLEANUP PASS' in capsys.readouterr().out


@pytest.mark.parametrize('kind', ['removed', 'residual', 'dangling', 'unreadable', 'unobserved', 'posix'])
def test_windows_cleanup_requires_observed_isolated_acq_removal(monkeypatch, tmp_path, capsys, kind):
    from scripts.release_oracle import load
    from scripts import release_host
    module = load()
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(release_host.platform, 'system', lambda: 'Linux' if kind == 'posix' else 'Windows')
    monkeypatch.setattr(module, 'private_msb_home', lambda: None)
    monkeypatch.setattr(module, '_step_runners', lambda *args: (None, None, None))
    directories = {key: str(tmp_path / key) for key in module.ISOLATED_DIRS}
    assert 'ACQ_SECRET_STORE_DIR' in directories
    if kind == 'unreadable':
        original = Path.lstat
        def lstat(path, *args, **kwargs):
            if path == Path(directories['ACQ_SECRET_STORE_DIR']):
                raise PermissionError('synthetic unreadable directory')
            return original(path, *args, **kwargs)
        monkeypatch.setattr(Path, 'lstat', lstat)
    def main(args):
        assert module.private_msb_home() is None
        if kind != 'unobserved':
            for path in directories.values():
                Path(path).mkdir()
            module._step_runners(directories, tmp_path, object())
            for path in directories.values():
                Path(path).rmdir()
        if kind == 'residual':
            Path(directories['ACQ_SECRET_STORE_DIR']).mkdir()
        elif kind == 'dangling':
            Path(directories['ACQ_SECRET_STORE_DIR']).symlink_to(tmp_path / 'absent', target_is_directory=True)
        return 0
    monkeypatch.setattr(module, 'main', main)
    assert release_host.oracle_entry(tmp_path, ['unused'], 'msb') == 0
    expected = 'PASS' if kind == 'removed' else 'BLOCKED'
    assert 'RELEASE-STATE-CLEANUP ' + expected in capsys.readouterr().out
    assert release_host.outcome({'msb': {'virtualization': 'PASS', 'private_state_cleanup': expected,
                                        'backend_resource_cleanup': 'PASS'}}) == expected


@pytest.mark.parametrize('kind', ['dangling', 'uncollected'])
def test_private_state_cleanup_refuses_residual_or_missing_evidence(monkeypatch, tmp_path, capsys, kind):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_entry
    module = load()
    private = tmp_path / 'private-home'
    if kind == 'directory':
        private.mkdir()
    elif kind == 'dangling':
        private.symlink_to(tmp_path / 'absent', target_is_directory=True)
    monkeypatch.setattr(module, 'private_msb_home', lambda: private)

    def run_cell(args):
        if kind != 'uncollected':
            module.private_msb_home()
        return 0
    monkeypatch.setattr(module, 'main', run_cell)
    assert oracle_entry(tmp_path, ['unused'], 'msb') == 0
    assert 'RELEASE-STATE-CLEANUP BLOCKED' in capsys.readouterr().out


@pytest.mark.parametrize('sandboxes,volumes,status', [
    ('', '', 'PASS'), ('unrelated\n', 'unrelated-volume\n', 'PASS'),
    ('acq-qual-msb-12345678\n', '', 'FAIL'), ('acq-qual-ro-12345678\n', '', 'FAIL'),
    ('', 'acq-acq-qual-msb-12345678-data\n', 'FAIL'),
    ('', 'acq-acq-qual-ro-12345678-data\n', 'FAIL'),
    ('unexpected table output\n', '', 'BLOCKED')])
def test_msb_catalog_cleanup_is_scoped(sandboxes, volumes, status):
    from scripts.release_msb_cleanup import resource_cleanup
    outputs = iter([sandboxes, volumes])
    calls = []

    def raw(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, next(outputs), '')
    assert resource_cleanup(raw, 'acq-qual-msb-12345678', 'acq-qual-ro-12345678') == status
    assert calls[0] == ['msb', 'list', '-q']


def test_msb_cleanup_inspection_failure_not_pass():
    from scripts.release_msb_cleanup import resource_cleanup
    assert resource_cleanup(lambda *a, **kw: None,
                            'acq-qual-msb-12345678', 'acq-qual-ro-12345678') == 'BLOCKED'


def test_msb_cleanup_mismatched_nonce_never_inspects():
    from scripts.release_msb_cleanup import resource_cleanup
    def raw(*args, **kwargs):
        pytest.fail('mismatched nonce must not inspect backend')
    assert resource_cleanup(raw, 'acq-qual-msb-12345678', 'acq-qual-ro-87654321') == 'BLOCKED'


def test_msb_cleanup_observer_keeps_stop_signals_masked(monkeypatch, tmp_path, capsys):
    import signal
    from scripts.release_oracle import load
    from scripts import release_host
    from types import SimpleNamespace
    module = load()
    monkeypatch.setattr(module.Cell, 'teardown', lambda cell: None)
    def observe(*args):
        assert signal.getsignal(signal.SIGTERM) == module._swallow
        signal.raise_signal(signal.SIGTERM)
        return 'PASS'
    monkeypatch.setattr(release_host, 'resource_cleanup', observe)
    cell = SimpleNamespace(backend='msb', raw=None,
                           names=SimpleNamespace(sandbox='acq-qual-msb-12345678',
                                                 canary_sandbox='acq-qual-ro-12345678'))
    def main(args):
        module.Cell.teardown(cell)
        return 0
    monkeypatch.setattr(module, 'main', main)
    previous = signal.getsignal(signal.SIGTERM)
    assert release_host.oracle_entry(tmp_path, ['unused'], 'msb') == 0
    assert signal.getsignal(signal.SIGTERM) == previous
    assert 'RELEASE-MSB-RESOURCE-CLEANUP PASS' in capsys.readouterr().out


@pytest.mark.parametrize('code,category', [
    ('timeout', 'sandbox creation or readiness timed out'),
    ('failure', 'sandbox provisioning operation failed'),
    ('validation_failed', 'sandbox create validation failed')])
def test_create_errors_preserve_safe_codes(code, category):
    from scripts.release_host import create_error, oracle_checks
    result = subprocess.CompletedProcess([], 1, json.dumps({
        'error': {'code': code, 'message': 'sensitive value and private path'}}), '')
    record = create_error(['--backend', 'msb', 'create', 'shell'], result)
    assert record == {'check': 'create', 'status': 'FAIL', 'category': category}
    assert oracle_checks('RELEASE-CHECK ' + json.dumps(record)) == [record]
    assert 'sensitive' not in json.dumps(record)


def test_create_errors_do_not_expose_unknown_or_malformed_output():
    from scripts.release_host import create_error
    for output in ('private raw output', '{"error":{"code":"private"}}', '[' * 1500):
        result = subprocess.CompletedProcess([], 1, output, '')
        assert create_error(['--backend', 'msb', 'create'], result) is None


def test_msb_create_trace_accepts_only_fixed_categories():
    from scripts.release_host import MSB_CREATE_CATEGORIES, oracle_checks, traced_msb_command
    category = 'image pull or image availability failed'
    assert oracle_checks('RELEASE-MSB-CREATE advisory ' + category) == [
        {'check': 'create', 'status': 'FAIL', 'category': category}]
    assert oracle_checks('RELEASE-MSB-CREATE private diagnostic') == []
    assert oracle_checks('RELEASE-MSB-CREATE advisory create entered') == [
        {'check': 'create', 'status': 'TRACE', 'category': 'create entered'}]
    assert oracle_checks('RELEASE-MSB-CREATE advisory instrumentation active') == [
        {'check': 'create', 'status': 'TRACE', 'category': 'instrumentation active'}]
    root = Path('/candidate')
    command = ['/candidate/py-acq/runtime/bin/python3', '-B', '-I', '-c', 'original', '/candidate/py-acq/src']
    traced = traced_msb_command(root, command)
    assert traced[5] == '/candidate/py-acq/src' and command[4] == 'original'
    compile(traced[4], '<trace>', 'exec')


@pytest.mark.parametrize('category,status', [
    ('create returned', 'TRACE'),
    ('create exception', 'FAIL'),
    ('lifecycle entered', 'TRACE'),
    ('lifecycle returned', 'TRACE'),
    ('lifecycle exception', 'FAIL'),
    ('dispatch entered', 'TRACE'),
    ('dispatch returned', 'TRACE'),
    ('dispatch exception', 'FAIL'),
    ('unclassified MSB backend create failure with stderr', 'FAIL'),
    ('MSB backend create failure without stderr', 'FAIL')])
def test_msb_create_trace_parser_covers_lifecycle_and_stderr_categories(category, status):
    from scripts.release_host import oracle_checks
    assert oracle_checks('RELEASE-MSB-CREATE advisory ' + category) == [
        {'check': 'create', 'status': status, 'category': category}]


def test_candidate_trace_relays_only_allowlisted_captured_stderr():
    from scripts.release_host import candidate_msb_trace
    result = subprocess.CompletedProcess([], 1, '', 'RELEASE-MSB-CREATE instrumentation active\n'
                                       'RELEASE-MSB-CREATE dispatch exception\n'
                                       'RELEASE-MSB-CREATE private output\nprivate\n')
    assert candidate_msb_trace(['--backend', 'msb', 'create'], result) == [
        'instrumentation active', 'dispatch exception']


def test_candidate_trace_refuses_missing_or_oversized_stderr():
    from scripts.release_host import candidate_msb_trace
    args = ['--backend', 'msb', 'create']
    assert candidate_msb_trace(args, None) == []
    assert candidate_msb_trace(args, subprocess.CompletedProcess([], 1, '', '[' * 70000)) == []


def test_candidate_trace_ignores_noncreate_stderr_spoof():
    from scripts.release_host import candidate_msb_trace
    result = subprocess.CompletedProcess([], 1, '', 'RELEASE-MSB-CREATE host permission denied\n')
    assert candidate_msb_trace(['--backend', 'msb', 'secret', 'set'], result) == []


def test_retained_msb_state_relays_one_safe_absolute_path():
    from scripts.release_host import retained_msb_state
    assert retained_msb_state('RELEASE-MSB-RETAINED-STATE /private/tmp/acq-qual-msb-test\n') == '/private/tmp/acq-qual-msb-test'
    assert retained_msb_state('RELEASE-MSB-RETAINED-STATE /tmp/acq-qual-msb-test\n') == '/tmp/acq-qual-msb-test'
    assert retained_msb_state('RELEASE-MSB-RETAINED-STATE relative\n') is None
    assert retained_msb_state('RELEASE-MSB-RETAINED-STATE /etc\n') is None
    assert retained_msb_state('RELEASE-MSB-RETAINED-STATE /tmp/a\nRELEASE-MSB-RETAINED-STATE /tmp/b\n') is None


def test_deferred_cleanup_attempts_every_home_after_failure(monkeypatch, tmp_path):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_entry
    module = load()
    first, second = tmp_path / 'one', tmp_path / 'two'
    first.mkdir(); second.mkdir()
    homes = iter([first, second])
    monkeypatch.setattr(module, 'private_msb_home', lambda: next(homes))
    def main(args):
        module.private_msb_home(); module.private_msb_home()
        return 0
    monkeypatch.setattr(module, 'main', main)
    original = module.remove_tree
    calls = []
    def remove(path):
        calls.append(path)
        if path == first:
            raise RuntimeError('synthetic')
        original(path)
    monkeypatch.setattr(module, 'remove_tree', remove)
    assert oracle_entry(tmp_path, ['unused'], 'msb', True) == 0
    assert calls == [first, second, first]
    assert second.exists() is False


def test_failed_cleanup_retries_retention_candidate(monkeypatch, tmp_path):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_entry
    module = load()
    eligible, failing = tmp_path / 'eligible', tmp_path / 'failing'
    eligible.mkdir(); failing.symlink_to(tmp_path / 'missing', target_is_directory=True)
    homes = iter([eligible, failing])
    monkeypatch.setattr(module, 'private_msb_home', lambda: next(homes))
    monkeypatch.setattr(module, '_step_runners', lambda env, workspace, names: (None, None, None))
    monkeypatch.setattr(module, 'run_process', lambda *args, **kwargs:
                        subprocess.CompletedProcess([], 1, '',
                                                    'RELEASE-MSB-CREATE unclassified MSB backend create failure with stderr\n'))
    def main(args):
        module.private_msb_home(); module.private_msb_home()
        acq, _, _ = module._step_runners({}, '', object())
        acq(['--backend', 'msb', 'create'])
        return 1
    monkeypatch.setattr(module, 'main', main)
    original = module.remove_tree
    calls = []
    def remove(path):
        calls.append(path)
        if path == failing and calls.count(failing) == 1:
            raise RuntimeError('synthetic')
        original(path)
    monkeypatch.setattr(module, 'remove_tree', remove)
    assert oracle_entry(tmp_path, ['unused'], 'msb', True) == 1
    assert eligible.exists() is False and failing.exists() is False
    assert calls == [failing, eligible, failing]


def test_exception_path_cleans_every_home_without_masking_original(monkeypatch, tmp_path):
    from scripts.release_oracle import load
    from scripts.release_host import oracle_entry
    module = load()
    first, second = tmp_path / 'one', tmp_path / 'two'
    first.mkdir(); second.mkdir()
    homes = iter([first, second])
    monkeypatch.setattr(module, 'private_msb_home', lambda: next(homes))
    def main(args):
        module.private_msb_home(); module.private_msb_home()
        raise ValueError('original oracle error')
    monkeypatch.setattr(module, 'main', main)
    original = module.remove_tree
    calls = []
    def remove(path):
        calls.append(path)
        if path == first:
            raise RuntimeError('cleanup failure')
        original(path)
    monkeypatch.setattr(module, 'remove_tree', remove)
    with pytest.raises(ValueError, match='original oracle error'):
        oracle_entry(tmp_path, ['unused'], 'msb', True)
    assert calls == [first, second]
    assert second.exists() is False


def test_msb_create_trace_uses_conservative_fixed_categories():
    from scripts.release_host import oracle_checks
    source = (ROOT / 'scripts/release_host.py').read_text()
    for category in ('MSB create command-line grammar or argument validation failed',
                     'MSB workspace, host-config, provider-input, or volume mount setup failed',
                     'MSB secret binding or TLS interception setup failed',
                     'MSB network, DNS, or TLS setup failed'):
        assert category in source
        assert oracle_checks('RELEASE-MSB-CREATE advisory ' + category) == [
            {'check': 'create', 'status': 'FAIL', 'category': category}]


def test_msb_create_trace_unknown_stderr_stays_unclassified():
    source = (ROOT / 'scripts/release_host.py').read_text()
    assert "category='unclassified MSB backend create failure with stderr' if text" in source


@pytest.mark.parametrize('stderr,category', [
    ('unknown flag --future', 'MSB create command-line grammar or argument validation failed'),
    ('invalid --volume /private/path', 'MSB workspace, host-config, provider-input, or volume mount setup failed'),
    ('invalid --secret binding', 'MSB secret binding or TLS interception setup failed'),
    ('invalid --net-rule dns', 'MSB network, DNS, or TLS setup failed'),
    ('image pull failed: private/image', 'image pull or image availability failed'),
    ('disk full on private path', 'storage capacity or filesystem operation failed'),
    ('connection refused while contacting registry', 'unclassified MSB backend create failure with stderr'),
    ('unrelated invalid value mentions dns and filesystem', 'unclassified MSB backend create failure with stderr'),
    ('', 'MSB backend create failure without stderr')])
def test_msb_create_signature_mapping_is_conservative(stderr, category):
    from scripts.release_host import classify_msb_create_stderr
    assert classify_msb_create_stderr(stderr) == category


def test_msb_create_signature_mapping_rejects_ambiguous_substrings_and_shim_drift():
    from scripts.release_host import MSB_CREATE_SIGNATURES, MSB_CREATE_TRACE_SHIM, classify_msb_create_stderr
    for stderr in ('unknown flagship state', 'the secret binding-record was stale',
                   'cannot use kvm-like compatibility fallback', 'permission denied in unrelated helper'):
        assert classify_msb_create_stderr(stderr) == 'unclassified MSB backend create failure with stderr'
    assert repr(MSB_CREATE_SIGNATURES) in MSB_CREATE_TRACE_SHIM


def test_msb_create_trace_refuses_same_shaped_noncandidate_command():
    from scripts.release_host import traced_msb_command
    root = Path('/candidate')
    command = ['/outside/python', '-B', '-I', '-c', 'original', '/outside/source']
    assert traced_msb_command(root, command) == command


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX interrupt integration')
def test_interrupt_runs_bounded_cleanup():
    import time
    code = ('from scripts.release_progress import run; import sys; '
            'run([sys.executable,"-c","import time;time.sleep(30)"],label="interrupt",timeout=2)')
    proc = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert 'starting' in proc.stdout.readline()
    time.sleep(.2)
    proc.terminate()
    proc.communicate(timeout=5)
    assert proc.returncode != 0


def test_installed_candidate_symlink_mutation_is_rejected_before_execution(tmp_path):
    import tarfile

    from scripts.release_host import installed_matches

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


@pytest.mark.parametrize('status', [200, 403, 500, 503])
def test_publish_collision_check_refuses_existing_or_ambiguous_identity(monkeypatch, status):
    from scripts import release_publish

    result = subprocess.CompletedProcess([], 0 if status == 200 else 1,
                                         f'HTTP/2.0 {status}\n', '')
    monkeypatch.setattr(release_publish, 'executable', lambda name: name)
    monkeypatch.setattr(release_publish.subprocess, 'run', lambda *args, **kwargs: result)
    with pytest.raises(ValueError):
        release_publish.github_absent('repos/example/tag')


def test_inference_shape_reports_structure_never_content():
    from scripts.release_host import inference_shape
    output = ('{"type":"step_start","sessionID":"SECRET-ID","part":{"type":"step-start","id":"x"}}\n'
              '{"type":"text","part":{"type":"text","text":"READY","time":{"a":1}}}\n'
              '{"type":"text","part":{"type":"text","text":"private model text"}}\n'
              'not json\n[1]\n'
              '{"type":"weird/\\u00e9","bad key":"SECRET","SECRET_TOKEN":"x","part":{"SECRET path":1,"CREDENTIAL":"y"}}\n')
    shape = inference_shape(output)
    assert 'text=READY' in shape and 'step_start' in shape and 'non-json' in shape
    assert 'other' in shape
    for forbidden in ('SECRET', 'CREDENTIAL', 'private model text', 'weird', 'bad key'):
        assert forbidden not in shape
    assert inference_shape('') == 'empty' and inference_shape(None) == 'unreadable'


def _stream(**changes):
    import copy
    base = {
        'start': {'type': 'step_start', 'timestamp': 1, 'sessionID': 's',
                  'part': {'id': 'p', 'messageID': 'm', 'sessionID': 's', 'type': 'step-start'}},
        'text': {'type': 'text', 'timestamp': 2, 'sessionID': 's',
                 'part': {'id': 'q', 'messageID': 'm', 'sessionID': 's', 'type': 'text',
                          'text': 'READY', 'time': {'start': 1}}},
        'finish': {'type': 'step_finish', 'timestamp': 3, 'sessionID': 's',
                   'part': {'id': 'r', 'messageID': 'm', 'sessionID': 's', 'type': 'step-finish',
                            'reason': 'stop', 'cost': 0, 'tokens': {'input': 1}}},
    }
    base = copy.deepcopy(base)
    for path, value in changes.items():
        event, *keys = path.split('.')
        target = base[event]
        for key in keys[:-1]:
            target = target[key]
        if value is _DELETE:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value
    return base


_DELETE = object()


def _lines(base, order=('start', 'text', 'finish')):
    return '\n'.join(json.dumps(base[name]) for name in order) + '\n'


def test_inference_parser_accepts_observed_opencode_event_stream():
    from scripts.release_host import inference_event_observed
    assert inference_event_observed(_lines(_stream()))
    assert inference_event_observed(_lines(_stream(), ('text',)))


@pytest.mark.parametrize('changes', [
    {'text.part.text': ''}, {'text.part.text': 'READY and more'},
    {'text.sessionID': False}, {'text.timestamp': []}, {'text.timestamp': True},
    {'text.part.time': 'x'}, {'finish.part.tokens': []}, {'finish.part.cost': 'free'},
    {'start.part': {}}, {'start.part.type': 'step-finish'}, {'finish.part.type': 'text'},
    {'text.part.type': 'tool'}, {'start.part.id': _DELETE}, {'text.part.text': _DELETE},
    {'text.extra': 1}, {'text.part.extra': 1}, {'finish.part.reason': 5},
    {'start.type': 'tool_use'}, {'text.type': 'error'},
])
def test_inference_parser_rejects_forged_or_malformed_events(changes):
    from scripts.release_host import inference_event_observed
    assert not inference_event_observed(_lines(_stream(**changes)))


@pytest.mark.parametrize('constant', ['NaN', 'Infinity', '-Infinity'])
@pytest.mark.parametrize('field', ['"timestamp": 2', '"cost": 0'])
def test_inference_parser_rejects_nonstandard_json_constants(constant, field):
    from scripts.release_host import inference_event_observed
    text = _lines(_stream())
    assert field in text
    assert not inference_event_observed(text.replace(field, field.split(':')[0] + ': ' + constant))


def test_inference_parser_rejects_structure_and_count_violations():
    from scripts.release_host import inference_event_observed
    base = _stream()
    assert not inference_event_observed(_lines(base, ('start', 'finish')))
    assert not inference_event_observed(_lines(base, ('start', 'text', 'text', 'finish')))
    assert not inference_event_observed(_lines(base, ('start',) * 8 + ('text',)))
    assert not inference_event_observed(_lines(base) + '[]\n')
    assert not inference_event_observed(_lines(base) + 'not json\n')
    assert not inference_event_observed('')
    duplicate = ('{"type":"text","type":"text","timestamp":2,"sessionID":"s","part":'
                 '{"id":"q","messageID":"m","sessionID":"s","type":"text","text":"READY","time":{}}}')
    assert not inference_event_observed(duplicate)


@pytest.mark.parametrize('bad', ['[]', '{}', '[1]', '{"a":1}', '5', 'true', 'null'])
def test_inference_shape_tolerates_non_string_types_at_both_levels(bad):
    from scripts.release_host import inference_shape
    top = '{"type":%s,"part":{"type":"text","text":"x"}}\n' % bad
    inner = '{"type":"text","part":{"type":%s,"text":"x"}}\n' % bad
    for output in (top, inner):
        shape = inference_shape(output)
        assert shape.startswith(('other', 'text'))
        assert '"a"' not in shape and '{' not in shape.split('[')[0]


@pytest.mark.parametrize('bad', ['[]', '{}', '{"a":1}'])
def test_inference_malformed_types_return_blocked_and_still_clean_up(monkeypatch, tmp_path, capsys, bad):
    from scripts import release_host
    calls = []
    monkeypatch.setattr(release_host, 'inference_consent', lambda: None)
    output = '{"type":%s,"part":{"type":%s}}\n' % (bad, bad)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if 'exec' in argv:
            return subprocess.CompletedProcess(argv, 0, output, '')
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(release_host, 'run', fake_run)
    assert release_host.inference_check(['candidate-acq'], tmp_path, tmp_path / 'private') == 'BLOCKED'
    assert calls[-1][-2] == 'rm'
    assert 'observed event shape' in capsys.readouterr().out


def test_safe_inference_shape_never_raises(monkeypatch):
    from scripts import release_host
    monkeypatch.setattr(release_host, 'inference_shape',
                        lambda output: (_ for _ in ()).throw(TypeError('boom')))
    assert release_host.safe_inference_shape('x') == 'unreadable'
