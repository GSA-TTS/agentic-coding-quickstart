"""Content-only ledger advances preserve the immutable candidate builder."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable

LEDGER = 'docs/qualification-ledger.json'


def approval_tuple(version: str, approval: str, path: str, digest: str, ledger: str) -> dict:
    """Independent configuration must name one literal version path, never a glob."""
    if not re.fullmatch(r'5\.0\.0-rc\.[1-9][0-9]*', version):
        raise ValueError('invalid approval version')
    if path != f'docs/preview-approvals/{version}/evidence.json':
        raise ValueError('approval path must be the exact version-derived evidence path')
    if not all(re.fullmatch(r'[0-9a-f]{40}', sha) for sha in (approval, ledger)):
        raise ValueError('approval and ledger commits require full lowercase SHA pins')
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('approval requires an independent raw-byte SHA256 pin')
    return {'approval_commit': approval, 'evidence_path': path,
            'evidence_sha256': digest, 'ledger_commit': ledger}


def regular_blob(revision: str, path: str, git: Callable[..., str]) -> str:
    entry = git('ls-tree', revision, '--', path)
    match = re.fullmatch(r'100644 blob ([0-9a-f]{40})\t' + re.escape(path), entry)
    if not match:
        raise ValueError('publication evidence/ledger must be a regular 100644 blob')
    return match[1]


def tree_delta(before: str, after: str, paths: set[str], git: Callable[..., str]) -> None:
    actual = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames',
                 '--ignore-submodules=none', '--name-only', '-z', before, after, '--')
    if actual != ''.join(path + '\0' for path in sorted(paths)):
        raise ValueError('publication tree delta contains missing or unauthorized paths')


def single_parent(revision: str, git: Callable[..., str]) -> str:
    parents = git('rev-list', '--parents', '-n', '1', revision).split()
    if len(parents) != 2 or parents[0] != revision:
        raise ValueError('approval/ledger requires exactly one complete parent')
    return parents[1]


def publication_dispatch(source: str, dispatch: str, pins: dict,
                          git: Callable[..., str], read: Callable[..., bytes]) -> bytes:
    """Separately reviewed C→E→L→D exception; NEVER used by frozen-builder binding."""
    _check_publication_revisions(source, dispatch, git)
    approval, ledger, path = pins['approval_commit'], pins['ledger_commit'], pins['evidence_path']
    if source == approval or approval == ledger:
        raise ValueError('candidate, evidence and ledger commits must be distinct')
    try:
        _check_publication_ancestry(source, approval, ledger, dispatch, git)
        _check_evidence_addition(source, approval, dispatch, path, git)
        _check_publication_ledgers(source, ledger, dispatch, git)
        raw = _check_publication_evidence(approval, dispatch, path, pins, git, read)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('cannot establish complete publication approval history') from exc
    return raw


def _check_publication_revisions(source: str, dispatch: str, git: Callable[..., str]) -> None:
    if not all(re.fullmatch(r'[0-9a-f]{40}', sha) for sha in (source, dispatch)):
        raise ValueError('invalid publication source/dispatch revision')
    if git('rev-parse', '--is-shallow-repository') != 'false':
        raise ValueError('publication requires complete history')


def _check_publication_ancestry(source: str, approval: str, ledger: str, dispatch: str,
                                git: Callable[..., str]) -> None:
    for before, after in ((source, approval), (approval, ledger), (ledger, dispatch),
                          (approval, 'origin/main'), (dispatch, 'origin/main')):
        git('merge-base', '--is-ancestor', before, after)
    # Verify the complete reachable object graph, not a truncated parent chain.
    git('rev-list', '--objects', '--missing=error', dispatch, approval, source)


def _check_evidence_addition(source: str, approval: str, dispatch: str, path: str,
                             git: Callable[..., str]) -> None:
    tree_delta(source, dispatch, {LEDGER, path}, git)
    parent = single_parent(approval, git)
    tree_delta(parent, approval, {path}, git)
    if git('ls-tree', source, '--', path) or git('ls-tree', parent, '--', path):
        raise ValueError('authorized evidence must be a new addition absent at C and E parent')


def _check_publication_ledgers(source: str, ledger: str, dispatch: str,
                               git: Callable[..., str]) -> None:
    parent = single_parent(ledger, git)
    tree_delta(parent, ledger, {LEDGER}, git)
    for revision in (source, dispatch, parent, ledger):
        regular_blob(revision, LEDGER, git)


def _check_publication_evidence(approval: str, dispatch: str, path: str, pins: dict,
                                git: Callable[..., str], read: Callable[..., bytes]) -> bytes:
    blob = regular_blob(approval, path, git)
    if regular_blob(dispatch, path, git) != blob:
        raise ValueError('evidence changed after authorization')
    raw = read('cat-file', 'blob', blob)
    if hashlib.sha256(raw).hexdigest() != pins['evidence_sha256']:
        raise ValueError('authorized raw-byte evidence digest mismatch')
    return raw


def ledger_delta(source: str, builder: str, git: Callable[..., str]) -> bool:
    """Validate immutable commit trees, never worktree paths or rename heuristics."""
    _check_builder_revisions(source, builder)
    if builder == source:
        return False
    if git('rev-parse', '--is-shallow-repository') != 'false':
        raise ValueError('builder/source comparison requires complete history')
    try:
        _check_builder_delta(source, builder, git)
        _check_builder_ledger_modes(source, builder, git)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('cannot establish builder/source ledger-only ancestry') from exc
    return True


def _check_builder_revisions(source: str, builder: str) -> None:
    if not all(isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha)
               for sha in (source, builder)):
        raise ValueError('invalid builder/source revision')


def _check_builder_delta(source: str, builder: str, git: Callable[..., str]) -> None:
    git('merge-base', '--is-ancestor', source, builder)
    paths = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--ignore-submodules=none',
                '--name-only', '-z', source, builder, '--')
    if paths != LEDGER + '\0':
        raise ValueError('builder/source delta must contain only the qualification ledger')


def _check_builder_ledger_modes(source: str, builder: str, git: Callable[..., str]) -> None:
    for sha in (source, builder):
        entry = git('ls-tree', sha, '--', LEDGER)
        if not re.fullmatch(r'100644 blob [0-9a-f]{40}\t' + re.escape(LEDGER), entry):
            raise ValueError('builder/source ledger must remain a regular 100644 blob')


def manifest_binding(data: dict, source: str, git: Callable[..., str]) -> None:
    delta = ledger_delta(source, data.get('builder_revision'), git)
    if data.get('harness_revision') != source or data.get('ledger_only_delta') is not delta:
        raise ValueError('frozen manifest builder/source/harness or ledger delta mismatch')
