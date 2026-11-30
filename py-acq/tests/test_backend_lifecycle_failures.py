"""Offline CLI regressions for lifecycle setup and mounted-input cleanup.

Backend wrappers inject failures at the guest execution/removal boundary; the
real CLI, adapters, kit application and host records run unchanged. These are
stub-backed observations, not native backend qualification.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys

import pytest

from acq_py import kits, msb, provider_input, state
from provider_input_helpers import current_generation

pytestmark = pytest.mark.provider_key


def _environment(monkeypatch, tmp_path, backend):
    monkeypatch.setenv(f"ACQ_{backend.upper()}_BIN", "__stub__")
    monkeypatch.setenv(f"ACQ_{backend.upper()}_INSTALLED", "1")
    monkeypatch.setenv(f"{backend.upper()}_HOME", str(tmp_path / backend))
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return workspace


def _cli(backend, *args):
    proc = subprocess.run(
        [sys.executable, "-m", "acq_py", "--backend", backend, *args, "--json"],
        capture_output=True, text=True, timeout=60,
    )
    return proc.returncode, json.loads(proc.stdout), proc.stderr


def _wrapper(monkeypatch, tmp_path, backend, source):
    script = tmp_path / f"{backend}_wrapper.py"
    script.write_text(source, encoding="utf-8")
    monkeypatch.setenv(f"ACQ_{backend.upper()}_BIN",
                       f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")


@pytest.mark.parametrize("command", ["start", "restart"])
def test_agent_user_failure_never_reports_a_successful_heal(monkeypatch, tmp_path, command):
    workspace = _environment(monkeypatch, tmp_path, "msb")
    assert _cli("msb", "create", "shell", str(workspace), "--name", "box")[0] == 0
    if command == "start":
        assert _cli("msb", "stop", "box")[0] == 0
    record = state.record_path("msb", "box").read_bytes()
    bindings = msb.held_read("box").bindings
    provenance_path = kits._provenance_path("msb", "box")
    old = json.loads(provenance_path.read_text())
    old["recorded_at"] = "2000-01-01T00:00:00+00:00"
    provenance_path.write_text(json.dumps(old), encoding="utf-8")
    provenance = provenance_path.read_bytes()
    root = provider_input.input_root("msb", "box")
    generation = current_generation(root)
    _wrapper(monkeypatch, tmp_path, "msb", '''
import sys
from acq_py import _stub_msb
args = sys.argv[1:]
if args[0] == "exec" and any("created=0\\n" in arg for arg in args):
    print("forced agent-user setup failure", file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(_stub_msb.main(["msb", *args]))
''')

    rc, doc, err = _cli("msb", command, "box")
    assert rc == 1, doc
    assert "error" in doc and "data" not in doc
    assert "is running" in doc["error"]["message"]
    assert "agent user" in doc["error"]["message"]
    assert "could not establish a writable agent home" in err
    assert "did not apply to sandbox" not in err
    assert state.record_path("msb", "box").read_bytes() == record
    assert msb.held_read("box").bindings == bindings
    assert kits._provenance_path("msb", "box").read_bytes() == provenance
    assert root.exists()
    assert current_generation(root) == generation
    assert _cli("msb", "ls")[1]["data"]["sandboxes"][0]["state"] == "running"


@pytest.mark.parametrize("orphan", [False, True])
def test_sbx_rm_removes_published_provider_inputs_only_after_guest_removal(monkeypatch, tmp_path, orphan):
    workspace = _environment(monkeypatch, tmp_path, "sbx")
    assert _cli("sbx", "create", "shell", str(workspace), "--name", "box")[0] == 0
    root = provider_input.input_root("sbx", "box")
    generation = current_generation(root)
    assert generation.is_dir()
    assert (generation / "models" / "providers" / "usai").is_dir()
    if orphan:
        catalog = tmp_path / "sbx" / ".docker-sbx" / "catalog.json"
        catalog.write_text("{}", encoding="utf-8")
    _wrapper(monkeypatch, tmp_path, "sbx", '''
import sys
from acq_py import _stub_sbx, provider_input
args = sys.argv[1:]
if args[0] == "rm":
    root = provider_input.input_root("sbx", "box")
    if not (root / "current").exists():
        raise SystemExit("provider input removed before backend removal")
raise SystemExit(_stub_sbx.main(["sbx", *args]))
''')

    rc, doc, err = _cli("sbx", "rm", "box")
    assert rc == 0, (doc, err)
    assert doc["data"]["removed"] is True
    assert bool(doc["data"].get("backend_absent")) is orphan
    assert not root.exists()
    assert not generation.exists()
    assert not state.record_path("sbx", "box").exists()
    assert not kits._provenance_path("sbx", "box").exists()


@pytest.mark.parametrize("listing_fails", [False, True])
def test_failed_sbx_rm_preserves_the_mounted_generation_and_host_records(monkeypatch, tmp_path, listing_fails):
    workspace = _environment(monkeypatch, tmp_path, "sbx")
    assert _cli("sbx", "create", "shell", str(workspace), "--name", "box")[0] == 0
    root = provider_input.input_root("sbx", "box")
    generation = current_generation(root)
    record = state.record_path("sbx", "box").read_bytes()
    provenance = kits._provenance_path("sbx", "box").read_bytes()
    monkeypatch.setenv("FAIL_LISTING", "1" if listing_fails else "0")
    _wrapper(monkeypatch, tmp_path, "sbx", '''
import os, sys
from acq_py import _stub_sbx
args = sys.argv[1:]
if args[0] == "rm" or (args[0] == "ls" and os.environ["FAIL_LISTING"] == "1"):
    raise SystemExit(1)
raise SystemExit(_stub_sbx.main(["sbx", *args]))
''')

    rc, doc, _err = _cli("sbx", "rm", "box")
    assert rc == 1 and "error" in doc
    assert generation.is_dir() and current_generation(root) == generation
    assert state.record_path("sbx", "box").read_bytes() == record
    assert kits._provenance_path("sbx", "box").read_bytes() == provenance
