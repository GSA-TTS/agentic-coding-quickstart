"""Publish accepted same-run preview files after environment approval."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import re
import tempfile
from pathlib import Path

from .release_tools import executable
from .release_candidate import MANIFEST, REPOSITORY, digest, verify

IDENTITY = (
    'https://github.com/GSA-TTS/agentic-coding-quickstart/'
    '.github/workflows/python-release.yml@refs/heads/main'
)
ISSUER = 'https://token.actions.githubusercontent.com'


def github_absent(endpoint: str) -> None:
    result = subprocess.run([executable('gh'), 'api', '--include', endpoint], capture_output=True, text=True,
                            check=False, timeout=60)
    if result.returncode == 0:
        raise ValueError('preview tag/release already exists')
    statuses = re.findall(r'^HTTP/\S+ (\d{3})\b', result.stdout, re.MULTILINE)
    if statuses != ['404']:
        raise ValueError('cannot establish absence of preview tag/release')



def verify_signature(checksums: Path, bundle: Path) -> None:
    subprocess.run([executable('cosign'), 'verify-blob', '--bundle', str(bundle),
                    '--certificate-identity', IDENTITY, '--certificate-oidc-issuer', ISSUER,
                    str(checksums)], check=True, timeout=120)


def sign_checksums(dist: Path, bundle: Path) -> None:
    subprocess.run([executable('cosign'), 'sign-blob', '--yes', '--bundle', str(bundle),
                    str(dist / 'SHA256SUMS')], check=True, timeout=120)
    verify_signature(dist / 'SHA256SUMS', bundle)


def create_and_upload(tag: str, candidate: dict, dist: Path, bundle: Path) -> list[str]:
    command = [executable('gh'), 'release']
    subprocess.run([*command, 'create', tag, '--repo', REPOSITORY, '--target',
                    candidate['source_sha'], '--draft', '--prerelease', '--latest=false',
                    '--generate-notes'], check=True, timeout=120)
    files = [str(dist / name) for name in sorted(candidate['assets'])]
    files += [str(dist / MANIFEST), str(bundle)]
    subprocess.run([*command, 'upload', tag, *files, '--repo', REPOSITORY], check=True, timeout=300)
    return command


def downloaded_assets(command: list[str], tag: str, expected: str) -> None:
    with tempfile.TemporaryDirectory(prefix='acq-published-') as tmp:
        directory = Path(tmp)
        subprocess.run([*command, 'download', tag, '--repo', REPOSITORY, '--dir', tmp],
                       check=True, timeout=300)
        bundle = directory / 'SHA256SUMS.sigstore.json'
        if not bundle.is_file():
            raise ValueError('published signature bundle is missing')
        verify_signature(directory / 'SHA256SUMS', bundle)
        bundle.unlink()
        verify(directory, expected)


def undraft(command: list[str], tag: str) -> dict:
    """Un-draft the fully verified release and report its real remote state.

    A client-side failure here can follow a remote success, so the message says
    the release may already be public instead of implying it is still a draft.
    """
    try:
        subprocess.run([*command, 'edit', tag, '--repo', REPOSITORY, '--draft=false',
                        '--prerelease', '--latest=false'], check=True, timeout=120)
        release = json.loads(subprocess.check_output([*command, 'view', tag, '--repo', REPOSITORY,
            '--json', 'isDraft,isPrerelease,url,targetCommitish'], text=True, timeout=60))
        if not (isinstance(release, dict) and isinstance(release.get('isDraft'), bool)
                and isinstance(release.get('isPrerelease'), bool)
                and isinstance(release.get('url'), str)):
            raise ValueError('unexpected release view schema')
        return release
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError('verified release may already be public although confirmation failed '
                         f'({type(exc).__name__}); inspect {tag} remotely before any retry') from None


def publish(dist: Path, expected: str) -> None:
    candidate = verify(dist, expected)
    if (os.environ.get('GITHUB_REPOSITORY'), os.environ.get('GITHUB_REF'),
        os.environ.get('GITHUB_RUN_ID'), os.environ.get('GITHUB_RUN_ATTEMPT')) != (
        REPOSITORY, 'refs/heads/main', candidate['run_id'], candidate['run_attempt'],
    ):
        raise ValueError('publication requires the original main run and attempt')
    tag = f"v{candidate['version']}"
    github_absent(f'repos/{REPOSITORY}/git/ref/tags/{tag}')
    github_absent(f'repos/{REPOSITORY}/releases/tags/{tag}')
    with tempfile.TemporaryDirectory(prefix='acq-signature-') as tmp:
        bundle = Path(tmp) / 'SHA256SUMS.sigstore.json'
        sign_checksums(dist, bundle)
        command = create_and_upload(tag, candidate, dist, bundle)
        downloaded_assets(command, tag, expected)
    release = undraft(command, tag)
    if release['isDraft'] or not release['isPrerelease']:
        raise ValueError('cannot confirm published prerelease; inspect remote state before retry')
    print(f"Published {release['url']} from {candidate['source_sha']}; manifest {digest(dist / MANIFEST)}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    try:
        publish(args.dist, args.manifest_sha256)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit(f'Publication failed: {exc}. Preserve tag/draft; reconcile explicitly before retry.')
