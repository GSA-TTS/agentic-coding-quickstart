"""Publish accepted same-run preview files after environment approval."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import re
from pathlib import Path

from .release_tools import executable
from .release_candidate import MANIFEST, REPOSITORY, digest, verify


def github_absent(endpoint: str) -> None:
    result = subprocess.run([executable('gh'), 'api', '--include', endpoint], capture_output=True, text=True,
                            check=False, timeout=60)
    if result.returncode == 0:
        raise ValueError('preview tag/release already exists')
    statuses = re.findall(r'^HTTP/\S+ (\d{3})\b', result.stdout, re.MULTILINE)
    if statuses != ['404']:
        raise ValueError('cannot establish absence of preview tag/release')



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
    command = [executable('gh'), 'release']
    subprocess.run([*command, 'create', tag, '--repo', REPOSITORY, '--target',
                    candidate['source_sha'], '--draft', '--prerelease', '--latest=false',
                    '--generate-notes'], check=True, timeout=120)
    files = [str(dist / name) for name in sorted(candidate['assets'])]
    files += [str(dist / MANIFEST)]
    subprocess.run([*command, 'upload', tag, *files, '--repo', REPOSITORY], check=True, timeout=300)
    # Verify downloaded Release bytes, not just asset sizes or upload exit status.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='acq-published-') as tmp:
        subprocess.run([*command, 'download', tag, '--repo', REPOSITORY, '--dir', tmp],
                       check=True, timeout=300)
        verify(Path(tmp), expected)
    subprocess.run([*command, 'edit', tag, '--repo', REPOSITORY, '--draft=false',
                    '--prerelease', '--latest=false'], check=True, timeout=120)
    release = json.loads(subprocess.check_output([*command, 'view', tag, '--repo', REPOSITORY,
        '--json', 'isDraft,isPrerelease,url,targetCommitish'], text=True, timeout=60))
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
