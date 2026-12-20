"""Fixed disposable SDK worker for inspection and preparation, not generic exec.

Only the parent supervisor invokes this operation. Process exit, not asyncio.run
shutdown, retires cancellation-resistant native futures. Parent owns quarantine.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from . import sdk_context_runtime, sdk_preparation
from .runtime_preparation import InvocationIdentity


def main() -> int:
    disposition = sdk_preparation.CleanupState()
    result = {"ok": False, "uncertain": True, "stdout": ""}
    try:
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            raise ValueError
        request = sdk_context_runtime._json(raw)
        if (type(request) is dict and set(request) == {'operation', 'config', 'name'}
                and request['operation'] == 'inspect'):
            result = inspect_target(request)
            sys.stdout.write(json.dumps(result, separators=(',', ':')) + '\n')
            sys.stdout.flush()
            return 0
        if type(request) is not dict or set(request) != {
            "config", "name", "identity", "target_home", "target_id", "paths",
        }:
            raise ValueError
        config = sdk_context_runtime.SDKContextRuntimeConfig(**request["config"])
        identity = InvocationIdentity(**request["identity"])
        # Capture no native diagnostics, including Python warnings about abandoned
        # tasks. The external parent imposes a wall deadline even if native blocks.
        with sdk_context_runtime._quiet_native():
            loaded = sdk_context_runtime.load_private_sdk_context(config)
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                prepared = loop.run_until_complete(sdk_preparation.prepare_context(
                    loaded, request["name"], identity, state=disposition, env={},
                    target_home=request["target_home"], target_id=request["target_id"],
                    recheck=lambda: None, **request["paths"]))
                result = {"ok": True, "uncertain": disposition.uncertain, "stdout": json.dumps(
                    {"sourceOutcome": prepared.source_outcome,
                     "metadataOutcome": prepared.metadata_outcome}, separators=(",", ":"))}
            finally:
                asyncio.set_event_loop(None)
                loop.close()  # Never await shutdown of cancellation-resistant tasks.
    except BaseException:
        result = {"ok": False, "uncertain": True, "stdout": ""}
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return 0


def inspect_target(request: dict) -> dict:
    """Inspect only an existing handle; never ensure_running or prepare_runtime."""
    config = sdk_context_runtime.SDKContextRuntimeConfig(**request['config'])
    with sdk_context_runtime._quiet_native():
        loaded = sdk_context_runtime.load_private_sdk_context(config)
        loop = asyncio.new_event_loop()
        try:
            async def inspect():
                sandbox = await loaded.context.sandboxes.get(request['name'])
                info = await sandbox.info()
                return {'ok': True, 'id': info['id'], 'name': info['name'],
                        'status': str(info['status'])}
            return loop.run_until_complete(asyncio.wait_for(inspect(), timeout=15))
        finally:
            loop.close()


if __name__ == "__main__":
    status = main()
    os._exit(status)  # Disposable worker only: native destructors cannot delay exit.
