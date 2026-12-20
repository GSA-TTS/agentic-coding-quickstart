"""Durable foreground ownership and cleanup for fresh and legacy sessions.

These helpers keep attempt persistence and exact-job cleanup together, separate
from profile preparation and process admission. Calls resolve through the
fresh_launch facade so its existing replacement and monkeypatch seams remain
effective after the move.
"""

from __future__ import annotations

import errno
import json
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import (
    fresh_launch,
    hostexec,
    kit_msb,
    lock,
    msb,
    msb_preparation,
    provider_input,
    security,
)
from .runtime_preparation import PreparationError


@dataclass
class LaunchOwnership:
    """One foreground launch's cleanup ownership, established before spawn.

    This is not reusable admission evidence. Callers keep this context outside
    their lifecycle lock, through the handoff and wait, including BaseException.
    """

    name: str
    command: tuple[str, ...] = ()
    argv: tuple[str, ...] = ()
    tty: bool = False
    proc: subprocess.Popen | None = None
    ca_path: Path | None = None
    job: str | None = None
    boot: str | None = None
    spawned: bool = False
    completed: bool = False
    ending_signal: int = signal.SIGTERM
    attempt_path: Path | None = None
    attempt_fd: int | None = None
    sandbox_instance: str | None = None
    retired: bool = False
    termination: BaseException | None = None
    interrupt_handler: hostexec._Handler | None = None
    interrupt_held: bool = False
    registering: bool = False


@contextmanager
def own_launch(name: str) -> Iterator[LaunchOwnership]:
    owner = fresh_launch.LaunchOwnership(name)
    saved: dict[int, hostexec._Handler] = {}
    failure: BaseException | None = None
    cleanup_failure: BaseException | None = None
    def terminated(signum: int, frame) -> None:
        previous = saved[signum]
        try:
            if callable(previous):
                previous(signum, frame)
        except BaseException as exc:
            if owner.termination is None:
                owner.termination = exc
                owner.ending_signal = signum
            if owner.registering:
                # Invoke the CLI policy now (including its repeat-signal clock),
                # but defer its exception until the child handle is registered.
                return
            raise

    try:
        if threading.current_thread() is threading.main_thread():
            for watched_signal in (signal.SIGTERM, signal.SIGHUP):
                previous = signal.getsignal(watched_signal)
                # Delegate the installed CLI handler; preserve ignored/default
                # dispositions rather than inventing a new termination policy.
                if callable(previous):
                    saved[watched_signal] = previous
                    signal.signal(watched_signal, terminated)
        yield owner
    except BaseException as exc:
        failure = exc
        exception_signal = getattr(exc, "signum", None)
        if exception_signal in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            owner.ending_signal = exception_signal
    finally:
        # Cleanup never replaces _Terminated/KeyboardInterrupt or a handoff
        # exception. The CLI boundary remains responsible for signal exit codes.
        try:
            fresh_launch._release_launch(owner)
        except BaseException as exc:
            cleanup_failure = exc
        if owner.attempt_fd is not None:
            try:
                os.close(owner.attempt_fd)
                owner.attempt_fd = None
            except BaseException as exc:
                if cleanup_failure is None:
                    cleanup_failure = exc
        if owner.interrupt_held and owner.interrupt_handler is not None:
            try:
                signal.signal(signal.SIGINT, owner.interrupt_handler)
                owner.interrupt_held = False
            except BaseException as exc:
                if cleanup_failure is None:
                    cleanup_failure = exc
        for saved_signal, previous in saved.items():
            try:
                signal.signal(saved_signal, previous)
            except BaseException as exc:
                if cleanup_failure is None:
                    cleanup_failure = exc
    if cleanup_failure is not None and (owner.termination is not None or failure is not None):
        try:
            print("acq: foreground finalization failed; original termination or failure preserved", file=sys.stderr)
        except BaseException:
            pass  # A failed diagnostic must not replace the primary exception.
    if owner.termination is not None:
        raise owner.termination
    if failure is not None:
        raise failure
    if cleanup_failure is not None:
        raise cleanup_failure


def _attempts(name: str) -> Path:
    # Host-only sibling, NOT inside the guest-mounted host-config directory.
    return security.host_config_dir(name).with_suffix(".fresh-launches")


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_attempt(owner: LaunchOwnership, phase: str) -> None:
    if owner.attempt_fd is None or owner.attempt_path is None:
        raise fresh_launch._refuse("foreground attempt persistence is unavailable")
    raw = json.dumps({"version": 1, "phase": phase, "instance": owner.sandbox_instance,
                      "job": owner.job, "boot": owner.boot,
                      "argv": owner.argv, "tty": owner.tty}, separators=(",", ":")).encode()
    if len(raw) > 131072:
        raise fresh_launch._refuse("foreground attempt exceeds the bounded record size")
    os.lseek(owner.attempt_fd, 0, os.SEEK_SET)
    os.ftruncate(owner.attempt_fd, 0)
    with os.fdopen(os.dup(owner.attempt_fd), "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    fresh_launch._sync_dir(owner.attempt_path.parent)


def _begin_attempt(owner: LaunchOwnership) -> None:
    import fcntl

    root = fresh_launch._attempts(owner.name)
    owner.sandbox_instance = fresh_launch._session_instance(owner.name)
    provider_input._safe_dir(root)
    # Sync every containing directory, including parents created by _safe_dir.
    # Syncing only root would not persist its own entry after first creation.
    for directory in (root, *root.parents):
        fresh_launch._sync_dir(directory)
    owner.attempt_path = root / (uuid.uuid4().hex + ".json")
    owner.attempt_fd = os.open(owner.attempt_path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    fcntl.flock(owner.attempt_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fresh_launch._write_attempt(owner, "pending")


def _admission_attempts(name: str) -> None:
    """Caller holds lifecycle lock. Healthy live owners may coexist; unknown may not."""
    import fcntl

    root = fresh_launch._attempts(name)
    if not os.path.lexists(root):
        return
    if root.is_symlink() or not root.is_dir():
        raise fresh_launch._refuse("unsafe foreground attempt directory")
    command = tuple(msb.msb_command())
    deadline = time.monotonic() + 15
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            if index >= 32 or re.fullmatch(r"[0-9a-f]{32}\.json", entry.name) is None:
                raise fresh_launch._refuse("foreground attempt inventory is unsafe or full")
            fd = os.open(root / entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 131072 or info.st_nlink != 1:
                    raise fresh_launch._refuse("invalid foreground attempt record")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN):
                        raise
                else:
                    raise fresh_launch._refuse("abandoned foreground attempt requires sandbox removal/recreation")
                raw = os.read(fd, 131073)
                doc = json.loads(raw, object_pairs_hook=msb_preparation._unique)
                if (not isinstance(doc, dict) or set(doc) != {"version", "phase", "instance", "job", "boot", "argv", "tty"}
                        or doc["version"] != 1 or doc["phase"] != "active"
                        or not isinstance(doc["instance"], str) or doc["instance"] != fresh_launch._session_instance(name)
                        or not isinstance(doc["argv"], list) or type(doc["tty"]) is not bool
                        or not all(isinstance(arg, str) for arg in doc["argv"])
                        or not isinstance(doc["job"], str) or msb_preparation._JOB.fullmatch(doc["job"]) is None
                        or not isinstance(doc["boot"], str) or msb_preparation._BOOT.fullmatch(doc["boot"]) is None):
                    raise fresh_launch._refuse("unresolved foreground attempt blocks admission")
                previous = fresh_launch.LaunchOwnership(name, command=command, argv=tuple(doc["argv"]),
                                           tty=doc["tty"], job=doc["job"], boot=doc["boot"])
                if fresh_launch._terminal_job(previous, deadline):
                    raise fresh_launch._refuse("completed foreground attempt is awaiting owner cleanup")
            finally:
                os.close(fd)


def _terminal_job(owner: LaunchOwnership, deadline: float) -> bool:
    if owner.job is None or owner.boot is None:
        return False
    raw = msb_preparation._control(owner.command,
        ["inspect", "--job", owner.job, "--format", "json", owner.name], deadline)
    item = json.loads(raw, object_pairs_hook=msb_preparation._unique,
                      parse_constant=msb_preparation._constant)
    if (not isinstance(item, dict) or item.get("id") != owner.job
            or item.get("runtime_boot_id") != owner.boot
            or item.get("command") != list(owner.argv) or item.get("tty") is not owner.tty
            or type(item.get("stdin_closed")) is not bool):
        raise PreparationError("foreground exact-job identity changed")
    # Reuse the closed preparation status validator after validating the two
    # intentional foreground differences (TTY and open stdin) above.
    normalized = {**item, "tty": False, "stdin_closed": True}
    status = msb_preparation._job_fields(normalized, owner.argv, owner.boot)
    return status.state == "exited"


def _end_host(owner: LaunchOwnership) -> bool:
    if owner.proc is None:
        return not owner.spawned
    try:
        if owner.proc.poll() is not None:
            return True
        owner.proc.send_signal(owner.ending_signal)
        try:
            owner.proc.wait(timeout=hostexec._SESSION_SIGNAL_GRACE_S)
        except subprocess.TimeoutExpired:
            owner.proc.kill()
            owner.proc.wait(timeout=1)
        return True
    except BaseException:
        return False


def _end_guest(owner: LaunchOwnership) -> bool:
    if not owner.spawned:
        return True
    if owner.job is None or owner.boot is None:
        return False
    deadline = time.monotonic() + msb_preparation.CLEANUP_SECONDS
    for action in (None, "signal", "kill"):
        try:
            # Never signal a job unless its identity still matches. A boot or
            # argv mismatch is uncertainty, not permission to target another job.
            if fresh_launch._terminal_job(owner, deadline):
                return True
            if action is not None:
                flags = [action, "--job", owner.job]
                if action == "signal":
                    flags += ["--signal", "TERM"]
                msb_preparation._control(owner.command, [*flags, owner.name], deadline)
            phase_end = min(deadline, time.monotonic() + (0.2 if action != "kill" else 1.0))
            while time.monotonic() < phase_end:
                if fresh_launch._terminal_job(owner, deadline):
                    return True
                time.sleep(0.05)
        except (PreparationError, ValueError, TypeError, KeyError):
            continue
    return False


def _release_launch(owner: LaunchOwnership) -> None:
    if owner.completed or owner.retired:
        return
    if owner.attempt_path is None and not owner.spawned:
        if owner.ca_path is not None:
            owner.ca_path.unlink(missing_ok=True)
        owner.completed = True
        return
    acquired = False
    try:
        with lock.sandbox_lock("msb", owner.name):
            acquired = True
            try:
                fresh_launch._release_locked(owner)
            finally:
                # Publish abandonment before releasing the lifecycle lock even
                # if the durable phase update failed. No admission may observe
                # an old active record with a live ownership lock during cleanup.
                if owner.attempt_fd is not None:
                    os.close(owner.attempt_fd)
                    owner.attempt_fd = None
    except BaseException:
        # Even without the lifecycle lock we own this exact host process handle.
        # Reap it, but never address a guest/name or delete retained CA/attempts.
        if not acquired:
            fresh_launch._end_host(owner)
        if owner.attempt_fd is not None:
            os.close(owner.attempt_fd)
            owner.attempt_fd = None
        # The original durable pending/active record remains. Once ownership's
        # fd closes, its abandoned lock excludes the next admission even if a
        # disk-full condition prevented writing cleanup/quarantine state.
        print("acq: foreground cleanup unconfirmed; durable attempt retained; remove/recreate before admission", file=sys.stderr)


def _owns_current_attempt(owner: LaunchOwnership) -> bool:
    """Called under lifecycle lock; a reused name/path is not this owner."""
    if owner.attempt_path is None or owner.attempt_fd is None or owner.sandbox_instance is None:
        return False
    try:
        opened = os.fstat(owner.attempt_fd)
        current = owner.attempt_path.lstat()
        return (stat.S_ISREG(current.st_mode) and opened.st_nlink == current.st_nlink == 1
                and (opened.st_dev, opened.st_ino) == (current.st_dev, current.st_ino)
                and fresh_launch._session_instance(owner.name) == owner.sandbox_instance)
    except (OSError, msb.MsbError):
        return False


def _release_locked(owner: LaunchOwnership) -> None:
    if not fresh_launch._owns_current_attempt(owner):
        # rm/recreate may have retired this attempt while its foreground owner
        # was still unwinding. Never address the replacement's guest or state.
        host_ended = fresh_launch._end_host(owner)
        owner.retired = host_ended
        print("acq: foreground attempt identity retired or unavailable; old guest cleanup remains unconfirmed; replacement state untouched",
              file=sys.stderr)
        return
    persisted = True
    if owner.attempt_fd is not None:
        try:
            fresh_launch._write_attempt(owner, "cleanup")
        except OSError:
            persisted = False
    host_ended = fresh_launch._end_host(owner)
    try:
        guest_ended = fresh_launch._end_guest(owner)
    except BaseException:
        guest_ended = False
    if host_ended and guest_ended and persisted:
        try:
            if owner.ca_path is not None:
                owner.ca_path.unlink(missing_ok=True)
            if owner.attempt_path is not None:
                owner.attempt_path.unlink(missing_ok=True)
                fresh_launch._sync_dir(owner.attempt_path.parent)
            owner.completed = True
            return
        except OSError:
            pass
    # A durable cleanup record already excludes admission. This compatibility
    # marker is supplementary, never the sole crash/disk-failure protection.
    kit_msb.hc_write(owner.name, "fresh-quarantine", "1")
    raise fresh_launch._refuse("foreground cleanup unconfirmed; durable attempt retained")
