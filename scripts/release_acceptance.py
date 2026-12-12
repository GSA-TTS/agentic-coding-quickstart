"""Native current-package installation checks; not VMM qualification."""

import argparse
import json
import tempfile
from pathlib import Path

from .release_candidate import verify
from .release_host import install, native_platform
from .release_progress import run


def accept(dist: Path, expected: str) -> None:
    candidate = verify(dist, expected)
    native = native_platform()
    with tempfile.TemporaryDirectory(prefix='acq-native-acceptance-') as tmp:
        root = Path(tmp).resolve() / 'installed'
        command = install(dist.resolve(), root, candidate)
        result = run([*command, 'version', '--json'], label='Installed version identity', timeout=60)
        if result.returncode:
            raise ValueError('installed runtime failed')
        data = json.loads(result.stdout)['data']
        if (data['impl'], data['acq_version'], data['source_revision']) != (
            'python', candidate['version'], candidate['source_sha'],
        ):
            raise ValueError('installed identity differs from candidate')
        install(dist.resolve(), root, candidate)
    print(f'PASS current-package install/identity/reinstall on {native}; not backend qualification.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    accept(args.dist, args.manifest_sha256)
