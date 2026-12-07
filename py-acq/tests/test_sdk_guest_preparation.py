"""Synthetic admission seam tests; no native VM or end-to-end evidence."""

import pytest

from acq_py import fresh_launch, kit_msb, sdk_context_runtime, sdk_guest_preparation
from acq_py.runtime_preparation import InvocationIdentity, PreparationError


def test_missing_private_selection_never_falls_back_to_cli(monkeypatch):
    monkeypatch.setattr(sdk_context_runtime, "_LOADED", None)
    with pytest.raises(PreparationError, match="no CLI fallback"):
        sdk_guest_preparation.run_preparation("vm", InvocationIdentity(
            "attempt", "instance", "generation", "1" * 64, "2" * 64, "3" * 64),
            recheck=lambda: pytest.fail("unselected runtime must not admit"))


def test_foreground_refuses_before_any_spawn(monkeypatch):
    monkeypatch.setattr(fresh_launch.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    with pytest.raises(fresh_launch.ForegroundTransportUnqualified):
        fresh_launch._acknowledge_foreground("vm", None, [], lambda: None,
            json_mode=False, ownership=fresh_launch.LaunchOwnership("vm"))


@pytest.mark.parametrize("failure", [KeyboardInterrupt, RuntimeError])
def test_child_loss_or_cancellation_retains_quarantine(monkeypatch, failure):
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    monkeypatch.setattr(sdk_guest_preparation, "runtime_config", lambda: config)
    events = []
    monkeypatch.setattr(sdk_guest_preparation, "_persist_quarantine", lambda *args: events.append("quarantine"))
    monkeypatch.setattr(sdk_guest_preparation, "_clear_quarantine", lambda *args: events.append("clear"))

    def child(*args):
        assert events == ["check", "quarantine"]
        raise failure()

    monkeypatch.setattr(sdk_guest_preparation, "_child", child)
    with pytest.raises((KeyboardInterrupt, PreparationError)):
        sdk_guest_preparation.run_preparation("vm", InvocationIdentity(
            "attempt", "instance", "generation", "1" * 64, "2" * 64, "3" * 64),
            recheck=lambda: events.append("check"), target_home=config.home, target_id="native-id")
    assert events == ["check", "quarantine"]


def test_child_success_rechecks_before_clearing_quarantine(monkeypatch):
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    monkeypatch.setattr(sdk_guest_preparation, "runtime_config", lambda: config)
    events = []
    monkeypatch.setattr(sdk_guest_preparation, "_persist_quarantine", lambda *args: events.append("quarantine"))
    monkeypatch.setattr(sdk_guest_preparation, "_clear_quarantine", lambda *args: events.append("clear"))
    monkeypatch.setattr(sdk_guest_preparation, "_child", lambda *args:
        b'{"ok":true,"uncertain":false,"stdout":"{\\"sourceOutcome\\":\\"live\\",\\"metadataOutcome\\":\\"not-requested\\"}"}')
    sdk_guest_preparation.run_preparation("vm", InvocationIdentity(
        "attempt", "instance", "generation", "1" * 64, "2" * 64, "3" * 64),
        recheck=lambda: events.append("check"), target_home=config.home, target_id="native-id")
    assert events == ["check", "quarantine", "check", "clear"]


@pytest.mark.parametrize("program", ["import time; time.sleep(60)",
    "import sys,time; sys.stdout.write('x'*8192); sys.stdout.flush(); time.sleep(60)",
    "import asyncio; asyncio.run(asyncio.sleep(60))"])
def test_disposable_child_deadline_or_oversize_reaps_process(monkeypatch, program):
    import subprocess
    import sys
    import time

    original = subprocess.Popen
    children = []

    def spawn(argv, **kwargs):
        child = original([sys.executable, "-c", program], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(sdk_guest_preparation.subprocess, "Popen", spawn)
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    before = time.monotonic()
    with pytest.raises(PreparationError):
        sdk_guest_preparation._child(b"{}", config, 0.1)
    assert time.monotonic() - before < 2
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdin.closed and children[0].stdout.closed


def test_quarantine_directory_is_synced_before_dispatch(tmp_path, monkeypatch):
    from acq_py import security

    events = []
    monkeypatch.setattr(kit_msb, "hc_write", lambda *args: events.append("write"))
    monkeypatch.setattr(security, "host_config_dir", lambda name: tmp_path)
    monkeypatch.setattr(sdk_guest_preparation.os, "fsync", lambda fd: events.append("sync"))
    sdk_guest_preparation._persist_quarantine("vm")
    assert events[0] == "write"
    assert events[1:] == ["sync"] * (len(tmp_path.parents) + 1)


@pytest.mark.parametrize("signum", [2, 15])
def test_signal_after_child_creation_still_registers_and_reaps(monkeypatch, signum):
    import signal
    import subprocess
    import sys

    original = subprocess.Popen
    children = []
    saved = signal.getsignal(signum)

    def terminated(signum, frame):
        raise KeyboardInterrupt("parent termination")

    def spawn(argv, **kwargs):
        child = original([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        children.append(child)
        signal.getsignal(signum)(signum, None)
        return child

    monkeypatch.setattr(sdk_guest_preparation.subprocess, "Popen", spawn)
    signal.signal(signum, terminated)
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    try:
        with pytest.raises(KeyboardInterrupt):
            sdk_guest_preparation._child(b"{}", config, 0.1)
        assert len(children) == 1 and children[0].poll() is not None
        assert children[0].stdin.closed and children[0].stdout.closed
    finally:
        signal.signal(signum, saved)


def test_failed_quarantine_removal_is_never_reported_as_success(tmp_path, monkeypatch):
    from acq_py import security
    from acq_py.msb_preparation import CleanupUnconfirmed

    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    monkeypatch.setattr(sdk_guest_preparation, "runtime_config", lambda: config)
    monkeypatch.setattr(security, "host_config_dir", lambda name: tmp_path)
    monkeypatch.setattr(sdk_guest_preparation, "_persist_quarantine", lambda *args: (tmp_path / "fresh-quarantine").write_text("1"))
    monkeypatch.setattr(sdk_guest_preparation, "_child", lambda *args:
        b'{"ok":true,"uncertain":false,"stdout":"{\\"sourceOutcome\\":\\"live\\",\\"metadataOutcome\\":\\"not-requested\\"}"}')
    real_unlink = type(tmp_path).unlink

    def deny(self, *args, **kwargs):
        if self.name == "fresh-quarantine":
            raise PermissionError("denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(type(tmp_path), "unlink", deny)
    with pytest.raises(CleanupUnconfirmed):
        sdk_guest_preparation.run_preparation("vm", InvocationIdentity(
            "attempt", "instance", "generation", "1" * 64, "2" * 64, "3" * 64),
            recheck=lambda: None, target_home=config.home, target_id="native-id")
    assert (tmp_path / "fresh-quarantine").exists()


def test_successful_removal_deletes_the_marker_and_syncs_the_directory(tmp_path, monkeypatch):
    from acq_py import security

    (tmp_path / "fresh-quarantine").write_text("1")
    synced = []
    monkeypatch.setattr(security, "host_config_dir", lambda name: tmp_path)
    monkeypatch.setattr(sdk_guest_preparation.os, "fsync", lambda fd: synced.append(fd))
    sdk_guest_preparation._clear_quarantine("vm")
    assert not (tmp_path / "fresh-quarantine").exists() and len(synced) == 1
