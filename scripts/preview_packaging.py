"""Freeze the dedicated npm Git source; push only through the publication gate."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from .preview_tools import executable


def git(repo: Path, *args: str, **kwargs) -> str:
    return subprocess.check_output([executable('git'), '-C', str(repo), *args],
                                   text=True, timeout=120, **kwargs).strip()


def bundle(package: Path, out: Path, manifest: dict) -> None:
    # Isolated generated repository: no developer identity, hooks or source edits.
    with tempfile.TemporaryDirectory(prefix='.packaging-', dir=out) as directory:
        repo = Path(directory)
        git(repo, 'init', '-q')
        for file in sorted(package.rglob('*')):
            if not file.is_file():
                continue
            blob = git(repo, 'hash-object', '-w', '--', str(file.resolve()))
            mode = '100755' if file.name in ('launch.cjs', 'install.cjs') else '100644'
            git(repo, 'update-index', '--add', '--cacheinfo',
                f'{mode},{blob},{file.relative_to(package).as_posix()}')
        tree = git(repo, 'write-tree')
        env = {**os.environ, 'GIT_AUTHOR_NAME': 'OpenCode preview publisher',
               'GIT_AUTHOR_EMAIL': 'preview-publisher@users.noreply.github.com',
               'GIT_COMMITTER_NAME': 'OpenCode preview publisher',
               'GIT_COMMITTER_EMAIL': 'preview-publisher@users.noreply.github.com',
               'GIT_AUTHOR_DATE': '2000-01-01T00:00:00Z',
               'GIT_COMMITTER_DATE': '2000-01-01T00:00:00Z'}
        commit = git(repo, 'commit-tree', tree, env=env, input=(
            f'build(preview): freeze {manifest["version"]} npm package\n\n'
            f'Accepted source: {manifest["source_sha"]}\n'
            'AI-generated packaging commit; not a source integration commit.\n'))
        tag = f'v{manifest["version"]}-npm'
        git(repo, 'update-ref', f'refs/tags/{tag}', commit)
        git(repo, 'symbolic-ref', 'HEAD', f'refs/tags/{tag}')
        git(repo, 'bundle', 'create', str((out / 'preview-npm.bundle').resolve()), '--all')
        (out / 'packaging.json').write_text(json.dumps({
            'source_sha': manifest['source_sha'], 'commit': commit, 'tree': tree,
            'tag': tag, 'fixture': manifest['fixture'],
        }, indent=2, sort_keys=True) + '\n')


def publish(args) -> None:
    from .preview_collisions import check
    from .preview_publish_gate import authorize
    authorize(args)
    check(args.version, os.environ.get('GITHUB_REPOSITORY', ''))
    binding = json.loads((args.routes / 'packaging.json').read_text())
    if (binding['source_sha'], binding['tag'], binding['fixture']) != (
        args.source_sha, f'v{args.version}-npm', False,
    ):
        raise ValueError('packaging identity mismatch')
    with tempfile.TemporaryDirectory(prefix='.publish-package-', dir=args.routes.parent) as directory:
        repo = Path(directory)
        git(repo, 'init', '--bare', '-q')
        git(repo, 'fetch', str((args.routes / 'preview-npm.bundle').resolve()),
            f'refs/tags/{binding["tag"]}:refs/tags/{binding["tag"]}')
        if git(repo, 'rev-parse', f'refs/tags/{binding["tag"]}') != binding['commit']:
            raise ValueError('packaging commit mismatch')
        git(repo, '-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential',
            'push', 'https://github.com/GSA-TTS/agentic-coding-quickstart.git',
            f'refs/tags/{binding["tag"]}:refs/tags/{binding["tag"]}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['publish'])
    parser.add_argument('dist', type=Path)
    parser.add_argument('--routes', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--ledger', type=Path, default=Path('current-ledger.json'))
    for name in ('version', 'source-sha', 'confirmation', 'manifest-sha256'):
        parser.add_argument(f'--{name}', required=True)
    try:
        publish(parser.parse_args())
        return 0
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        print(f'packaging publication refused: {exc}', file=__import__('sys').stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
