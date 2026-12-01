"""Read-only collision preflight; any transport ambiguity refuses publication."""

from __future__ import annotations

import subprocess
import sys

from .preview_publisher import identity
from .preview_tools import executable


def github_absent(endpoint: str) -> None:
    result = subprocess.run([executable('gh'), 'api', '--include', endpoint], capture_output=True, text=True,
                            check=False, timeout=60)
    if result.returncode == 0:
        raise ValueError('preview tag/release already exists')
    if 'HTTP/2.0 404' not in result.stdout and 'HTTP/1.1 404' not in result.stdout:
        raise ValueError('cannot establish absence of preview tag/release')


def check(version: str, repo: str) -> None:
    identity(version, 'a' * 40, False)
    if repo != 'GSA-TTS/agentic-coding-quickstart':
        raise ValueError('publisher repository identity mismatch')
    github_absent(f'repos/{repo}/git/ref/tags/v{version}')
    github_absent(f'repos/{repo}/releases/tags/v{version}')
    github_absent(f'repos/{repo}/git/ref/tags/v{version}-npm')


def main() -> int:
    import os
    try:
        check(sys.argv[1], os.environ.get('GITHUB_REPOSITORY', ''))
        return 0
    except (ValueError, OSError, IndexError) as exc:
        print(f'preview collision preflight: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
