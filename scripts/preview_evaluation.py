"""Same-run evaluation handoff; publication checks integrity, never qualification.

The digest is not a signature: trust comes from the successful read-only job's
output and immutable Actions artifact in this trusted workflow (ADR-0075).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from .preview_publisher import MANIFEST, approval_pins, digest, identity

REPOSITORY = 'GSA-TTS/agentic-coding-quickstart'
WORKFLOW = '.github/workflows/python-preview.yml'


def canonical_digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def binding(args) -> dict:
    identity(args.version, args.source_sha, False)
    env = os.environ
    for name in ('GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT'):
        if not re.fullmatch(r'[1-9][0-9]*', env.get(name, '')):
            raise ValueError('evaluation requires explicit current run identity')
    if not re.fullmatch(r'[1-9][0-9]*', args.frozen_run):
        raise ValueError('evaluation requires explicit frozen run identity')
    if (env.get('GITHUB_REPOSITORY'), env.get('GITHUB_REF')) != (REPOSITORY, 'refs/heads/main'):
        raise ValueError('evaluation requires trusted repository and main dispatch')
    if not re.fullmatch(r'[0-9a-f]{40}', env.get('GITHUB_SHA', '')):
        raise ValueError('evaluation requires workflow revision')
    manifest = digest(args.dist / MANIFEST)
    if manifest != args.manifest_sha256:
        raise ValueError('evaluation manifest digest mismatch')
    pins = approval_pins(args.version)
    if digest(args.evidence) != pins['evidence_sha256']:
        raise ValueError('evaluation evidence differs from the independently pinned digest')
    candidate = json.loads((args.dist / MANIFEST).read_text())
    return {'schema': 1, 'source_sha': args.source_sha, 'version': args.version,
            **pins, 'builder_revision': candidate['builder_revision'],
            'manifest_sha256': manifest, 'routes_sha256': digest(args.routes / 'route-manifest.json'),
            'evidence_sha256': digest(args.evidence), 'ledger_sha256': digest(args.ledger),
            'signing_policy_sha256': hashlib.sha256(args.signing_policy.encode()).hexdigest(),
            'frozen_run_id': args.frozen_run, 'repository': REPOSITORY,
            'evaluator_run_id': env['GITHUB_RUN_ID'], 'evaluator_run_attempt': env['GITHUB_RUN_ATTEMPT'],
            'evaluator_sha': env['GITHUB_SHA']}


def write_result(args) -> None:
    data = binding(args)
    data['content_sha256'] = canonical_digest(data)
    args.result.parent.mkdir(parents=True, exist_ok=True)
    with args.result.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(data, sort_keys=True, indent=2) + '\n')


def integrity(root: Path, seal: dict, seal_name: str) -> None:
    files = {}
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError('evaluation assets must not contain symlinks')
        if path.is_file():
            files[path.relative_to(root).as_posix()] = path
    if set(files) != set(seal['assets']) | {seal_name}:
        raise ValueError('evaluation asset enumeration mismatch')
    for name, expected in seal['assets'].items():
        if digest(files[name]) != expected:
            raise ValueError('evaluation asset digest mismatch')


def actions_binding(args, data: dict) -> None:
    for path in (args.run_metadata, args.jobs_metadata, args.artifact_metadata):
        digest(path)
    run = json.loads(args.run_metadata.read_text())
    if (str(run['id']), str(run['run_attempt']), run['head_sha'], run['path'],
        run['event'], run['head_branch'], run['repository']['full_name']) != (
        data['evaluator_run_id'], data['evaluator_run_attempt'], data['evaluator_sha'],
        WORKFLOW, 'workflow_dispatch', 'main', REPOSITORY,
    ):
        raise ValueError('evaluation Actions run identity mismatch')
    jobs = json.loads(args.jobs_metadata.read_text())['jobs']
    evaluators = [job for job in jobs if job['name'] == 'evaluate']
    if len(evaluators) != 1 or any(
        (str(job['run_id']), str(job['run_attempt']), job['head_sha'], job['conclusion']) != (
            data['evaluator_run_id'], data['evaluator_run_attempt'], data['evaluator_sha'], 'success',
        ) for job in evaluators
    ):
        raise ValueError('evaluation Actions job did not succeed in this attempt')
    artifact = json.loads(args.artifact_metadata.read_text())
    origin = artifact['workflow_run']
    name = f'preview-evaluation-{data["evaluator_run_id"]}-{data["evaluator_run_attempt"]}'
    if (str(artifact['id']), artifact['name'], artifact['expired'], str(origin['id']),
        origin['head_sha'], origin['head_branch']) != (
        args.artifact_id, name, False, data['evaluator_run_id'], data['evaluator_sha'], 'main',
    ):
        raise ValueError('evaluation Actions artifact identity mismatch')


def verify_result(args) -> dict:
    if not re.fullmatch(r'[0-9a-f]{64}', args.result_sha256) or digest(args.result) != args.result_sha256:
        raise ValueError('evaluation result digest mismatch')
    data = json.loads(args.result.read_text())
    expected = binding(args)
    expected['content_sha256'] = canonical_digest(expected)
    if data != expected:
        raise ValueError('evaluation result identity/content mismatch')
    actions_binding(args, data)
    manifest = json.loads((args.dist / MANIFEST).read_text())
    if (manifest['schema'], manifest['fixture'], manifest['source_sha'], manifest['version']) != (
        1, False, args.source_sha, args.version,
    ):
        raise ValueError('evaluation frozen identity mismatch')
    seal = json.loads((args.routes / 'route-manifest.json').read_text())
    if seal['preview_manifest_sha256'] != data['manifest_sha256']:
        raise ValueError('evaluation routes manifest binding mismatch')
    from .preview_packaging import PACKAGE, tarball_name
    if manifest.get('npm') != {'name': PACKAGE, 'version': args.version,
                               'tarball': tarball_name(args.version)}:
        raise ValueError('evaluation frozen npm identity mismatch')
    if seal.get('npm') != {
        **manifest['npm'], 'sha256': manifest['assets'][manifest['npm']['tarball']],
    }:
        raise ValueError('evaluation npm route binding mismatch')
    integrity(args.dist, manifest, MANIFEST)
    integrity(args.routes, seal, 'route-manifest.json')
    return data


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('dist', type=Path)
    for name in ('routes', 'evidence', 'ledger', 'result'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    for name in ('version', 'source-sha', 'manifest-sha256', 'frozen-run', 'signing-policy'):
        parser.add_argument(f'--{name}', required=True)
    parser.add_argument('--result-sha256', default='')
    parser.add_argument('--artifact-id', default='')
    for name in ('run-metadata', 'jobs-metadata', 'artifact-metadata'):
        parser.add_argument(f'--{name}', type=Path, default=Path(name + '.json'))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('write', 'verify'))
    arguments(parser)
    try:
        args = parser.parse_args()
        if args.command == 'write':
            write_result(args)
        else:
            verify_result(args)
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f'preview evaluation refused: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
