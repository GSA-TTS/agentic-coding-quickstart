"""Observe nonce-scoped MSB catalog/volume cleanup, not host process absence."""

import re


def resource_cleanup(raw, sandbox: str, canary: str, *, timeout: float = 30) -> str:
    main = re.fullmatch(r'acq-qual-msb-([0-9a-f]{8})', sandbox)
    companion = re.fullmatch(r'acq-qual-ro-([0-9a-f]{8})', canary)
    if not main or not companion or main[1] != companion[1]:
        return 'BLOCKED'
    names = []
    for argv in (['msb', 'list', '-q'], ['msb', 'volume', 'ls', '-q']):
        result = raw(argv, timeout=timeout)
        if result is None or result.returncode != 0:
            return 'BLOCKED'
        lines = result.stdout.splitlines()
        if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}', line) for line in lines):
            return 'BLOCKED'
        names.append(lines)
    if sandbox in names[0] or canary in names[0]:
        return 'FAIL'
    prefixes = (f'acq-{sandbox}-', f'acq-{canary}-')
    return 'FAIL' if any(name.startswith(prefixes) for name in names[1]) else 'PASS'
