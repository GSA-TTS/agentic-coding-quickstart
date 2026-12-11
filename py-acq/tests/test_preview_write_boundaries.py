"""Offline refusal paths at remote write boundaries; no GitHub requests."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from scripts import preview_collisions as collisions
from scripts import preview_evaluation as evaluation
from scripts import preview_packaging as release
from scripts import preview_tap as tap

REPO = 'GSA-TTS/agentic-coding-quickstart'


@pytest.fixture(autouse=True)
def tools(monkeypatch):
    for module in (collisions, release, tap):
        monkeypatch.setattr(module, 'executable', lambda name: name)


def response(status, body='{}'):
    return SimpleNamespace(returncode=0 if status == 200 else 1,
                           stdout=f'HTTP/2.0 {status}\n\n{body}')


@pytest.mark.parametrize('status', [200, 403, 500, 503])
@pytest.mark.parametrize('boundary', ['tag', 'release'])
def test_existing_or_ambiguous_remote_identity_refuses(monkeypatch, status, boundary):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return response(status if len(calls) == (1 if boundary == 'tag' else 2) else 404)

    monkeypatch.setattr(collisions.subprocess, 'run', run)
    with pytest.raises(ValueError):
        collisions.check('5.0.0-rc.1', REPO)
    assert all('git/ref/tags' in c[-1] or 'releases/tags' in c[-1] for c in calls)
    # A release existing with any assets is refused as a whole: never upload/clobber.


def test_only_unambiguous_404_proceeds(monkeypatch):
    calls = []
    monkeypatch.setattr(collisions.subprocess, 'run', lambda command, **kw:
                        calls.append(command) or response(404))
    collisions.check('5.0.0-rc.1', REPO)
    assert len(calls) == 2
    assert not any('-npm' in c[-1] for c in calls)


def test_existing_release_with_assets_refuses_without_upload(monkeypatch):
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return response(404 if len(calls) == 1 else 200,
                        '{"assets":[{"name":"acq-python-preview-5.0.0-rc.1.tgz"}]}')
    monkeypatch.setattr(collisions.subprocess, 'run', run)
    with pytest.raises(ValueError, match='already exists'):
        collisions.check('5.0.0-rc.1', REPO)
    assert len(calls) == 2 and all(command[1] == 'api' for command in calls)


@pytest.mark.parametrize('output', ['', 'transport failed', 'HTTP/2.0 403\nHTTP/2.0 404',
                                    'body mentions HTTP/2.0 404'])
def test_transport_text_is_not_absence(monkeypatch, output):
    monkeypatch.setattr(collisions.subprocess, 'run', lambda *a, **kw:
                        SimpleNamespace(returncode=1, stdout=output))
    with pytest.raises(ValueError):
        collisions.check('5.0.0-rc.1', REPO)


@pytest.mark.parametrize('error', [subprocess.TimeoutExpired('gh', 60), OSError('transport')])
def test_transport_exception_refuses(monkeypatch, error):
    def run(*args, **kwargs):
        raise error
    monkeypatch.setattr(collisions.subprocess, 'run', run)
    with pytest.raises((subprocess.TimeoutExpired, OSError)):
        collisions.check('5.0.0-rc.1', REPO)


def test_repository_or_version_mismatch_before_remote_lookup(monkeypatch):
    monkeypatch.setattr(collisions.subprocess, 'run', lambda *a, **kw: pytest.fail('no lookup'))
    for version, repo in [('5.0.0-rc.1', 'other/repo'), ('5.0.0-rc.0', REPO)]:
        with pytest.raises(ValueError):
            collisions.check(version, repo)


@pytest.mark.parametrize('status', [404, 200])
def test_tap_absence_and_existing_sha_update(tmp_path, monkeypatch, status):
    formula = tmp_path / 'acq-python.rb'
    formula.write_text('class AcqPython < Formula\nend\n')
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return response(status, json.dumps({'path': 'Formula/acq-python.rb', 'sha': 'a' * 40}))

    monkeypatch.setattr(tap.subprocess, 'run', run)
    tap.publish(formula)
    assert calls[1][0][2:4] == ['--method', 'PUT']
    request = json.loads(calls[1][1]['input'])
    assert request.get('sha') == ('a' * 40 if status == 200 else None)
    assert all(any(arg.endswith('Formula/acq-python.rb') for arg in c[0]) for c in calls)


@pytest.mark.parametrize('mutation', ['formula', 'path', 'sha', '403', '500', 'timeout', 'transport'])
def test_tap_refuses_before_put(tmp_path, monkeypatch, mutation):
    formula = tmp_path / 'acq-python.rb'
    formula.write_text('class AcqPython < Formula\nend\n' if mutation != 'formula' else 'class Acq < Formula\n')
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        assert '--method' not in command, 'must refuse before write'
        if mutation == 'timeout':
            raise subprocess.TimeoutExpired('gh', 60)
        if mutation == 'transport':
            return SimpleNamespace(returncode=1, stdout='network failed')
        if mutation in ('403', '500'):
            return response(int(mutation))
        return response(200, json.dumps({'path': 'Formula/acq.rb' if mutation == 'path' else 'Formula/acq-python.rb',
                                         'sha': 'bad' if mutation == 'sha' else 'a' * 40}))

    monkeypatch.setattr(tap.subprocess, 'run', run)
    with pytest.raises((ValueError, subprocess.TimeoutExpired)):
        tap.publish(formula)
    assert len(calls) <= 1


@pytest.mark.parametrize('failure', ['integrity', 'collision'])
def test_release_checks_fail_before_any_write(tmp_path, monkeypatch, failure):
    def refuse(*args):
        raise ValueError('blocked')
    monkeypatch.setattr(evaluation, 'verify_result', refuse if failure == 'integrity' else lambda *a: None)
    monkeypatch.setattr(collisions, 'check', refuse)
    monkeypatch.setattr(release.subprocess, 'run', lambda *a, **kw: pytest.fail('write before checks'))
    args = SimpleNamespace(version='5.0.0-rc.1', dist=tmp_path)
    with pytest.raises(ValueError):
        release.publish(args)


@pytest.mark.parametrize('guard', ['404', 'repo', 'tap_identity', 'tap_sha', 'integrity', 'collision'])
def test_write_guard_mutations_are_detected(tmp_path, monkeypatch, guard):
    """Run the production module with one critical guard removed in memory."""
    module = collisions if guard in ('404', 'repo') else tap if guard.startswith('tap') else release
    source = __import__('inspect').getsource(module)
    replacements = {
        '404': ("if statuses != ['404']:", 'if False:'),
        'repo': ("if repo != 'GSA-TTS/agentic-coding-quickstart':", 'if False:'),
        'tap_identity': ("if not content.startswith(b'class AcqPython < Formula\\n'):", 'if False:'),
        'tap_sha': ("if existing.get('path') != 'Formula/acq-python.rb' or not re.fullmatch(r'[0-9a-f]{40}', sha):", 'if False:'),
        'integrity': ('verify_result(args)  # Integrity and successful read-only handoff; never evaluate.', 'pass'),
        'collision': ("check(args.version, os.environ.get('GITHUB_REPOSITORY', ''))", 'pass'),
    }
    old, new = replacements[guard]
    assert old in source
    namespace = {'__name__': 'scripts.mutant', '__package__': 'scripts'}
    exec(compile(source.replace(old, new, 1), '<mutant>', 'exec'), namespace)
    namespace['executable'] = lambda name: name
    writes = []
    monkeypatch.setattr(module.subprocess, 'run', lambda command, **kw:
                        writes.append(command) or response(403))
    if guard in ('404', 'repo'):
        namespace['github_absent'] = namespace['github_absent'] if guard == '404' else lambda *a: None
        namespace['check']('5.0.0-rc.1', REPO if guard == '404' else 'other/repo')
    elif guard.startswith('tap'):
        formula = tmp_path / 'formula'
        formula.write_text('class Acq < Formula\n' if guard == 'tap_identity' else 'class AcqPython < Formula\n')
        monkeypatch.setattr(module.subprocess, 'run', lambda command, **kw:
                            writes.append(command) or response(404 if guard == 'tap_identity' else 200,
                                                               '{"path":"Formula/acq.rb","sha":"bad"}'))
        namespace['publish'](formula)
        assert any('--method' in call for call in writes)
    else:
        def refuse(*a):
            raise ValueError('blocked')
        monkeypatch.setattr(evaluation, 'verify_result', refuse if guard == 'integrity' else lambda *a: None)
        monkeypatch.setattr(collisions, 'check', refuse if guard == 'collision' else lambda *a: None)
        routes = tmp_path / 'routes'
        routes.mkdir()
        namespace['publish'](SimpleNamespace(version='5.0.0-rc.1', source_sha='a' * 40,
                                            dist=tmp_path, routes=routes))
        assert any('create' in call for call in writes)
