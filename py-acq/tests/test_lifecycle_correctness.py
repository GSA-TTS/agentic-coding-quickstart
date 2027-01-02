"""Tier-2 tests for sandbox lifecycle correctness (ADR-0058, ADR-0059).

Covers the host-record and in-guest execution rules the create/rm/recreate
verbs must keep:

* ``rm`` clears every per-sandbox host record (state and applied-kit), including
  for a sandbox removed outside acq, so re-creating the name re-installs the
  agent kit;
* create, recreate and rm on one sandbox are serialized by a per-sandbox lock,
  which also honours a live Bash lock for the same sandbox;
* a failed recreate keeps the host record so it can be retried;
* ``.`` names the sandbox from the logical working directory, like Bash;
* in-guest kit and substrate steps never read the user's terminal, carry the
  non-interactive git guards and a timeout, and substrate steps run as root.

These drive ``cli.main`` in-process (and, for the lock, as subprocesses) against
the deterministic ``__stub__`` msb. The stub is an internal test seam.
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from acq_py import cli, errors, kit_msb, kits, lock, msb, security, state
from acq_py.commands import common
from fresh_fixture import fresh_fixture, qualified_session_fixture, trusted_fresh_root as trusted_fresh_root

pytestmark = pytest.mark.provider_key  # creates msb sandboxes: needs a stored provider key

_INSTALL = ["sh", "/home/agent/opencode-install.sh"]
# A token only the bundled opencode kit's install command carries.
_INSTALL_MARK = "OPENCODE_SHA256_LINUX_X64="


def _env(monkeypatch, tmp_path, *, fresh=False, real_ancestors=False):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.7")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb-home"))
    if fresh:
        fresh_fixture(monkeypatch, tmp_path, real_ancestors=real_ancestors)


def _invoke(capsys, *argv):
    rc = cli.main(list(argv))
    out = capsys.readouterr().out.strip()
    doc = json.loads(out.splitlines()[-1]) if out else None
    return rc, doc


def _catalog_path(tmp_path) -> Path:
    return tmp_path / "msb-home" / ".microsandbox" / "catalog.json"


def _write_catalog(tmp_path, catalog: dict) -> None:
    path = _catalog_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog), encoding="utf-8")


def _spy_installs(monkeypatch) -> list[list[str]]:
    """Record every in-guest install argv the msb adapter runs."""
    installs: list[list[str]] = []
    real = msb._run

    def spy(argv, **kwargs):
        if argv[0] == "exec" and any(_INSTALL_MARK in token for token in argv):
            installs.append(list(argv))
        return real(argv, **kwargs)

    monkeypatch.setattr(msb, "_run", spy)
    return installs


def _kit_record_path(backend: str, name: str) -> Path:
    return kits._kit_applied_path(backend, name)


# ---------------------------------------------------------------------------
# rm clears every per-sandbox host record.
# ---------------------------------------------------------------------------

def test_rm_then_create_reinstalls_the_agent_kit(monkeypatch, tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    _env(monkeypatch, tmp_path, fresh=True)
    installs = _spy_installs(monkeypatch)

    rc, _ = _invoke(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "box", "--json")
    assert rc == 0
    assert len(installs) == 1
    assert _kit_record_path("msb", "box").exists()

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 0
    assert doc["data"]["removed"] is True
    assert not _kit_record_path("msb", "box").exists()
    assert state.record_read("msb", "box") is None

    rc, doc = _invoke(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "box", "--json")
    assert rc == 0
    assert doc["data"]["kit"] == "opencode"
    assert len(installs) == 2  # the fresh guest got its agent installed again


def test_create_ignores_a_stale_kit_record_left_by_an_out_of_band_removal(monkeypatch, tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    _env(monkeypatch, tmp_path, fresh=True)
    installs = _spy_installs(monkeypatch)
    # A record left behind by a sandbox removed outside acq (no guest, no state).
    kits.kit_applied_write("msb", "box", "opencode", "opencode")

    rc, _ = _invoke(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "box", "--json")
    assert rc == 0
    assert len(installs) == 1


def test_rm_clears_orphaned_host_records(monkeypatch, tmp_path, capsys):
    _created_box(monkeypatch, tmp_path, capsys)
    _write_catalog(tmp_path, {})  # the guest is removed outside acq

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 0
    assert doc["data"] == {"name": "box", "backend": "msb", "removed": True, "backend_absent": True}
    assert not state.record_path("msb", "box").exists()
    assert not _kit_record_path("msb", "box").exists()

    rc, doc = _invoke(capsys, "--backend", "msb", "ls", "--json")
    assert rc == 0
    assert doc["data"]["sandboxes"] == []


def test_rm_clears_an_unreadable_orphaned_record(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    path = state.record_path("msb", "box")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    _write_catalog(tmp_path, {})

    # Migration refuses an unparseable record tree-wide, so drive rm directly.
    from acq_py.commands import lifecycle

    class _Parsed:
        name = "box"

    rc = lifecycle.run_rm(_Parsed(), True, "msb")
    doc = json.loads(capsys.readouterr().out.strip())
    assert rc == 0
    assert doc["data"]["backend_absent"] is True
    assert not path.exists()


def test_rm_cleans_up_when_remove_fails_because_the_guest_is_already_gone(monkeypatch, tmp_path, capsys):
    _created_box(monkeypatch, tmp_path, capsys)

    def remove_races_an_external_removal(name):
        _write_catalog(tmp_path, {})
        raise msb.MsbError(errors.FAILURE, f"msb remove failed for sandbox '{name}'")

    monkeypatch.setattr(msb, "remove", remove_races_an_external_removal)
    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 0
    assert doc["data"]["removed"] is True
    assert not state.record_path("msb", "box").exists()
    assert not _kit_record_path("msb", "box").exists()


# ---------------------------------------------------------------------------
# A failed recreate keeps the host record so it can be retried.
# ---------------------------------------------------------------------------

_SEC_RECORD = {
    "schema": 1,
    "name": "sec",
    "backend": "msb",
    "agent": "shell",
    "workspace": "/w",
    "ro_host_config": True,
}


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_recreate_kit_failure_keeps_the_host_record_for_a_retry(monkeypatch, tmp_path, capsys, windows):
    _env(monkeypatch, tmp_path, fresh=not windows)
    monkeypatch.setattr(kit_msb, "WINDOWS", windows)
    monkeypatch.setattr(security, "WINDOWS", windows)  # Windows never gets the read-only mount
    _write_catalog(tmp_path, {"sec": "running"})
    path = state.record_path("msb", "sec")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**_SEC_RECORD, "agent": "opencode", "image": common.OPENCODE_DEVENV_IMAGE}), encoding="utf-8")
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", json.dumps({"sec": "missing"}))

    real_apply = kit_msb.apply_kit

    def failing_apply(name, kit, *args, **kwargs):
        if kit.name == "opencode":
            raise msb.MsbError(errors.FAILURE, f"could not apply kit '{kit.name}' to sandbox '{name}'", "retry")
        return real_apply(name, kit, *args, **kwargs)

    monkeypatch.setattr(kit_msb, "apply_kit", failing_apply)
    rc, doc = _invoke(capsys, "--backend", "msb", "create", "--recreate", "sec", "--yes", "--json")
    assert rc == 1
    if windows:
        # Fresh OpenCode is explicitly POSIX-only: refusal must precede removal
        # or attempted application, not masquerade as a retryable kit failure.
        assert doc["error"]["code"] == errors.UNSUPPORTED
        assert json.loads(path.read_text())["agent"] == "opencode"
        assert _catalog_path(tmp_path).exists()
        assert json.loads(_catalog_path(tmp_path).read_text()) == {"sec": "running"}
        return
    assert doc["error"]["code"] == errors.FAILURE
    record = state.record_read("msb", "sec")
    assert record is not None
    assert record["agent"] == "opencode"
    assert record.get("ro_host_config") is True  # the record the recreate started from
    assert not _kit_record_path("msb", "sec").exists()

    monkeypatch.setattr(kit_msb, "apply_kit", real_apply)
    rc, doc = _invoke(capsys, "--backend", "msb", "create", "--recreate", "sec", "--yes", "--json")
    assert rc == 0
    assert doc["data"]["recreated"] is True


# ---------------------------------------------------------------------------
# `.` derives the sandbox name from the logical working directory.
# ---------------------------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinked cwd")
def test_dot_derives_the_name_from_the_logical_working_directory(monkeypatch, tmp_path, capsys):
    real = tmp_path / "real-target"
    real.mkdir()
    link = tmp_path / "my-proj"
    link.symlink_to(real, target_is_directory=True)
    _env(monkeypatch, tmp_path, fresh=True)
    monkeypatch.chdir(link)  # os.getcwd() now reports the physical real-target
    monkeypatch.setenv("PWD", str(link))  # the shell's logical $PWD

    rc, doc = _invoke(capsys, "--backend", "msb", "create", "opencode", ".", "--json")
    assert rc == 0
    assert doc["data"]["name"] == "opencode-my-proj"


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinked cwd")
def test_dot_ignores_a_pwd_that_does_not_name_the_working_directory(monkeypatch, tmp_path, capsys):
    real = tmp_path / "real-target"
    real.mkdir()
    other = tmp_path / "elsewhere"
    other.mkdir()
    _env(monkeypatch, tmp_path)
    monkeypatch.chdir(real)
    monkeypatch.setenv("PWD", str(other))  # stale: names a different directory

    assert cli._derive_name("opencode", common._logical_abspath(".")) == "opencode-real-target"


# ---------------------------------------------------------------------------
# Per-sandbox lock.
# ---------------------------------------------------------------------------

_SLOW_STUB = """
import os, sys, time
from pathlib import Path
args = sys.argv[1:]
gate = Path(os.environ["SLOW_GATE"])
if any("OPENCODE_SHA256_LINUX_X64=" in a for a in args):
    (gate / "installing").touch()
    deadline = time.monotonic() + 30
    while not (gate / "release").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
from acq_py import _stub_msb
raise SystemExit(_stub_msb.main(["msb", *args]))
"""


@pytest.mark.skipif(os.name == "nt", reason="the slow-stub wrapper is a POSIX command line")
@pytest.mark.parametrize("verb", ["rm", "stop"])
def test_concurrent_create_and_rm_are_serialized(monkeypatch, tmp_path, trusted_fresh_root, verb):
    tmp_path = trusted_fresh_root
    ws = tmp_path / "ws"
    ws.mkdir()
    gate = tmp_path / "gate"
    gate.mkdir()
    script = tmp_path / "slow_msb.py"
    script.write_text(_SLOW_STUB, encoding="utf-8")
    _env(monkeypatch, tmp_path, fresh=True, real_ancestors=True)
    monkeypatch.setenv("ACQ_MSB_BIN", f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
    monkeypatch.setenv("SLOW_GATE", str(gate))
    # Explicit synthetic preparation transport for this lock-serialization test;
    # normal production selection remains refused, not implicitly installed.
    fixture = (
        "from acq_py import fresh_launch,msb_preparation; "
        "fresh_launch.sdk_guest_preparation.run_preparation="
        "lambda name,identity,recheck,target_home,target_id,**paths: "
        "msb_preparation.run_preparation(name,identity,**paths); "
        "from acq_py.cli import main; raise SystemExit(main())"
    )
    base = [sys.executable, "-c", fixture, "--backend", "msb"]

    create = subprocess.Popen(
        [*base, "create", "opencode", str(ws), "--name", "box", "--json"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
    )
    rm = None
    try:
        deadline = time.monotonic() + 30
        while not (gate / "installing").exists():
            assert create.poll() is None, create.communicate()
            assert time.monotonic() < deadline, "create never reached the kit install"
            time.sleep(0.05)
        rm = subprocess.Popen(
            [*base, verb, "box", "--json"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
        )
        time.sleep(1.5)
        # The mutation must wait for the in-flight create rather than tear the sandbox down
        # underneath it.
        assert rm.poll() is None, rm.communicate()
    finally:
        (gate / "release").touch()
    c_out, c_err = create.communicate(timeout=60)
    r_out, r_err = rm.communicate(timeout=60)
    assert create.returncode == 0, (c_out, c_err)
    assert rm.returncode == 0, (r_out, r_err)
    assert json.loads(r_out.splitlines()[-1])["data"].get("backend_absent") is None
    if verb == "stop":
        assert json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8")) == {"box": "stopped"}
        assert state.record_path("msb", "box").exists()
        assert _kit_record_path("msb", "box").exists()
        return
    # rm ran after create finished: nothing of the sandbox is left behind.
    assert json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8")) == {}
    assert not state.record_path("msb", "box").exists()
    assert not _kit_record_path("msb", "box").exists()


def test_sandbox_lock_times_out_while_another_holder_has_it(monkeypatch, tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.2")
    with lock.sandbox_lock("msb", "box"):
        rc, doc = _invoke(capsys, "--backend", "msb", "create", "opencode", str(ws), "--name", "box", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.TIMEOUT
    assert "box" in doc["error"]["message"]
    catalog = _catalog_path(tmp_path)
    assert not catalog.exists() or "box" not in json.loads(catalog.read_text(encoding="utf-8"))
    assert state.record_read("msb", "box") is None


def test_stop_waits_before_backend_checks_or_tunnel_teardown(monkeypatch, tmp_path, capsys):
    from acq_py import publish

    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.2")
    events = []
    real_run = msb._run
    real_teardown = publish.teardown

    def backend(argv, **kwargs):
        events.append(argv[0])
        return real_run(argv, **kwargs)

    def teardown(name):
        events.append("teardown")
        return real_teardown(name)

    monkeypatch.setattr(msb, "_run", backend)
    monkeypatch.setattr(publish, "teardown", teardown)
    with lock.sandbox_lock("msb", "box"):
        rc, doc = _invoke(capsys, "--backend", "msb", "stop", "box", "--json")
        assert rc == 1 and doc["error"]["code"] == errors.TIMEOUT
        assert events == [], "stop must not check existence or tear down under another mutation"
        assert json.loads(_catalog_path(tmp_path).read_text())["box"] == "running"
    rc, doc = _invoke(capsys, "--backend", "msb", "stop", "box", "--json")
    assert rc == 0 and doc["data"]["state"] == "stopped"
    assert events == ["list", "teardown", "stop"]
    assert json.loads(_catalog_path(tmp_path).read_text())["box"] == "stopped"


_REPO = Path(__file__).resolve().parents[2]
_POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="Bash locks carry POSIX pids")


def _bash_lock(name: str = "box") -> Path:
    return lock._bash_lock_dir("msb", name)


def _bash(script: str, *args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    """Run ``script`` in Bash with acq.backends/common.sh sourced (its real lock code)."""
    return subprocess.run(
        ["bash", "-c", f'source "{_REPO}/acq.backends/common.sh" >/dev/null 2>&1; {script}', "bash", *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
    )


@_POSIX_ONLY
def test_a_live_bash_lock_for_the_same_sandbox_blocks_rm(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    bash_lock = _bash_lock()
    bash_lock.mkdir(parents=True)
    identity = lock._process_identity(os.getpid())
    assert identity
    (bash_lock / "owner").write_text(f"{os.getpid()} {identity}\n", encoding="utf-8")

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.TIMEOUT
    assert str(bash_lock) in doc["error"]["remediation"]
    assert "box" in json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8"))
    assert bash_lock.is_dir()  # a live holder's lock is never touched


@_POSIX_ONLY
def test_a_bash_lock_with_no_owner_is_kept_and_the_timeout_names_the_recovery_command(monkeypatch, tmp_path, capsys):
    # A directory with no owner file may be another command's lock in the
    # instant before it writes its owner, so it is never removed automatically.
    # The timeout says how to remove a leftover one, and that command works.
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    bash_lock = _bash_lock()
    bash_lock.mkdir(parents=True)

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1 and doc["error"]["code"] == errors.TIMEOUT
    command = f"rm -f -- {shlex.quote(str(bash_lock / 'owner'))} && rmdir -- {shlex.quote(str(bash_lock))}"
    assert doc["error"]["remediation"].endswith(
        f"remove the leftover lock directory: {command} (see docs/KNOWN_FAILURE_MODES.md, section 79)")
    assert bash_lock.is_dir()
    subprocess.run(["sh", "-c", command], check=True)
    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 0, doc


@_POSIX_ONLY
@pytest.mark.parametrize(
    "owner",
    [
        "999999999 12345",  # the owner process is gone
        "{pid} not-my-start-time",  # a reused PID: alive, but a different process
        "\u00b2 12345",  # a non-ASCII digit PID is not a PID
        "\u0663\u0664 12345",
    ],
)
def test_a_stale_bash_lock_is_recovered(monkeypatch, tmp_path, capsys, owner):
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    bash_lock = _bash_lock()
    bash_lock.mkdir(parents=True)
    (bash_lock / "owner").write_text(owner.format(pid=os.getpid()) + "\n", encoding="utf-8")

    rc, _doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 0
    assert not bash_lock.exists()  # recovered, then taken and released by acq


@_POSIX_ONLY
def test_an_ownerless_bash_lock_is_not_touched(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    bash_lock = _bash_lock()
    bash_lock.mkdir(parents=True)

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.TIMEOUT
    assert bash_lock.is_dir()


@_POSIX_ONLY
def test_a_stale_lock_retaken_before_its_removal_is_kept(monkeypatch, tmp_path):
    # Two commands judge the same lock stale. The other one recovers it and
    # takes it anew first; this one must not then remove that new, live lock.
    _env(monkeypatch, tmp_path)
    bash_lock = _bash_lock()
    bash_lock.mkdir(parents=True)
    (bash_lock / "owner").write_text("999999999 12345\n", encoding="utf-8")
    identity = lock._process_identity(os.getpid())
    assert identity
    live = f"{os.getpid()} {identity}"
    real = lock._bash_owner_state
    calls = []

    def judged_stale_then_retaken(path, line=None):
        verdict = real(path, line)
        if not calls:
            (bash_lock / "owner").write_text(live + "\n", encoding="utf-8")  # the other command's new lock
        calls.append(verdict)
        return verdict

    monkeypatch.setattr(lock, "_bash_owner_state", judged_stale_then_retaken)
    holder = lock._BashLock("msb", "box")
    assert holder.acquire() is False
    assert calls == ["stale", "live"] and holder.blocked
    assert (bash_lock / "owner").read_text(encoding="utf-8") == live + "\n"


@_POSIX_ONLY
def test_a_racing_takers_owner_file_is_never_overwritten(monkeypatch, tmp_path):
    # A Bash taker's mkdir is not exclusive with every coreutils, so it may
    # share the directory with this one. The exclusive create of the owner file
    # decides: this take backs off and leaves the winner's owner line alone.
    _env(monkeypatch, tmp_path)
    bash_lock = _bash_lock()
    bash_lock.mkdir(parents=True)
    identity = lock._process_identity(os.getpid())
    assert identity
    winner = f"{os.getpid()} {identity}\n"
    (bash_lock / "owner").write_text(winner, encoding="utf-8")
    real = os.mkdir

    def racy_mkdir(path, *args, **kwargs):
        with contextlib.suppress(FileExistsError):
            real(path, *args, **kwargs)

    holder = lock._BashLock("msb", "box")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(os, "mkdir", racy_mkdir)
        assert holder.acquire() is False
    assert holder.blocked and holder.token is None
    assert (bash_lock / "owner").read_text(encoding="utf-8") == winner


@_POSIX_ONLY
@pytest.mark.parametrize("planted", ["provider-input", "provider-input/msb"])
def test_a_link_in_the_lock_parent_is_never_followed(monkeypatch, tmp_path, capsys, planted):
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    root = lock.bash_provenance_dir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = root / planted
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(lock.SandboxLockUnsafe) as info:
        with lock.sandbox_lock("msb", "box"):
            pytest.fail("the lock was taken through a link")
    assert str(link) in str(info.value) and str(link) in (info.value.remediation or "")
    assert list(elsewhere.iterdir()) == []
    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1 and doc["error"]["code"] == errors.VALIDATION_FAILED
    assert "box" in json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8"))
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("token", ["12", "007"])
def test_owner_pid_accepts_ascii_digits(token):
    assert lock._owner_pid(token) == int(token)


@pytest.mark.parametrize("token", ["", "-1", "1.5", " 12", "\u00b2", "\u0663\u0664", "12a"])
def test_owner_pid_rejects_anything_but_ascii_digits(token):
    assert lock._owner_pid(token) is None


@_POSIX_ONLY
@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_bash_waits_for_a_python_held_sandbox_lock(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    with lock.sandbox_lock("msb", "ascii box"):
        held = _bash_lock("ascii box")
        owner = (held / "owner").read_text(encoding="utf-8").split()
        assert owner[0] == str(os.getpid())
        expected = subprocess.run(
            ["sh", "-c", 'ps -o lstart= -p "$1" | tr -d "[:space:]"', "sh", str(os.getpid())],
            capture_output=True, text=True,
        ).stdout
        assert " ".join(owner[1:]) == expected
        # Bash's own acquire refuses: the Python owner is live.
        proc = _bash(
            'ACQ_PROVIDER_INPUT_LOCK_RETRIES=1 acq_provider_input_lock_acquire msb "$1" $$', "ascii box"
        )
        assert proc.returncode == 1
        assert "owned by live pid" in proc.stderr
    assert not held.exists()


@_POSIX_ONLY
@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_python_waits_for_a_bash_held_sandbox_lock_and_recovers_it_when_stale(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    holder = subprocess.Popen(["sleep", "60"])
    try:
        proc = _bash('acq_provider_input_lock_acquire msb "$1" "$2"', "box", str(holder.pid))
        assert proc.returncode == 0, proc.stderr
        assert Path(proc.stdout.strip()) == _bash_lock()
        with pytest.raises(lock.SandboxLockTimeout) as info:
            with lock.sandbox_lock("msb", "box"):
                pass
        assert str(_bash_lock()) in (info.value.remediation or "")
    finally:
        holder.kill()
        holder.wait()
    with lock.sandbox_lock("msb", "box"):  # the Bash owner is gone: stale, recovered
        assert _bash_lock().is_dir()
    assert not _bash_lock().exists()


@pytest.mark.skipif(not (shutil.which("tr") and shutil.which("cksum")), reason="needs tr and cksum")
def test_bash_lock_key_matches_tr_and_cksum_for_a_non_ascii_name():
    name = "café box/ü"
    safe = subprocess.run(
        ["tr", "-c", "A-Za-z0-9._-", "_"], input=name.encode("utf-8"), capture_output=True,
        env={**os.environ, "LC_ALL": "C"},
    ).stdout.decode("ascii")
    total = subprocess.run(["cksum"], input=name.encode("utf-8"), capture_output=True).stdout.split()[0]
    assert lock._bash_safe(name) == safe == "caf___box___"
    assert lock._posix_cksum(name.encode("utf-8")) == int(total)


@_POSIX_ONLY
@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_unicode_lock_refusal_precedes_character_based_legacy_key_writes(monkeypatch, tmp_path):
    """Ambiguous legacy targets fail before creating either lock variant."""
    _env(monkeypatch, tmp_path)
    # Model the observed BSD UTF-8 complement behavior on Linux too. C locale
    # delegates to the real byte-based tool; this is not native BSD evidence.
    tools = tmp_path / "bsd-tools"
    tools.mkdir()
    tr = tools / "tr"
    real_tr = shutil.which("tr")
    assert real_tr is not None
    tr.write_text(
        f"#!{sys.executable}\nimport os, re, sys\n"
        "if sys.argv[1:] == ['-c', 'A-Za-z0-9._-', '_'] and os.environ.get('LC_ALL') != 'C':\n"
        "    print(re.sub(r'[^A-Za-z0-9._-]', '_', sys.stdin.buffer.read().decode('utf-8')), end='')\n"
        f"else:\n    os.execv({real_tr!r}, [{real_tr!r}, *sys.argv[1:]])\n",
        encoding="utf-8", newline="\n",
    )
    tr.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    name = "café box/ü"
    root = lock.bash_provenance_dir()
    before = sorted(root.rglob("*")) if root.exists() else []
    with pytest.raises(lock.SandboxLockUnsafe, match="non-ASCII sandbox mutations"):
        with lock.sandbox_lock("msb", name):
            pytest.fail("an ambiguous legacy lock was acquired")
    proc = _bash('ACQ_PROVIDER_INPUT_LOCK_RETRIES=1 acq_provider_input_lock_acquire msb "$1" $$', name)
    assert proc.returncode == 1
    assert "non-ASCII sandbox mutations" in proc.stderr
    assert (sorted(root.rglob("*")) if root.exists() else []) == before
    # Read-only legacy spelling remains unchanged, and witnesses why refusal
    # replaced the unrestricted byte-key parity claim.
    proc = _bash('acq_provider_input_root msb "$1"', name)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() + ".lock" != str(lock._bash_lock_dir("msb", name))


@_POSIX_ONLY
@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_bash_lock_dir_matches_bash_provider_input_root(monkeypatch, tmp_path):
    for name in ("box", "ascii box"):
        proc = _bash('acq_provider_input_root msb "$1"', name)
        assert proc.returncode == 0, proc.stderr
        assert str(lock._bash_lock_dir("msb", name)) == proc.stdout.strip() + ".lock"


@pytest.mark.parametrize("argv", [["rm", "café"], ["start", "café"], ["run", "café"],
                                  ["kit", "apply", "café", "opencode"], ["create", "shell", "--recreate", "café"],
                                  ["secret", "set", "café", "github"], ["github-scope", "café"],
                                  ["cp", "café:/guest", "local"], ["cp", "é:/guest", "local"],
                                  ["secret", "import", "github", "café", "--all"],
                                  ["secret", "import", "--all", "github", "café"]])
def test_non_ascii_target_refused_before_migration_or_backend(monkeypatch, tmp_path, capsys, argv):
    _env(monkeypatch, tmp_path)
    before = list(tmp_path.rglob("*"))
    monkeypatch.setattr(cli.migration, "migrate_tree", lambda: pytest.fail("migration ran"))
    monkeypatch.setattr(msb, "_run", lambda *a, **kw: pytest.fail("backend ran"))
    rc, doc = _invoke(capsys, "--backend", "msb", *argv, "--json")
    assert rc == 1
    assert "non-ASCII sandbox mutations" in doc["error"]["message"]
    assert list(tmp_path.rglob("*")) == before


def test_copy_drive_classification_requires_ascii_drive_letter(monkeypatch):
    before = os.name
    monkeypatch.setattr(common, "WINDOWS", True)
    assert common._sandbox_ref("C:/guest") is None
    assert common._sandbox_ref("é:/guest") == ("é", "/guest")
    assert os.name == before  # pytest's own cache/reporting path stays native


@pytest.mark.parametrize("argv", [["secret", "rm", "-g", "github"], ["secret", "set", "-g", "github"],
                                  ])
def test_global_mixed_targets_refused_before_first_write(monkeypatch, tmp_path, capsys, argv):
    _env(monkeypatch, tmp_path)
    monkeypatch.setattr(msb, "list_names", lambda: ["ascii-first", "café"])
    monkeypatch.setattr(cli.migration, "migrate_tree", lambda: pytest.fail("migration wrote"))
    monkeypatch.setattr(cli.secret.secretstore, "store", lambda *a: pytest.fail("credential wrote"))
    monkeypatch.setattr(common, "_read_secret_value", lambda *a: "fixture-value-not-a-secret")
    before = list(tmp_path.rglob("*"))
    rc, doc = _invoke(capsys, "--backend", "msb", *argv, "--json")
    assert rc == 1 and "non-ASCII sandbox mutations" in doc["error"]["message"]
    assert list(tmp_path.rglob("*")) == before


def _unlistable_sbx(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.39.0")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setattr(common.sbx, "list_names", lambda: None)
    monkeypatch.setattr(common, "_read_secret_value", lambda *a: "fixture-value-not-a-secret")


def test_global_secret_set_skips_an_unused_backend_it_cannot_list(monkeypatch, tmp_path, capsys):
    _unlistable_sbx(monkeypatch, tmp_path)
    rc = cli.main(["--backend", "msb", "secret", "set", "-g", "github", "--json"])
    out, err = capsys.readouterr()
    assert rc == 0, out
    assert "acq: skipping sbx: its sandboxes could not be listed; continuing with msb" in err
    assert "fixture-value-not-a-secret" not in out + err


def test_global_secret_set_refuses_an_active_backend_it_cannot_list(monkeypatch, tmp_path, capsys):
    _unlistable_sbx(monkeypatch, tmp_path)
    monkeypatch.setattr(cli.secret.secretstore, "store", lambda *a: pytest.fail("credential wrote"))
    rc, doc = _invoke(capsys, "--backend", "sbx", "secret", "set", "-g", "github", "--json")
    assert rc == 1
    assert "could not list sbx sandboxes" in doc["error"]["message"]
    assert "nothing was changed" in doc["error"]["remediation"]


@_POSIX_ONLY
@pytest.mark.parametrize("argv", [["rm", "café"], ["run", "café"], ["attach", "café"],
                                  ["secret", "set", "café", "github"], ["cp", "café:/guest", "local"]])
def test_bash_command_non_ascii_refusal_precedes_fetch_or_backend(monkeypatch, tmp_path, argv):
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    before = list(tmp_path.rglob("*"))
    proc = subprocess.run([shutil.which("bash"), str(_REPO / "acq"), "--backend", "msb", *argv],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 1
    assert "non-ASCII sandbox mutations" in proc.stderr
    assert list(tmp_path.rglob("*")) == before


@_POSIX_ONLY
@pytest.mark.parametrize("argv", [["secret", "rm", "-g", "github"],
                                  ["secret", "set", "github", "--host", "github.com", "--env", "GITHUB_TOKEN"]])
def test_bash_global_mixed_targets_refused_before_writes(monkeypatch, tmp_path, argv):
    tools = tmp_path / "tools"
    tools.mkdir()
    msb_bin = tools / "msb"
    msb_bin.write_text('#!/bin/sh\n[ "$1" = list ] || exit 97\nprintf "ascii-first\\ncafé\\n"\n',
                       encoding="utf-8", newline="\n")
    msb_bin.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    before = list(tmp_path.rglob("*"))
    proc = subprocess.run([shutil.which("bash"), str(_REPO / "acq"), "--backend", "msb", *argv],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 1
    assert "non-ASCII sandbox mutations" in proc.stderr
    assert list(tmp_path.rglob("*")) == before


@_POSIX_ONLY
@pytest.mark.parametrize("argv", [["provider-credential", "rm", "usai", "--help"],
                                  ["secret", "rm", "-g", "github", "--help"]])
def test_bash_help_never_lists_mutation_targets(monkeypatch, tmp_path, argv):
    tools = tmp_path / "tools"
    tools.mkdir()
    marker = tmp_path / "listed"
    msb_bin = tools / "msb"
    msb_bin.write_text(f'#!/bin/sh\nif [ "$1" = list ]; then touch "{marker}"; exit 97; fi\nexit 0\n',
                       encoding="utf-8", newline="\n")
    msb_bin.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    proc = subprocess.run([shutil.which("bash"), str(_REPO / "acq"), "--backend", "msb", *argv],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0
    assert not marker.exists()


def test_posix_cksum_matches_the_bash_lock_key():
    # `printf '%s' box | cksum` and `printf '' | cksum`.
    assert lock._posix_cksum(b"box") == 3360700413
    assert lock._posix_cksum(b"") == 4294967295


# ---------------------------------------------------------------------------
# Unique temp names for atomic record writes.
# ---------------------------------------------------------------------------

def test_record_writes_use_unique_temp_names(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    sources: list[str] = []
    real_replace = os.replace

    def spy(src, dst):
        sources.append(str(src))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    state.record_write("msb", "box", agent="shell", workspace="/w")
    state.record_write("msb", "box", agent="shell", workspace="/w")
    kits.kit_applied_write("msb", "box", "opencode", "opencode")
    kits.kit_applied_write("msb", "box", "opencode", "opencode")
    assert len(sources) == 4
    assert len(set(sources)) == 4
    assert all(not Path(s).exists() for s in sources)


# ---------------------------------------------------------------------------
# In-guest kit and substrate steps.
# ---------------------------------------------------------------------------

def _capture_subprocess(monkeypatch, *, raise_timeout=False):
    # Transport capture excludes the separate read-only version probe.
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.8.4")
    calls: list[tuple[list[str], dict]] = []

    def fake_run(argv, **kwargs):
        calls.append((list(argv), kwargs))
        if raise_timeout:
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout") or 0)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(msb.subprocess, "run", fake_run)
    return calls


_GUARDS = ["-e", "GIT_TERMINAL_PROMPT=0", "-e", "GIT_ASKPASS=/bin/false", "-e", "SSH_ASKPASS=/bin/false"]


def _contains(seq: list[str], sub: list[str]) -> bool:
    return any(seq[i:i + len(sub)] == sub for i in range(len(seq) - len(sub) + 1))


def test_kit_command_runs_detached_from_the_terminal_with_git_guards(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    calls = _capture_subprocess(monkeypatch)
    msb.kit_exec("box", kit_msb.exec_flags("1000", kit_msb.command_env([], [])), _INSTALL)
    (argv, kwargs), = calls
    assert kwargs.get("stdin") is subprocess.DEVNULL
    assert kwargs.get("timeout") is not None and kwargs["timeout"] > 0
    head = argv[: argv.index("--")]
    assert _contains(head, ["-u", "agent"])
    assert _contains(head, _GUARDS)
    assert argv[argv.index("--") + 1:] == _INSTALL


def test_kit_command_timeout_is_a_stable_error(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_KIT_TIMEOUT", "7")
    calls = _capture_subprocess(monkeypatch, raise_timeout=True)
    with pytest.raises(msb.MsbError) as info:
        msb.kit_exec("box", ["-u", "0"], _INSTALL)
    assert info.value.code == errors.TIMEOUT
    assert calls[0][1]["timeout"] == 7.0


def test_substrate_steps_run_as_their_own_user_detached_with_git_guards(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    calls = _capture_subprocess(monkeypatch)
    msb.provision_substrate("box", [("root", ["useradd", "-m", "agent"]), ("agent", ["install-nix", "--single-user"])])
    assert len(calls) == 2
    users = []
    for argv, kwargs in calls:
        head = argv[: argv.index("--")]
        users.append(head[head.index("-u") + 1])
        assert _contains(head, _GUARDS)
        assert kwargs.get("stdin") is subprocess.DEVNULL
        assert kwargs.get("timeout") is not None
    assert users == ["root", "agent"]


@pytest.mark.parametrize("gaps", [["nix", "agent-user"], ["agent-user", "direnv", "nix", "devenv"]])
def test_substrate_plan_creates_the_agent_user_first_as_root(gaps):
    from acq_py.commands import lifecycle

    steps = lifecycle._substrate_provision_steps(gaps)
    assert steps[0] == ("root", ["useradd", "-m", "agent"])
    assert all(user == "agent" for user, _argv in steps[1:])
    assert [argv[0] for _user, argv in steps[1:]][:1] == ["install-nix"]


# ---------------------------------------------------------------------------
# rm needs positive proof that a guest is gone before it clears host records.
# ---------------------------------------------------------------------------

def _created_box(monkeypatch, tmp_path, capsys):
    """Removal-only fixture: seed records without depending on a new create."""
    ws = tmp_path / "ws"
    ws.mkdir()
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    state.record_write("msb", "box", agent="opencode", workspace=str(ws))
    kits.kit_applied_write("msb", "box", "opencode", "opencode")
    assert _kit_record_path("msb", "box").exists()


def _records_intact():
    assert state.record_path("msb", "box").exists()
    assert _kit_record_path("msb", "box").exists()


def test_rm_keeps_records_when_remove_fails_and_listing_fails(monkeypatch, tmp_path, capsys):
    _created_box(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "remove")
    monkeypatch.setattr(msb, "list_names", lambda: None)

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.FAILURE
    assert "could not confirm" in doc["error"]["message"]
    _records_intact()
    assert "box" in json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8"))


def test_rm_keeps_records_of_an_apparent_orphan_when_listing_fails(monkeypatch, tmp_path, capsys):
    # The guest still exists, but msb cannot list it (and remove fails too): that
    # is not evidence that the guest is gone, so nothing is cleared.
    _created_box(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "remove")
    monkeypatch.setattr(msb, "list_names", lambda: None)
    monkeypatch.setattr(msb, "exists", lambda name: False)

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1
    _records_intact()


def test_rm_keeps_records_when_listing_raises(monkeypatch, tmp_path, capsys):
    _created_box(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "remove")

    def cannot_list():
        raise msb.cli_unavailable()

    monkeypatch.setattr(msb, "list_names", cannot_list)
    rc, _doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1
    _records_intact()


def test_rm_keeps_records_when_remove_fails_and_the_guest_is_still_listed(monkeypatch, tmp_path, capsys):
    _created_box(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("ACQ_MSB_STUB_FAIL", "remove")

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 1
    assert doc["error"]["message"] == "msb remove failed for sandbox 'box'"
    _records_intact()


def test_rm_trusts_a_successful_remove_even_when_listing_fails(monkeypatch, tmp_path, capsys):
    _created_box(monkeypatch, tmp_path, capsys)
    monkeypatch.setattr(msb, "list_names", lambda: None)
    monkeypatch.setattr(msb, "exists", lambda name: False)

    rc, doc = _invoke(capsys, "--backend", "msb", "rm", "box", "--json")
    assert rc == 0
    assert doc["data"] == {"name": "box", "backend": "msb", "removed": True}
    assert not state.record_path("msb", "box").exists()
    assert not _kit_record_path("msb", "box").exists()


# ---------------------------------------------------------------------------
# run, recreate and kit apply take the sandbox lock; recreate re-checks under it.
# ---------------------------------------------------------------------------

def test_run_waits_for_the_sandbox_lock(monkeypatch, tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    _env(monkeypatch, tmp_path)
    qualified_session_fixture(monkeypatch)
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    with lock.sandbox_lock("msb", "box"):
        rc, doc = _invoke(capsys, "--backend", "msb", "run", "opencode", str(ws), "--name", "box", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.TIMEOUT
    assert state.record_read("msb", "box") is None
    assert not _catalog_path(tmp_path).exists() or "box" not in json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8"))


def _sec_sandbox(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"sec": "running"})
    path = state.record_path("msb", "sec")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_SEC_RECORD), encoding="utf-8")
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", json.dumps({"sec": "missing"}))


def _spy_removes(monkeypatch) -> list[str]:
    removed: list[str] = []
    real = msb.remove

    def spy(name):
        removed.append(name)
        return real(name)

    monkeypatch.setattr(msb, "remove", spy)
    return removed


def test_recreate_waits_for_the_sandbox_lock(monkeypatch, tmp_path, capsys):
    _sec_sandbox(monkeypatch, tmp_path)
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    removed = _spy_removes(monkeypatch)
    with lock.sandbox_lock("msb", "sec"):
        rc, doc = _invoke(capsys, "--backend", "msb", "create", "--recreate", "sec", "--yes", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.TIMEOUT
    assert removed == []


def _on_lock_entry(monkeypatch, action):
    """Run ``action`` the moment a command gets the sandbox lock (a racing command's effect)."""
    real = lock.sandbox_lock

    @contextlib.contextmanager
    def racing(backend, name):
        with real(backend, name):
            action()
            yield

    monkeypatch.setattr(lock, "sandbox_lock", racing)


def test_recreate_rereads_the_record_under_the_lock(monkeypatch, tmp_path, capsys):
    _sec_sandbox(monkeypatch, tmp_path)
    removed = _spy_removes(monkeypatch)
    _on_lock_entry(monkeypatch, lambda: state.record_remove("msb", "sec"))  # a racing rm

    rc, doc = _invoke(capsys, "--backend", "msb", "create", "--recreate", "sec", "--yes", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.SANDBOX_NOT_FOUND
    assert removed == []


def test_recreate_rechecks_eligibility_under_the_lock(monkeypatch, tmp_path, capsys):
    # A concurrent recreate finished first: the sandbox now has its read-only
    # mount, and this recreate must not destroy the guest that one just rebuilt.
    _sec_sandbox(monkeypatch, tmp_path)
    removed = _spy_removes(monkeypatch)
    _on_lock_entry(monkeypatch, lambda: os.environ.__setitem__("ACQ_SECURITY_MOUNT_STATE", json.dumps({"sec": "ok"})))

    rc, doc = _invoke(capsys, "--backend", "msb", "create", "--recreate", "sec", "--yes", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.VALIDATION_FAILED
    assert removed == []
    assert "sec" in json.loads(_catalog_path(tmp_path).read_text(encoding="utf-8"))


def test_kit_apply_waits_for_the_sandbox_lock(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    _write_catalog(tmp_path, {"box": "running"})
    monkeypatch.setenv("ACQ_SANDBOX_LOCK_TIMEOUT", "0.3")
    installs = _spy_installs(monkeypatch)
    with lock.sandbox_lock("msb", "box"):
        rc, doc = _invoke(capsys, "--backend", "msb", "kit", "apply", "box", "opencode", "--json")
    assert rc == 1
    assert doc["error"]["code"] == errors.TIMEOUT
    assert installs == []
    assert not _kit_record_path("msb", "box").exists()


# ---------------------------------------------------------------------------
# `.` with a $PWD that normalises to a different directory.
# ---------------------------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinked cwd")
def test_dot_ignores_a_pwd_whose_normal_form_is_a_different_directory(monkeypatch, tmp_path):
    target = tmp_path / "a" / "b"
    target.mkdir(parents=True)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "link").symlink_to(target, target_is_directory=True)
    monkeypatch.chdir(tmp_path / "a")
    # Physically x/link/.. is a (the cwd); lexically it is x, a different directory.
    monkeypatch.setenv("PWD", str(tmp_path / "x" / "link" / ".."))

    assert common._logical_abspath(".") == str((tmp_path / "a").resolve())
    assert cli._derive_name("opencode", common._logical_abspath(".")) == "opencode-a"
