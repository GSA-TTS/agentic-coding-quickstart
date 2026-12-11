"""Freeze/verify manual preview assets; never publishes by default (ADR-0075).

Frozen builders permit only a ledger delta; publication separately permits pinned evidence.
Local reusable workflows execute at dispatch, not their checkout ref.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .preview_packaging import freeze_tarball, tarball_name
from .preview_provenance import (
    approval_tuple,
    ledger_delta,
    manifest_binding,
    publication_dispatch,
)
from .preview_routes import generate
from .preview_tools import executable

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'preview-manifest.json'


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'expected a regular asset: {path.name}')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(version: str, source: str, fixture: bool) -> None:
    pattern = r'5\.0\.0-rc\.0' if fixture else r'5\.0\.0-rc\.[1-9][0-9]*'
    if not re.fullmatch(pattern, version) or not re.fullmatch(r'[0-9a-f]{40}', source):
        raise ValueError('invalid explicit preview version or full source SHA')


def git_bytes(*args: str) -> bytes:
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    command = [executable('git'), '--no-replace-objects']
    graft = subprocess.check_output([*command, 'rev-parse', '--git-path', 'info/grafts'],
                                   cwd=ROOT, env=env, text=True, timeout=60).strip()
    if (ROOT / graft).exists():
        raise ValueError('legacy Git graft metadata forbids builder provenance verification')
    env['GIT_GRAFT_FILE'] = os.devnull
    return subprocess.check_output([executable('git'), '--no-replace-objects', *args],
                                   cwd=ROOT, env=env, timeout=60)


def git(*args: str) -> str:
    return git_bytes(*args).decode('utf-8').rstrip('\n')


def approval_pins(version: str) -> dict:
    return approval_tuple(version, os.environ.get('PREVIEW_APPROVAL_COMMIT', ''),
                          os.environ.get('PREVIEW_APPROVAL_PATH', ''),
                          os.environ.get('PREVIEW_AUTHORIZED_EVIDENCE_SHA256', ''),
                          os.environ.get('PREVIEW_LEDGER_COMMIT', ''))


def source_guard(source: str, ref: str, version: str = '') -> bytes | None:
    identity('5.0.0-rc.1', source, False)
    builder = os.environ.get('GITHUB_SHA', '')
    raw = None
    if version:
        raw = publication_dispatch(source, builder, approval_pins(version), git, git_bytes)
    else:
        ledger_delta(source, builder, git)
    if ref != 'refs/heads/main' or git('rev-parse', 'HEAD') != source:
        raise ValueError('publisher requires the exact source checkout dispatched from main')
    try:
        git('merge-base', '--is-ancestor', builder, 'origin/main')
    except subprocess.CalledProcessError as exc:
        raise ValueError('builder/source is not an accepted origin/main ancestor') from exc
    return raw


def asset_names() -> set[str]:
    spec = json.loads((ROOT / 'installer/assets.json').read_text())
    return {'install.sh', 'install.ps1', spec['provenance'],
            *(p['archive'] for p in spec['platforms'].values()), *spec['wheelhouses'], *spec['recovery']}


def revisions() -> dict:
    paths = ('py-acq/src/acq_py/backends.py', 'py-acq/src/acq_py/kitspec.py',
             'qualification/matrix.py', 'py-acq/src/acq_py/kits.py',
             '.github/workflows/build-assets.yml')
    tree = ast.parse((ROOT / 'py-acq/src/acq_py/kits.py').read_text())
    patterns = next(ast.literal_eval(node.value) for node in tree.body
                    if isinstance(node, ast.Assign) and any(
                        isinstance(target, ast.Name) and target.id == 'CONTROL_PLANE_REF'
                        for target in node.targets))
    return {'harness_revision': git('rev-parse', 'HEAD'),
            'patterns_revision': patterns,
            'pin_files_sha256': {path: digest(ROOT / path) for path in paths}}


def freeze(dist: Path, version: str, source: str, fixture: bool) -> None:
    identity(version, source, fixture)
    builder = os.environ.get('GITHUB_SHA', '')
    delta = ledger_delta(source, builder, git)
    if git('rev-parse', 'HEAD') != source:
        raise ValueError('builder requires the exact source checkout at freeze')
    names = asset_names()
    if {p.name for p in dist.iterdir()} != names | {'SHA256SUMS'}:
        raise ValueError('dist must contain exactly the complete enumerated asset set and SHA256SUMS')
    provenance = json.loads((dist / 'provenance.json').read_text())
    if provenance['acq'] != {'acq_version': version, 'source_revision': source}:
        raise ValueError('provenance version/source mismatch')
    assets = {name: digest(dist / name) for name in sorted(names | {'SHA256SUMS'})}
    expected_sums = ''.join(f'{assets[name]}  {name}\n' for name in sorted(names))
    actual = (dist / 'SHA256SUMS').read_text().splitlines()
    if sorted(actual) != sorted(expected_sums.splitlines()):
        raise ValueError('SHA256SUMS mismatch or incomplete enumeration')
    manifest = {'schema': 1, 'fixture': fixture, 'version': version, 'source_sha': source,
                'builder_revision': builder, 'ledger_only_delta': delta,
                'assets': assets, 'runtimes': provenance['runtimes'], **revisions()}
    name = freeze_tarball(dist, manifest)
    manifest['assets'][name] = digest(dist / name)
    manifest['npm'] = {'name': '@gsa-tts/agentic-coding-quickstart', 'version': version,
                       'tarball': name}
    with (dist / MANIFEST).open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, indent=2, sort_keys=True)
        stream.write('\n')


def verify(dist: Path, version: str, source: str, fixture: bool, expected: str = '') -> dict:
    identity(version, source, fixture)
    manifest_path = dist / MANIFEST
    if expected and digest(manifest_path) != expected:
        raise ValueError('frozen manifest digest mismatch')
    digest(manifest_path)
    data = json.loads(manifest_path.read_text())
    if (data.get('schema'), data.get('fixture'), data.get('version'), data.get('source_sha')) != (
        1, fixture, version, source,
    ):
        raise ValueError('frozen manifest identity mismatch')
    manifest_binding(data, source, git)
    expected_names = asset_names() | {'SHA256SUMS', tarball_name(version)}
    if data.get('npm') != {'name': '@gsa-tts/agentic-coding-quickstart', 'version': version,
                           'tarball': tarball_name(version)}:
        raise ValueError('frozen npm identity mismatch')
    if set(data['assets']) != expected_names or {p.name for p in dist.iterdir()} != expected_names | {MANIFEST}:
        raise ValueError('frozen assets are incomplete or contain unexpected files')
    for name, sha in data['assets'].items():
        if digest(dist / name) != sha:
            raise ValueError(f'frozen asset hash mismatch: {name}')
    return data


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest='command', required=True)
    guard = sub.add_parser('source-guard')
    guard.add_argument('--source-sha', required=True)
    guard.add_argument('--ref', required=True)
    guard.add_argument('--version', default='')
    retrieve = sub.add_parser('retrieve-evidence')
    retrieve.add_argument('--source-sha', required=True)
    retrieve.add_argument('--version', required=True)
    retrieve.add_argument('--output', type=Path, required=True)
    publish = sub.add_parser('publish-gate')
    publish.add_argument('dist', type=Path)
    publish.add_argument('--version', required=True)
    publish.add_argument('--source-sha', required=True)
    publish.add_argument('--confirmation', required=True)
    publish.add_argument('--manifest-sha256', required=True)
    publish.add_argument('--routes', type=Path, default=Path('routes'))
    publish.add_argument('--evidence', type=Path, default=Path('preview-evidence.json'))
    publish.add_argument('--ledger', type=Path, default=Path('current-ledger.json'))
    for name in ('freeze', 'verify', 'routes'):
        command = sub.add_parser(name)
        command.add_argument('dist', type=Path)
        if name == 'routes':
            command.add_argument('output', type=Path)
        command.add_argument('--version', required=True)
        command.add_argument('--source-sha', required=True)
        command.add_argument('--fixture', action='store_true')
        command.add_argument('--no-publish', action='store_true', default=True)
        command.add_argument('--manifest-sha256', default='')
    return result


def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == 'source-guard':
            source_guard(args.source_sha, args.ref, args.version)
        elif args.command == 'retrieve-evidence':
            raw = source_guard(args.source_sha, os.environ.get('GITHUB_REF', ''), args.version)
            with args.output.open('xb') as stream:
                stream.write(raw)
        elif args.command == 'publish-gate':
            from .preview_publish_gate import authorize
            authorize(args)
        elif args.command == 'freeze':
            freeze(args.dist, args.version, args.source_sha, args.fixture)
        elif args.command == 'routes':
            manifest = verify(args.dist, args.version, args.source_sha, args.fixture)
            generate(args.dist, args.output, manifest)
        else:
            verify(args.dist, args.version, args.source_sha, args.fixture, args.manifest_sha256)
        print('verified; no publication performed')
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f'preview publisher: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
