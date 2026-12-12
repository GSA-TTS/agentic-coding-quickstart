"""Identity handoff and authority separation; synthetic data is not qualification."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from scripts import preview_evaluation as evaluation
from scripts import preview_packaging as packaging
from scripts import preview_publish_gate as gate

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def result_args(tmp_path, monkeypatch):
    for key, value in {'GITHUB_REPOSITORY': evaluation.REPOSITORY, 'GITHUB_REF': 'refs/heads/main',
                       'GITHUB_SHA': 'b' * 40, 'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '2'}.items():
        monkeypatch.setenv(key, value)
    dist, routes = tmp_path / 'dist', tmp_path / 'routes'
    dist.mkdir()
    routes.mkdir()
    (dist / 'payload').write_text('frozen')
    npm = {'name': packaging.PACKAGE, 'version': '5.0.0-rc.1',
           'tarball': packaging.tarball_name('5.0.0-rc.1')}
    (dist / npm['tarball']).write_text('synthetic tarball, not native evidence')
    npm_sha = evaluation.digest(dist / npm['tarball'])
    (dist / evaluation.MANIFEST).write_text(json.dumps({
        'schema': 1, 'fixture': False, 'source_sha': 'a' * 40, 'version': '5.0.0-rc.1',
        'builder_revision': 'a' * 40, 'npm': npm,
        'assets': {'payload': evaluation.digest(dist / 'payload'), npm['tarball']: npm_sha}}))
    md = evaluation.digest(dist / evaluation.MANIFEST)
    (routes / 'payload').write_text('route')
    (routes / 'route-manifest.json').write_text(json.dumps({
        'preview_manifest_sha256': md, 'npm': {**npm, 'sha256': npm_sha},
        'assets': {'payload': evaluation.digest(routes / 'payload')}}))
    args = SimpleNamespace(dist=dist, routes=routes, version='5.0.0-rc.1', source_sha='a' * 40,
                           manifest_sha256=md, frozen_run='100', signing_policy='attestation-only',
                           result=tmp_path / 'result.json', evidence=tmp_path / 'evidence.json',
                           ledger=tmp_path / 'ledger.json', artifact_id='456', result_sha256='')
    args.evidence.write_text('{}')
    for key, value in {'PREVIEW_APPROVAL_COMMIT': 'c' * 40,
                       'PREVIEW_LEDGER_COMMIT': 'd' * 40,
                       'PREVIEW_APPROVAL_PATH': 'docs/preview-approvals/5.0.0-rc.1/evidence.json',
                       'PREVIEW_AUTHORIZED_EVIDENCE_SHA256': evaluation.digest(args.evidence)}.items():
        monkeypatch.setenv(key, value)
    args.ledger.write_text('{}')
    metadata = {
        'run_metadata': {'id': 123, 'run_attempt': 2, 'head_sha': 'b' * 40,
                         'path': evaluation.WORKFLOW, 'event': 'workflow_dispatch',
                         'head_branch': 'main', 'repository': {'full_name': evaluation.REPOSITORY}},
        'jobs_metadata': {'jobs': [{'name': 'evaluate', 'run_id': 123, 'run_attempt': 2,
                                   'head_sha': 'b' * 40, 'conclusion': 'success'}]},
        'artifact_metadata': {'id': 456, 'name': 'preview-evaluation-123-2', 'expired': False,
                             'workflow_run': {'id': 123, 'head_sha': 'b' * 40, 'head_branch': 'main'}},
    }
    for name, data in metadata.items():
        path = tmp_path / f'{name}.json'
        path.write_text(json.dumps(data))
        setattr(args, name, path)
    evaluation.write_result(args)
    args.result_sha256 = evaluation.digest(args.result)
    return args


def test_valid_result_is_identity_bound_without_policy_evaluation(result_args, monkeypatch):
    monkeypatch.setattr(gate, 'authorize', lambda *a: pytest.fail('must not authorize'))
    data = evaluation.verify_result(result_args)
    assert data['source_sha'] == 'a' * 40
    assert data['frozen_run_id'] == '100'
    assert data['evaluator_run_attempt'] == '2'
    content = {key: value for key, value in data.items() if key != 'content_sha256'}
    assert data['content_sha256'] == evaluation.canonical_digest(content)


@pytest.mark.parametrize('mutation', [
    'source', 'version', 'digest', 'tampered', 'run', 'attempt', 'sha', 'frozen_run',
    'missing', 'manifest', 'routes', 'evidence', 'ledger', 'policy', 'payload', 'route_payload',
    'run_metadata', 'jobs_metadata', 'artifact_metadata', 'extra', 'symlink',
    'approval_pin', 'ledger_pin', 'path_pin', 'evidence_pin', 'builder',
])
def test_result_refuses_changed_identity_bytes_and_origin(result_args, monkeypatch, mutation):
    args = result_args
    if mutation == 'source':
        args.source_sha = 'c' * 40
    elif mutation == 'version':
        args.version = '5.0.0-rc.2'
    elif mutation == 'digest':
        args.result_sha256 = 'c' * 64
    elif mutation == 'tampered':
        data = json.loads(args.result.read_text())
        data['frozen_run_id'] = '101'
        args.result.write_text(json.dumps(data))
        args.result_sha256 = evaluation.digest(args.result)  # Even a recomputed file hash fails.
    elif mutation in ('run', 'attempt', 'sha'):
        name, value = {'run': ('GITHUB_RUN_ID', '124'), 'attempt': ('GITHUB_RUN_ATTEMPT', '3'),
                       'sha': ('GITHUB_SHA', 'c' * 40)}[mutation]
        monkeypatch.setenv(name, value)
    elif mutation in ('approval_pin', 'ledger_pin', 'path_pin', 'evidence_pin'):
        name, value = {'approval_pin': ('PREVIEW_APPROVAL_COMMIT', 'e' * 40),
                       'ledger_pin': ('PREVIEW_LEDGER_COMMIT', 'e' * 40),
                       'path_pin': ('PREVIEW_APPROVAL_PATH', 'docs/preview-approvals/*/evidence.json'),
                       'evidence_pin': ('PREVIEW_AUTHORIZED_EVIDENCE_SHA256', 'e' * 64)}[mutation]
        monkeypatch.setenv(name, value)
    elif mutation == 'builder':
        path = args.dist / evaluation.MANIFEST
        data = json.loads(path.read_text())
        data['builder_revision'] = 'e' * 40
        path.write_text(json.dumps(data))
    elif mutation == 'frozen_run':
        args.frozen_run = '101'
    elif mutation == 'missing':
        args.result.unlink()
    elif mutation in ('manifest', 'routes', 'evidence', 'ledger'):
        path = {'manifest': args.dist / evaluation.MANIFEST,
                'routes': args.routes / 'route-manifest.json',
                'evidence': args.evidence, 'ledger': args.ledger}[mutation]
        path.write_text('{"changed": true}')
    elif mutation == 'policy':
        args.signing_policy = 'other'
    elif mutation in ('payload', 'route_payload'):
        ((args.dist if mutation == 'payload' else args.routes) / 'payload').write_text('changed')
    elif mutation.endswith('_metadata'):
        getattr(args, mutation).write_text('{}')
    elif mutation == 'extra':
        (args.routes / 'extra').write_text('extra')
    else:
        (args.routes / 'link').symlink_to(args.evidence)
    with pytest.raises((ValueError, OSError, KeyError)):
        evaluation.verify_result(args)


def test_packaging_refuses_missing_result_before_collision_or_write(result_args, monkeypatch):
    import scripts.preview_collisions as collisions
    monkeypatch.setattr(gate, 'authorize', lambda *a: pytest.fail('must not authorize'))
    monkeypatch.setattr(collisions, 'check', lambda *a: pytest.fail('must refuse before collision'))
    monkeypatch.setattr(packaging.subprocess, 'run', lambda *a, **kw: pytest.fail('must not write'))
    result_args.result.unlink()
    with pytest.raises((ValueError, OSError)):
        packaging.publish(result_args)


@pytest.mark.parametrize('target,field,value', [
    ('run_metadata', 'path', '.github/workflows/other.yml'),
    ('run_metadata', 'head_sha', 'c' * 40),
    ('run_metadata', 'run_attempt', 1),
    ('jobs_metadata', 'conclusion', 'failure'),
    ('jobs_metadata', 'run_attempt', 1),
    ('artifact_metadata', 'id', 457),
    ('artifact_metadata', 'name', 'preview-evaluation-123-1'),
    ('artifact_metadata', 'expired', True),
])
def test_actions_metadata_must_match_successful_current_evaluator(result_args, target, field, value):
    path = getattr(result_args, target)
    data = json.loads(path.read_text())
    record = data['jobs'][0] if target == 'jobs_metadata' else data
    record[field] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        evaluation.verify_result(result_args)


def test_packaging_uses_verified_result_not_authorize(result_args, monkeypatch):
    import scripts.preview_collisions as collisions
    monkeypatch.setattr(gate, 'authorize', lambda *a: pytest.fail('must not authorize'))
    checked = []
    monkeypatch.setattr(evaluation, 'verify_result', lambda args: checked.append(args))
    monkeypatch.setattr(collisions, 'check', lambda *a: None)
    calls = []
    monkeypatch.setattr(packaging, 'executable', lambda name: name)
    monkeypatch.setattr(packaging.subprocess, 'run', lambda *a, **kw: calls.append(a))
    packaging.publish(result_args)
    assert checked == [result_args]
    assert calls[0][0][1:3] == ['release', 'create']
    assert '--latest=false' in calls[0][0]


def assert_separation(workflow):
    jobs = workflow['jobs']
    evaluate, publish = jobs['evaluate'], jobs['publish']
    assert evaluate['permissions'] == {'contents': 'read', 'actions': 'read', 'attestations': 'read'}
    assert 'environment' not in evaluate
    serialized = json.dumps(evaluate)
    assert 'secrets.' not in serialized
    assert 'PREVIEW_PACKAGING_TOKEN' not in serialized and 'PREVIEW_TAP_TOKEN' not in serialized
    import re
    assert not re.search(r'PREVIEW_[A-Z_]*TOKEN', serialized)
    assert 'publish-gate' in serialized and 'qualification.gate' in serialized
    assert publish['needs'] == 'evaluate'
    assert publish['environment'] == 'python-preview-publish'
    assert publish['permissions']['contents'] == 'write'
    text = json.dumps(publish)
    assert 'publish-gate' not in text and 'qualification.gate' not in text and 'authorize' not in text
    assert 'scripts.preview_evaluation verify' in text
    assert 'needs.evaluate.outputs.result_sha256' in text
    assert 'needs.evaluate.outputs.artifact_id' in text
    assert 'PREVIEW_PACKAGING_TOKEN' not in json.dumps(workflow)
    assert 'secrets.PREVIEW_TAP_TOKEN' in text
    steps = publish['steps']
    preflight = next(i for i, step in enumerate(steps) if 'preview_tap import preflight' in step.get('run', ''))
    release = next(i for i, step in enumerate(steps) if 'scripts.preview_packaging publish' in step.get('run', ''))
    tap = next(i for i, step in enumerate(steps) if 'scripts.preview_tap frozen' in step.get('run', ''))
    assert preflight < release < tap
    assert steps[preflight]['env']['GH_TOKEN'] == '${{ secrets.PREVIEW_TAP_TOKEN }}'
    # Check the write-credential helper too, not just the shell command's spelling.
    import ast
    tree = ast.parse((ROOT / 'scripts/preview_packaging.py').read_text())
    assert 'authorize' not in ast.dump(tree) and 'preview_publish_gate' not in ast.dump(tree)


def test_workflow_keeps_evaluation_outside_publication_authority():
    assert_separation(yaml.safe_load((ROOT / '.github/workflows/python-preview.yml').read_text()))
    text = (ROOT / '.github/workflows/python-preview.yml').read_text()
    assert 'PREVIEW_EVIDENCE_JSON' not in text
    assert 'scripts.preview_publisher retrieve-evidence' in text
    assert 'PREVIEW_APPROVAL_COMMIT' in text and 'PREVIEW_LEDGER_COMMIT' in text


@pytest.mark.parametrize('mutation', ['write', 'secret', 'authorize'])
def test_separation_guard_rejects_authority_mutations(mutation):
    workflow = copy.deepcopy(yaml.safe_load((ROOT / '.github/workflows/python-preview.yml').read_text()))
    if mutation == 'write':
        workflow['jobs']['evaluate']['permissions']['contents'] = 'write'
    elif mutation == 'secret':
        workflow['jobs']['evaluate']['steps'].append({'env': {'GH_TOKEN': '${{ secrets.EXTRA }}'}})
    else:
        workflow['jobs']['publish']['steps'].append({'run': 'python3 -c "authorize()"'})
    with pytest.raises(AssertionError):
        assert_separation(workflow)
