"""Fresh target-VM preparation for the plain packaged terminal profile.

The caller holds the lifecycle lock; preparation additionally holds the shared
store lock. Guest completion is operational evidence, never host routing or
credential authority (ADR-0078). No result survives this call or permits reuse.
This facade preserves helper names while ownership and profile validation live
in cohesive modules separate from admission and process handoff.
"""

from __future__ import annotations

import copy
import errno as errno
import json as json
import os as os
import re as re
import signal
import stat as stat
import subprocess
import sys as sys
import threading as threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass as dataclass
from pathlib import Path as Path

from . import (
    errors as errors,
)
from . import (
    fresh_inputs,
    hostexec,
    kit_msb,
    kits,
    kitspec,
    msb,
    msb_preparation,
    sdk_guest_preparation,
    security,
    state,
)
from . import (
    lock as lock,
)
from . import (
    provider_input as provider_input,
)
from .fresh_launch_ownership import (
    LaunchOwnership as LaunchOwnership,
)
from .fresh_launch_ownership import _admission_attempts as _admission_attempts
from .fresh_launch_ownership import _attempts as _attempts
from .fresh_launch_ownership import _begin_attempt as _begin_attempt
from .fresh_launch_ownership import _end_guest as _end_guest
from .fresh_launch_ownership import _end_host as _end_host
from .fresh_launch_ownership import _owns_current_attempt as _owns_current_attempt
from .fresh_launch_ownership import _release_launch as _release_launch
from .fresh_launch_ownership import _release_locked as _release_locked
from .fresh_launch_ownership import _sync_dir as _sync_dir
from .fresh_launch_ownership import _terminal_job as _terminal_job
from .fresh_launch_ownership import _write_attempt as _write_attempt
from .fresh_launch_ownership import own_launch as own_launch
from .fresh_launch_profile import _active_binding as _active_binding
from .fresh_launch_profile import _binding_snapshot as _binding_snapshot
from .fresh_launch_profile import _ca_source as _ca_source
from .fresh_launch_profile import _inspect as _inspect
from .fresh_launch_profile import _mounted_inputs as _mounted_inputs
from .fresh_launch_profile import _native_session_instance as _native_session_instance
from .fresh_launch_profile import _public_ca as _public_ca
from .fresh_launch_profile import _refuse as _refuse
from .fresh_launch_profile import _session_instance as _session_instance
from .fresh_launch_profile import _stage_ca as _stage_ca
from .fresh_launch_profile import existing_profile as existing_profile
from .fresh_launch_profile import require_session_backend as require_session_backend
from .fresh_launch_profile import resolved_home as resolved_home
from .fresh_launch_profile import session_guard_locked as session_guard_locked
from .fresh_launch_profile import session_instance_matches as session_instance_matches
from .fresh_launch_profile import terminal_refusal as terminal_refusal
from .runtime_preparation import InvocationIdentity, PreparationError, require_current

GLOBAL_CONFIG = "/home/agent/.config/opencode"
_CA_LIMIT = 2 * 1024 * 1024

def admit_legacy_locked(name: str, record: dict | None, workspace: str | None,
                        env: list[str], *, ownership: LaunchOwnership, json_mode: bool,
                        guest_command: list[str], tty: bool | None, shell_env: bool,
                        selection_check: Callable[[], None]) -> LaunchOwnership:
    """Only foreground ownership/ack; no provider/profile/CA preparation."""
    session_guard_locked(name)
    expected_record = copy.deepcopy(record)
    expected_instance = _session_instance(name)

    def recheck() -> None:
        selection_check()
        if (state.record_read("msb", name) != expected_record
                or _session_instance(name) != expected_instance
                or kit_msb.hc_has(name, "fresh-quarantine")):
            raise _refuse("foreground session record or instance changed")

    try:
        _acknowledge_foreground(name, workspace, env, recheck, json_mode=json_mode,
            ownership=ownership, guest_command=guest_command, tty=tty, shell_env=shell_env)
        return ownership
    except (PreparationError, OSError, ValueError, KeyError, TypeError):
        if ownership.termination is not None:
            raise ownership.termination from None
        raise _refuse("foreground session acknowledgment failed") from None


def prepare_locked(name: str) -> None:
    """Current-invocation live refresh before lifecycle success; no launch lease."""
    try:
        with msb.store_shared():
            with _prepare_locked(name):
                pass
    except (PreparationError, fresh_inputs.FreshInputsError, ValueError, KeyError,
            TypeError, AttributeError, OSError, kits.ProviderSelectionError, kitspec.KitSelectionError) as exc:
        if isinstance(exc, msb_preparation.CleanupUnconfirmed):
            kit_msb.hc_write(name, "fresh-quarantine", "1")
            raise _refuse("fresh preparation cleanup is unconfirmed; stop/remove the sandbox before retry") from None
        raise _refuse("fresh target-guest preparation failed; no lifecycle success or launch admitted") from None


@contextmanager
def _prepare_locked(name: str) -> Iterator[tuple[Callable[[], None], str]]:
    session_guard_locked(name)
    before = _inspect(name)
    inputs = _mounted_inputs(name, before)
    _active_binding(before, usai=inputs.usai)
    # Persisted provider selection, not a guest inventory or a stale receipt,
    # determines whether this invocation is USAi or explicit NONE.
    with kits.recorded_provider_selection("msb", name):
        refs, extras = kit_msb.cli_kits_read(name)
        selection = kit_msb.selection_for("opencode", refs, image_is_default=True, extras=extras)
        # _mounted_inputs has already checked the exact image against the pin.
        kit_msb.require_fresh_profile(selection, image_is_default=True)
        if any(entry.role == "provider" for entry in selection.kits) != inputs.usai:
            raise _refuse("mounted generation differs from the selected provider profile")
    binding = _binding_snapshot(name, usai=inputs.usai)
    source = _ca_source(name, before)
    certificate = _public_ca(source)
    ca = _stage_ca(name, certificate)
    instance = binding[0].instance
    if instance is None:
        raise _refuse("missing sandbox instance")
    identity = InvocationIdentity(uuid.uuid4().hex, instance,
                                  inputs.generation.name, inputs.routing_digest,
                                  inputs.artifact_sha256, inputs.base_config_sha256)
    def recheck() -> None:
        after = _inspect(name)
        if (before["created_at"] != after["created_at"]
                or before["active_config"] != after["active_config"]
                or _mounted_inputs(name, after) != inputs or _binding_snapshot(name, usai=inputs.usai) != binding
                or _ca_source(name, after) != source or _public_ca(source) != certificate):
            raise _refuse("fresh preparation identity, bindings, mounts or CA changed")

    try:
        result = sdk_guest_preparation.run_preparation(
            name, identity, node=msb_preparation.PROFILE_NODE, artifact=inputs.guest_artifact,
            provider_root=inputs.guest_root, global_dir=GLOBAL_CONFIG,
            base_config=inputs.guest_base_config, ca_bundle=ca, usai=inputs.usai, recheck=recheck,
            target_home=str(resolved_home(name, before)),
            target_id="",  # CLI inspection has no native id; capture it through the SDK.
        )
        recheck()
        require_current(result, identity)
        yield recheck, ca
    finally:
        (security.host_config_dir(name) / ca.rsplit("/", 1)[1]).unlink(missing_ok=True)


def admit_locked(name: str, workspace: str | None, env: list[str], *, json_mode: bool,
                  ownership: LaunchOwnership, agent_args: list[str] | None = None,
                  guest_command: list[str] | None = None, tty: bool | None = None,
                  selection_check: Callable[[], None] | None = None) -> LaunchOwnership:
    """Prepare then acknowledge foreground launch while both locks are held.

    Foreground stdio is connected before the harness can emit anything. The
    caller releases the lifecycle lock before wait_admitted; no detached replay.
    """
    if agent_args:
        raise terminal_refusal()
    if ownership.name != name or ownership.spawned or ownership.ca_path is not None:
        raise _refuse("invalid foreground cleanup ownership")
    try:
        with msb.store_shared():
            with _prepare_locked(name) as (recheck, ca):
                def checked() -> None:
                    if selection_check is not None:
                        selection_check()
                    recheck()
                # A distinct attempt-private public copy survives the preparation
                # context until foreground completion. Never hand the harness
                # the backend's inaccessible/writable runtime-state CA path.
                source = security.host_config_dir(name) / ca.rsplit("/", 1)[1]
                public = fresh_inputs._read(source.parent, source.name, _CA_LIMIT)
                session_ca = _stage_ca(name, public)
                retained = security.host_config_dir(name) / session_ca.rsplit("/", 1)[1]
                ownership.ca_path = retained
                session_env = [entry for entry in env if entry.split("=", 1)[0] not in
                               ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "NODE_TLS_REJECT_UNAUTHORIZED")]
                session_env += ["NODE_EXTRA_CA_CERTS=" + session_ca, "SSL_CERT_FILE=" + session_ca,
                                "NODE_TLS_REJECT_UNAUTHORIZED=1"]
                _acknowledge_foreground(name, workspace, session_env, checked,
                                        json_mode=json_mode, ownership=ownership,
                                        guest_command=guest_command, tty=tty)
                return ownership
    except (PreparationError, fresh_inputs.FreshInputsError, ValueError, KeyError, TypeError, AttributeError, OSError,
            kits.ProviderSelectionError, kitspec.KitSelectionError) as exc:
        if ownership.termination is not None:
            raise ownership.termination from None
        if isinstance(exc, msb_preparation.CleanupUnconfirmed):
            kit_msb.hc_write(name, "fresh-quarantine", "1")
        raise _refuse("fresh preparation or foreground launch acknowledgment failed; no launch success reported") from None
    except BaseException:
        # Preserve termination even if a context finalizer replaced it with an
        # adapter error not covered by the ordinary conversion above.
        if ownership.termination is not None:
            raise ownership.termination from None
        raise


def _launch_inventory(command: tuple[str, ...], name: str, deadline: float) -> list[dict]:
    return msb_preparation._inventory(msb_preparation._control(
        command, ["jobs", "--all", "--limit", str(msb_preparation.MAX_JOBS), "--format", "json", name], deadline))


class ForegroundTransportUnqualified(msb.MsbError):
    """No evidenced interactive control handle: refuse before any host spawn."""


def interactive_refusal() -> ForegroundTransportUnqualified:
    """One diagnostic for early admission and the final transport defense."""
    return ForegroundTransportUnqualified(errors.UNSUPPORTED,
        "foreground SDK transport is unqualified; MSB run/attach/shell are unsupported",
        "use 'acq create' for detached provisioning or 'acq exec NAME -- CMD...' for bounded "
        "noninteractive execution on MSB 0.8.4 with the authenticated SDK payload; "
        "exec has no interactive stdin or TTY. See docs/howto/python-interactive-limits.md")


def require_interactive_backend() -> None:
    """Refuse before effects, preserving the separate session-version diagnostic.

    Do not fold this into require_session_backend: bounded SDK exec shares that
    prerequisite, not this unqualified interactive transport (ADR-0082).
    """
    require_session_backend()
    raise interactive_refusal()


def _acknowledge_foreground(name: str, workspace: str | None, env: list[str], recheck: Callable[[], None],
                              *, json_mode: bool, ownership: LaunchOwnership,
                              guest_command: list[str] | None = None, tty: bool | None = None,
                              shell_env: bool = True) -> None:
    raise interactive_refusal()


def _unqualified_cli_foreground(name: str, workspace: str | None, env: list[str], recheck: Callable[[], None],
                             *, json_mode: bool, ownership: LaunchOwnership,
                             guest_command: list[str] | None = None, tty: bool | None = None,
                             shell_env: bool = True) -> None:
    command = tuple(msb.msb_command())
    deadline = time.monotonic() + 15
    previous = _launch_inventory(command, name, deadline)
    if len(previous) >= msb_preparation.MAX_JOBS:
        raise _refuse("managed-job inventory has no room for unambiguous launch acknowledgment")
    nonce = "acq-launch-" + uuid.uuid4().hex
    # User exec argv remains separate positional data, never shell source or
    # authority for host configuration. The fixed wrapper only execs "$@".
    payload = ["/usr/local/bin/opencode", "--standalone"] if guest_command is None else guest_command
    if not payload or any(not isinstance(arg, str) or "\0" in arg for arg in payload):
        raise _refuse("invalid foreground guest command")
    guest = ["/bin/sh", "-c", 'exec "$@"', nonce, *payload]
    host_stdin_tty = hostexec.stdin_is_tty()
    tty = host_stdin_tty if tty is None else tty
    flags = ["exec", "--tty" if tty else "--no-tty", "-u", "agent"]
    if not tty:
        # Native non-TTY exec otherwise buffers output until exit, even with
        # inherited host fds. Native streaming rejects terminal stdin unless
        # explicitly closed; noninteractive exec historically supplies EOF in
        # that case. Keep actual piped input connected.
        flags += ["--stream"]
        if host_stdin_tty:
            flags += ["--no-stdin"]
    directory = msb.start_directory(name) or workspace
    if directory:
        flags += ["-w", msb._guest_path(directory)]
    entries = ["HOME=/home/agent"]
    if shell_env:
        entries += ["SHELL=" + msb.agent_shell(name)]
    if tty:
        entries += hostexec.terminal_env()
    entries += env  # Preserve legacy precedence: explicit/kit entries are last.
    for entry in entries:
        flags += ["-e", entry]
    recheck()
    ownership.command, ownership.argv, ownership.tty = command, tuple(guest), tty
    _begin_attempt(ownership)
    # Match hostexec.run_foreground: capture whole-job SIGINT before spawn,
    # including the acknowledgment/handoff interval. Never SIG_IGN the child.
    hostexec._interrupted = False
    ownership.interrupt_handler = hostexec._hold_interrupt()
    ownership.interrupt_held = ownership.interrupt_handler is not None
    ownership.spawned = True
    try:
        ownership.registering = True
        try:
            ownership.proc = subprocess.Popen([*command, *flags, name, "--", *guest], stdout=2 if json_mode else None)
        finally:
            # Caught signals reset to default at exec; blocked masks would be
            # inherited. Defer exceptions only until handle registration ends.
            ownership.registering = False
    except OSError:
        # Synchronous Popen failure returned no process and cannot have admitted
        # a guest job. Retire the pending attempt while the caller STILL owns
        # the lifecycle lock. Reacquiring later may itself need an unavailable
        # host executable; unlike lost acknowledgment, no backend reconciliation
        # is needed for this confirmed pre-child failure.
        ownership.spawned = False
        _release_locked(ownership)
        raise
    finally:
        if ownership.termination is not None:
            raise ownership.termination
    old = {item["id"] for item in previous}
    while time.monotonic() < deadline:
        matches = [item for item in _launch_inventory(command, name, deadline)
                   if item["id"] not in old and item.get("command") == guest]
        if len(matches) > 1:
            raise _refuse("foreground launch acknowledgment is ambiguous")
        if matches:
            item = matches[0]
            if (item.get("version") != 1 or item.get("tty") is not tty
                    or item.get("state") not in ("running", "exited")
                    or not isinstance(item.get("runtime_boot_id"), str)
                    or msb_preparation._BOOT.fullmatch(item["runtime_boot_id"]) is None
                    or item.get("failure") is not None or item.get("error") is not None
                    or item.get("timed_out") is not False):
                raise _refuse("foreground launch acknowledgment is malformed")
            ownership.job, ownership.boot = item["id"], item["runtime_boot_id"]
            _terminal_job(ownership, deadline)  # validate exact foreground job, including terminal fields
            recheck()
            _write_attempt(ownership, "active")
            return
        time.sleep(0.05)
    raise _refuse("foreground launch was not acknowledged before the deadline; cleanup may require quarantine")


def wait_admitted(admitted: LaunchOwnership) -> int:
    """Keep inherited terminal input/output and child status, outside locks."""
    proc = admitted.proc
    if proc is None:
        raise _refuse("foreground launch has no acknowledged process")
    # Normally installed before spawn; standalone test callers may arrive here
    # without it. Do not reset an interrupt observed during acknowledgment.
    if not admitted.interrupt_held:
        hostexec._interrupted = False
        admitted.interrupt_handler = hostexec._hold_interrupt()
        admitted.interrupt_held = admitted.interrupt_handler is not None
    previous = admitted.interrupt_handler
    try:
        code = proc.wait()
        _release_launch(admitted)
        if not admitted.completed:
            message = ("foreground instance was retired; old guest completion remains unconfirmed; replacement untouched"
                       if admitted.retired else "foreground completion is unconfirmed; durable exclusion retained")
            raise _refuse(message)
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)
            admitted.interrupt_held = False
    if code == -signal.SIGINT and hostexec._interrupted and previous is not None:
        hostexec._die_of_interrupt()
    return hostexec.exit_status(code)
