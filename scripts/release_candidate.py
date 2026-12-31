"""Same-run Python release identity and package integrity (ADR-0081)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from .release_tools import executable

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'GSA-TTS/agentic-coding-quickstart'
WORKFLOW = '.github/workflows/python-release.yml'
MANIFEST = 'release-candidate.json'


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'expected a regular file: {path.name}')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(version: str, source: str) -> None:
    if not re.fullmatch(r'5\.0\.0-rc\.[1-9][0-9]*', version):
        raise ValueError('initial pipeline requires an explicit 5.0.0-rc.N preview (N > 0)')
    if not re.fullmatch(r'[0-9a-f]{40}', source):
        raise ValueError('full lowercase source SHA required')


def classify(source: str, workflow_ref: str, ancestor: bool) -> str:
    """Both reviewed workflow origin and source acceptance are required to publish."""
    return 'release' if workflow_ref == 'refs/heads/main' and ancestor else 'test'


def resolve_source(requested: str) -> str:
    """Resolve an omitted source once; never normalize an explicit identity."""
    source = requested
    if not source:
        source = subprocess.check_output(
            [executable('git'), '--no-replace-objects', 'rev-parse', 'origin/main'],
            text=True, timeout=60).rstrip('\n')
    if not re.fullmatch(r'[0-9a-f]{40}', source):
        raise ValueError('full lowercase source SHA required')
    return source


def guard(source: str, version: str) -> str:
    identity(version, source)
    if os.environ.get('GITHUB_REPOSITORY') != REPOSITORY:
        raise ValueError('workflow must execute in the official repository')
    subprocess.run([executable('git'), '--no-replace-objects', 'cat-file', '-e',
                    f'{source}^{{commit}}'], check=True, timeout=60)
    result = subprocess.run([executable('git'), '--no-replace-objects', 'merge-base',
                            '--is-ancestor', source, 'origin/main'], timeout=60)
    if result.returncode not in (0, 1):
        raise ValueError('cannot determine source ancestry')
    mode = classify(source, os.environ.get('GITHUB_REF', ''), result.returncode == 0)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
            stream.write(f'Source: {source}\nVersion: {version}\nMode: {mode}\n')
    print(f'Mode: {mode}; branch workflows never publish.', flush=True)
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as stream:
            stream.write(f'mode={mode}\n')
    return mode


def asset_names() -> set[str]:
    spec = json.loads((ROOT / 'installer/assets.json').read_text())
    return {'install.sh', 'install.ps1', spec['provenance'], *spec['recovery'],
            *spec['wheelhouses'], *(p['archive'] for p in spec['platforms'].values()),
            'SHA256SUMS'}


def seal(dist: Path, version: str, source: str, run: str, attempt: str) -> dict:
    identity(version, source)
    if not all(re.fullmatch(r'[1-9][0-9]*', value) for value in (run, attempt)):
        raise ValueError('run and attempt identity required')
    if {p.name for p in dist.iterdir()} != asset_names():
        raise ValueError('candidate must contain exactly the enumerated assets')
    provenance = json.loads((dist / 'provenance.json').read_text())
    if provenance['acq'] != {'acq_version': version, 'source_revision': source}:
        raise ValueError('package provenance does not match selected source/version')
    assets = {name: digest(dist / name) for name in sorted(asset_names())}
    expected = {f'{sha}  {name}' for name, sha in assets.items() if name != 'SHA256SUMS'}
    actual = (dist / 'SHA256SUMS').read_text().splitlines()
    if len(actual) != len(expected) or set(actual) != expected:
        raise ValueError('checksums do not enumerate exact candidate bytes')
    data = {'schema': 1, 'repository': REPOSITORY, 'workflow': WORKFLOW,
            'source_sha': source, 'version': version, 'run_id': run,
            'run_attempt': attempt, 'assets': assets}
    with (dist / MANIFEST).open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(data, indent=2, sort_keys=True) + '\n')
    return data


def verify(dist: Path, expected: str = '') -> dict:
    manifest = dist / MANIFEST
    if expected and digest(manifest) != expected:
        raise ValueError('candidate manifest differs from Stage A output')
    digest(manifest)
    data = json.loads(manifest.read_text())
    if set(data) != {'schema', 'repository', 'workflow', 'source_sha', 'version',
                     'run_id', 'run_attempt', 'assets'}:
        raise ValueError('unexpected candidate manifest fields')
    identity(data['version'], data['source_sha'])
    if (data['schema'], data['repository'], data['workflow']) != (1, REPOSITORY, WORKFLOW):
        raise ValueError('candidate origin mismatch')
    if not all(re.fullmatch(r'[1-9][0-9]*', data[k]) for k in ('run_id', 'run_attempt')):
        raise ValueError('invalid candidate run identity')
    if set(data['assets']) != asset_names():
        raise ValueError('candidate asset set mismatch')
    if {p.name for p in dist.iterdir()} != asset_names() | {MANIFEST}:
        raise ValueError('unexpected or missing candidate file')
    for name, sha in data['assets'].items():
        if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha):
            raise ValueError('invalid candidate asset digest')
        if digest(dist / name) != sha:
            raise ValueError(f'candidate hash mismatch: {name}')
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['resolve-source', 'guard', 'seal', 'verify'])
    parser.add_argument('--dist', type=Path, default=Path('dist'))
    parser.add_argument('--version', default='')
    parser.add_argument('--source', default='')
    parser.add_argument('--manifest-sha256', default='')
    args = parser.parse_args()
    try:
        if args.command == 'resolve-source':
            source = resolve_source(args.source)
            with open(os.environ['GITHUB_OUTPUT'], 'a') as stream:
                stream.write(f'source={source}\n')
        elif args.command == 'guard':
            guard(args.source, args.version)
        elif args.command == 'seal':
            seal(args.dist, args.version, args.source,
                 os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT'])
        else:
            verify(args.dist, args.manifest_sha256)
        print('Candidate verified; no publication performed.')
        return 0
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print(f'release candidate: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
