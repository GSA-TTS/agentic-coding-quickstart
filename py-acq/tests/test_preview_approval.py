"""Real C→E→L→D object history; synthetic approvals are not native evidence."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml
from scripts import preview_provenance as provenance
from scripts import preview_publisher as publisher

ROOT = Path(__file__).resolve().parents[2]
VERSION = '5.0.0-rc.1'
PATH = f'docs/preview-approvals/{VERSION}/evidence.json'


@pytest.fixture
def approved(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    for name in tuple(os.environ):
        if name.startswith('GIT_'):
            monkeypatch.delenv(name)
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'Fixture', 'GIT_COMMITTER_NAME': 'Fixture',
           'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
           'GIT_COMMITTER_EMAIL': 'fixture@example.invalid'}

    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args], env=env,
                                       text=True).strip()

    def commit(parent, message):
        git('add', '-A')
        return git('commit-tree', git('write-tree'), *(['-p', parent] if parent else []),
                   '-m', message)

    git('init', '-q')
    (repo / 'docs').mkdir()
    (repo / provenance.LEDGER).write_text('{}')
    (repo / 'builder').write_text('unchanged')
    c = commit(None, 'C')
    evidence = repo / PATH
    evidence.parent.mkdir(parents=True)
    raw = b'{ "reviewed": true }\r\n'
    evidence.write_bytes(raw)
    e = commit(c, 'E')
    (repo / provenance.LEDGER).write_text('{"entries": []}')
    l = commit(e, 'L')
    d = commit(l, 'D')
    git('update-ref', 'HEAD', c)
    git('update-ref', 'refs/remotes/origin/main', d)
    git('update-ref', 'refs/heads/main', d)
    monkeypatch.setattr(publisher, 'ROOT', repo)
    pins = {'PREVIEW_APPROVAL_COMMIT': e, 'PREVIEW_LEDGER_COMMIT': l,
            'PREVIEW_APPROVAL_PATH': PATH,
            'PREVIEW_AUTHORIZED_EVIDENCE_SHA256': hashlib.sha256(raw).hexdigest(),
            'GITHUB_SHA': d, 'GITHUB_REF': 'refs/heads/main'}
    for name, value in pins.items():
        monkeypatch.setenv(name, value)
    return repo, git, commit, c, e, l, d, raw


def test_original_candidate_survives_approval_dispatch_without_rebuild(approved, tmp_path, monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from scripts import preview_publish_gate as gate
    from test_preview_publisher import fixture_dist
    repo, git, commit, c, e, l, d, raw = approved
    dist = fixture_dist(tmp_path)
    prov = json.loads((dist / 'provenance.json').read_text())
    prov['acq'] = {'acq_version': VERSION, 'source_revision': c}
    (dist / 'provenance.json').write_text(json.dumps(prov))
    names = {p.name for p in dist.iterdir()} - {'SHA256SUMS'}
    (dist / 'SHA256SUMS').write_text(''.join(
        f'{publisher.digest(dist / name)}  {name}\n' for name in sorted(names)))
    monkeypatch.setattr(publisher, 'asset_names', lambda: names)
    monkeypatch.setattr(publisher, 'revisions', lambda: {'harness_revision': c})
    monkeypatch.setenv('GITHUB_SHA', c)
    publisher.freeze(dist, VERSION, c, False)
    original = {p.name: p.read_bytes() for p in dist.iterdir()}
    monkeypatch.setenv('GITHUB_SHA', d)
    assert publisher.source_guard(c, 'refs/heads/main', VERSION) == raw
    candidate = publisher.verify(dist, VERSION, c, False)
    assert candidate['builder_revision'] == c
    assert candidate['ledger_only_delta'] is False
    assert {p.name: p.read_bytes() for p in dist.iterdir()} == original
    # Exercise actual authorization on the original candidate. Native qualification
    # is stubbed explicitly: this is a Git/publication regression, not live evidence.
    routes = tmp_path / 'routes'
    publisher.generate(dist, routes, candidate)
    md = publisher.digest(dist / publisher.MANIFEST)
    rd = publisher.digest(routes / 'route-manifest.json')
    observation = {'results': dict.fromkeys(
        ('install', 'upgrade', 'backout', 'bash_preserved', 'offline', 'package_identity'), 'PASS'),
        'native_host': 'synthetic fixture', 'recorded_at': datetime.now(UTC).isoformat(),
        'transcript_sha256': 'b' * 64}
    native = {f'{route}/{platform}': observation for route, platforms in {
        'installer': ['linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64'],
        'npm': ['linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64'],
        'homebrew': ['linux-x86_64', 'linux-aarch64', 'macos-arm64'],
    }.items() for platform in platforms}
    path = repo / PATH
    path.write_bytes(json.dumps({'source_sha': c, 'manifest_sha256': md, 'routes_sha256': rd,
                                'signing_policy': 'attestation-only',
                                'native_routes': native}).encode() + b'\r\n')
    (repo / provenance.LEDGER).write_text('{}')
    e = commit(c, 'review original candidate')
    (repo / provenance.LEDGER).write_text('{"entries": []}')
    l = commit(e, 'record qualification')
    d = commit(l, 'dispatch original candidate')
    git('update-ref', 'refs/remotes/origin/main', d)
    for name, value in {'GITHUB_SHA': d, 'PREVIEW_APPROVAL_COMMIT': e,
                        'PREVIEW_LEDGER_COMMIT': l,
                        'PREVIEW_AUTHORIZED_EVIDENCE_SHA256': publisher.digest(path),
                        'PREVIEW_AUTHORIZED_MANIFEST_SHA256': md,
                        'PREVIEW_AUTHORIZED_ROUTES_SHA256': rd,
                        'PREVIEW_APPROVED_SIGNING_POLICY': 'attestation-only'}.items():
        monkeypatch.setenv(name, value)
    evidence = tmp_path / 'retrieved.json'
    evidence.write_bytes(publisher.source_guard(c, 'refs/heads/main', VERSION))
    monkeypatch.setattr(gate, 'validate_tier3', lambda *args: None)
    gate.authorize(SimpleNamespace(source_sha=c, version=VERSION, dist=dist, routes=routes,
                                  confirmation=f'publish {VERSION}', manifest_sha256=md,
                                  evidence=evidence, ledger=repo / provenance.LEDGER))
    assert {p.name: p.read_bytes() for p in dist.iterdir()} == original
    # The original frozen-builder rule is deliberately narrower.
    with pytest.raises(ValueError):
        provenance.ledger_delta(c, d, publisher.git)


@pytest.mark.parametrize('mutation', [
    'unrelated_e', 'not_main', 'digest', 'mutated', 'mode', 'symlink', 'present_c',
    'extra_d', 'extra_e', 'extra_l', 'wildcard', 'shallow', 'missing', 'order',
    'equal_e_l', 'ledger_mode', 'merge_e', 'e_mode', 'unrelated_c', 'sibling_l',
])
def test_approval_refuses_history_path_mode_digest_and_order(approved, monkeypatch, mutation):
    repo, git, commit, c, e, l, d, raw = approved
    path = repo / PATH
    if mutation == 'digest':
        monkeypatch.setenv('PREVIEW_AUTHORIZED_EVIDENCE_SHA256', '0' * 64)
    elif mutation == 'wildcard':
        monkeypatch.setenv('PREVIEW_APPROVAL_PATH', 'docs/preview-approvals/*/evidence.json')
    elif mutation == 'shallow':
        (repo / '.git/shallow').write_text(c + '\n')
    elif mutation == 'missing':
        monkeypatch.setenv('PREVIEW_APPROVAL_COMMIT', 'a' * 40)
    elif mutation == 'order':
        monkeypatch.setenv('PREVIEW_LEDGER_COMMIT', c)
    elif mutation == 'equal_e_l':
        monkeypatch.setenv('PREVIEW_LEDGER_COMMIT', e)
    elif mutation == 'not_main':
        git('update-ref', 'refs/remotes/origin/main', c)
    elif mutation == 'unrelated_c':
        c = git('commit-tree', git('rev-parse', c + '^{tree}'), '-m', 'unrelated same tree C')
        git('update-ref', 'HEAD', c)
    elif mutation == 'sibling_l':
        sibling = git('commit-tree', git('rev-parse', l + '^{tree}'), '-p', e, '-m', 'sibling L')
        monkeypatch.setenv('PREVIEW_LEDGER_COMMIT', sibling)
    else:
        if mutation == 'mutated':
            path.write_text('{}')
        elif mutation == 'mode':
            git('update-index', '--chmod=+x', PATH)
            path.chmod(0o755)
        elif mutation == 'symlink':
            path.unlink()
            path.symlink_to('../../../builder')
        elif mutation == 'ledger_mode':
            (repo / provenance.LEDGER).chmod(0o755)
        elif mutation.startswith('extra'):
            (repo / 'extra').write_text('unauthorized')
        if mutation in ('extra_e', 'unrelated_e', 'present_c', 'merge_e', 'e_mode'):
            # Reconstruct E from the current index; a bad parent or extra path fails.
            if mutation == 'present_c':
                c = commit(None, 'candidate already contains approval')
                git('update-ref', 'HEAD', c)
            (repo / provenance.LEDGER).write_text('{}')
            if mutation == 'e_mode':
                path.chmod(0o755)
            e = commit(None if mutation == 'unrelated_e' else c, 'bad E')
            if mutation == 'merge_e':
                e = git('commit-tree', git('write-tree'), '-p', c, '-p', l, '-m', 'merge E')
            (repo / provenance.LEDGER).write_text('{"entries": []}')
            l = commit(e, 'L after bad E')
            monkeypatch.setenv('PREVIEW_APPROVAL_COMMIT', e)
            monkeypatch.setenv('PREVIEW_LEDGER_COMMIT', l)
        elif mutation == 'extra_l':
            l = commit(e, 'bad L')
            monkeypatch.setenv('PREVIEW_LEDGER_COMMIT', l)
        if mutation in ('extra_e', 'extra_l'):
            (repo / 'extra').unlink()  # Endpoint delta is clean; intermediate delta is not.
        d = commit(l, 'changed D')
        git('update-ref', 'refs/remotes/origin/main', d)
        monkeypatch.setenv('GITHUB_SHA', d)
    with pytest.raises(ValueError):
        publisher.source_guard(c, 'refs/heads/main', VERSION)


@pytest.mark.parametrize('extra', [False, True])
def test_workflow_owned_precheckout_exception_matches_python(approved, tmp_path, extra):
    repo, git, commit, c, e, l, d, raw = approved
    if extra:
        (repo / 'extra').write_text('forbidden')
        d = commit(l, 'extra D')
        git('update-ref', 'refs/heads/main', d)
    home = tmp_path / 'home'
    home.mkdir()
    (home / '.gitconfig').write_text(
        f'[url "{repo}"]\n\tinsteadOf = https://github.com/fixture/repo.git\n')
    workflow = yaml.safe_load((ROOT / '.github/workflows/python-preview.yml').read_text())
    script = workflow['jobs']['validate']['steps'][0]['run']
    env = {**os.environ, 'HOME': str(home), 'SOURCE': c, 'GITHUB_SHA': d,
           'GITHUB_REPOSITORY': 'fixture/repo', 'PUBLISH': 'true', 'VERSION': VERSION}
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert (result.returncode == 0) is (not extra), result.stderr


def test_retrieval_hashes_exact_bytes_before_json_parsing(approved, tmp_path, monkeypatch):
    repo, git, commit, c, e, l, d, raw = approved
    import sys
    output = tmp_path / 'evidence.json'
    monkeypatch.setattr(sys, 'argv', ['preview_publisher', 'retrieve-evidence', '--source-sha', c,
                                    '--version', VERSION, '--output', str(output)])
    assert publisher.main() == 0
    assert output.read_bytes() == raw
    assert publisher.main() == 1  # Refuses overwrite, even of identical bytes.


@pytest.mark.parametrize('mutation,old,new', [
    ('unrelated_c', "(source, approval), ", ''),
    ('sibling_l', "(ledger, dispatch),", ''),
    ('not_main', "(approval, 'origin/main'), (dispatch, 'origin/main')", ''),
    ('digest', "hashlib.sha256(raw).hexdigest() != pins['evidence_sha256']", 'False'),
    ('mutated', "regular_blob(dispatch, path, git) != blob", 'False'),
    ('extra_d', "tree_delta(source, dispatch, {LEDGER, path}, git)", 'pass'),
    ('extra_e', "tree_delta(parent, approval, {path}, git)", 'pass'),
    ('extra_l', "tree_delta(parent, ledger, {LEDGER}, git)", 'pass'),
    ('shallow', "git('rev-parse', '--is-shallow-repository') != 'false'", 'False'),
    ('e_mode', r'100644 blob ([0-9a-f]{40})', r'100[0-9]{3} blob ([0-9a-f]{40})'),
])
def test_mutating_each_critical_guard_breaks_a_negative_regression(approved, monkeypatch,
                                                                 mutation, old, new):
    # Compile mutations in memory: no source files, hooks or history are modified.
    source = (ROOT / 'scripts/preview_provenance.py').read_text()
    assert old in source
    namespace = {'__name__': 'mutation_fixture'}
    exec(compile(source.replace(old, new), '<guard mutation>', 'exec'), namespace)
    monkeypatch.setattr(publisher, 'publication_dispatch', namespace['publication_dispatch'])
    if mutation == 'not_main':
        original = publisher.git
        d = approved[6]
        monkeypatch.setattr(publisher, 'git', lambda *args: '' if args == (
            'merge-base', '--is-ancestor', d, 'origin/main') else original(*args))
    with pytest.raises(pytest.fail.Exception):
        test_approval_refuses_history_path_mode_digest_and_order(approved, monkeypatch, mutation)
