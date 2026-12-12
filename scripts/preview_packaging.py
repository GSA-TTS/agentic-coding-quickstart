"""Freeze a conventional npm tarball once; publish only verified Release assets."""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

from .preview_tools import executable

PACKAGE = '@gsa-tts/agentic-coding-quickstart'


def tarball_name(version: str) -> str:
    return f'acq-python-preview-{version}.tgz'


def freeze_tarball(dist: Path, manifest: dict) -> str:
    """Embed the payload manifest, not the outer tarball digest (no hash cycle)."""
    name = tarball_name(manifest['version'])
    package = {'name': PACKAGE, 'version': manifest['version'], 'private': True,
               'description': 'Opt-in Python preview in a separate npm prefix',
               'license': 'CC0-1.0', 'bin': {'acq-python': 'launch.cjs'},
               'scripts': {'postinstall': 'node install.cjs'},
               'os': ['darwin', 'linux', 'win32'], 'cpu': ['x64', 'arm64']}
    files = {'package.json': json.dumps(package).encode(),
             'assets/preview-manifest.json': json.dumps(manifest).encode()}
    scripts = Path(__file__).resolve().parent / 'preview-npm'
    for script in ('launch.cjs', 'install.cjs', 'provenance.cjs'):
        files[script] = (scripts / script).read_bytes()
    for asset in manifest['assets']:
        files[f'assets/{asset}'] = (dist / asset).read_bytes()
    with (dist / name).open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as packed:
        for relative, content in sorted(files.items()):
            item = tarfile.TarInfo(f'package/{relative}')
            item.size = len(content)
            item.mode = 0o755 if relative.endswith('.cjs') else 0o644
            packed.addfile(item, io.BytesIO(content))
    return name


def publish(args) -> None:
    from .preview_collisions import check
    from .preview_evaluation import verify_result
    verify_result(args)  # Integrity and successful read-only handoff; never evaluate.
    check(args.version, os.environ.get('GITHUB_REPOSITORY', ''))
    assets = [str(path) for path in sorted(args.dist.iterdir())]
    assets += [str(args.routes / name) for name in (
        'acq-python.rb', 'route-manifest.json', 'preview-npm-install.cjs')]
    subprocess.run([executable('gh'), 'release', 'create', f'v{args.version}', *assets,
                    '--repo', 'GSA-TTS/agentic-coding-quickstart', '--target', args.source_sha,
                    '--prerelease', '--latest=false', '--title', f'Python preview {args.version}',
                    '--notes', ('Explicit opt-in preview. Install the verified frozen tarball '
                                'with preview-npm-install.cjs into a new separate prefix. Bash is unchanged.')],
                   check=True, timeout=120)


def main() -> int:
    from .preview_evaluation import arguments
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['publish'])
    arguments(parser)
    try:
        publish(parser.parse_args())
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f'preview Release refused: {exc}', file=__import__('sys').stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
