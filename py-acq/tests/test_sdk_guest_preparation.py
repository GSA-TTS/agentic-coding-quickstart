"""Synthetic admission seam tests; no native VM or end-to-end evidence."""

import pytest


@pytest.mark.parametrize('members,exited,allowed', [
    ('123 123 Z\n', True, True), ('123 123 Z\n124 123 S\n', True, False),
    ('123 123 S\n', False, False), ('unparseable', True, False),
])
def test_group_permission_error_requires_exited_leader_and_no_live_members(monkeypatch, members, exited, allowed):
    import os
    from types import SimpleNamespace

    proc = SimpleNamespace(pid=123, returncode=None)
    reaped = []
    proc.wait = lambda timeout: reaped.append(timeout) or 0
    monkeypatch.setattr(sdk_guest_preparation.os, 'killpg',
                        lambda *args: (_ for _ in ()).throw(PermissionError(1, 'denied')))
    monkeypatch.setattr(sdk_guest_preparation.os, 'waitid', lambda *args:
                        SimpleNamespace(si_code=os.CLD_EXITED) if exited else None)
    monkeypatch.setattr(sdk_guest_preparation.hostexec, 'which', lambda name: '/usr/bin/ps')
    monkeypatch.setattr(sdk_guest_preparation.subprocess, 'run', lambda *args, **kwargs:
                        SimpleNamespace(returncode=0, stdout=members))
    if allowed:
        sdk_guest_preparation._terminate_worker_group(proc)
        assert reaped == [1]
    else:
        with pytest.raises(PermissionError):
            sdk_guest_preparation._terminate_worker_group(proc)


def test_group_access_denied_is_not_treated_as_zombie_permission(monkeypatch):
    import errno
    from types import SimpleNamespace
    monkeypatch.setattr(sdk_guest_preparation.os, 'killpg',
        lambda *args: (_ for _ in ()).throw(PermissionError(errno.EACCES, 'denied')))
    monkeypatch.setattr(sdk_guest_preparation, '_exited_group_without_live_members',
                        lambda *args: pytest.fail('EACCES must not invoke zombie exception'))
    with pytest.raises(PermissionError) as caught:
        sdk_guest_preparation._signal_worker_group(SimpleNamespace(pid=123), 15)
    assert caught.value.errno == errno.EACCES


def test_quarantine_sync_accepts_canonical_ancestor_alias(tmp_path, monkeypatch):
    target = tmp_path / 'real'
    target.mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(target, target_is_directory=True)
    root = alias / 'host-config'
    root.mkdir()
    monkeypatch.setattr(sdk_guest_preparation.security, 'host_config_dir', lambda name: root)
    monkeypatch.setattr(sdk_guest_preparation.kit_msb, 'hc_write',
                        lambda name, key, value: (root / key).write_text(value))
    sdk_guest_preparation._persist_quarantine('box')
    assert (target / 'host-config/fresh-quarantine').read_text() == '1'


def test_quarantine_sync_refuses_host_config_symlink(tmp_path, monkeypatch):
    target = tmp_path / 'real'
    target.mkdir()
    root = tmp_path / 'host-config'
    root.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(sdk_guest_preparation.security, 'host_config_dir', lambda name: root)
    monkeypatch.setattr(sdk_guest_preparation.kit_msb, 'hc_write',
                        lambda *args: pytest.fail('symlink refusal must precede write'))
    with pytest.raises(OSError, match='must not be a symlink'):
        sdk_guest_preparation._persist_quarantine('box')


def test_quarantine_sync_refuses_leaf_replaced_during_write(tmp_path, monkeypatch):
    root = tmp_path / 'host-config'
    root.mkdir()
    target = tmp_path / 'replacement'
    target.mkdir()
    monkeypatch.setattr(sdk_guest_preparation.security, 'host_config_dir', lambda name: root)
    def write(*args):
        root.rmdir()
        root.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(sdk_guest_preparation.kit_msb, 'hc_write', write)
    with pytest.raises(OSError):
        sdk_guest_preparation._persist_quarantine('box')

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
    assert events == ["check", "quarantine", "check", "check", "clear"]


def test_host_change_during_final_same_id_inspection_retains_quarantine(monkeypatch, tmp_path):
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "", "/trusted/config")
    monkeypatch.setattr(sdk_guest_preparation, "runtime_config", lambda: config)
    events = []
    host_changed = False

    def inspect(*args):
        nonlocal host_changed
        events.append("inspect")
        if events.count("inspect") == 2:
            host_changed = True
        return "native-id"

    def recheck():
        events.append("check")
        if host_changed:
            raise PreparationError("host state changed")

    monkeypatch.setattr(sdk_guest_preparation, "inspect_identity", inspect)
    marker = tmp_path / "fresh-quarantine"

    def persist(*args):
        events.append("quarantine")
        marker.write_text("1")

    monkeypatch.setattr(sdk_guest_preparation, "_persist_quarantine", persist)
    monkeypatch.setattr(sdk_guest_preparation, "_clear_quarantine", lambda *args: marker.unlink())
    monkeypatch.setattr(sdk_guest_preparation, "_child", lambda *args:
        b'{"ok":true,"uncertain":false,"stdout":"{\\"sourceOutcome\\":\\"live\\",\\"metadataOutcome\\":\\"not-requested\\"}"}')

    with pytest.raises(PreparationError, match="durable quarantine retained"):
        sdk_guest_preparation.run_preparation("vm", InvocationIdentity(
            "attempt", "instance", "generation", "1" * 64, "2" * 64, "3" * 64),
            recheck=recheck, target_home=str(tmp_path))
    assert events == ["check", "inspect", "check", "check", "quarantine", "check", "inspect", "check"]
    assert marker.read_text() == "1"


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


@pytest.mark.parametrize("outcome", ["deadline", "oversize", "success", "cancel"])
def test_worker_descendant_is_terminated_on_every_exit(tmp_path, monkeypatch, outcome):
    import os
    import subprocess
    import sys
    import time

    pid_file = tmp_path / "descendant.pid"
    original = subprocess.Popen
    children = []
    program = (
        "import subprocess,sys,time; "
        "p=subprocess.Popen([sys.executable,'-c',"
        "'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)']); "
        f"open({str(pid_file)!r},'w').write(str(p.pid)); "
        + ("sys.stdout.write('x'*8192); sys.stdout.flush(); " if outcome == "oversize" else "")
        + ("sys.exit(0)" if outcome == "success" else "time.sleep(60)"))

    def spawn(argv, **kwargs):
        child = original([sys.executable, "-c", program], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(sdk_guest_preparation.subprocess, "Popen", spawn)
    if outcome in ("success", "cancel"):
        def exchange(proc, request, timeout):
            deadline = time.monotonic() + 2
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert pid_file.exists()
            if outcome == "cancel":
                raise KeyboardInterrupt()
            sdk_guest_preparation._wait_worker(proc, time.monotonic() + 1)
            return b"{}"
        monkeypatch.setattr(sdk_guest_preparation, "_exchange", exchange)
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    pid = None
    try:
        if outcome == "success":
            assert sdk_guest_preparation._child(b"{}", config, 0.3) == b"{}"
        else:
            with pytest.raises((PreparationError, KeyboardInterrupt)):
                sdk_guest_preparation._child(b"{}", config, 0.3)
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 1
        while _process_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not _process_alive(pid), "owned worker descendant survived cleanup"
        assert children[0].returncode is not None
        assert children[0].stdin.closed and children[0].stdout.closed
    finally:
        if pid is None and pid_file.exists():
            pid = int(pid_file.read_text())
        if pid is not None and _process_alive(pid):
            os.kill(pid, 9)


def _process_alive(pid):
    import os
    from pathlib import Path

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    status = Path(f"/proc/{pid}/stat")
    try:
        text = status.read_text()
    except (FileNotFoundError, ProcessLookupError):
        # Without procfs (macOS) the successful signal probe is the only verdict.
        if not Path("/proc/self/stat").exists():
            return True
        # On a procfs host the process exited between the probe and the read.
        return False
    # An orphan zombie is dead; its reap belongs to the host's init process.
    return not text.split(") ", 1)[1].startswith("Z")


@pytest.mark.parametrize("error", [FileNotFoundError, ProcessLookupError])
def test_process_alive_treats_procfs_disappearance_as_dead(monkeypatch, error):
    import os
    from pathlib import Path

    monkeypatch.setattr(os, "kill", lambda pid, sig: None)
    # Model a procfs host explicitly so the result does not depend on the machine.
    original_exists = Path.exists
    monkeypatch.setattr(
        Path, "exists", lambda self: True if str(self) == "/proc/self/stat" else original_exists(self)
    )

    def vanished(self, *args, **kwargs):
        raise error()

    monkeypatch.setattr(Path, "read_text", vanished)
    assert _process_alive(4242) is False


def test_process_alive_without_procfs_keeps_the_signal_probe_verdict(monkeypatch):
    import subprocess
    import sys
    from pathlib import Path

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    original = Path.read_text

    def no_procfs(self, *args, **kwargs):
        if str(self).startswith("/proc/"):
            raise FileNotFoundError(str(self))
        return original(self, *args, **kwargs)

    original_exists = Path.exists
    monkeypatch.setattr(Path, "read_text", no_procfs)
    monkeypatch.setattr(
        Path, "exists", lambda self: False if str(self).startswith("/proc") else original_exists(self)
    )
    try:
        assert child.poll() is None
        assert _process_alive(child.pid) is True
    finally:
        monkeypatch.undo()
        child.kill()
        child.wait()


def test_process_alive_still_surfaces_unrelated_io_errors(monkeypatch):
    import os
    from pathlib import Path

    monkeypatch.setattr(os, "kill", lambda pid, sig: None)

    def denied(self, *args, **kwargs):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(PermissionError):
        _process_alive(4242)


@pytest.mark.parametrize("signum", [2, 15])
def test_signal_during_group_cleanup_still_reaps(monkeypatch, signum):
    import os
    import signal
    import subprocess
    import sys

    children = []
    original, killpg = subprocess.Popen, os.killpg
    saved = signal.getsignal(signum)

    def terminated(signum, frame):
        raise KeyboardInterrupt("cleanup cancellation")

    def spawn(argv, **kwargs):
        child = original([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        children.append(child)
        return child

    def interrupted(pgid, sig):
        killpg(pgid, sig)
        if sig == signal.SIGTERM:
            signal.getsignal(signum)(signum, None)

    monkeypatch.setattr(sdk_guest_preparation.subprocess, "Popen", spawn)
    monkeypatch.setattr(sdk_guest_preparation.os, "killpg", interrupted)
    signal.signal(signum, terminated)
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    try:
        with pytest.raises(KeyboardInterrupt, match="cleanup cancellation"):
            sdk_guest_preparation._child(b"{}", config, 0.05)
        assert children[0].returncode is not None
        assert children[0].stdin.closed and children[0].stdout.closed
    finally:
        signal.signal(signum, saved)
        if children and children[0].poll() is None:
            children[0].kill()
            children[0].wait(timeout=1)


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_post_unlink_failure_restores_quarantine(tmp_path, monkeypatch, failure):
    from acq_py import security
    from acq_py.msb_preparation import CleanupUnconfirmed

    marker = tmp_path / "fresh-quarantine"
    config = sdk_context_runtime.SDKContextRuntimeConfig("/payload", "1" * 64,
        "/payload/msb", "/payload/fw", "/trusted/msb", "/trusted/config")
    monkeypatch.setattr(sdk_guest_preparation, "runtime_config", lambda: config)
    monkeypatch.setattr(security, "host_config_dir", lambda name: tmp_path)
    monkeypatch.setattr(sdk_guest_preparation, "_persist_quarantine", lambda name: marker.write_text("1"))
    monkeypatch.setattr(sdk_guest_preparation, "_child", lambda *args:
        b'{"ok":true,"uncertain":false,"stdout":"{\\"sourceOutcome\\":\\"live\\",\\"metadataOutcome\\":\\"not-requested\\"}"}')
    calls = []

    def sync(fd):
        calls.append(True)
        if not marker.exists():
            raise failure("post-unlink failure")

    monkeypatch.setattr(sdk_guest_preparation.os, "fsync", sync)
    with pytest.raises(KeyboardInterrupt if failure is KeyboardInterrupt else CleanupUnconfirmed):
        sdk_guest_preparation.run_preparation("vm", InvocationIdentity(
            "attempt", "instance", "generation", "1" * 64, "2" * 64, "3" * 64),
            recheck=lambda: None, target_home=config.home, target_id="native-id")
    assert calls and marker.exists()


def test_failed_durable_restoration_does_not_claim_retention(tmp_path, monkeypatch):
    from acq_py import security
    from acq_py.msb_preparation import CleanupUnconfirmed

    marker = tmp_path / "fresh-quarantine"
    marker.write_text("1")
    monkeypatch.setattr(security, "host_config_dir", lambda name: tmp_path)

    def fail(*args):
        raise OSError("sync unavailable")

    monkeypatch.setattr(sdk_guest_preparation.os, "fsync", fail)
    monkeypatch.setattr(sdk_guest_preparation, "_persist_quarantine", fail)
    with pytest.raises(CleanupUnconfirmed, match="retention could not be established"):
        sdk_guest_preparation._clear_quarantine("vm")
    assert not marker.exists()
