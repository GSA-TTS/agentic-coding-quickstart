"""Interactive Stage C environment approval with evidence rechecks (ADR-0081)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path

from .release_host import MANIFEST, REPOSITORY, WORKFLOW, digest, executable, retrieve

REQUIRED_PLATFORMS = ('macos-arm64', 'linux-x86_64', 'linux-aarch64', 'windows-x86_64')
ENVIRONMENT = 'python-release-approval'


def unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON member')
        result[key] = value
    return result


def read_json(text: str):
    def reject_constant(value):
        raise ValueError('nonstandard JSON constant')
    return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)


def api(endpoint: str, *, paginate: bool = False, body: dict | None = None):
    argv = [executable('gh'), 'api', endpoint]
    if paginate:
        argv += ['--paginate', '--slurp']
    if body is not None:
        argv += ['--method', 'POST', '--input', '-']
    try:
        result = subprocess.run(argv, input=json.dumps(body) if body is not None else None,
                                capture_output=True, text=True, timeout=60, check=False)
        if result.returncode:
            raise ValueError('GitHub request failed')
        return read_json(result.stdout)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        message = ('approval POST failed or response unconfirmed; inspect the run before retrying'
                   if body is not None else 'GitHub read failed; check access and retry explicitly')
        raise ValueError(message) from exc


def pending_environment(repo: str, run_id: str) -> dict:
    metadata = api(f'repos/{repo}/actions/runs/{run_id}')
    if not isinstance(metadata, dict) or (
        str(metadata.get('id')), metadata.get('path'), metadata.get('head_branch'),
        metadata.get('event'),
    ) != (run_id, WORKFLOW, 'main', 'workflow_dispatch'):
        raise ValueError('requires a main workflow_dispatch run of python-release.yml')
    pending = api(f'repos/{repo}/actions/runs/{run_id}/pending_deployments')
    if not isinstance(pending, list):
        raise TypeError('invalid pending deployments response')
    matches = [item for item in pending if isinstance(item, dict)
               and isinstance(item.get('environment'), dict)
               and item['environment'].get('name') == ENVIRONMENT]
    if len(matches) != 1:
        raise ValueError('run must be waiting on exactly one python-release-approval deployment')
    if matches[0].get('current_user_can_approve') is not True:
        raise ValueError('current user cannot approve; reviewer eligibility or self-review policy blocks approval')
    identifier = matches[0]['environment'].get('id')
    if type(identifier) is not int or identifier < 1:
        raise ValueError('invalid approval environment id')
    attempt, status = metadata.get('run_attempt'), metadata.get('status')
    if type(attempt) is not int or attempt < 1 or status not in (
        'queued', 'in_progress', 'waiting', 'pending', 'requested', 'completed',
    ):
        raise ValueError('invalid run attempt or status')
    return {'run_attempt': str(attempt), 'status': status, 'environment_id': identifier}


def verified_candidate(run_id: str) -> tuple[dict, str]:
    try:
        with tempfile.TemporaryDirectory(prefix='acq-release-approve-') as tmp:
            dist = Path(tmp) / 'dist'
            candidate = retrieve(run_id, dist)
            return candidate, digest(dist / MANIFEST)
    except (ValueError, OSError, KeyError, TypeError, RecursionError,
            subprocess.SubprocessError) as exc:
        raise ValueError('candidate retrieval or manifest verification failed; no approval authorized') from exc


def is_writer(repo: str, login: str, cache: dict) -> bool:
    if login not in cache:
        try:
            permission = api(f'repos/{repo}/collaborators/{login}/permission')
            cache[login] = isinstance(permission, dict) and permission.get('permission') in (
                'write', 'maintain', 'admin')
        except ValueError:
            cache[login] = False
    return cache[login]


def timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
        r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})', value,
    ):
        raise ValueError('invalid report or comment timestamp')
    return datetime.fromisoformat(value)


def report_body(body: str) -> dict:
    if not isinstance(body, str):
        raise TypeError('missing report body')
    openings = re.findall(r'^```json[^\n]*$', body, re.MULTILINE)
    blocks = re.findall(r'^```json[ \t]*\n(.*?)\n```[ \t]*$', body, re.MULTILINE | re.DOTALL)
    if len(openings) != 1 or len(blocks) != 1:
        raise ValueError('requires exactly one fenced JSON report')
    try:
        report = read_json(blocks[0])
    except (ValueError, RecursionError) as exc:
        raise ValueError('malformed or duplicate JSON report') from exc
    if not isinstance(report, dict) or report.get('kind') != 'external-host-observation' or (
        type(report.get('schema')) is not int or report['schema'] != 1
    ):
        raise ValueError('not a schema 1 external-host-observation')
    return report


def qualifying_report(comment: dict, repo: str, candidate: dict, manifest_hash: str,
                      cache: dict) -> dict:
    user = comment.get('user')
    login = user.get('login') if isinstance(user, dict) else None
    if not isinstance(login, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', login):
        raise ValueError('invalid reporter login')
    if not is_writer(repo, login, cache):
        raise ValueError('author is not a repository writer (or permission lookup failed)')
    report = report_body(comment.get('body'))
    identity = report.get('candidate')
    if not isinstance(identity, dict) or identity.get('run_id') != candidate['run_id']:
        raise ValueError('report belongs to a different run')
    if report.get('manifest_sha256') != manifest_hash:
        raise ValueError('report manifest hash does not match verified candidate')
    if report.get('outcome') not in ('PASS', 'FAIL', 'BLOCKED'):
        raise ValueError('invalid report outcome')
    if report.get('platform') not in REQUIRED_PLATFORMS:
        raise ValueError('report is not for a required platform')
    recorded = timestamp(report.get('recorded_at')).isoformat()
    created = timestamp(comment.get('created_at'))
    identifier = comment.get('id')
    if type(identifier) is not int or identifier < 1:
        raise ValueError('invalid comment id')
    return {'platform': report['platform'], 'status': report['outcome'], 'reporter': login,
            'recorded': recorded, 'newest': (created, identifier), 'id': identifier}


def reports(repo: str, issue: str, candidate: dict, manifest_hash: str) -> dict:
    pages = api(f'repos/{repo}/issues/{issue}/comments', paginate=True)
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError('invalid paginated issue comments response')
    selected, cache = {}, {}
    for page in pages:
        for index, comment in enumerate(page, 1):
            try:
                if not isinstance(comment, dict):
                    raise TypeError('invalid comment envelope')
                report = qualifying_report(comment, repo, candidate, manifest_hash, cache)
            except (ValueError, TypeError) as exc:
                identifier = comment.get('id') if isinstance(comment, dict) else None
                label = str(identifier) if type(identifier) is int and identifier > 0 else f'entry {index}'
                print(f'Ignored comment {label}: {exc}')
                continue
            previous = selected.get(report['platform'])
            if previous is None or report['newest'] > previous['newest']:
                selected[report['platform']] = report
    return selected


def platform_table(repo: str, issue: str, selected: dict) -> str:
    lines = ['| Platform | Status | Reporter | Recorded time | Report comment |',
             '| --- | --- | --- | --- | --- |']
    for platform in REQUIRED_PLATFORMS:
        report = selected.get(platform)
        if report is None:
            lines.append(f'| {platform} | MISSING | — | — | — |')
        else:
            url = f"https://github.com/{repo}/issues/{issue}#issuecomment-{report['id']}"
            lines.append(f"| {platform} | {report['status']} | {report['reporter']} | "
                         f"{report['recorded']} | {url} |")
    return '\n'.join(lines)


def may_proceed(selected: dict) -> tuple[bool, bool, str]:
    """Decide whether publication is forbidden or needs an unverified-host reason."""
    statuses = [(platform, selected.get(platform, {}).get('status', 'MISSING'))
                for platform in REQUIRED_PLATFORMS]
    failed = [platform for platform, status in statuses if status == 'FAIL']
    if failed:
        return False, False, 'FAIL is never overridable: ' + ', '.join(failed)
    unverified = [f'{platform}: {status}' for platform, status in statuses if status != 'PASS']
    return True, bool(unverified), 'Unverified platforms: ' + ', '.join(unverified) if unverified else ''


def unverified_reason() -> str:
    try:
        answer = input('Reason to publish with unverified platforms (empty refuses): ')
    except EOFError:
        return ''
    if any(unicodedata.category(char) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') for char in answer):
        raise ValueError('reason must be one line without control characters')
    answer = answer.strip()
    if len(answer) > 300:
        raise ValueError('reason must not exceed 300 characters')
    return answer


def reason_comment(reason: str, unverified: str) -> str:
    if not reason:
        return ''
    # A fenced plain-text quote cannot create Markdown links; remove fence,
    # mention and HTML delimiters before embedding the human's reason.
    safe = reason.translate(str.maketrans('', '', '`@<>'))
    return f'\n\n{unverified}\nReason (neutralized):\n```text\n{safe}\n```'


def approval_comment(candidate: dict, manifest_hash: str, table: str,
                     reason: str = '', unverified: str = '') -> str:
    return (f"Publish {candidate['version']}\nSource SHA: {candidate['source_sha']}\n"
            f"Run attempt: {candidate['run_attempt']}\nManifest SHA-256: {manifest_hash}\n\n{table}\n\n"
            'This approval is the attestation of the human at the keyboard.'
            + reason_comment(reason, unverified))


def approval_snapshot(args) -> tuple[dict, dict]:
    snapshot = pending_environment(args.repo, args.run)
    candidate, manifest_hash = verified_candidate(args.run)
    if candidate['run_attempt'] != snapshot['run_attempt']:
        raise ValueError('run_attempt changed during candidate retrieval; restart the tool with fresh confirmation')
    selected = reports(args.repo, args.issue, candidate, manifest_hash)
    snapshot.update(manifest_sha256=manifest_hash, version=candidate['version'],
                    source_sha=candidate['source_sha'],
                    table=platform_table(args.repo, args.issue, selected))
    return snapshot, selected


def require_unchanged(before: dict, after: dict) -> None:
    changed = [key for key in after if before[key] != after[key]]
    if changed:
        raise ValueError('approval snapshot changed: ' + ', '.join(changed)
                         + '; restart the tool with fresh typed confirmation; nothing written')


def recheck(args, snapshot: dict) -> None:
    try:
        current = pending_environment(args.repo, args.run)
    except (ValueError, TypeError) as exc:
        raise ValueError(f'pending deployment or run changed: {exc}; restart the tool with fresh typed confirmation') from exc
    require_unchanged(snapshot, current)
    candidate, manifest_hash = verified_candidate(args.run)
    require_unchanged(snapshot, {'run_attempt': candidate['run_attempt'],
                               'manifest_sha256': manifest_hash, 'version': candidate['version'],
                               'source_sha': candidate['source_sha']})
    selected = reports(args.repo, args.issue, candidate, manifest_hash)
    require_unchanged(snapshot, {'table': platform_table(args.repo, args.issue, selected)})


def approve(args) -> int:
    if args.repo != REPOSITORY:
        raise ValueError(f'--repo must equal the official repository {REPOSITORY}')
    if not all(re.fullmatch(r'[1-9][0-9]*', value) for value in (args.run, args.issue)):
        raise ValueError('positive numeric run and issue IDs required')
    if not sys.stdin.isatty():
        raise ValueError('approval requires an interactive TTY')
    snapshot, selected = approval_snapshot(args)
    print(f"Run attempt: {snapshot['run_attempt']}; status: {snapshot['status']}; "
          f"pending environment id: {snapshot['environment_id']}; version: {snapshot['version']}; "
          f"source SHA: {snapshot['source_sha']}; manifest SHA-256: {snapshot['manifest_sha256']}\n{snapshot['table']}")
    allowed, reason_needed, text = may_proceed(selected)
    if not allowed:
        raise ValueError(text)
    reason = ''
    if reason_needed:
        print(text)
        reason = unverified_reason()
        if not reason:
            print('Approval refused by default; no reason supplied, nothing written.')
            return 0
    phrase = f"publish {snapshot['version']}"
    try:
        confirmed = input(f'Type {phrase} to approve publication: ') == phrase
    except EOFError:
        confirmed = False
    if not confirmed:
        print('Approval declined; nothing written.')
        return 0
    recheck(args, snapshot)
    response = api(f'repos/{args.repo}/actions/runs/{args.run}/pending_deployments', body={
        'environment_ids': [snapshot['environment_id']], 'state': 'approved',
        'comment': approval_comment(snapshot, snapshot['manifest_sha256'], snapshot['table'], reason, text),
    })
    # Only response shape is printed: GitHub payloads may contain arbitrary text.
    summary = f'{len(response)} deployment records' if isinstance(response, list) else 'JSON response received'
    print(f'Approval POST response: {summary}.')
    print(f'Run: https://github.com/{args.repo}/actions/runs/{args.run}')
    print(f'Watch: gh run watch {args.run} --repo {args.repo}; no polling started.')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True)
    parser.add_argument('--issue', required=True)
    parser.add_argument('--repo', default=REPOSITORY)
    args = parser.parse_args(argv)
    try:
        return approve(args)
    except ValueError as exc:
        print(f'Approval BLOCKED: {exc}', file=sys.stderr)
        return 2
    except (OSError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        print('Approval BLOCKED: unreadable input or unavailable tooling; inspect before retrying.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
