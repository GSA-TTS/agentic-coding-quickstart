"""SDK exec checks guest readiness; interactive shell refuses before those probes."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from acq_py import state

STRICT_MSB = r'''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
catalog = Path(os.environ["READINESS_CATALOG"])
status = catalog.read_text()
with open(os.environ["READINESS_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
from acq_py import _stub_msb
handled = _stub_msb._fresh_control(args, {"box": "running"})
if handled is not None:
    sys.exit(handled)
command = args[args.index("--") + 1:] if "--" in args else []
if len(command) > 3 and command[3].startswith("acq-launch-"):
    _stub_msb._fixture_write("fresh-instances", {"box": {
        "boot": "boot_" + "b" * 32, "created_at": "strict-instance"}})
    sys.exit(_stub_msb._fresh_exec("box", args[1:args.index("--")], command))
if args == ["--version"]:
    print("msb 0.8.4")
elif args[:1] == ["list"]:
    if status == "list-timeout" or (status == "running-list-timeout" and "--running" in args):
        import time
        time.sleep(5)
    if status == "list-failed" or (status == "running-list-failed" and "--running" in args):
        sys.exit(7)
    if status != "missing" and ("--running" not in args or status == "running"):
        print("box")
elif args[:1] == ["exec"]:
    if status != "running":
        print("STRICT: exec on stopped guest", file=sys.stderr)
        sys.exit(91)
    if "getent passwd agent" in " ".join(args):
        print("/bin/sh")
    if ".acq-ro-probe" in " ".join(args):
        sys.exit(int(os.environ.get("READINESS_WRITE_RESULT", "0")))
elif args[:1] == ["inspect"]:
    mount = {"guest": "/var/lib/acq/host", "host": os.environ["READINESS_HOST_CONFIG"],
             "type": "Bind", "options": {"readonly": True}}
    print(json.dumps({"name": "box", "created_at": "strict-instance", "status": "Running", "pending_changes": [],
                      "storage": {"path": os.environ["MSB_HOME"] + "/sandboxes/box"},
                      "active_config": {"mounts": [mount]}}))
elif args == ["start", "box"]:
    catalog.write_text("running")
else:
    print("STRICT: unexpected backend operation", file=sys.stderr)
    sys.exit(92)
'''


@pytest.fixture
def readiness_backend(tmp_path, monkeypatch):
    script = tmp_path / "strict-msb.py"
    script.write_text(STRICT_MSB, encoding="utf-8")
    catalog = tmp_path / "catalog"
    catalog.write_text("stopped")
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("ACQ_MSB_BIN", shlex.join([sys.executable, str(script)]))
    monkeypatch.setenv("ACQ_TEST_SYNTHETIC_CLI_SESSION", "1")
    monkeypatch.setenv("READINESS_CATALOG", str(catalog))
    monkeypatch.setenv("READINESS_LOG", str(log))
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "sdk.jsonl"))
    state.record_write("msb", "box", agent="shell", workspace="/work", ro_host_config=True)
    from acq_py import security
    monkeypatch.setenv("READINESS_HOST_CONFIG", str(security.host_config_dir("box")))
    return catalog, log


def run_session(verb, json_mode):
    argv = [sys.executable, "-m", "acq_py", "--backend", "msb"]
    if json_mode:
        argv.append("--json")
    argv += [verb, "box"]
    if verb == "exec":
        argv += ["--", "true"]
    return subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=10)


def assert_shell_unqualified(proc, log, json_mode, *, offset=0):
    assert proc.returncode == 1
    assert "foreground SDK transport is unqualified" in proc.stdout + proc.stderr
    if json_mode:
        error = json.loads(proc.stdout)["error"]
        assert error["code"] == "unsupported_capability"
    else:
        assert proc.stdout == ""
    calls = [json.loads(line) for line in log.read_text().splitlines()[offset:]]
    assert calls
    assert all(call == ["--version"] or call[1:] == ["--help"] for call in calls)


@pytest.mark.parametrize("verb", ["exec", "shell"])
@pytest.mark.parametrize("json_mode", [False, True])
@pytest.mark.parametrize("ro_required", [False, True])
@pytest.mark.parametrize("agent", ["shell", "opencode"])
def test_stopped_session_refuses_before_any_guest_probe(readiness_backend, verb, json_mode, ro_required, agent):
    _, log = readiness_backend
    state.record_write("msb", "box", agent=agent, workspace="/work", ro_host_config=ro_required)
    proc = run_session(verb, json_mode)
    if verb == "shell":
        assert_shell_unqualified(proc, log, json_mode)
        assert readiness_backend[0].read_text() == "stopped"
        return
    assert proc.returncode == 1
    output = proc.stdout + proc.stderr
    assert "stopped" in output and "acq start box" in output
    assert "recreate" not in output and "acq create" not in output
    assert "STRICT" not in output
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert calls == [["--version"], ["--version"], ["list", "-q"], ["--version"], ["list", "--running", "-q"]]
    if json_mode:
        doc = json.loads(proc.stdout)
        assert doc["command"] == verb and doc["error"]["code"] == "failure"
    else:
        assert proc.stdout == ""


@pytest.mark.parametrize("verb", ["exec", "shell"])
@pytest.mark.parametrize("json_mode", [False, True])
@pytest.mark.parametrize("status,code", [
    ("missing", "sandbox_not_found"),
    ("list-failed", "failure"),
    ("running-list-failed", "failure"),
])
def test_missing_and_inspection_failure_are_distinct(readiness_backend, verb, json_mode, status, code):
    catalog, log = readiness_backend
    catalog.write_text(status)
    proc = run_session(verb, json_mode)
    if verb == "shell":
        assert_shell_unqualified(proc, log, json_mode)
        assert catalog.read_text() == status
        return
    assert proc.returncode == 1
    output = proc.stdout + proc.stderr
    assert "acq start" not in output and "stopped" not in output
    assert ("not found" if status == "missing" else "could not inspect") in output
    assert "STRICT" not in output
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert all(call[0] in ("--version", "list") for call in calls)
    if json_mode:
        assert json.loads(proc.stdout)["error"]["code"] == code


@pytest.mark.parametrize("verb", ["exec", "shell"])
def test_explicit_start_enables_exec_but_not_interactive_shell(readiness_backend, verb):
    catalog, log = readiness_backend
    initial = run_session(verb, True)
    if verb == "shell":
        assert_shell_unqualified(initial, log, True)
    else:
        assert initial.returncode == 1
        assert "stopped" in json.loads(initial.stdout)["error"]["message"]
    proc = subprocess.run(
        [sys.executable, "-m", "acq_py", "--backend", "msb", "--json", "start", "box"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert catalog.read_text() == "running"
    before = len(log.read_text().splitlines())
    proc = run_session(verb, True)
    if verb == "shell":
        assert_shell_unqualified(proc, log, True, offset=before)
        assert catalog.read_text() == "running"
        return
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["data"]["exit_code"] == 0
    calls = [json.loads(line) for line in log.read_text().splitlines()[before:]]
    assert any(call[0] == "inspect" for call in calls)
    execs = [call for call in calls if call[0] == "exec" and "--help" not in call]
    assert len(execs) == 2  # trust probes only; user command is SDK data
    sdk = [json.loads(line) for line in Path(os.environ["FAKE_LOG"]).read_text().splitlines()]
    assert len(sdk) == 1 and sdk[0]["transport"] == "sdk"
    assert sdk[0]["argv"] == ["true"] and sdk[0]["tty"] is False


@pytest.mark.parametrize("verb", ["exec", "shell"])
@pytest.mark.parametrize("status", ["list-timeout", "running-list-timeout"])
def test_inspection_timeout_is_bounded_and_does_not_touch_guest(readiness_backend, monkeypatch, verb, status):
    catalog, log = readiness_backend
    catalog.write_text(status)
    monkeypatch.setenv("ACQ_LIST_TIMEOUT", "0.1")
    proc = run_session(verb, True)
    if verb == "shell":
        assert_shell_unqualified(proc, log, True)
        assert catalog.read_text() == status
        return
    assert proc.returncode == 1
    doc = json.loads(proc.stdout)
    assert doc["error"]["code"] == "timeout"
    assert "acq start" not in proc.stdout and "recreate" not in proc.stdout
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert all(call[0] in ("--version", "list") for call in calls)


@pytest.mark.parametrize("verb", ["exec", "shell"])
@pytest.mark.parametrize("write_result", ["1", "2"])
def test_running_guest_still_requires_confirmed_trust(readiness_backend, monkeypatch, verb, write_result):
    catalog, log = readiness_backend
    catalog.write_text("running")
    monkeypatch.setenv("READINESS_WRITE_RESULT", write_result)
    proc = run_session(verb, True)
    if verb == "shell":
        assert_shell_unqualified(proc, log, True)
        assert catalog.read_text() == "running"
        return
    assert proc.returncode == 1
    assert json.loads(proc.stdout)["error"]["code"] == "security_exception"
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    execs = [call for call in calls if call[0] == "exec" and "--help" not in call]
    assert len(execs) == 2  # trust probes only; no preparation or user session
