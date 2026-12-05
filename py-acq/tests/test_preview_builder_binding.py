"""Builder/source provenance must not depend on the checkout alone."""

import json
import subprocess

import pytest
from scripts import preview_publisher as publisher


@pytest.mark.parametrize('dispatch', ['', 'b' * 40, 'a' * 40])
def test_source_guard_binds_dispatch_even_with_matching_accepted_checkout(monkeypatch, dispatch):
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    monkeypatch.setattr(publisher, 'git', lambda *args: 'a' * 40)
    monkeypatch.setattr(publisher.subprocess, 'run', lambda *args, **kwargs:
                        subprocess.CompletedProcess(args, 0))
    if dispatch == 'a' * 40:
        publisher.source_guard('a' * 40, 'refs/heads/main')
    else:
        with pytest.raises(ValueError, match='builder'):
            publisher.source_guard('a' * 40, 'refs/heads/main')


@pytest.mark.parametrize('dispatch', [None, 'b' * 40, 'a' * 40])
def test_freeze_requires_and_records_matching_builder(tmp_path, monkeypatch, dispatch):
    from test_preview_publisher import fixture_dist
    monkeypatch.setattr(publisher, 'git', lambda *args: 'a' * 40)
    dist = fixture_dist(tmp_path)
    if dispatch is None:
        monkeypatch.delenv('GITHUB_SHA', raising=False)
    else:
        monkeypatch.setenv('GITHUB_SHA', dispatch)
    if dispatch == 'a' * 40:
        publisher.freeze(dist, '5.0.0-rc.0', 'a' * 40, True)
        manifest = json.loads((dist / publisher.MANIFEST).read_text())
        assert manifest['builder_revision'] == manifest['source_sha'] == 'a' * 40
    else:
        with pytest.raises(ValueError, match='builder'):
            publisher.freeze(dist, '5.0.0-rc.0', 'a' * 40, True)
        assert not (dist / publisher.MANIFEST).exists()


@pytest.mark.parametrize('builder', [None, 'b' * 40, 'a' * 40])
def test_verify_requires_matching_builder_without_dispatch_environment(tmp_path, monkeypatch, builder):
    from test_preview_publisher import fixture_dist
    monkeypatch.setattr(publisher, 'git', lambda *args: 'a' * 40)
    dist = fixture_dist(tmp_path)
    monkeypatch.setenv('GITHUB_SHA', 'a' * 40)
    publisher.freeze(dist, '5.0.0-rc.0', 'a' * 40, True)
    path = dist / publisher.MANIFEST
    manifest = json.loads(path.read_text())
    manifest.pop('builder_revision')
    if builder is not None:
        manifest['builder_revision'] = builder
    path.write_text(json.dumps(manifest))
    monkeypatch.delenv('GITHUB_SHA')  # Offline consumers validate the frozen binding.
    if builder == 'a' * 40:
        assert publisher.verify(dist, '5.0.0-rc.0', 'a' * 40, True)['builder_revision'] == builder
    else:
        with pytest.raises(ValueError, match='builder'):
            publisher.verify(dist, '5.0.0-rc.0', 'a' * 40, True)


@pytest.mark.parametrize('builder', [None, 'b' * 40])
def test_npm_install_rejects_missing_or_mismatching_builder_before_installer(tmp_path, builder):
    from pathlib import Path
    root = tmp_path / 'npm'
    assets = root / 'assets'
    assets.mkdir(parents=True)
    manifest = {'version': '5.0.0-rc.0', 'source_sha': 'a' * 40,
                'harness_revision': 'a' * 40, 'assets': {}}
    if builder is not None:
        manifest['builder_revision'] = builder
    (assets / publisher.MANIFEST).write_text(json.dumps(manifest))
    (root / 'package.json').write_text(json.dumps({'version': '5.0.0-rc.0', 'private': True}))
    (assets / 'install.sh').write_text(f'#!/bin/sh\ntouch "{root / "invoked"}"\n')
    script = Path(publisher.ROOT / 'scripts/preview-npm/install.cjs')
    (root / 'install.cjs').write_bytes(script.read_bytes())
    (root / 'provenance.cjs').write_bytes(script.with_name('provenance.cjs').read_bytes())
    result = subprocess.run(['node', str(root / 'install.cjs')], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'builder' in result.stderr
    assert not (root / 'invoked').exists()


def test_different_dispatch_recipe_cannot_build_older_main_source(tmp_path, monkeypatch):
    """Real Git ancestry: a newer builder recipe must not qualify an old checkout."""
    import os

    from scripts.preview_tools import executable
    repo = tmp_path / 'repo'
    repo.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update({'GIT_AUTHOR_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
                'GIT_COMMITTER_NAME': 'Fixture', 'GIT_COMMITTER_EMAIL': 'fixture@example.invalid'})

    def git(*args):
        return subprocess.check_output([executable('git'), '-C', str(repo), *args],
                                       env=env, text=True).strip()

    git('init', '-q')
    recipe = repo / 'recipe'
    recipe.write_text('old runtime pin')
    git('add', 'recipe')
    source = git('commit-tree', git('write-tree'), '-m', 'fixture old recipe')
    recipe.write_text('new runtime pin')
    git('add', 'recipe')
    dispatch = git('commit-tree', git('write-tree'), '-p', source, '-m', 'fixture new recipe')
    git('update-ref', 'HEAD', dispatch)
    git('update-ref', 'refs/remotes/origin/main', dispatch)
    git('checkout', '-q', source)
    monkeypatch.setattr(publisher, 'ROOT', repo)
    for key in tuple(os.environ):
        if key.startswith('GIT_'):
            monkeypatch.delenv(key)
    monkeypatch.setenv('GITHUB_SHA', dispatch)
    with pytest.raises(ValueError, match='builder'):
        publisher.source_guard(source, 'refs/heads/main')
    git('checkout', '-q', dispatch)
    publisher.source_guard(dispatch, 'refs/heads/main')


@pytest.mark.parametrize('dispatch', ['invalid', 'a' * 40])
def test_workflow_owned_guard_runs_before_untrusted_source_checkout(dispatch):
    import os

    import yaml
    workflow = yaml.safe_load((publisher.ROOT / '.github/workflows/python-preview.yml').read_text())
    steps = workflow['jobs']['validate']['steps']
    assert 'run' in steps[0], 'the dispatch-owned guard must precede source checkout'
    assert steps[0]['env']['SOURCE'] == '${{ inputs.source_sha }}'
    env = {**os.environ, 'SOURCE': 'a' * 40, 'GITHUB_SHA': dispatch,
           'GITHUB_REF': 'refs/heads/main'}
    result = subprocess.run(['bash', '-e', '-c', steps[0]['run']], env=env,
                            capture_output=True, text=True)
    assert (result.returncode == 0) == (dispatch == 'a' * 40)
    assert steps[1]['uses'].startswith('actions/checkout@')
