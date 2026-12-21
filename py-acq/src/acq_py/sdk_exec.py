"""Bounded, synchronous SDK exec supervisor; no ambient/native parent imports.

The caller holds lifecycle/store locks and validates host routing and trust.
Guest output is explicitly requested data, not sanitized backend diagnostics.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import PurePosixPath

from . import kit_msb, sdk_context_runtime, sdk_guest_preparation
from .msb_preparation import CleanupUnconfirmed
from .runtime_preparation import PreparationError
from .sdk_preparation import _environment, _seconds

MAX_OUTPUT_BYTES = 1024 * 1024
MAX_REPLY_BYTES = ((MAX_OUTPUT_BYTES + 2) // 3) * 4 + 4096
MAX_REQUEST_BYTES = 65536
DEFAULT_TIMEOUT = 300.0


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: bytes
    stderr: bytes


def validate(argv: list[str], cwd: str, env: dict[str, str], timeout: float) -> None:
    """Bound explicit data before serialization or guest dispatch."""
    _seconds(timeout)
    if (type(argv) is not list or not 1 <= len(argv) <= 1024 or not argv[0]
            or any(type(arg) is not str or '\0' in arg for arg in argv)):
        raise PreparationError('invalid SDK exec argv')
    if (type(cwd) is not str or not cwd.startswith('/') or '\0' in cwd
            or len(cwd) > 4096 or '..' in PurePosixPath(cwd).parts):
        raise PreparationError('invalid SDK exec directory')
    _environment(env)
    # These credential slots belong to interception, never to worker requests.
    # Caller also excludes every credential name in the host-held bindings.
    for key in env:
        upper = key.upper()
        if (upper in ('USAI_API_KEY', 'GITHUB_TOKEN', 'GITLAB_TOKEN')
                or upper.endswith(('_TOKEN', '_PASSWORD', '_SECRET', '_API_KEY'))):
            raise PreparationError('credential environment refused for SDK exec')


def _result(raw: bytes) -> ExecResult:
    if len(raw) > MAX_REPLY_BYTES:
        raise PreparationError('SDK exec reply limit exceeded')
    doc = sdk_context_runtime._json(raw)
    if (type(doc) is not dict or set(doc) != {'ok', 'uncertain', 'started', 'terminal',
            'closed', 'exit_code', 'stdout', 'stderr'} or doc['ok'] is not True
            or doc['uncertain'] is not False or doc['started'] is not True
            or doc['terminal'] is not True or doc['closed'] is not True
            or type(doc['exit_code']) is not int or not -(2**31) <= doc['exit_code'] < 2**31):
        raise PreparationError('SDK exec terminal protocol refused')
    chunks = []
    for key in ('stdout', 'stderr'):
        if type(doc[key]) is not str:
            raise PreparationError('invalid SDK exec bytes')
        try:
            chunks.append(base64.b64decode(doc[key], validate=True))
        except (ValueError, binascii.Error):
            raise PreparationError('invalid SDK exec bytes') from None
    if sum(map(len, chunks)) > MAX_OUTPUT_BYTES:
        raise PreparationError('SDK exec output limit exceeded')
    return ExecResult(doc['exit_code'], *chunks)


def run(name: str, argv: list[str], cwd: str, env: dict[str, str], *,
        target_home: str, recheck: Callable[[], None],
        timeout: float = DEFAULT_TIMEOUT) -> ExecResult:
    """Never retry. Any loss/cancellation retains durable guest exclusion."""
    validate(argv, cwd, env, timeout)
    if os.name != 'posix':
        raise PreparationError('SDK exec platform unavailable')
    config = sdk_guest_preparation.runtime_config()
    if not config.home:
        config = replace(config, home=target_home)
        sdk_context_runtime._private(sdk_context_runtime._absolute(target_home), directory=True)
    if config.home != target_home or kit_msb.hc_has(name, 'fresh-quarantine'):
        raise PreparationError('SDK exec home or admission refused')
    recheck()
    native_id = sdk_guest_preparation.inspect_identity(config, name)
    recheck()
    request = json.dumps(dict(operation='exec', config=asdict(config), name=name,
        target_home=target_home, target_id=native_id, argv=argv, cwd=cwd, env=env,
        timeout=timeout), separators=(',', ':')).encode()
    if len(request) > MAX_REQUEST_BYTES:
        raise PreparationError('SDK exec request limit exceeded')
    sdk_guest_preparation._persist_quarantine(name)
    try:
        raw = sdk_guest_preparation._child(request, config, timeout + 4,
                                          max_output_bytes=MAX_REPLY_BYTES)
        result = _result(raw)
        recheck()
        if sdk_guest_preparation.inspect_identity(config, name) != native_id:
            raise PreparationError('SDK exec native identity changed')
        recheck()
        sdk_guest_preparation._clear_quarantine(name)
        return result
    except sdk_guest_preparation._RetentionUnconfirmed:
        raise
    except Exception:
        raise CleanupUnconfirmed('SDK exec refused; durable quarantine retained') from None
