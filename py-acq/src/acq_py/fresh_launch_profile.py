"""Profile, mounted-input and public-CA validation for fresh preparation.

Keeping host-authoritative validation together separates it from foreground
ownership and process handoff without changing the preparation policy. Helper
calls use the fresh_launch facade to preserve the existing replaceable seams
used by session dispatch and its tests.
"""

from __future__ import annotations

import copy
import json
import os
import re
import stat
import time
import uuid
from pathlib import Path

from . import (
    errors,
    fresh_inputs,
    fresh_launch,
    kit_msb,
    kits,
    kitspec,
    msb,
    msb_preparation,
    provider_input,
    security,
)
from .runtime_preparation import PreparationError


def _refuse(message: str) -> msb.MsbError:
    return msb.MsbError(errors.VALIDATION_FAILED, message,
                        "verify the packaged profile, MSB mounts and interception CA; recreate if necessary")


def existing_profile(name: str, record: dict) -> None:
    """Check recorded selection before any resume, heal, or guest command."""
    from .commands.common import OPENCODE_DEVENV_IMAGE

    try:
        with kits.recorded_provider_selection("msb", name):
            refs, extras = kit_msb.cli_kits_read(name)
            selection = kit_msb.selection_for("opencode", refs,
                                             image_is_default=record.get("image") == OPENCODE_DEVENV_IMAGE,
                                             extras=extras)
            kit_msb.require_fresh_profile(selection,
                                         image_is_default=record.get("image") == OPENCODE_DEVENV_IMAGE)
    except (kits.ProviderSelectionError, kitspec.KitSelectionError):
        raise fresh_launch._refuse("recorded fresh profile selection is unavailable") from None


def terminal_refusal() -> msb.MsbError:
    return msb.MsbError(errors.UNSUPPORTED,
                        "this command is unsupported for the fresh plain OpenCode profile",
                        "use 'acq create' with the supported plain profile for detached provisioning; "
                        "bounded noninteractive 'acq exec' requires fresh admission and the authenticated SDK payload. "
                        "MSB interactive run/attach/shell remain unqualified. "
                        "See docs/howto/python-interactive-limits.md")


def require_session_backend() -> None:
    """Session-only qualification; no new floor for create/start/stop or SBX."""
    try:
        msb_preparation._capabilities(tuple(msb.msb_command()), time.monotonic() + 15)
    except (PreparationError, OSError):
        raise msb.MsbError(errors.UNSUPPORTED,
            "MSB sessions require the qualified MSB 0.8.4 acknowledgment contract",
            "upgrade to MSB 0.8.4; native acknowledgment qualification remains outstanding") from None


def _session_instance(name: str) -> str:
    held = msb.held_read(name).instance
    if held is not None:
        return held
    return fresh_launch._native_session_instance(name)


def session_instance_matches(name: str, expected: str) -> bool:
    """A legacy record may acquire a held token during readiness, not a new VM.

    Preserve its original native creation identity through that promotion. A
    held-token snapshot still requires exact equality, including replacement.
    """
    if expected.startswith("native:"):
        return fresh_launch._native_session_instance(name) == expected
    return fresh_launch._session_instance(name) == expected


def _native_session_instance(name: str) -> str:
    # Old host records need not be rewritten merely to open a legacy session.
    # Native creation identity supplies the replacement guard when the acq-held
    # token is absent. Read under the same lifecycle lock as selection/cleanup.
    try:
        raw = msb_preparation._control(tuple(msb.msb_command()),
            ["inspect", name, "--format", "json"], time.monotonic() + 15)
        doc = json.loads(raw, object_pairs_hook=msb_preparation._unique,
                         parse_constant=msb_preparation._constant)
        if (not isinstance(doc, dict) or doc.get("name") != name
                or not isinstance(doc.get("created_at"), str) or not doc["created_at"]):
            raise ValueError
        return "native:" + doc["created_at"]
    except (ValueError, TypeError, OSError):
        raise fresh_launch._refuse("foreground session instance identity is unavailable") from None


def session_guard_locked(name: str) -> None:
    """Reject quarantine/abandonment before any guest setup, including legacy."""
    try:
        fresh_launch._admission_attempts(name)
    except (PreparationError, OSError, ValueError, TypeError, KeyError):
        raise fresh_launch._refuse("foreground attempt admission could not be verified") from None
    if kit_msb.hc_has(name, "fresh-quarantine"):
        raise fresh_launch._refuse("session is quarantined; remove and recreate the sandbox")


def _inspect(name: str) -> dict:
    command = tuple(msb.msb_command())
    raw = msb_preparation._control(command, ["inspect", name, "--format", "json"], time.monotonic() + 15)
    try:
        document = json.loads(raw, object_pairs_hook=msb_preparation._unique,
                              parse_constant=msb_preparation._constant)
        if (type(document) is not dict or document.get("name") != name
                or document.get("status") != "Running" or document.get("pending_changes") != []
                or not isinstance(document.get("created_at"), str)
                or type(document.get("active_config")) is not dict):
            raise ValueError
        return document
    except (ValueError, RecursionError):
        raise fresh_launch._refuse("fresh preparation requires an unambiguous running backend instance") from None


def _mounted_inputs(name: str, document: dict) -> fresh_inputs.PreparedInputs:
    from .commands.common import OPENCODE_DEVENV_IMAGE

    active = document["active_config"]
    if (active.get("image", {}).get("Oci", {}).get("reference") != OPENCODE_DEVENV_IMAGE
            or active.get("deployment_profile") != "single_tenant"):
        raise fresh_launch._refuse("backend image or deployment profile differs from the plain packaged profile")
    env = active.get("env")
    if not isinstance(env, list):
        raise fresh_launch._refuse("backend provider-input environment is unavailable")
    roots = [entry.get("value") for entry in env
             if isinstance(entry, dict) and entry.get("key") == provider_input.ROOT_ENV]
    if len(roots) != 1 or not isinstance(roots[0], str):
        raise fresh_launch._refuse("backend provider-input root is missing or ambiguous")
    entries = msb._inspect_mounts(json.dumps(document))
    mounts = [mount for guest, mount in entries if guest == roots[0]]
    if len(mounts) != 1 or not isinstance(mounts[0].get("host"), str):
        raise fresh_launch._refuse("backend provider-input source is missing or ambiguous")
    inputs = fresh_inputs.read_existing(name, Path(mounts[0]["host"]))
    if inputs.guest_root != roots[0]:
        raise fresh_launch._refuse("backend provider-input generation differs from its mounted source")
    msb._check_ro_mount(entries, inputs.guest_root, [str(inputs.generation)])
    msb._check_ro_mount(entries, security.HOST_CONFIG_GUEST_DIR,
                        [str(security.host_config_dir(name))])
    return inputs


def _ca_source(name: str, document: dict) -> Path:
    """Resolve only the host original public cert; never inspect/read a key."""
    home = resolved_home(name, document)
    tls = document["active_config"]["network"]["tls"]
    if (tls.get("enabled") is not True or tls.get("verify_upstream") is not True
            or tls.get("bypass") != [] or tls.get("scoped_verify_upstream") != []):
        raise fresh_launch._refuse("fresh preparation requires verified TLS interception")
    custom = tls["intercept_ca"].get("cert_path")
    if custom is not None:
        source = Path(custom)
    else:
        source = home / "tls/ca.crt"
    storage = Path(document["storage"]["path"])
    if (not source.is_absolute() or source.name == "ca.key" or source.is_relative_to(storage)
            or ".." in source.parts or source.as_posix() != str(source)):
        raise fresh_launch._refuse("interception CA is not an approved host public source")
    # Never adopt a certificate under a guest-writable host mount.
    for _guest, mount in msb._inspect_mounts(json.dumps(document)):
        host = mount.get("host")
        if isinstance(host, str) and source.is_relative_to(Path(host)):
            raise fresh_launch._refuse("interception CA source overlaps a guest mount")
    return source


def resolved_home(name: str, document: dict) -> Path:
    """Validate the catalog destination independently of the selected public CA."""
    value = document['storage']['path']
    if type(value) is not str:
        raise fresh_launch._refuse('backend storage home unavailable')
    storage = Path(value)
    if (not storage.is_absolute() or '..' in storage.parts or str(storage) != value
            or storage.name != name or storage.parent.name != 'sandboxes'):
        raise fresh_launch._refuse('backend storage does not establish the resolved MSB home')
    home = storage.parent.parent
    for part in (home, *home.parents):
        if part.is_symlink():
            raise fresh_launch._refuse('backend storage home contains a symlink')
    override = os.environ.get('MSB_HOME')
    if override is not None and Path(override) != home:
        raise fresh_launch._refuse('MSB home override and backend storage disagree')
    return home


def _public_ca(source: Path) -> bytes:
    """Bounded no-follow public certificate read, including every ancestor."""
    if not source.is_absolute() or ".." in source.parts:
        raise fresh_launch._refuse("interception CA is not an approved host public source")
    for path in (source, *source.parents):
        info = path.lstat()
        if (stat.S_ISLNK(info.st_mode) or info.st_mode & 0o022
                or info.st_uid not in (0, os.getuid())):
            raise fresh_launch._refuse("interception CA source or ancestor is unsafe")
    # Host paths are operator-chosen, not packaged inventory identifiers. Keep
    # the descriptor-relative traversal without imposing the inventory alphabet.
    raw = fresh_inputs._read_parts(Path("/"), list(source.parts[1:]), fresh_launch._CA_LIMIT)
    # A public-only PEM, never a mixed cert/key file. TLS itself validates trust.
    cert = rb"-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*"
    if not raw or re.fullmatch(rb"(?:" + cert + rb")+", raw) is None:
        raise fresh_launch._refuse("interception CA source is not a bounded public-only certificate")
    return raw


def _stage_ca(name: str, raw: bytes) -> str:
    # This is runtime host state, never repository content or guest readback.
    root = security.host_config_dir(name)
    if root.is_symlink() or not root.is_dir():
        raise fresh_launch._refuse("trusted host-config directory is unavailable")
    target = root / ("preparation-ca-" + uuid.uuid4().hex + ".crt")
    provider_input._copy_out(raw, target, 0o444)
    return security.HOST_CONFIG_GUEST_DIR + "/" + target.name


def _binding_snapshot(name: str, *, usai: bool = True):
    held = msb.held_read(name)
    snapshot = msb.held_apply_snapshot(name, store_locked=True)
    current = snapshot.services.get("usai")
    binding = held.bindings.get("USAI_API_KEY")
    if not usai:
        if not held.complete or not snapshot.instance or binding is not None:
            raise fresh_launch._refuse("provider-NONE profile requires an instance with no USAi binding")
        return copy.deepcopy((snapshot, held.bindings))
    if (not held.complete or not snapshot.instance or current is None or current.current is None
            or current.current.env != "USAI_API_KEY" or current.current.host != "api.gsa.usai.gov"
            or binding is None or binding.get("service") != "usai"
            or binding.get("host") != "api.gsa.usai.gov"):
        raise fresh_launch._refuse("fresh preparation requires the current USAi instance and binding")
    # Unknown revisions remain unknown. Live success, not applied status, gates.
    return copy.deepcopy((snapshot, held.bindings))


def _active_binding(document: dict, *, usai: bool = True) -> None:
    entries = document["active_config"]["network"]["secrets"]["secrets"]
    if not isinstance(entries, list):
        raise fresh_launch._refuse("backend secret bindings unavailable")
    matches = [entry for entry in entries if isinstance(entry, dict) and entry.get("env_var") == "USAI_API_KEY"]
    if not usai:
        if matches:
            raise fresh_launch._refuse("provider-NONE profile unexpectedly has an active USAi binding")
        return
    if len(matches) != 1:
        raise fresh_launch._refuse("backend USAi binding is missing or ambiguous")
    entry = matches[0]
    if any(other is not entry and isinstance(other, dict)
           and ({"exact": "api.gsa.usai.gov"} in other.get("allowed_hosts", [])
                or other.get("placeholder") == "$MSB_USAI_API_KEY") for other in entries):
        raise fresh_launch._refuse("backend USAi routing or placeholder is ambiguous")
    if (entry.get("allowed_hosts") != [{"exact": "api.gsa.usai.gov"}]
            or entry.get("require_tls_identity") is not True
            or entry.get("placeholder") != "$MSB_USAI_API_KEY"
            or entry.get("source") != {"kind": "env", "var": "USAI_API_KEY"}
            or entry.get("passthrough_hosts") != []
            or entry.get("substitution") != {"headers": True, "body": False, "query": False}):
        raise fresh_launch._refuse("backend USAi binding differs from the selected routing")
