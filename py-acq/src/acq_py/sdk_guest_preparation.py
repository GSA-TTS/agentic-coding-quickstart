"""Synchronous lifecycle seam over the isolated SDK loader, not a resolver.

Installed selection verifies the bundled payload. Only an exclusive disposable
worker initializes the private loader; missing selection refuses before dispatch.
"""

from __future__ import annotations

import errno
import json
import math
import os
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from . import hostexec, kit_msb, msb_preparation, sdk_context_runtime, security
from .runtime_preparation import (
    InvocationIdentity,
    PreparationError,
    PreparationResult,
    parse_result,
)


def runtime_config() -> sdk_context_runtime.SDKContextRuntimeConfig:
    """Select the authenticated installed payload; never an ambient SDK."""
    from .sdk_selection import select_runtime
    return select_runtime()


def inspect_identity(config: sdk_context_runtime.SDKContextRuntimeConfig, name: str) -> str:
    """Capture native identity in a bounded, read-only disposable SDK worker."""
    request = json.dumps({'operation': 'inspect', 'config': asdict(config), 'name': name}).encode()
    raw = _child(request, config, 19.0)
    doc = sdk_context_runtime._json(raw)
    if (type(doc) is not dict or set(doc) != {'ok', 'id', 'name', 'status'}
            or doc['ok'] is not True or doc['name'] != name or doc['status'] != 'running'
            or type(doc['id']) is not str or not doc['id'] or len(doc['id']) > 256
            or any(ord(c) < 33 or ord(c) > 126 for c in doc['id'])):
        raise PreparationError('native SDK identity inspection refused')
    return doc['id']


def _child(request: bytes, config: sdk_context_runtime.SDKContextRuntimeConfig,
           timeout: float, *, max_output_bytes: int = 4096) -> bytes:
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
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=env, start_new_session=True)
        deadline = time.monotonic() + timeout
        output = (_exchange(proc, request, timeout) if max_output_bytes == 4096 else
                  _exchange(proc, request, timeout, max_output_bytes=max_output_bytes))
        if _wait_worker(proc, deadline) != 0:
            raise PreparationError("SDK child completion refused")
        return output
    finally:
        if proc is not None:
            try:
                _terminate_worker_group(proc)
            finally:
                for pipe in (proc.stdin, proc.stdout):
                    if pipe is not None:
                        pipe.close()


def _wait_worker(proc: subprocess.Popen[bytes], deadline: float) -> int:
    """Observe completion without reaping the leader that owns our process group."""
    while True:
        status = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
        if status is not None:
            return status.si_status if status.si_code == os.CLD_EXITED else -status.si_status
        if time.monotonic() >= deadline:
            raise PreparationError("SDK child deadline exceeded")
        time.sleep(0.01)


def _signal_worker_group(proc: subprocess.Popen[bytes], signum: int) -> None:
    try:
        os.killpg(proc.pid, signum)
    except ProcessLookupError:
        pass
    except PermissionError as exc:
        # Darwin may reject signaling an all-zombie group. Keep the leader
        # unreaped while checking membership so its group id cannot be reused.
        if exc.errno != errno.EPERM or not _exited_group_without_live_members(proc):
            raise


def _exited_group_without_live_members(proc: subprocess.Popen[bytes]) -> bool:
    observed = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
    if observed is None:
        return False
    ps = hostexec.which('ps')
    if ps is None:
        return False
    result = subprocess.run([ps, '-axo', 'pid=,pgid=,stat='],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False)
    if result.returncode:
        return False
    found = False
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) != 3 or not fields[0].isdigit() or not fields[1].isdigit():
            return False
        if int(fields[1]) == proc.pid:
            if not fields[2].startswith('Z'):
                return False
            found |= int(fields[0]) == proc.pid
    return found


def _terminate_worker_group(proc: subprocess.Popen[bytes]) -> None:
    """End the owned session; host termination says nothing about guest cleanup."""
    # The leader remains unreaped until all group signals finish, preventing
    # reuse of its PID/group even when the worker exited before its descendants.
    with msb_preparation._defer_spawn_termination(include_interrupt=True):
        try:
            _signal_worker_group(proc, signal.SIGTERM)
            time.sleep(0.1)
        finally:
            _signal_worker_group(proc, signal.SIGKILL)
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                raise PreparationError("SDK host worker cleanup unconfirmed") from None


def _persist_quarantine(name: str) -> None:
    root = security.host_config_dir(name)
    if root.is_symlink():
        raise OSError('host-config directory must not be a symlink')
    kit_msb.hc_write(name, "fresh-quarantine", "1")
    # Check the original leaf after writing as well; canonicalization must not
    # follow a host-config symlink substituted by a concurrent writer.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    for directory in root.resolve(strict=True).parents:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _clear_quarantine(name: str) -> None:
    """Remove durably, restoring exclusion on any interrupted/failed clear.

    The best-effort ``kit_msb.hc_clear`` swallows OSError, which would let a
    preparation report success while the marker is still on disk.
    """
    root = security.host_config_dir(name)
    try:
        try:
            (root / "fresh-quarantine").unlink()
        except FileNotFoundError:
            pass
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except BaseException:
        try:
            with msb_preparation._defer_spawn_termination(include_interrupt=True):
                _persist_quarantine(name)
        except BaseException:
            raise _RetentionUnconfirmed(
                "SDK preparation refused; durable quarantine retention could not be established; "
                "remove and recreate the sandbox") from None
        raise


class _RetentionUnconfirmed(msb_preparation.CleanupUnconfirmed):
    """Exclusion restoration failed; never claim that durable retention succeeded."""


def _exchange(proc: subprocess.Popen, request: bytes, timeout: float, *,
              max_output_bytes: int = 4096) -> bytes:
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
                    chunk = os.read(key.fd, min(65536, max_output_bytes + 1 - len(output)))
                    if not chunk:
                        selector.unregister(proc.stdout)
                    output.extend(chunk)
                    if len(output) > max_output_bytes:
                        raise PreparationError("SDK child output limit exceeded")
        _wait_worker(proc, deadline)
    return bytes(output)


def run_preparation(name: str, identity: InvocationIdentity, *,
                    recheck: Callable[[], None], target_home: str = "",
                    target_id: str = "", **kwargs: Any) -> PreparationResult:
    config = runtime_config()
    captured_native_identity = not target_id
    if config.home == '' and target_home:
        config = replace(config, home=target_home)
        sdk_context_runtime._private(sdk_context_runtime._absolute(target_home), directory=True)
    if not target_id and config.home == target_home:
        recheck()
        target_id = inspect_identity(config, name)
        recheck()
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
        if captured_native_identity and inspect_identity(config, name) != target_id:
            raise PreparationError('native sandbox changed after preparation')
        recheck()
        _clear_quarantine(name)
        return result
    except _RetentionUnconfirmed:
        raise
    except Exception:
        from .msb_preparation import CleanupUnconfirmed

        raise CleanupUnconfirmed("SDK preparation refused; durable quarantine retained") from None
    except BaseException:
        # Failed/interrupted clears restore the marker before cancellation escapes.
        raise
