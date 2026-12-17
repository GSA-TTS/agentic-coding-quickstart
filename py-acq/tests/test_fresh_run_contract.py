"""Public run dispatch: recorded profile refusal precedes resume and guest work."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from acq_py import cli, kit_msb, kitspec, msb, state
from fresh_fixture import fresh_fixture

pytestmark = pytest.mark.provider_key


def setup(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb-home"))
    fresh_fixture(monkeypatch, tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    assert invoke(capsys, "create", "opencode", str(workspace), "--name", "box")[0] == 0
    return workspace


def invoke(capsys, *args):
    rc = cli.main(["--backend", "msb", "--json", *args])
    out = capsys.readouterr().out
    return rc, json.loads(out)


@pytest.mark.parametrize("route", ["typed", "named", "start"])
@pytest.mark.parametrize("unsupported", ["image", "kits"])
@pytest.mark.parametrize("running", [False, True])
def test_unsupported_recorded_profile_refuses_before_backend_effects(
        monkeypatch, tmp_path, capsys, route, unsupported, running):
    workspace = setup(monkeypatch, tmp_path, capsys)
    if not running:
        assert invoke(capsys, "stop", "box")[0] == 0
    if unsupported == "image":
        path = state.record_path("msb", "box")
        record = json.loads(path.read_text())
        record["image"] = "synthetic-unsupported-image"
        path.write_text(json.dumps(record))
    else:
        kit_msb._cli_kits_path("box").write_text(
            "schema=1\nextra=" + kitspec.builtin_kit_ref("git-ssh-sign") + "\n")
    home = tmp_path / "msb-home/.microsandbox"
    before = {p.name: p.read_bytes() for p in home.glob("*.json")}
    held = msb.held_path("box").read_bytes()
    calls = []
    original = msb._run

    def logged(argv, **kwargs):
        calls.append(list(argv))
        return original(argv, **kwargs)

    monkeypatch.setattr(msb, "_run", logged)
    args = (["run", "opencode", str(workspace), "--name", "box"] if route == "typed"
            else ["run", "box"] if route == "named" else ["start", "box"])
    rc, doc = invoke(capsys, *args)
    assert rc != 0 and "error" in doc, doc
    assert not [call for call in calls if call[0] in ("start", "modify", "exec")], calls
    assert msb.held_path("box").read_bytes() == held
    assert {p.name: p.read_bytes() for p in home.glob("*.json")} == before


def test_named_run_valid_running_profile_launches(monkeypatch, tmp_path, capsys):
    setup(monkeypatch, tmp_path, capsys)
    path = Path(str(tmp_path / "msb-home/.microsandbox/fresh-jobs.json"))
    before = set(json.loads(path.read_text())["box"])
    rc, doc = invoke(capsys, "run", "box")
    assert rc == 0 and doc["data"]["action"] == "reattached", doc
    jobs = json.loads(path.read_text())["box"]
    new = [job["status"]["command"][3] for key, job in jobs.items() if key not in before]
    assert len(new) == 2
    assert new[0].startswith("acq-preparation-") and new[1].startswith("acq-launch-")


def test_named_run_valid_stopped_profile_requires_explicit_start(monkeypatch, tmp_path, capsys):
    setup(monkeypatch, tmp_path, capsys)
    assert invoke(capsys, "stop", "box")[0] == 0
    before = msb.held_path("box").read_bytes()
    rc, doc = invoke(capsys, "run", "box")
    assert rc != 0 and doc["error"]["code"] == "failure", doc
    assert "stopped" in doc["error"]["message"]
    assert "start" in doc["error"]["remediation"]
    assert msb.held_path("box").read_bytes() == before
    assert "box" not in msb.running_names()
    assert invoke(capsys, "start", "box")[0] == 0
    assert invoke(capsys, "run", "box")[0] == 0


@pytest.mark.parametrize("unsupported", ["image", "kits"])
def test_named_run_unsupported_profile_refuses_before_the_job_inventory(
        monkeypatch, tmp_path, capsys, unsupported):
    from acq_py import errors, fresh_launch, lock

    setup(monkeypatch, tmp_path, capsys)
    if unsupported == "image":
        path = state.record_path("msb", "box")
        record = json.loads(path.read_text())
        record["image"] = "synthetic-unsupported-image"
        path.write_text(json.dumps(record))
    else:
        kit_msb._cli_kits_path("box").write_text(
            "schema=1\nextra=" + kitspec.builtin_kit_ref("git-ssh-sign") + "\n")

    held = False
    reads = []
    original_read = state.record_read

    @contextmanager
    def locked(*args):
        nonlocal held
        assert not held
        held = True
        try:
            yield
        finally:
            held = False

    def read(*args):
        assert held, "session route selected a record outside the lifecycle lock"
        reads.append(args)
        return original_read(*args)

    def forbidden(*args, **kwargs):
        raise AssertionError("job inventory read before the profile refusal")

    monkeypatch.setattr(lock, "sandbox_lock", locked)
    monkeypatch.setattr(state, "record_read", read)
    monkeypatch.setattr(fresh_launch, "_admission_attempts", forbidden)
    rc, doc = invoke(capsys, "run", "box")
    assert rc != 0 and "error" in doc, doc
    assert reads == [("msb", "box")]
    assert doc["error"]["code"] == errors.UNSUPPORTED


@pytest.mark.parametrize("unsupported", ["image", "kits"])
def test_typed_run_unsupported_profile_refuses_before_inventory_and_advice(
        monkeypatch, tmp_path, capsys, unsupported):
    from acq_py import errors, fresh_launch
    from acq_py.commands import lifecycle

    workspace = setup(monkeypatch, tmp_path, capsys)
    if unsupported == "image":
        path = state.record_path("msb", "box")
        record = json.loads(path.read_text())
        record["image"] = "synthetic-unsupported-image"
        path.write_text(json.dumps(record))
    else:
        kit_msb._cli_kits_path("box").write_text(
            "schema=1\nextra=" + kitspec.builtin_kit_ref("git-ssh-sign") + "\n")

    calls = []

    def logged(label):
        def replacement(*args, **kwargs):
            calls.append(label)
        return replacement

    monkeypatch.setattr(fresh_launch, "session_guard_locked", logged("session guard"))
    monkeypatch.setattr(fresh_launch, "_admission_attempts", logged("job inventory"))
    monkeypatch.setattr(lifecycle, "_offer_msb_refresh", logged("refresh advice"))
    monkeypatch.setattr(lifecycle, "_scope_advice", logged("credential advice"))
    rc, doc = invoke(capsys, "run", "opencode", str(workspace), "--name", "box")
    assert rc != 0 and "error" in doc, doc
    assert doc["error"]["code"] == errors.UNSUPPORTED
    assert calls == [], calls


@pytest.mark.parametrize("command", ["start", "restart"])
@pytest.mark.parametrize("exclusion", ["quarantine", "abandoned"])
@pytest.mark.parametrize("running", [False, True])
def test_start_restart_exclusion_precedes_all_backend_effects(
        monkeypatch, tmp_path, capsys, command, exclusion, running):
    from acq_py import fresh_launch
    from acq_py.commands import lifecycle

    setup(monkeypatch, tmp_path, capsys)
    if not running:
        assert invoke(capsys, "stop", "box")[0] == 0
    if exclusion == "quarantine":
        kit_msb.hc_write("box", "fresh-quarantine", "1")
    else:
        owner = fresh_launch.LaunchOwnership(
            "box", command=("/trusted/msb",), argv=("/bin/sh",),
            job="job_" + "a" * 32, boot="boot_" + "b" * 32)
        fresh_launch._begin_attempt(owner)
        fresh_launch._write_attempt(owner, "active")
        os.close(owner.attempt_fd)
        owner.attempt_fd = None
        monkeypatch.setattr(fresh_launch, "_terminal_job", lambda *args: False)
    home = tmp_path / "msb-home/.microsandbox"
    before = {p.name: p.read_bytes() for p in home.glob("*.json")}
    held = msb.held_path("box").read_bytes()
    calls, heals = [], []
    original, heal = msb._run, lifecycle._heal_after_start

    def logged(argv, **kwargs):
        calls.append(list(argv))
        return original(argv, **kwargs)

    def healing(*args, **kwargs):
        heals.append(True)
        return heal(*args, **kwargs)

    monkeypatch.setattr(msb, "_run", logged)
    monkeypatch.setattr(lifecycle, "_heal_after_start", healing)
    rc, doc = invoke(capsys, command, "box")
    assert rc != 0 and "error" in doc, doc
    assert not [call for call in calls if call[0] in ("stop", "start", "modify", "exec")], calls
    assert not heals
    assert msb.held_path("box").read_bytes() == held
    assert {p.name: p.read_bytes() for p in home.glob("*.json")} == before
