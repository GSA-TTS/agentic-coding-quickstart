"""Build a closed SDK payload from exact reviewed wheels, without imports or network.

The manifest hash must be authenticated separately by the release pipeline.
This preparation tool does not select or activate a production SDK runtime.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath

from acq_py import sdk_context_runtime as runtime

PINS = Path(__file__).with_name('sdk-payload-pins.json')


def wheel_members(path: Path, digest: str) -> dict[str, bytes]:
    """Validate the entire wheel before writing any payload bytes."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > runtime.MAX_TOTAL:
        raise ValueError('wheel must be a bounded regular file')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('wheel hash does not match the reviewed pin')
    result: dict[str, bytes] = {}
    total = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for info in archive.infolist():
            name = info.filename.rstrip('/')
            parts = PurePosixPath(name).parts
            mode = info.external_attr >> 16
            if (not name or '\\' in name or '\x00' in name or not parts
                    or parts[0] not in runtime.ALLOWED_TOP_LEVEL
                    or any(p in ('.', '..') for p in name.split('/'))
                    or name.startswith('/') or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))):
                raise ValueError('wheel contains an unsafe member')
            if info.is_dir():
                continue
            if (name in result or not runtime._relative(name)
                    or info.file_size > runtime.MAX_FILE):
                raise ValueError('wheel contains a duplicate or unsupported file')
            total += info.file_size
            if total > runtime.MAX_TOTAL or len(result) >= runtime.MAX_FILES:
                raise ValueError('wheel exceeds payload limits')
            result[name] = archive.read(info)
    return result


def validate_packages(files: dict[str, bytes]) -> None:
    """Permit only the two-package closure supported by the existing loader."""
    if not set(runtime.REQUIRED_FILES) <= files.keys():
        raise ValueError('wheel pair is incomplete')
    for directory, package in ((runtime.DIST_INFO, 'microsandbox'),
                               (runtime.CORE_DIST_INFO, 'microsandbox-core')):
        from email.parser import BytesParser
        metadata = BytesParser().parsebytes(files[f'{directory}/METADATA'])
        if (metadata.get_all('Name') != [package]
                or metadata.get_all('Version') != [runtime.VERSION]):
            raise ValueError('wheel metadata does not match the selected package')
        requires = metadata.get_all('Requires-Dist', [])
        expected = [runtime.CORE_REQUIREMENT] if package == 'microsandbox' else []
        if requires != expected:
            raise ValueError('unreviewed SDK dependency closure')


def payload_files(wheelhouse: Path, platform: str) -> dict[str, bytes]:
    pins = json.loads(PINS.read_text())
    if pins['version'] != runtime.VERSION or platform not in pins['platforms']:
        raise ValueError('unsupported SDK platform or version')
    files: dict[str, bytes] = {}
    for pin in (pins['core'], pins['platforms'][platform]):
        members = wheel_members(wheelhouse / pin['filename'], pin['sha256'])
        if files.keys() & members.keys():
            raise ValueError('wheel pair contains overlapping files')
        files.update(members)
    if (sum(map(len, files.values())) > runtime.MAX_TOTAL
            or len(files) > runtime.MAX_FILES):
        raise ValueError('combined payload exceeds loader limits')
    validate_packages(files)
    return files


def write_payload(files: dict[str, bytes], output: Path) -> str:
    """Create a new private directory; partial output is never a successful build."""
    if not output.is_absolute() or output != output.resolve():
        raise ValueError('output must be absolute without symlink components')
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    manifest = {'schema': 1, 'version': runtime.VERSION, 'files': {}}
    for name, data in sorted(files.items()):
        path = output / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(data)
        path.chmod(0o700 if name == 'microsandbox/_bundled/bin/msb' else 0o600)
        manifest['files'][name] = {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    raw = (json.dumps(manifest, sort_keys=True, separators=(',', ':')) + '\n').encode()
    with (output / runtime.MANIFEST).open('xb') as stream:
        stream.write(raw)
    (output / runtime.MANIFEST).chmod(0o600)
    digest = hashlib.sha256(raw).hexdigest()
    config = runtime.SDKContextRuntimeConfig(str(output), digest, '', '', '', '')
    runtime._payload(config)  # File verification only: never imports the SDK.
    return digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheelhouse', type=Path, required=True)
    parser.add_argument('--platform', required=True,
                        choices=['macos-arm64', 'linux-aarch64', 'linux-x86_64'])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        files = payload_files(args.wheelhouse, args.platform)
        print(write_payload(files, args.output))
        return 0
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        print('SDK payload build refused; output is not approved for use', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
