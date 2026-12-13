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


def retain_previous_install(root: Path, private_root: Path) -> Path | None:
    """Reconcile only this test's backup without discarding retained user files."""
    if private_root.is_symlink() or private_root.is_junction() or not private_root.is_dir() or root.parent != private_root:
        raise ValueError('acceptance installation must be directly inside the active private root')
    if root.is_symlink() or root.is_junction() or root.parent.resolve() != private_root.resolve():
        raise ValueError('acceptance installation crosses a private-root boundary')
    backup = root.with_name(root.name + '.acq-python-preview-previous')
    if not backup.exists() and not backup.is_symlink() and not backup.is_junction():
        return None
    if backup.is_symlink() or backup.is_junction() or not backup.is_dir():
        raise ValueError('acceptance backup must be a real directory')
    # The acceptance root is in this run's private TemporaryDirectory. Preserve
    # the entire backup by rename; do not traverse or recursively delete it.
    container = Path(tempfile.mkdtemp(prefix='retained-install-', dir=root.parent))
    retained = container / 'previous'
    backup.rename(retained)
    return retained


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
        prior_sentinel = root / 'acceptance-prior-unrelated.txt'
        prior_sentinel.write_text('preserve previous installation data\n')
        install(dist.resolve(), root, candidate)
        retained = retain_previous_install(root, Path(tmp).resolve())
        if platform.system() == 'Windows' and retained is None:
            raise ValueError('Windows reinstall did not retain the expected previous installation')
        if retained is not None and (retained / prior_sentinel.name).read_text() != 'preserve previous installation data\n':
            raise ValueError('retained previous installation lost unrelated data')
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
