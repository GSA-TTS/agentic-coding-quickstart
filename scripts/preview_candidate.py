"""Record installed frozen-candidate execution separately from source Tier-3."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

from qualification.model import Environment, canonical_transcript_bytes
from qualification.runner import exit_code_for, run_cell, transcript_document

from .preview_publisher import digest, verify


def installed_matches(archive: Path, root: Path) -> None:
    """Compare installed regular payload bytes to the frozen archive before running."""
    entries, links = _read_frozen_payload(archive)
    _check_installed_enumeration(root, entries, links)
    _check_installed_boundaries(root)
    _check_installed_links(root, links)
    _check_installed_bytes(root, entries)


def _read_frozen_payload(archive: Path) -> tuple[list, list]:
    links = []
    if archive.suffix == '.zip':
        with zipfile.ZipFile(archive) as packed:
            entries = [(item.filename, packed.read(item)) for item in packed.infolist()
                       if not item.is_dir()]
    else:
        with tarfile.open(archive) as packed:
            entries = []
            for item in packed.getmembers():
                if item.issym():
                    links.append((item.name, item.linkname))
                if item.isfile():
                    stream = packed.extractfile(item)
                    if stream is None:
                        raise ValueError('unreadable candidate archive member')
                    entries.append((item.name, stream.read()))
    return entries, links


def _check_installed_enumeration(root: Path, entries: list, links: list) -> None:
    allowed = {name for name, _ in entries + links}
    for path in root.rglob('*'):
        relative = path.relative_to(root).as_posix()
        if relative.startswith(('py-acq/src/', 'py-acq/runtime/')) and (
            path.is_symlink() or not path.is_dir()
        ) and relative not in allowed:
            raise ValueError('unexpected installed runtime/source entry')


def _check_installed_boundaries(root: Path) -> None:
    for directory in ('py-acq', 'py-acq/src', 'py-acq/runtime'):
        if (root / directory).is_symlink():
            raise ValueError('installed source/runtime boundary is a symlink')


def _check_installed_links(root: Path, links: list) -> None:
    for name, target in links:
        path = root / name
        if not path.is_symlink() or path.readlink().as_posix() != target or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('installed runtime/source symlink differs from frozen archive')


def _check_installed_bytes(root: Path, entries: list) -> None:
    for name, data in entries:
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or not path.is_file() or path.read_bytes() != data:
            raise ValueError('installed payload differs from the frozen candidate')


def run(args) -> int:
    manifest = verify(args.dist, args.version, args.source_sha, False, args.manifest_sha256)
    native = {'Linux': {'x86_64': 'linux-x86_64', 'aarch64': 'linux-aarch64'},
              'Darwin': {'arm64': 'macos-arm64'}, 'Windows': {'AMD64': 'windows-x86_64'}}
    if native.get(platform.system(), {}).get(platform.machine()) != args.platform:
        raise ValueError('candidate observations must run on the claimed native host')
    archive_name = 'acq-windows-x64.zip' if args.platform == 'windows-x86_64' else f'acq-{args.platform}.tar.gz'
    installed_matches(args.dist / archive_name, args.installed)
    runtime = args.installed / ('py-acq/runtime/python.exe' if platform.system() == 'Windows'
                                else 'py-acq/runtime/bin/python3')
    source = args.installed / 'py-acq/src'
    # POSIX source is not in isolated Python's path; use the same shim as builder.
    shim = ('import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); '
            'sys.argv[0]="acq_py"; runpy.run_module("acq_py",run_name="__main__")')
    command = [str(runtime.resolve()), '-B', '-I', '-c', shim, str(source.resolve())]
    ident = subprocess.check_output([*command, 'version', '--json'], text=True, timeout=30)
    data = json.loads(ident)['data']
    if (data['acq_version'], data['source_revision']) != (args.version, args.source_sha):
        raise ValueError('installed candidate identity mismatch')
    environment = Environment(platform.system(), platform.version(), platform.machine(),
                              args.hypervisor, args.backend, args.backend_version, args.image,
                              args.source_sha, manifest['assets'][archive_name], '<transcript-dir>')
    invocation = args.argv[1:] if args.argv[:1] == ['--'] else args.argv
    if not invocation:
        raise ValueError('explicit installed CLI operation required')
    result = run_cell([*command, *invocation], environment, max_attempts=1, timeout=args.timeout)
    doc = transcript_document(result)
    doc['preview_binding'] = {
        'manifest_sha256': digest(args.dist / 'preview-manifest.json'),
        'patterns_revision': manifest['patterns_revision'], 'harness_revision': manifest['harness_revision'],
        'runtimes': manifest['runtimes'], 'operation': args.operation,
    }
    with args.output.open('xb') as stream:
        stream.write(canonical_transcript_bytes(doc))
    return exit_code_for(result.outcome)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path)
    for name in ('installed', 'output'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    for name in ('version', 'source-sha', 'manifest-sha256', 'platform', 'backend',
                 'backend-version', 'hypervisor', 'image'):
        parser.add_argument(f'--{name}', required=True)
    parser.add_argument('--operation', choices=['sandbox', 'inference', 'substitution'], required=True)
    parser.add_argument('--timeout', type=float, default=600)
    try:
        supplied = sys.argv[1:]
        separator = supplied.index('--') if '--' in supplied else len(supplied)
        args = parser.parse_args(supplied[:separator])
        args.argv = supplied[separator + 1:]
        return run(args)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        print(f'candidate observation blocked: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
