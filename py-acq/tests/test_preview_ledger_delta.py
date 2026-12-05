"""Real Git ledger-only publication provenance, not live qualification evidence."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from scripts import preview_publisher as publisher

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def history(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    for key in tuple(os.environ):
        if key.startswith('GIT_'):
            monkeypatch.delenv(key)
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'Fixture',
           'GIT_AUTHOR_EMAIL': 'fixture@example.invalid', 'GIT_COMMITTER_NAME': 'Fixture',
           'GIT_COMMITTER_EMAIL': 'fixture@example.invalid'}

    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args], env=env, text=True).strip()

    git('init', '-q')
    (repo / 'docs').mkdir()
    (repo / 'docs/qualification-ledger.json').write_text('{}')
    (repo / 'recipe').write_text('fixed builder')
    git('add', '.')
    source = git('commit-tree', git('write-tree'), '-m', 'candidate')
    git('update-ref', 'HEAD', source)
    git('update-ref', 'refs/remotes/origin/main', source)
    monkeypatch.setattr(publisher, 'ROOT', repo)
    monkeypatch.setenv('GITHUB_SHA', source)
    return repo, git, source


def ledger_commit(history, content='{"entries": []}'):
    repo, git, source = history
    (repo / 'docs/qualification-ledger.json').write_text(content)
    git('add', 'docs/qualification-ledger.json')
    dispatch = git('commit-tree', git('write-tree'), '-p', source, '-m', 'ledger')
    git('update-ref', 'refs/remotes/origin/main', dispatch)
    return dispatch


def test_freeze_qualify_merge_then_authorize_source(history, tmp_path, monkeypatch):
    from test_preview_publisher import fixture_dist
    repo, git, source = history
    dist = fixture_dist(tmp_path)
    provenance = json.loads((dist / 'provenance.json').read_text())
    provenance['acq']['source_revision'] = source
    (dist / 'provenance.json').write_text(json.dumps(provenance))
    names = sorted(p.name for p in dist.iterdir() if p.name != 'SHA256SUMS')
    (dist / 'SHA256SUMS').write_text(''.join(
        f'{publisher.digest(dist / name)}  {name}\n' for name in names))
    monkeypatch.setattr(publisher, 'revisions', lambda: {'harness_revision': source})
    monkeypatch.setattr(publisher, 'asset_names', lambda: set(names))
    publisher.freeze(dist, '5.0.0-rc.0', source, True)
    dispatch = ledger_commit(history)
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    publisher.source_guard(source, 'refs/heads/main')
    candidate = publisher.verify(dist, '5.0.0-rc.0', source, True)
    assert candidate['source_sha'] == candidate['builder_revision'] == source
    assert candidate['ledger_only_delta'] is False
    (dist / publisher.MANIFEST).unlink()
    publisher.freeze(dist, '5.0.0-rc.0', source, True)
    candidate = publisher.verify(dist, '5.0.0-rc.0', source, True)
    assert candidate['builder_revision'] == dispatch
    assert candidate['source_sha'] == source
    assert candidate['ledger_only_delta'] is True
    check_tier3(history, candidate, dispatch, monkeypatch)


def check_tier3(history, candidate, dispatch, monkeypatch):
    import hashlib
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from qualification import gate
    from scripts import preview_publish_gate
    repo, git, source = history
    archive = subprocess.check_output(['git', '-C', str(repo), 'archive', source])
    entry = {'backend': 'msb', 'platform': 'linux-x86_64', 'verdict': 'PASS',
             'backend_version': '0.7.7', 'os_build': 'fixture', 'arch': 'x86_64',
             'hypervisor': 'kvm', 'rev': source, 'artifact_sha256': hashlib.sha256(archive).hexdigest(),
             'recorded_at': datetime.now(UTC).isoformat(), 'transcript_sha256': 'b' * 64}
    path = repo / 'docs/qualification-ledger.json'
    path.write_text(json.dumps({'schema_version': 1, 'entries': [entry]}))
    dispatch = ledger_commit(history, path.read_text())
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    publisher.source_guard(source, 'refs/heads/main')
    monkeypatch.setattr(gate, 'evaluate', lambda *a, **kw: [SimpleNamespace(
        backend='msb', platform='linux-x86_64', status='qualified')])
    monkeypatch.setattr(preview_publish_gate, 'validate_candidate_runs', lambda *a: None)
    monkeypatch.chdir(repo)
    candidate.update({'patterns_revision': 'c' * 40, 'runtimes': {}})
    cell = {'status': 'PASS', 'source_sha': source, 'backend_version': '0.7.7',
            'transcript_sha256': 'b' * 64, 'patterns_revision': 'c' * 40,
            'harness_revision': source, 'runtimes': {}}
    preview_publish_gate.validate_tier3({'tier3': {'msb/linux-x86_64': cell}}, candidate, path)
    entry['rev'] = dispatch
    path.write_text(json.dumps({'schema_version': 1, 'entries': [entry]}))
    with pytest.raises(ValueError, match='frozen candidate'):
        preview_publish_gate.validate_tier3({'tier3': {'msb/linux-x86_64': cell}}, candidate, path)


@pytest.mark.parametrize('mutation', ['extra', 'unrelated', 'missing', 'symlink', 'mode', 'shallow'])
def test_guard_refuses_non_ledger_provenance(history, monkeypatch, mutation):
    repo, git, source = history
    path = repo / 'docs/qualification-ledger.json'
    if mutation == 'extra':
        (repo / 'extra').write_text('not ledger')
        git('add', 'extra')
    elif mutation == 'missing':
        path.unlink()
    elif mutation == 'symlink':
        path.unlink()
        path.symlink_to('../recipe')
    elif mutation == 'mode':
        path.chmod(0o755)
    if mutation in ('missing', 'symlink', 'mode'):
        git('add', '-A')
        dispatch = git('commit-tree', git('write-tree'), '-p', source, '-m', mutation)
    else:
        dispatch = ledger_commit(history)
    if mutation == 'unrelated':
        dispatch = git('commit-tree', git('write-tree'), '-m', 'unrelated')
    git('update-ref', 'refs/remotes/origin/main', dispatch)
    if mutation == 'shallow':
        (repo / '.git/shallow').write_text(source + '\n')
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    with pytest.raises(ValueError):
        publisher.source_guard(source, 'refs/heads/main')


@pytest.mark.parametrize('extra', [False, True, 'submodule'])
def test_workflow_plain_git_matches_python(history, tmp_path, monkeypatch, extra):
    import yaml
    repo, git, source = history
    if extra == 'submodule':
        git('update-index', '--add', '--cacheinfo', f'160000,{source},vendor')
        git('config', 'diff.ignoreSubmodules', 'all')
    elif extra:
        (repo / 'extra').write_text('must reject')
        git('add', 'extra')
    dispatch = ledger_commit(history)
    git('update-ref', 'refs/heads/main', dispatch)
    workflow = yaml.safe_load((ROOT / '.github/workflows/python-preview.yml').read_text())
    script = workflow['jobs']['validate']['steps'][0]['run']
    # Git's URL rewrite uses real local transport; no stubbed guard or network.
    home = tmp_path / 'home'
    home.mkdir()
    config = home / '.gitconfig'
    config.write_text(f'[url "{repo}"]\n\tinsteadOf = https://github.com/fixture/repo.git\n')
    env = {**os.environ, 'HOME': str(home), 'SOURCE': source,
           'GITHUB_SHA': dispatch, 'GITHUB_REF': 'refs/heads/main',
           'GITHUB_REPOSITORY': 'fixture/repo'}
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert (result.returncode == 0) is (not extra), result.stderr
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    if extra:
        with pytest.raises(ValueError):
            publisher.source_guard(source, 'refs/heads/main')
    else:
        publisher.source_guard(source, 'refs/heads/main')


@pytest.mark.parametrize('extra', [False, True, 'submodule'])
def test_offline_npm_validates_real_bundle(history, tmp_path, extra):
    from scripts.preview_routes import provenance_bundle
    repo, git, source = history
    if extra == 'submodule':
        git('update-index', '--add', '--cacheinfo', f'160000,{source},vendor')
        git('config', 'diff.ignoreSubmodules', 'all')
    elif extra:
        (repo / 'extra').write_text('must reject')
        git('add', 'extra')
    dispatch = ledger_commit(history)
    package = tmp_path / 'package'
    package.mkdir()
    provenance_bundle(repo, package / 'provenance.bundle', dispatch)
    manifest = {'source_sha': source, 'builder_revision': dispatch,
                'harness_revision': source, 'ledger_only_delta': True}
    script = ROOT / 'scripts/preview-npm/provenance.cjs'
    result = subprocess.run(['node', '-e',
        'require(process.argv[1])(JSON.parse(process.argv[2]), process.argv[3])',
        str(script), json.dumps(manifest), str(package)], capture_output=True, text=True)
    assert (result.returncode == 0) is (not extra), result.stderr


@pytest.mark.parametrize('mutation', ['missing_builder', 'wrong_builder', 'missing_delta', 'wrong_delta'])
def test_manifest_requires_verified_revision_and_delta(history, mutation):
    from scripts.preview_provenance import manifest_binding
    repo, git, source = history
    dispatch = ledger_commit(history)
    manifest = {'builder_revision': dispatch, 'harness_revision': source, 'ledger_only_delta': True}
    if mutation == 'missing_builder':
        del manifest['builder_revision']
    elif mutation == 'wrong_builder':
        manifest['builder_revision'] = 'a' * 40
    elif mutation == 'missing_delta':
        del manifest['ledger_only_delta']
    else:
        manifest['ledger_only_delta'] = False
    with pytest.raises(ValueError):
        manifest_binding(manifest, source, publisher.git)


def test_hidden_submodule_change_is_not_ledger_only(history, monkeypatch):
    repo, git, source = history
    git('update-index', '--add', '--cacheinfo', f'160000,{source},vendor')
    (repo / 'docs/qualification-ledger.json').write_text('{"entries": []}')
    git('add', 'docs/qualification-ledger.json')
    dispatch = git('commit-tree', git('write-tree'), '-p', source, '-m', 'hidden gitlink')
    git('config', 'diff.ignoreSubmodules', 'all')
    git('update-ref', 'refs/remotes/origin/main', dispatch)
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    with pytest.raises(ValueError):
        publisher.source_guard(source, 'refs/heads/main')


@pytest.mark.parametrize('override', ['metadata', 'environment'])
def test_grafts_cannot_turn_unrelated_builder_into_descendant(history, monkeypatch, override):
    repo, git, source = history
    (repo / 'docs/qualification-ledger.json').write_text('{"entries": []}')
    git('add', '.')
    dispatch = git('commit-tree', git('write-tree'), '-m', 'unrelated ledger')
    git('update-ref', 'refs/remotes/origin/main', dispatch)
    graft = repo / ('.git/info/grafts' if override == 'metadata' else 'grafts')
    graft.write_text(f'{dispatch} {source}\n')
    if override == 'environment':
        monkeypatch.setenv('GIT_GRAFT_FILE', str(graft))
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    with pytest.raises(ValueError):
        publisher.source_guard(source, 'refs/heads/main')
