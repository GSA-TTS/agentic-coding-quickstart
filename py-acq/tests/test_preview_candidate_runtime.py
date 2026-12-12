"""Real import behavior and native host binding of frozen observations."""

import hashlib
import json
import shutil
import subprocess
import sys
import sysconfig
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def test_real_import_and_repeated_candidate_operations_leave_no_bytecode(tmp_path, monkeypatch):
    from scripts import preview_candidate as recorder
    root = tmp_path / 'installed'
    source = root / 'py-acq/src/acq_py'
    source.mkdir(parents=True)
    (source / '__init__.py').write_text('')
    (source / '__main__.py').write_text(
        'import json\nprint(json.dumps({"data": {"acq_version": "5.0.0-rc.1", '
        '"source_revision": "' + 'a' * 40 + '"}}))\n')
    runtime = root / 'py-acq/runtime/bin/python3'
    runtime.parent.mkdir(parents=True)
    shutil.copyfile(sys.executable, runtime)
    runtime.chmod(0o755)
    # A relocatable standalone interpreter needs its stdlib beside the binary;
    # the launcher's isolated probe intentionally ignores PYTHONHOME.
    shutil.copytree(sysconfig.get_path('stdlib'), runtime.parents[1] / 'lib' / f'python{sys.version_info.major}.{sys.version_info.minor}',
                    ignore=shutil.ignore_patterns('site-packages', '__pycache__', '*.pyc'))
    shutil.copyfile(ROOT / 'acq-python', root / 'acq-python')
    (root / 'acq-python').chmod(0o755)
    (root / '.acq-python-preview-receipt').write_text('channel=python\n')
    archive = tmp_path / 'acq-linux-aarch64.tar.gz'
    with tarfile.open(archive, 'w:gz') as packed:
        packed.add(root / 'py-acq', arcname='py-acq')
        packed.add(root / 'acq-python', arcname='acq-python')
    (tmp_path / 'preview-manifest.json').write_text('fixture-only')
    manifest = {'assets': {archive.name: hashlib.sha256(archive.read_bytes()).hexdigest()},
                'patterns_revision': 'b' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
    monkeypatch.setattr(recorder, 'verify', lambda *args: manifest)
    monkeypatch.setattr(recorder.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(recorder.platform, 'machine', lambda: 'aarch64')
    subprocess.run([str(root / 'acq-python'), 'version', '--json'], check=True, capture_output=True)
    for operation in ('sandbox', 'inference', 'substitution'):
        args = SimpleNamespace(dist=tmp_path, installed=root, output=tmp_path / f'{operation}.json',
            version='5.0.0-rc.1', source_sha='a' * 40, manifest_sha256='', platform='linux-aarch64',
            backend='msb', backend_version='0.7.7', hypervisor='kvm', image='fixture',
            operation=operation, argv=['version', '--json'], timeout=10)
        assert recorder.run(args) == 0
    assert not list(root.rglob('*.pyc'))
    assert not list(root.rglob('__pycache__'))


@pytest.mark.parametrize(('field', 'value'), [('os', 'Darwin'), ('arch', 'x86_64'), ('hypervisor', 'hvf')])
def test_candidate_host_mutation_is_refused_even_with_rehashed_transcript(field, value):
    from qualification.model import Environment, canonical_transcript_bytes
    from qualification.runner import run_cell, transcript_document
    from scripts.preview_publish_gate import validate_candidate_runs
    candidate = {'source_sha': 'a' * 40, 'assets': {'archive': 'b' * 64},
                 'patterns_revision': 'c' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
    env = Environment('Linux', 'fixture', 'aarch64', 'kvm', 'msb', '0.7.7', 'fixture',
                      'a' * 40, 'b' * 64, 'none')
    doc = transcript_document(run_cell([sys.executable, '-c', 'pass'], env, max_attempts=1, timeout=10))
    evidence = {'manifest_sha256': 'd' * 64, 'tier3': {'msb/linux-aarch64': {'backend_version': '0.7.7'}},
                'candidate_runs': {'msb/linux-aarch64': {}}}
    for operation in ('sandbox', 'inference', 'substitution'):
        copy = json.loads(json.dumps(doc))
        copy['preview_binding'] = {'manifest_sha256': 'd' * 64, 'operation': operation,
            'patterns_revision': 'c' * 40, 'harness_revision': 'a' * 40, 'runtimes': {}}
        copy['attempts'][0]['environment'][field] = value
        evidence['candidate_runs']['msb/linux-aarch64'][operation] = {
            'transcript': copy, 'sha256': hashlib.sha256(canonical_transcript_bytes(copy)).hexdigest()}
    with pytest.raises(ValueError, match='native host mismatch'):
        validate_candidate_runs(evidence, SimpleNamespace(backend='msb', platform='linux-aarch64'), candidate, 'archive')
