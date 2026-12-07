"""Synchronous lifecycle seam over the isolated SDK loader, not a resolver.

No packaging or runtime selection is activated. The caller must initialize the
private loader in an exclusive process; missing selection refuses before dispatch.
"""

from __future__ import annotations

import json
import math
import os
import selectors
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import kit_msb, msb_preparation, sdk_context_runtime, security
from .runtime_preparation import (
    InvocationIdentity,
    PreparationError,
    PreparationResult,
    parse_result,
)


def runtime_config() -> sdk_context_runtime.SDKContextRuntimeConfig:
    """Production packaging/selection deliberately unselected; no ambient import."""
    raise PreparationError("private SDK runtime selection unavailable; no CLI fallback")


def _child(request: bytes, config: sdk_context_runtime.SDKContextRuntimeConfig,
           timeout: float) -> bytes:
    # No host secrets are inherited. Worker code is trusted, suppresses native
    # diagnostics and emits only a bounded protocol. No parent event loop exists.
    env = {"MSB_PATH": config.msb_path, "MSB_LIBKRUNFW_PATH": config.libkrunfw_path,
           "MSB_HOME": config.home, "MSB_CONFIG_PATH": config.config_path,
           "HOME": config.home, "LANG": "C.UTF-8"}
    entry = ("import sys,os; sys.path.insert(0,sys.argv[1]); "
             "from acq_py.sdk_preparation_worker import main; os._exit(main())")
    proc = None
    try:
        with msb_preparation._defer_spawn_termination(include_interrupt=True):
            proc = subprocess.Popen([sys.executable, "-B", "-s", "-P", "-c", entry,
                                    str(Path(__file__).resolve().parents[1])],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        output = _exchange(proc, request, timeout)
        if proc.returncode != 0:
            raise PreparationError("SDK child completion refused")
        return output
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=1)
            for pipe in (proc.stdin, proc.stdout):
                if pipe is not None:
                    pipe.close()


def _persist_quarantine(name: str) -> None:
    kit_msb.hc_write(name, "fresh-quarantine", "1")
    root = security.host_config_dir(name)
    for directory in (root, *root.parents):
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _clear_quarantine(name: str) -> None:
    """Remove the marker and make the removal durable; any failure keeps the quarantine.

    The best-effort ``kit_msb.hc_clear`` swallows OSError, which would let a
    preparation report success while the marker is still on disk.
    """
    root = security.host_config_dir(name)
    try:
        (root / "fresh-quarantine").unlink()
    except FileNotFoundError:
        pass
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _exchange(proc: subprocess.Popen, request: bytes, timeout: float) -> bytes:
    deadline = time.monotonic() + timeout
    output, sent = bytearray(), 0
    if proc.stdin is None or proc.stdout is None:
        raise PreparationError("SDK child pipes unavailable")
    with selectors.DefaultSelector() as selector:
        for pipe, event in ((proc.stdin, selectors.EVENT_WRITE), (proc.stdout, selectors.EVENT_READ)):
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, event)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PreparationError("SDK child deadline exceeded")
            for key, _ in selector.select(min(remaining, 0.05)):
                if key.fileobj is proc.stdin:
                    sent += os.write(key.fd, request[sent:sent + 4096])
                    if sent == len(request):
                        selector.unregister(proc.stdin)
                        proc.stdin.close()
                else:
                    chunk = os.read(key.fd, 4097 - len(output))
                    if not chunk:
                        selector.unregister(proc.stdout)
                    output.extend(chunk)
                    if len(output) > 4096:
                        raise PreparationError("SDK child output limit exceeded")
        proc.wait(timeout=max(0.001, deadline - time.monotonic()))
    return bytes(output)


def run_preparation(name: str, identity: InvocationIdentity, *,
                    recheck: Callable[[], None], target_home: str = "",
                    target_id: str = "", **kwargs: Any) -> PreparationResult:
    config = runtime_config()
    if (config.home != target_home or type(target_id) is not str or not target_id):
        raise PreparationError("CLI native identity or matching SDK home unavailable")
    timeout = kwargs.get("timeout", 30.0)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 300:
        raise PreparationError("invalid SDK child budget")
    request = json.dumps({"config": asdict(config), "name": name, "identity": asdict(identity),
                          "target_home": target_home, "target_id": target_id,
                          "paths": kwargs}, separators=(",", ":")).encode()
    if len(request) > 16384 or os.name != "posix":
        raise PreparationError("invalid SDK child request")
    recheck()
    # Durable exclusion BEFORE dispatch. Parent termination and child loss retain
    # it; even SIGKILL cannot open admission while an unknown guest runs.
    _persist_quarantine(name)
    try:
        raw = _child(request, config, timeout + 4)
        doc = sdk_context_runtime._json(raw)
        if (type(doc) is not dict or set(doc) != {"ok", "uncertain", "stdout"}
                or doc["ok"] is not True or doc["uncertain"] is not False
                or type(doc["stdout"]) is not str):
            raise PreparationError("SDK child execution refused")
        result = parse_result(identity, returncode=0, stdout=doc["stdout"].encode())
        recheck()
        _clear_quarantine(name)
        return result
    except Exception:
        from .msb_preparation import CleanupUnconfirmed

        raise CleanupUnconfirmed("SDK preparation refused; durable quarantine retained") from None
    except BaseException:
        # Preserve cancellation/termination; the already-written marker survives.
        raise
