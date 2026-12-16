"""Stubbed Stage C approval tests; never live publication qualification."""

import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

approval = importlib.import_module('scripts.release_approve')
candidate = importlib.import_module('scripts.release_candidate')
host = importlib.import_module('scripts.release_host')


@pytest.fixture
def approve_stub(monkeypatch):
    identity = {'version': '5.0.0-rc.1', 'source_sha': 'a' * 40, 'run_id': '123', 'run_attempt': '1'}
    state = SimpleNamespace(
        identity=identity, hash='b' * 64, calls=[], posts=[], answer='publish 5.0.0-rc.1',
        permissions={}, post_failure=False, post_timeout=False, reason='',
        metadata={'id': 123, 'path': candidate.WORKFLOW, 'head_branch': 'main',
                  'event': 'workflow_dispatch', 'run_attempt': 1, 'status': 'waiting'},
        pending=[{'environment': {'id': 42, 'name': approval.ENVIRONMENT},
                  'current_user_can_approve': True}], comments=[], prompts=[])
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(approval, 'executable', lambda name: name)
    monkeypatch.setattr(approval, 'verified_candidate', lambda run: (identity, state.hash))

    def answer(prompt):
        state.prompts.append(prompt)
        return state.reason if prompt.startswith('Reason') else state.answer

    monkeypatch.setattr('builtins.input', answer)
    monkeypatch.setattr(subprocess, 'run', lambda argv, **kwargs: stub_gh(state, argv, kwargs))
    state.comments = [report_comment(state, platform, i + 1)
                      for i, platform in enumerate(approval.REQUIRED_PLATFORMS)]
    return state


def stub_gh(state, argv, kwargs):
    state.calls.append((argv, kwargs))
    assert argv[:2] == ['gh', 'api']
    assert kwargs['capture_output'] and kwargs['text'] and kwargs['timeout'] == 60
    endpoint = argv[2]
    if '--method' in argv:
        state.posts.append((argv, json.loads(kwargs['input'])))
        if state.post_timeout:
            raise subprocess.TimeoutExpired(argv, 60)
        return subprocess.CompletedProcess(argv, int(state.post_failure), '[{"state":"approved"}]', '')
    if endpoint.endswith('/pending_deployments'):
        data = state.pending
    elif endpoint.endswith('/comments'):
        assert '--paginate' in argv and '--slurp' in argv
        data = [state.comments[:2], state.comments[2:]]
    elif endpoint.endswith('/permission'):
        login = endpoint.split('/')[-2]
        permission = state.permissions.get(login, 'write')
        if permission == 'error':
            return subprocess.CompletedProcess(argv, 1, '', 'private diagnostic')
        data = {'permission': permission}
    else:
        assert endpoint.endswith('/actions/runs/123')
        data = state.metadata
    return subprocess.CompletedProcess(argv, 0, json.dumps(data), '')


def report_comment(state, platform, identifier, *, outcome='PASS', login='maintainer',
                   created='2026-12-15T12:00:00Z'):
    report = {'kind': 'external-host-observation', 'schema': 1,
              'candidate': dict(state.identity), 'manifest_sha256': state.hash,
              'platform': platform, 'outcome': outcome, 'recorded_at': created,
              'diagnostics': {'msb': 'raw report must not enter approval'}}
    return {'id': identifier, 'created_at': created, 'user': {'login': login},
            'body': 'Host report\n```json\n' + json.dumps(report) + '\n```\n'}


def run_approve():
    return approval.main(['--run', '123', '--issue', '9'])


def alter_report(comment, **changes):
    report = approval.report_body(comment['body'])
    report.update(changes)
    comment['body'] = '```json\n' + json.dumps(report) + '\n```\n'


def test_approve_required_platforms_match_adr_and_native_identifiers(monkeypatch):
    text = (ROOT / 'docs/adr/0081-github-release-pipeline.md').read_text()
    assert 'macOS Apple Silicon, Linux x86_64/aarch64 and Windows x64' in text
    matrix = [('Darwin', 'arm64'), ('Linux', 'x86_64'), ('Linux', 'aarch64'), ('Windows', 'AMD64')]
    found = []
    for system, machine in matrix:
        monkeypatch.setattr(host.platform, 'system', lambda system=system: system)
        monkeypatch.setattr(host.platform, 'machine', lambda machine=machine: machine)
        monkeypatch.setattr(host.platform, 'libc_ver', lambda: ('glibc', '2.31'))
        found.append(host.native_platform())
    assert approval.REQUIRED_PLATFORMS == tuple(found)


def test_approve_noninteractive_never_calls_github(approve_stub, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: False)
    assert run_approve() == 2
    assert approve_stub.calls == []
    assert 'interactive TTY' in capsys.readouterr().err


def test_approve_other_repo_refused_before_github(approve_stub, capsys):
    assert approval.main(['--run', '123', '--issue', '9', '--repo', 'other/repo']) == 2
    assert approve_stub.calls == []
    assert 'official repository' in capsys.readouterr().err


@pytest.mark.parametrize('field,value', [('path', '.github/workflows/other.yml'),
                                      ('head_branch', 'feature'), ('event', 'push'), ('id', 456)])
def test_approve_wrong_run_refuses(approve_stub, field, value):
    approve_stub.metadata[field] = value
    assert run_approve() == 2
    assert not approve_stub.posts


@pytest.mark.parametrize('pending', [[], [{'environment': {'id': 5, 'name': 'other'}}],
                                     [{'environment': {'id': 42, 'name': approval.ENVIRONMENT},
                                       'current_user_can_approve': False}]])
def test_approve_pending_or_reviewer_refusal(approve_stub, pending):
    approve_stub.pending = pending
    assert run_approve() == 2
    assert not approve_stub.posts


def test_approve_manifest_mismatch_refuses(approve_stub, monkeypatch, capsys, tmp_path):
    monkeypatch.undo()
    monkeypatch.setattr(host, 'executable', lambda name: name)
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(approval, 'api', lambda endpoint, **kw:
                        approve_stub.pending if endpoint.endswith('pending_deployments') else approve_stub.metadata)
    # Exercise the real verifier through the retrieval helper, with a corrupt candidate.
    monkeypatch.setattr(host.subprocess, 'check_output', lambda *a, **kw: json.dumps({
        **approve_stub.metadata, 'repository': {'full_name': candidate.REPOSITORY}, 'run_attempt': 1}))
    def download(argv, **kwargs):
        dist = Path(argv[-1])
        dist.mkdir()
        (dist / candidate.MANIFEST).write_text('{}')
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(host, 'run', download)
    assert run_approve() == 2
    assert 'manifest verification failed' in capsys.readouterr().err


@pytest.mark.parametrize('permission', ['read', 'triage', 'none', 'error'])
def test_approve_nonwriter_report_ignored(approve_stub, permission, capsys):
    approve_stub.permissions['maintainer'] = permission
    assert run_approve() == 0
    assert not approve_stub.posts
    assert 'author is not a repository writer' in capsys.readouterr().out
    lookups = [argv for argv, _ in approve_stub.calls if argv[2].endswith('/permission')]
    assert len(lookups) == 1


@pytest.mark.parametrize('permission', ['write', 'maintain', 'admin'])
def test_approve_writer_permissions_allowed(approve_stub, permission):
    approve_stub.permissions['maintainer'] = permission
    assert run_approve() == 0
    assert len(approve_stub.posts) == 1


@pytest.mark.parametrize('change', ['run', 'hash'])
def test_approve_report_identity_mismatch_ignored(approve_stub, change, capsys):
    comment = approve_stub.comments[0]
    if change == 'run':
        alter_report(comment, candidate={**approve_stub.identity, 'run_id': '456'})
    else:
        alter_report(comment, manifest_sha256='c' * 64)
    assert run_approve() == 0
    assert not approve_stub.posts
    assert 'Ignored comment 1:' in capsys.readouterr().out


@pytest.mark.parametrize('body', ['```json\n{\n```\n', '```json\n{}\n```\n```json\n{}\n```\n',
                                 '```json\n{"schema":1,"schema":1}\n```\n', 'not JSON'])
def test_approve_malformed_duplicate_reports_ignored(approve_stub, body, capsys):
    approve_stub.comments[0]['body'] = body
    assert run_approve() == 0
    assert not approve_stub.posts
    assert 'Ignored comment 1:' in capsys.readouterr().out


@pytest.mark.parametrize('changes', [{'kind': 'other'}, {'schema': True}, {'outcome': 'OTHER'},
                                   {'platform': []}, {'recorded_at': 'bad'}])
def test_approve_invalid_report_ignored(approve_stub, changes):
    alter_report(approve_stub.comments[0], **changes)
    assert run_approve() == 0
    assert not approve_stub.posts


def test_approve_newest_qualifying_comment_wins(approve_stub, capsys):
    platform = approval.REQUIRED_PLATFORMS[0]
    newer = report_comment(approve_stub, platform, 20, outcome='FAIL', created='2026-12-15T13:00:00Z')
    approve_stub.comments.insert(0, newer)
    assert run_approve() == 2
    assert not approve_stub.posts
    assert '#issuecomment-20' in capsys.readouterr().out
    newest = report_comment(approve_stub, platform, 21, created='2026-12-15T14:00:00Z')
    approve_stub.comments.insert(0, newest)
    assert run_approve() == 0
    assert '#issuecomment-21' in approve_stub.posts[0][1]['comment']
    assert '#issuecomment-20' not in approve_stub.posts[0][1]['comment']


@pytest.mark.parametrize('answer', ['', 'y', 'yes', 'publish 5.0.0-rc.2', 'publish  5.0.0-rc.1',
                                  'PUBLISH 5.0.0-rc.1', 'publish\t5.0.0-rc.1',
                                  ' publish 5.0.0-rc.1', 'publish 5.0.0-rc.1 ',
                                  'publish 5.0.0-rc.1\t', 'publish 5.0.0-rc.1\r',
                                  ' publish 5.0.0-rc.1 \n'])
def test_approve_exact_confirmation_declines(approve_stub, answer, capsys):
    approve_stub.answer = answer
    assert run_approve() == 0
    assert not approve_stub.posts
    assert 'nothing written' in capsys.readouterr().out


@pytest.mark.parametrize('status', ['MISSING', 'BLOCKED'])
def test_approve_unverified_empty_reason_refuses(approve_stub, status):
    if status == 'MISSING':
        approve_stub.comments.pop()
    else:
        alter_report(approve_stub.comments[-1], outcome=status)
    assert run_approve() == 0
    assert not approve_stub.posts
    assert len(approve_stub.prompts) == 1 and approve_stub.prompts[0].startswith('Reason')


def test_approve_fail_never_overridable_no_reason_prompt(approve_stub, capsys):
    alter_report(approve_stub.comments[-1], outcome='FAIL')
    approve_stub.reason = 'would publish anyway'
    assert run_approve() == 2
    assert not approve_stub.posts and not approve_stub.prompts
    assert 'FAIL is never overridable' in capsys.readouterr().err


@pytest.mark.parametrize('status', ['MISSING', 'BLOCKED'])
def test_approve_unverified_reason_and_phrase_post(approve_stub, status):
    platform = approval.REQUIRED_PLATFORMS[-1]
    if status == 'MISSING':
        approve_stub.comments.pop()
    else:
        alter_report(approve_stub.comments[-1], outcome=status)
    approve_stub.reason = '  Selected preview excludes this host pending verification.  '
    assert run_approve() == 0
    comment = approve_stub.posts[0][1]['comment']
    assert f'{platform}: {status}' in comment
    assert '```text\nSelected preview excludes this host pending verification.\n```' in comment
    assert len(approve_stub.prompts) == 2


@pytest.mark.parametrize('reason', ['bad\nreason', 'bad\rreason', 'bad\treason', 'bad\x00reason',
                                  'bad\x7freason', 'bad\u2028reason', 'bad\u202ereason', 'x' * 301])
def test_approve_invalid_reason_no_write(approve_stub, reason, capsys):
    approve_stub.comments.pop()
    approve_stub.reason = reason
    assert run_approve() == 2
    assert not approve_stub.posts and len(approve_stub.prompts) == 1
    assert 'reason must' in capsys.readouterr().err


def test_approve_reason_neutralizes_mentions_markdown_html(approve_stub):
    approve_stub.comments.pop()
    approve_stub.reason = '@someone `test` <a href="https://example.invalid">link</a> [link](url)'
    assert run_approve() == 0
    comment = approve_stub.posts[0][1]['comment']
    assert '```text\nsomeone test a href="https://example.invalid"link/a [link](url)\n```' in comment
    assert '@someone' not in comment and '<a' not in comment


def test_approve_reason_still_requires_exact_phrase(approve_stub):
    approve_stub.comments.pop()
    approve_stub.reason = 'Deliberate preview selection.'
    approve_stub.answer = 'yes'
    assert run_approve() == 0
    assert not approve_stub.posts and len(approve_stub.prompts) == 2


def test_approve_post_exact_body_and_safe_comment(approve_stub, capsys, monkeypatch):
    approve_stub.answer = 'publish 5.0.0-rc.1'
    approve_stub.pending.append({'environment': {'id': 99, 'name': 'other'}})
    monkeypatch.setenv('GITHUB_TOKEN', 'ghp_SYNTHETIC_NOT_A_REAL_TOKEN')
    approve_stub.metadata['response_header'] = 'ghp_SYNTHETIC_NOT_A_REAL_TOKEN'
    assert run_approve() == 0
    argv, body = approve_stub.posts[0]
    assert '--input' in argv and argv[-1] == '-'
    assert argv[2] == f'repos/{candidate.REPOSITORY}/actions/runs/123/pending_deployments'
    assert set(body) == {'environment_ids', 'state', 'comment'}
    assert body['environment_ids'] == [42] and body['state'] == 'approved'
    comment = body['comment']
    assert approve_stub.identity['version'] in comment
    assert approve_stub.identity['source_sha'] in comment and approve_stub.hash in comment
    assert 'attestation of the human at the keyboard' in comment
    assert 'raw report' not in comment and '```' not in comment and 'diagnostics' not in comment
    assert all(f'#issuecomment-{i}' in comment for i in range(1, 5))
    output = capsys.readouterr()
    assert 'ghp_SYNTHETIC_NOT_A_REAL_TOKEN' not in output.out + output.err + comment
    assert 'Approval POST response:' in output.out and 'Watch: gh run watch 123' in output.out
    assert 'Run attempt: 1; status: waiting; pending environment id: 42' in output.out
    assert len(approve_stub.posts) == 1
    assert sum(argv[2].endswith('/comments') for argv, _ in approve_stub.calls) == 2


@pytest.mark.parametrize('change,expected', [
    ('run_attempt', 'run_attempt'), ('status', 'status'), ('hash', 'manifest_sha256'),
    ('environment', 'environment_id'), ('no_pending', 'pending deployment'),
    ('not_approvable', 'cannot approve'), ('edit_report', 'table'), ('add_report', 'table'),
    ('version', 'version'), ('source', 'source_sha'),
])
def test_approve_recheck_changes_refuse(approve_stub, monkeypatch, capsys, change, expected):
    def answer(prompt):
        assert prompt.startswith('Type publish')
        if change == 'run_attempt':
            approve_stub.metadata['run_attempt'] = 2
        elif change == 'status':
            approve_stub.metadata['status'] = 'in_progress'
        elif change == 'hash':
            approve_stub.hash = 'c' * 64
        elif change == 'environment':
            approve_stub.pending[0]['environment']['id'] = 43
        elif change == 'no_pending':
            approve_stub.pending = []
        elif change == 'not_approvable':
            approve_stub.pending[0]['current_user_can_approve'] = False
        elif change == 'edit_report':
            alter_report(approve_stub.comments[0], outcome='BLOCKED')
        elif change == 'add_report':
            approve_stub.comments.append(report_comment(
                approve_stub, approval.REQUIRED_PLATFORMS[0], 20,
                created='2026-12-15T13:00:00Z'))
        elif change == 'version':
            approve_stub.identity['version'] = '5.0.0-rc.2'
        else:
            approve_stub.identity['source_sha'] = 'c' * 40
        return 'publish 5.0.0-rc.1'
    monkeypatch.setattr('builtins.input', answer)
    assert run_approve() == 2
    assert not approve_stub.posts
    error = capsys.readouterr().err
    assert expected in error and 'fresh typed confirmation' in error


@pytest.mark.parametrize('failure', ['nonzero', 'timeout'])
def test_approve_failed_post_reported_not_retried(approve_stub, failure, capsys):
    approve_stub.post_failure = failure == 'nonzero'
    approve_stub.post_timeout = failure == 'timeout'
    assert run_approve() == 2
    assert len(approve_stub.posts) == 1
    assert 'inspect the run before retrying' in capsys.readouterr().err


def test_approve_no_yes_flag(approve_stub):
    with pytest.raises(SystemExit) as exc:
        approval.main(['--run', '123', '--issue', '9', '--yes'])
    assert exc.value.code == 2
    assert not approve_stub.calls
