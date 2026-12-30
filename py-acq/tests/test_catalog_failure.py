"""Provisioning needs positive inventory evidence, not a failed absence check.

Tier-2 regressions (ADR-0058/0059/0076): real CLI, locks, adapters and records,
with failures injected only at the backend transport boundary. These synthetic
observations do not qualify native MSB or SBX behavior.
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
from pathlib import Path

import pytest

from acq_py import (
    cli,
    errors,
    kit_msb,
    kit_sbx,
    kits,
    msb,
    provider_input,
    sbx,
    security,
    ssh_agent,
    state,
)
from acq_py.commands import lifecycle
from fresh_fixture import qualified_session_fixture

pytestmark = pytest.mark.provider_key


def _invoke(capsys, backend, command, workspace):
    rc = cli.main([
        "--backend", backend, command, "shell", str(workspace), "--name", "box", "--json",
    ])
    output = capsys.readouterr()
    return rc, json.loads(output.out), output.err


def _environment(monkeypatch, tmp_path, backend):
    monkeypatch.setenv(f"ACQ_{backend.upper()}_BIN", "__stub__")
    monkeypatch.setenv(f"ACQ_{backend.upper()}_INSTALLED", "1")
    monkeypatch.setenv(f"{backend.upper()}_HOME", str(tmp_path / backend))
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.8.4")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.51.0")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return workspace


def _artifact_paths(tmp_path, backend):
    paths = {
        "state": state.record_path(backend, "box"),
        "provenance": kits._provenance_path(backend, "box"),
        "kit": kits._kit_applied_path(backend, "box"),
        "cli_kits": kit_msb._cli_kits_path("box", backend),
        "provider": provider_input.input_root(backend, "box"),
        "host_config": (security if backend == "msb" else kit_sbx).host_config_dir("box"),
        "catalog": tmp_path / backend / (".microsandbox" if backend == "msb" else ".docker-sbx") / "catalog.json",
    }
    if backend == "msb":
        paths["held"] = msb.held_path("box")
    return paths


def _snapshot(paths):
    """Include missing entries, link targets and directory membership, not just files."""
    result = {}
    for label, root in paths.items():
        entries = [root, *sorted(root.rglob("*"))] if root.is_dir() and not root.is_symlink() else [root]
        for path in entries:
            key = (label, str(path.relative_to(root)))
            if path.is_symlink():
                result[key] = ("link", os.readlink(path))
            elif path.is_file():
                result[key] = ("file", path.read_bytes())
            elif path.is_dir():
                result[key] = ("directory",)
            else:
                result[key] = ("missing",)
    return result


def _existing(monkeypatch, tmp_path, capsys, backend):
    workspace = _environment(monkeypatch, tmp_path, backend)
    rc, doc, err = _invoke(capsys, backend, "create", workspace)
    assert rc == 0, (doc, err)
    paths = _artifact_paths(tmp_path, backend)
    assert paths["state"].is_file() and paths["provenance"].is_file()
    if os.name == "posix":
        assert (paths["provider"] / "current").exists()
    if backend == "msb":
        assert msb.held_read("box").bindings
        if os.name == "posix":
            # No real socket or credential is involved. Widen only the path-length
            # seam: this fixture checks link preservation, not socket transport.
            monkeypatch.setattr(ssh_agent, "SUN_PATH_MAX", 4096)
            link = ssh_agent.link_path("box")
            assert link is not None
            paths["ssh_link"] = Path(link)
            paths["ssh_link"].parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            paths["ssh_link"].symlink_to(tmp_path / "synthetic-agent.sock")
        qualified_session_fixture(monkeypatch)
    return workspace, paths, _snapshot(paths)


def _observe(monkeypatch):
    """Record real side effects, including writes later rolled back by cleanup."""
    events = []

    def watch(module, name, label):
        original = getattr(module, name)

        @functools.wraps(original)
        def observed(*args, **kwargs):
            events.append(label)
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, observed)

    for name in ("_onboarding", "_scope_advice", "_preflight_new", "_new_msb_sandbox",
                 "_new_sbx_sandbox", "_clear_host_records", "_forget_scoped_token"):
        watch(lifecycle, name, name)
    for module, names in (
        (state, ("record_write", "record_remove")),
        (msb, ("held_save", "held_forget", "_forget_instance")),
        (provider_input, ("prepare", "publish", "discard", "remove")),
        (ssh_agent, ("link_remove",)),
    ):
        for name in names:
            watch(module, name, f"{module.__name__}.{name}")
    return events


def _inventory(monkeypatch, backend, failure, *, active=True, recovers=False):
    adapter = msb if backend == "msb" else sbx
    original = adapter._run
    listing = "list" if backend == "msb" else "ls"
    probe = {"active": active, "failures": 0, "calls": []}

    def transport(argv, **kwargs):
        probe["calls"].append(tuple(argv))
        if argv[0] == listing and probe["active"]:
            probe["failures"] += 1
            if recovers:
                probe["active"] = False
            if failure == "timeout":
                assert kwargs.get("timeout", 0) > 0
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            return subprocess.CompletedProcess(argv, 1, "", "synthetic-private-catalog-diagnostic")
        return original(argv, **kwargs)

    monkeypatch.setattr(adapter, "_run", transport)
    return probe


def _assert_refusal(result, backend, failure):
    rc, doc, err = result
    assert rc == 1, (doc, err)
    assert "data" not in doc
    assert doc["error"]["code"] == (errors.TIMEOUT if failure == "timeout" else errors.FAILURE)
    message = doc["error"]["message"].lower()
    assert backend in message and ("list" in message or "ls" in message or "inspect" in message)
    assert "retry" in doc["error"]["remediation"].lower()
    assert "synthetic-private-catalog-diagnostic" not in json.dumps(doc) + err


def _assert_no_mutation(events, probe):
    # Read-only advice/planning before a healthy preflight's locked recheck is
    # allowed; provisioning and cleanup are not, even if final bytes match.
    allowed = {"_scope_advice", "_preflight_new", "_onboarding"}
    assert [event for event in events if event not in allowed] == []
    mutating = {"create", "remove", "rm", "stop", "start", "modify", "exec", "copy", "cp", "run", "secret"}
    assert [argv for argv in probe["calls"] if argv[0] in mutating] == []


@pytest.mark.parametrize("backend", ["msb", "sbx"])
@pytest.mark.parametrize("command", ["create", "run"])
@pytest.mark.parametrize("failure", ["nonzero", "timeout"])
@pytest.mark.parametrize("recovers", [False, True], ids=["persistent", "next-list-healthy"])
def test_failed_preflight_refuses_before_onboarding_and_preserves_records(
    monkeypatch, tmp_path, capsys, backend, command, failure, recovers,
):
    workspace, paths, before = _existing(monkeypatch, tmp_path, capsys, backend)
    events = _observe(monkeypatch)
    probe = _inventory(monkeypatch, backend, failure, recovers=recovers)

    result = _invoke(capsys, backend, command, workspace)

    # Check preservation before the error vocabulary so lost records cannot be
    # hidden by an incidental later error (or by timeout at the locked recheck).
    assert _snapshot(paths) == before
    assert events == [], "unknown inventory must not reach onboarding, scope advice, provisioning or cleanup"
    _assert_no_mutation(events, probe)
    assert probe["failures"] == 1, "do not swallow or silently retry failed preflight inventory"
    _assert_refusal(result, backend, failure)


@pytest.mark.parametrize("backend", ["msb", "sbx"])
@pytest.mark.parametrize("command", ["create", "run"])
@pytest.mark.parametrize("failure", ["nonzero", "timeout"])
def test_healthy_preflight_failed_locked_recheck_preserves_records(
    monkeypatch, tmp_path, capsys, backend, command, failure,
):
    workspace, paths, before = _existing(monkeypatch, tmp_path, capsys, backend)
    events = _observe(monkeypatch)
    probe = _inventory(monkeypatch, backend, failure, active=False)
    method = "_create_locked" if command == "create" else "_run_prepare_locked"
    original = getattr(lifecycle, method)
    boundary = []

    @functools.wraps(original)
    def inventory_fails_under_lock(*args, **kwargs):
        # The healthy catalog really contained box. Inject the outage precisely
        # at the locked provisioning decision, not at a guessed list call count.
        assert probe["calls"] and probe["failures"] == 0
        boundary.append(len(events))
        probe["active"] = True
        return original(*args, **kwargs)

    monkeypatch.setattr(lifecycle, method, inventory_fails_under_lock)
    result = _invoke(capsys, backend, command, workspace)

    assert len(boundary) == 1, "must reach the locked recheck after healthy preflight"
    assert _snapshot(paths) == before
    assert events[boundary[0]:] == [], "failed locked inventory must not provision, mutate or clean up"
    assert "_onboarding" not in events, "a healthy existing name does not need new-sandbox onboarding"
    _assert_no_mutation(events, probe)
    assert probe["failures"] >= 1
    _assert_refusal(result, backend, failure)


@pytest.mark.parametrize("backend", ["msb", "sbx"])
def test_healthy_duplicate_create_preserves_existing_records(monkeypatch, tmp_path, capsys, backend):
    workspace, paths, before = _existing(monkeypatch, tmp_path, capsys, backend)
    events = _observe(monkeypatch)
    probe = _inventory(monkeypatch, backend, "nonzero", active=False)

    rc, doc, err = _invoke(capsys, backend, "create", workspace)

    assert rc == 1, (doc, err)
    assert doc["error"]["code"] == errors.SANDBOX_EXISTS
    assert _snapshot(paths) == before
    assert events == []
    _assert_no_mutation(events, probe)
    assert probe["calls"] and probe["failures"] == 0


@pytest.mark.parametrize("backend", ["msb", "sbx"])
def test_healthy_absence_allows_first_create(monkeypatch, tmp_path, capsys, backend):
    workspace = _environment(monkeypatch, tmp_path, backend)
    probe = _inventory(monkeypatch, backend, "nonzero", active=False)

    rc, doc, err = _invoke(capsys, backend, "create", workspace)

    assert rc == 0, (doc, err)
    assert doc["data"]["name"] == "box" and doc["data"]["backend"] == backend
    assert sum(argv[0] == "create" for argv in probe["calls"]) == 1
    assert probe["failures"] == 0
    assert state.record_read(backend, "box")["agent"] == "shell"
    if backend == "msb":
        assert msb.held_read("box").bindings


def _eligible_recreate(monkeypatch, tmp_path, capsys):
    _workspace, paths, _before = _existing(monkeypatch, tmp_path, capsys, "msb")
    record = state.record_read("msb", "box")
    assert record is not None
    # Model a guest that lost its required mount, including on a host whose
    # normal fresh-create fixture does not establish that mount.
    record["ro_host_config"] = True
    paths["state"].write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", json.dumps({"box": "missing"}))
    with pytest.raises(security.SecurityException):
        security.assert_trusted(record, "msb", "box")
    return paths, _snapshot(paths)


def _invoke_recreate(capsys):
    rc = cli.main(["--backend", "msb", "create", "--recreate", "box", "--yes", "--json"])
    output = capsys.readouterr()
    return rc, json.loads(output.out), output.err


@pytest.mark.parametrize("failure", ["nonzero", "timeout"])
@pytest.mark.parametrize("recovers", [False, True], ids=["persistent", "next-list-healthy"])
def test_recreate_failed_preflight_preserves_records_before_advice(
    monkeypatch, tmp_path, capsys, failure, recovers,
):
    paths, before = _eligible_recreate(monkeypatch, tmp_path, capsys)
    events = _observe(monkeypatch)
    probe = _inventory(monkeypatch, "msb", failure, recovers=recovers)

    result = _invoke_recreate(capsys)

    assert _snapshot(paths) == before
    assert events == [], "unknown inventory must refuse recreation before credential advice or cleanup"
    _assert_no_mutation(events, probe)
    assert probe["failures"] == 1, "failed recreation inventory must not be swallowed or retried"
    _assert_refusal(result, "msb", failure)


@pytest.mark.parametrize("failure", ["nonzero", "timeout"])
def test_recreate_healthy_preflight_failed_locked_recheck_preserves_records(
    monkeypatch, tmp_path, capsys, failure,
):
    paths, before = _eligible_recreate(monkeypatch, tmp_path, capsys)
    events = _observe(monkeypatch)
    probe = _inventory(monkeypatch, "msb", failure, active=False)
    original = lifecycle._recreate_locked
    boundary = []

    @functools.wraps(original)
    def inventory_fails_under_lock(*args, **kwargs):
        boundary.append((len(events), list(probe["calls"])))
        probe["active"] = True
        return original(*args, **kwargs)

    monkeypatch.setattr(lifecycle, "_recreate_locked", inventory_fails_under_lock)
    result = _invoke_recreate(capsys)

    assert len(boundary) == 1, "eligible recreation must reach its locked decision"
    assert _snapshot(paths) == before
    assert events[boundary[0][0]:] == [], "failed locked inventory must not mutate or clean up"
    _assert_no_mutation(events, probe)
    assert any(argv[0] == "list" for argv in boundary[0][1]), "recreation needs a healthy preflight"
    assert probe["failures"] == 1, "locked recreation must stop at its first failed inventory"
    _assert_refusal(result, "msb", failure)


@pytest.mark.parametrize("failure", ["nonzero", "timeout"])
def test_recreate_port_planning_does_not_swallow_inventory_failure(
    monkeypatch, tmp_path, capsys, failure,
):
    paths, before = _eligible_recreate(monkeypatch, tmp_path, capsys)
    events = _observe(monkeypatch)
    probe = _inventory(monkeypatch, "msb", failure, active=False, recovers=True)
    original = lifecycle._declared_create_ports
    boundary = []

    @functools.wraps(original)
    def inventory_fails_during_port_planning(*args, **kwargs):
        boundary.append(len(events))
        probe["active"] = True
        return original(*args, **kwargs)

    monkeypatch.setattr(lifecycle, "_declared_create_ports", inventory_fails_during_port_planning)
    result = _invoke_recreate(capsys)

    assert len(boundary) == 1, "healthy preflight and locked inventory must reach port planning"
    assert _snapshot(paths) == before
    assert events[boundary[0]:] == [], "inventory failure must not fall back to destructive recreation"
    _assert_no_mutation(events, probe)
    assert probe["failures"] == 1
    _assert_refusal(result, "msb", failure)
