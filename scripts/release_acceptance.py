"""Native current-package installation checks; not VMM qualification."""

import argparse
import json
import tempfile
import platform
from pathlib import Path

from .release_candidate import verify
from .release_host import install, native_platform
from .release_progress import run
from .preview_tools import executable


def remove_preview(dist: Path, root: Path, version: str) -> None:
    if platform.system() == 'Windows':
        argv = [executable('pwsh'), '-NoProfile', '-File', str(dist / 'install.ps1'),
                '-Channel', 'python', '-Version', version, '-InstallDir', str(root),
                '-RemovePreview', '-Yes']
        commands = [root / 'bin/acq-python.cmd', root / 'bin/acq-python.ps1']
    else:
        argv = [executable('sh'), str(dist / 'install.sh'), '--channel', 'python',
                '--ref', version, '--install-dir', str(root),
                '--bin-dir', str(root.parent / 'bin'), '--remove-preview', '--yes']
        commands = [root.parent / 'bin/acq-python']
    result = run(argv, label='Remove owned preview commands', timeout=120)
    if result.returncode or any(path.exists() or path.is_symlink() for path in commands):
        raise ValueError('preview command removal failed or left a command installed')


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
        # Removal intentionally preserves unknown and modified files. Verify it
        # cannot consume an unrelated file in the owned installation directory.
        unrelated = root / 'acceptance-unrelated.txt'
        unrelated.write_text('preserve unrelated data\n')
        remove_preview(dist.resolve(), root, candidate['version'])
        if unrelated.read_text() != 'preserve unrelated data\n':
            raise ValueError('preview removal modified unrelated data')
        install(dist.resolve(), root, candidate)
    print(f'PASS current-package install/identity/reinstall/command-removal/preservation on {native}; '
          'not differing-version back-out or backend qualification.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    accept(args.dist, args.manifest_sha256)
