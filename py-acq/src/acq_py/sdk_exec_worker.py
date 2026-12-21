"""Fixed exec operation inside the disposable SDK worker, not a host executor."""

from __future__ import annotations

import asyncio
import base64
import re
from typing import Any

from . import sdk_preparation as transport
from .sdk_context_runtime import LoadedSDKContext, require_loaded_context
from .sdk_exec import MAX_OUTPUT_BYTES, validate


class ExecStream(transport._Stream):
    """Collect separate requested byte streams using the shared strict grammar."""

    def __init__(self, kinds: Any, cap: int, state: transport.CleanupState):
        super().__init__(kinds, cap, state)
        self.stderr = bytearray()

    def output(self, data: Any, stdout: bool, collecting: bool) -> None:
        super().output(data, stdout, collecting)
        if collecting and not stdout:
            self.stderr.extend(data)


async def execute_context(loaded: LoadedSDKContext, name: str, target_id: str,
                          target_home: str, argv: list[str], cwd: str, env: dict[str, str],
                          state: transport.CleanupState, *, timeout: float = 300.0) -> dict:
    validate(argv, cwd, env, timeout)
    require_loaded_context(loaded)
    if (type(name) is not str or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', name) is None
            or target_home != loaded.config.home or type(target_id) is not str or not target_id
            or type(state) is not transport.CleanupState or state != transport.CleanupState()):
        raise transport.TransportError('SDK exec identity or disposition refused')
    deadline = asyncio.get_running_loop().time() + timeout
    sandbox = await transport._connection(loaded.context.sandboxes.get(name), deadline)  # type: ignore[attr-defined]
    if sandbox.id != target_id or sandbox.name != name:
        raise transport.ChangedInstance('SDK exec replacement refused')
    await transport._connection(sandbox.ping(), deadline)
    require_loaded_context(loaded)
    remaining = deadline - asyncio.get_running_loop().time()
    transport._seconds(remaining)
    stdin_type, kinds = transport._sdk_types()
    stream = ExecStream(kinds, MAX_OUTPUT_BYTES, state)
    await transport._execute(stream, sandbox, tuple(argv), transport._environment(env),
        stdin_type.null(), remaining, 2.0, cwd=cwd)
    if sandbox.id != target_id or sandbox.name != name:
        raise transport.ChangedInstance('SDK exec replacement refused')
    require_loaded_context(loaded)
    if (not state.started or not state.confirmed_terminal or not state.closed
            or state.uncertain or stream.exited is None):
        raise transport.UncertainExecution('SDK exec completion unverified')
    return dict(ok=True, uncertain=False, started=True, terminal=True, closed=True,
        exit_code=stream.exited, stdout=base64.b64encode(stream.stdout).decode('ascii'),
        stderr=base64.b64encode(stream.stderr).decode('ascii'))
