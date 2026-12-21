"""Fixed disposable SDK worker for inspection, preparation and bounded guest exec.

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
from .sdk_exec import MAX_REQUEST_BYTES


def main() -> int:
    disposition = sdk_preparation.CleanupState()
    result = {"ok": False, "uncertain": True, "stdout": ""}
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError
        request = sdk_context_runtime._json(raw)
        if (type(request) is dict and set(request) == {'operation', 'config', 'name'}
                and request['operation'] == 'inspect'):
            if len(raw) > 16384:
                raise ValueError
            result = inspect_target(request)
            sys.stdout.write(json.dumps(result, separators=(',', ':')) + '\n')
            sys.stdout.flush()
            return 0
        if (type(request) is dict and request.get('operation') == 'exec'):
            result = exec_target(request, disposition)
            sys.stdout.write(json.dumps(result, separators=(',', ':')) + '\n')
            sys.stdout.flush()
            return 0
        if len(raw) > 16384:
            raise ValueError
        if type(request) is not dict or set(request) != {
            "config", "name", "identity", "target_home", "target_id", "paths",
        }:
            raise ValueError
        result = prepare_target(request, disposition)
    except BaseException:
        result = {"ok": False, "uncertain": True, "stdout": ""}
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return 0


def prepare_target(request: dict, disposition: sdk_preparation.CleanupState) -> dict:
    config = sdk_context_runtime.SDKContextRuntimeConfig(**request["config"])
    identity = InvocationIdentity(**request["identity"])
    # Suppress native diagnostics; the parent bounds cancellation-resistant tasks.
    with sdk_context_runtime._quiet_native():
        loaded = sdk_context_runtime.load_private_sdk_context(config)
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            prepared = loop.run_until_complete(sdk_preparation.prepare_context(
                loaded, request["name"], identity, state=disposition, env={},
                target_home=request["target_home"], target_id=request["target_id"],
                recheck=lambda: None, **request["paths"]))
            return {"ok": True, "uncertain": disposition.uncertain, "stdout": json.dumps(
                {"sourceOutcome": prepared.source_outcome,
                 "metadataOutcome": prepared.metadata_outcome}, separators=(",", ":"))}
        finally:
            asyncio.set_event_loop(None)
            loop.close()  # Never await shutdown of cancellation-resistant tasks.


def exec_target(request: dict, disposition: sdk_preparation.CleanupState) -> dict:
    from .sdk_exec_worker import execute_context

    if set(request) != {'operation', 'config', 'name', 'target_home', 'target_id',
                        'argv', 'cwd', 'env', 'timeout'}:
        raise ValueError
    config = sdk_context_runtime.SDKContextRuntimeConfig(**request['config'])
    with sdk_context_runtime._quiet_native():
        loaded = sdk_context_runtime.load_private_sdk_context(config)
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(execute_context(loaded, request['name'],
                request['target_id'], request['target_home'], request['argv'], request['cwd'],
                request['env'], disposition, timeout=request['timeout']))
        finally:
            asyncio.set_event_loop(None)
            loop.close()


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
