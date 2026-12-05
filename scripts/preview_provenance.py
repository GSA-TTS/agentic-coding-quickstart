"""Content-only ledger advances preserve the immutable candidate builder."""

from __future__ import annotations

import re
from collections.abc import Callable

LEDGER = 'docs/qualification-ledger.json'


def ledger_delta(source: str, builder: str, git: Callable[..., str]) -> bool:
    """Validate immutable commit trees, never worktree paths or rename heuristics."""
    if not all(isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha)
               for sha in (source, builder)):
        raise ValueError('invalid builder/source revision')
    if builder == source:
        return False
    if git('rev-parse', '--is-shallow-repository') != 'false':
        raise ValueError('builder/source comparison requires complete history')
    try:
        git('merge-base', '--is-ancestor', source, builder)
        paths = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--ignore-submodules=none',
                    '--name-only', '-z', source, builder, '--')
        if paths != LEDGER + '\0':
            raise ValueError('builder/source delta must contain only the qualification ledger')
        for sha in (source, builder):
            entry = git('ls-tree', sha, '--', LEDGER)
            if not re.fullmatch(r'100644 blob [0-9a-f]{40}\t' + re.escape(LEDGER), entry):
                raise ValueError('builder/source ledger must remain a regular 100644 blob')
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('cannot establish builder/source ledger-only ancestry') from exc
    return True


def manifest_binding(data: dict, source: str, git: Callable[..., str]) -> None:
    delta = ledger_delta(source, data.get('builder_revision'), git)
    if data.get('harness_revision') != source or data.get('ledger_only_delta') is not delta:
        raise ValueError('frozen manifest builder/source/harness or ledger delta mismatch')
