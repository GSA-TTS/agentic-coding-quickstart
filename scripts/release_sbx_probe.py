"""Focused synthetic SBX credential-write diagnosis; no sandbox or real key."""

from __future__ import annotations

import json
import re
import secrets
import subprocess
import sys

from .preview_tools import executable


def classify(stderr: str) -> str:
    """Only fixed categories cross the output boundary."""
    text = stderr.lower()
    if 'unknown flag' in text or 'unknown option' in text:
        return 'SBX rejected a command option; check set-custom grammar/version compatibility.'
    if 'login' in text or 'unauthorized' in text or 'not authenticated' in text:
        return 'SBX reported an authentication prerequisite.'
    if 'permission denied' in text or 'access denied' in text:
        return 'SBX reported a host permission failure.'
    if 'connection refused' in text or 'daemon' in text or 'socket' in text:
        return 'SBX reported a daemon/connection problem.'
    if 'invalid' in text or 'required' in text:
        return 'SBX rejected the synthetic request or reported a missing requirement.'
    return 'SBX returned nonzero; no recognized safe diagnostic category.'


def listing(cli: str, env: str) -> list[str]:
    # Use the existing adapter parser rather than assuming a new metadata schema.
    from .release_candidate import ROOT
    sys.path.insert(0, str(ROOT / 'py-acq/src'))
    from acq_py import sbx
    # The parser does not inspect secret values; it normalizes scope/host/env.
    try:
        entries = sbx._read_listing(timeout=30)
    except sbx.SbxError:
        raise ValueError('Cannot read SBX secret metadata; cleanup cannot be confirmed.') from None
    scopes = sbx._Scopes(timeout=30)
    found = []
    for entry in entries:
        if entry.table != 'custom' or entry.key != env:
            continue
        match = scopes.match(entry.label, sbx._GLOBAL_SCOPE)
        if match is None:
            raise ValueError('Probe entry scope is ambiguous; preserve it for manual inspection.')
        if match:
            found.append(entry.placeholder)
    return found


def probe() -> int:
    cli = executable('sbx')
    env = 'QUAL_PROBE_' + secrets.token_hex(8).upper()
    print(f'Synthetic probe environment: {env}; destination: qualify.invalid', flush=True)
    before = listing(cli, env)
    if before:
        raise ValueError('Nonce collision: nothing written; existing entries preserved.')
    status = 2
    try:
        result = subprocess.run([cli, 'secret', 'set-custom', '--host', 'qualify.invalid',
                                 '--env', env, '--value-stdin'],
                                input=secrets.token_hex(24), capture_output=True,
                                text=True, timeout=30)
        if result.returncode:
            print(f'set-custom: FAIL, exit {result.returncode}; {classify(result.stderr)}')
            status = 1
        else:
            print('set-custom: exit 0; checking stored metadata.')
            status = 0 if len(listing(cli, env)) == 1 else 2
            print('Metadata: ' + ('PASS' if status == 0 else 'BLOCKED; expected exactly one entry.'))
    finally:
        found = listing(cli, env)
        for placeholder in found:
            if not isinstance(placeholder, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,199}', placeholder):
                raise ValueError(f'Unsafe or missing placeholder; inspect only environment {env} manually.')
            result = subprocess.run([cli, 'secret', 'rm', '--placeholder', placeholder, '-f'],
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise ValueError(f'Cleanup failed; inspect only environment {env} manually.')
        if listing(cli, env):
            raise ValueError(f'Cleanup unconfirmed; inspect only environment {env} manually.')
        print('Cleanup: PASS; no probe entry remains.')
    return status


if __name__ == '__main__':
    try:
        raise SystemExit(probe())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f'Probe BLOCKED: {exc}', file=sys.stderr)
        raise SystemExit(2)
