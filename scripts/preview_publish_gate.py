"""Fail-closed authorization for exact frozen bytes, not a qualification oracle."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, datetime

from .preview_publisher import digest, identity, source_guard, verify
from .preview_tools import executable


def authorize(args) -> None:
    identity(args.version, args.source_sha, False)
    raw = source_guard(args.source_sha, os.environ.get('GITHUB_REF', ''), args.version)
    if args.evidence.read_bytes() != raw:
        raise ValueError('evaluation evidence differs from the authorized Git blob')
    if args.confirmation != f'publish {args.version}':
        raise ValueError('explicit version-specific publication confirmation required')
    approved = os.environ.get('PREVIEW_AUTHORIZED_MANIFEST_SHA256', '')
    if not re.fullmatch(r'[0-9a-f]{64}', approved) or args.manifest_sha256 != approved:
        raise ValueError('administrator authorization of exact frozen manifest required')
    candidate = verify(args.dist, args.version, args.source_sha, False, approved)
    # Freeze dispatch and later publication dispatch are separately validated.
    # Never overwrite the native-tested manifest to record ledger publication.
    seal_path = args.routes / 'route-manifest.json'
    seal = json.loads(seal_path.read_text())
    if seal['preview_manifest_sha256'] != approved:
        raise ValueError('route artifacts not bound to frozen preview')
    if seal.get('npm') != {**candidate['npm'],
                           'sha256': candidate['assets'][candidate['npm']['tarball']]}:
        raise ValueError('npm route is not bound to the frozen tarball')
    files = {p.relative_to(args.routes).as_posix(): p for p in args.routes.rglob('*') if p.is_file()}
    if set(files) != set(seal['assets']) | {'route-manifest.json'}:
        raise ValueError('route file enumeration mismatch')
    for name, sha in seal['assets'].items():
        if name not in files or digest(files[name]) != sha:
            raise ValueError('route asset hash mismatch')
    approved_routes = os.environ.get('PREVIEW_AUTHORIZED_ROUTES_SHA256', '')
    if digest(seal_path) != approved_routes:
        raise ValueError('administrator authorization of exact route manifest required')
    evidence_sha = os.environ.get('PREVIEW_AUTHORIZED_EVIDENCE_SHA256', '')
    if not re.fullmatch(r'[0-9a-f]{64}', evidence_sha) or digest(args.evidence) != evidence_sha:
        raise ValueError('administrator-reviewed native evidence digest required')
    evidence = json.loads(args.evidence.read_text())
    if (evidence.get('source_sha'), evidence.get('manifest_sha256'), evidence.get('routes_sha256')) != (
        args.source_sha, approved, approved_routes,
    ):
        raise ValueError('native evidence source/byte identity mismatch')
    validate_routes(evidence)
    policy = os.environ.get('PREVIEW_APPROVED_SIGNING_POLICY', '')
    if policy != 'attestation-only' or evidence.get('signing_policy') != policy:
        raise ValueError('this unsigned builder requires explicit administrator attestation-only policy')
    validate_tier3(evidence, candidate, args.ledger)


def validate_routes(evidence: dict) -> None:
    required = {f'{route}/{platform}' for route, platforms in {
        'installer': ['linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64'],
        'npm': ['linux-x86_64', 'linux-aarch64', 'macos-arm64', 'windows-x86_64'],
        'homebrew': ['linux-x86_64', 'linux-aarch64', 'macos-arm64'],
    }.items() for platform in platforms}
    if set(evidence.get('native_routes', {})) != required:
        raise ValueError('missing required native route/platform observations')
    for observations in evidence['native_routes'].values():
        if observations.get('results') != dict.fromkeys(
            ('install', 'upgrade', 'backout', 'bash_preserved', 'offline', 'package_identity'), 'PASS',
        ):
            raise ValueError('blocked/skipped/missing native observations are not passes')
        validate_observation(observations)


def validate_observation(observation: dict) -> None:
    if not observation.get('native_host') or not re.fullmatch(
        r'[0-9a-f]{64}', observation.get('transcript_sha256', ''),
    ):
        raise ValueError('native host and transcript digest required')
    timestamp = datetime.fromisoformat(observation['recorded_at'])
    if not timestamp.tzinfo:
        raise ValueError('native timestamp must include timezone')
    age = datetime.now(UTC) - timestamp
    if not 0 <= age.total_seconds() <= 90 * 86400:
        raise ValueError('native evidence is stale or future-dated')


def validate_tier3(evidence: dict, candidate: dict, ledger_path) -> None:
    from qualification.gate import evaluate
    from qualification.ledger import latest_entry, load_ledger
    ledger = load_ledger(ledger_path)
    statuses = evaluate(ledger, now=datetime.now(UTC))
    cells = evidence.get('tier3', {})
    if set(cells) != {f'{s.backend}/{s.platform}' for s in statuses}:
        raise ValueError('missing exact Tier-3 cell mapping')
    archives = {'windows-x64': 'acq-windows-x64.zip', 'macos-arm64': 'acq-macos-arm64.tar.gz',
                'linux-x86_64': 'acq-linux-x86_64.tar.gz', 'linux-aarch64': 'acq-linux-aarch64.tar.gz'}
    for status in statuses:
        cell = cells[f'{status.backend}/{status.platform}']
        if status.status == 'waived':
            if cell != {'status': 'waived', 'reason': status.reason}:
                raise ValueError('waiver does not match current approved ledger')
            continue
        if status.status != 'qualified':
            raise ValueError('blocked Tier-3 cells forbid publication')
        entry = latest_entry(ledger, status.backend, status.platform)
        if entry is None:
            raise ValueError('qualified cell has no ledger entry')
        expected = {'status': 'PASS', 'source_sha': candidate['source_sha'],
                    'backend_version': entry.backend_version,
                    'transcript_sha256': entry.transcript_sha256,
                    'patterns_revision': candidate['patterns_revision'],
                    'harness_revision': candidate['harness_revision'],
                    'runtimes': candidate['runtimes']}
        source_archive = subprocess.check_output([executable('git'), 'archive', candidate['source_sha']], timeout=60)
        if cell != expected or entry.rev != candidate['source_sha'] or entry.artifact_sha256 != hashlib.sha256(source_archive).hexdigest():
            raise ValueError('Tier-3 transcript is not bound to the frozen candidate bytes/context')
        validate_candidate_runs(evidence, status, candidate, archives[status.platform])


def validate_candidate_runs(evidence: dict, status, candidate: dict, archive: str) -> None:
    runs = evidence.get('candidate_runs', {}).get(f'{status.backend}/{status.platform}', {})
    if set(runs) != {'sandbox', 'inference', 'substitution'}:
        raise ValueError('installed candidate sandbox/inference/substitution transcripts required')
    from qualification.model import canonical_transcript_bytes
    for operation, record in runs.items():
        doc = record['transcript']
        if hashlib.sha256(canonical_transcript_bytes(doc)).hexdigest() != record['sha256']:
            raise ValueError('candidate transcript hash mismatch')
        if doc.get('outcome') != 'PASS' or len(doc.get('attempts', [])) != 1:
            raise ValueError('blocked/skipped candidate execution is not a pass')
        attempt = doc['attempts'][0]
        env = attempt['environment']
        from qualification.matrix import host_mismatch
        expected_os = 'Windows' if status.platform.startswith('windows-') else (
            'Darwin' if status.platform.startswith('macos-') else 'Linux')
        if env['os'] != expected_os or host_mismatch(status.platform, env['arch'], env['hypervisor']):
            raise ValueError('candidate transcript native host mismatch')
        if (attempt['verdict'], env['rev'], env['artifact_sha256'], env['backend'], env['backend_version']) != (
            'PASS', candidate['source_sha'], candidate['assets'][archive], status.backend,
            evidence['tier3'][f'{status.backend}/{status.platform}']['backend_version'],
        ):
            raise ValueError('installed candidate transcript identity mismatch')
        if doc['preview_binding'] != {
            'manifest_sha256': evidence['manifest_sha256'], 'operation': operation,
            'patterns_revision': candidate['patterns_revision'], 'harness_revision': candidate['harness_revision'],
            'runtimes': candidate['runtimes'],
        }:
            raise ValueError('installed candidate context mismatch')
        validate_observation({'native_host': f'{env["os"]}/{env["arch"]}',
                              'transcript_sha256': record['sha256'], 'recorded_at': attempt['recorded_at']})
