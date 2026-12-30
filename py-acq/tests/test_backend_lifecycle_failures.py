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
from pathlib import Path

import pytest

from acq_py import (
    kit_msb,
    kit_sbx,
    kits,
    msb,
    msb_clone,
    provider_input,
    security,
    state,
)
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


def _init_clone_source(workspace):
    for args in (["init"], ["config", "user.name", "Test"], ["config", "user.email", "test@example.invalid"],
                 ["commit", "--allow-empty", "-m", "initial"]):
        subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=workspace,
                       check=True, capture_output=True, text=True)


@pytest.mark.parametrize("removal", ["present", "unknown", "absent", "success"])
@pytest.mark.parametrize("clone", [False, True])
def test_failed_msb_create_cleans_owned_records_only_when_guest_is_gone(monkeypatch, tmp_path, removal, clone):
    workspace = _environment(monkeypatch, tmp_path, "msb")
    if clone:
        _init_clone_source(workspace)
    monkeypatch.setenv("REMOVAL_OUTCOME", removal)
    snapshot = tmp_path / "recovery.json"
    monkeypatch.setenv("RECOVERY_SNAPSHOT", str(snapshot))
    _wrapper(monkeypatch, tmp_path, "msb", '''
import json, os, sys
from pathlib import Path
from acq_py import _stub_msb, msb, provider_input, security, state
args = sys.argv[1:]
if args[0] == "exec" and any("created=0\\n" in arg for arg in args):
    raise SystemExit(1)
if args[0] == "remove":
    paths = [state.record_path("msb", "box"), msb.held_path("box"),
             security.host_config_dir("box"), provider_input.input_root("msb", "box")]
    files = [f for p in paths for f in (p.rglob("*") if p.is_dir() else [p]) if f.is_file()]
    Path(os.environ["RECOVERY_SNAPSHOT"]).write_text(json.dumps({str(f): f.read_bytes().hex() for f in files}))
    if os.environ["REMOVAL_OUTCOME"] in ("absent", "success"):
        rc = _stub_msb.main(["msb", *args])
        if os.environ["REMOVAL_OUTCOME"] == "success":
            raise SystemExit(rc)
    print("backend-private-diagnostic", file=sys.stderr)
    raise SystemExit(1)
# The outage belongs to recovery, after create succeeded and removal was tried.
if (args[0] == "list" and Path(os.environ["RECOVERY_SNAPSHOT"]).exists()
        and os.environ["REMOVAL_OUTCOME"] in ("unknown", "success")):
    print("backend-private-diagnostic", file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(_stub_msb.main(["msb", *args]))
''')

    rc, doc, err = _cli("msb", "create", "shell", str(workspace), "--name", "box", *(["--clone"] if clone else []))
    assert rc == 1 and "error" in doc
    assert "agent user" in doc["error"]["message"]
    paths = [state.record_path("msb", "box"), msb.held_path("box"),
             security.host_config_dir("box"), provider_input.input_root("msb", "box")]
    before = json.loads(snapshot.read_text())
    assert before
    if removal in ("present", "unknown"):
        assert all(p.exists() for p in paths)
        assert {p: Path(p).read_bytes().hex() for p in before} == before
        assert "host records were kept" in err
        assert "acq --backend msb rm box" in err
        assert msb_clone.present("box") is clone
    else:
        assert all(not p.exists() for p in paths)
        assert "host records were kept" not in err
        assert not msb_clone.present("box")
    assert "backend-private-diagnostic" not in err


@pytest.mark.parametrize("backend", ["sbx", "msb"])
@pytest.mark.parametrize("artifact", ["provider", "host_config", "provenance", "cli_kits"])
@pytest.mark.parametrize("listing", ["absent", "unknown"])
def test_rm_recognizes_each_owned_orphan_artifact(monkeypatch, tmp_path, backend, artifact, listing):
    _environment(monkeypatch, tmp_path, backend)
    paths = {
        "provider": provider_input.input_root(backend, "box"),
        "host_config": kit_sbx.host_config_dir("box") if backend == "sbx" else security.host_config_dir("box"),
        "provenance": kits._provenance_path(backend, "box"),
        "cli_kits": kit_msb._cli_kits_path("box", backend),
    }
    target = paths[artifact]
    if artifact in ("provider", "host_config"):
        target.mkdir(parents=True)
        leaf = target / "owned-record"
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        leaf = target
    leaf.write_text("unreadable-schema-contents", encoding="utf-8")
    other = target.with_name(target.name + ".unrelated")
    other.write_text("keep unrelated records", encoding="utf-8")
    monkeypatch.setenv("LISTING_OUTCOME", listing)
    _wrapper(monkeypatch, tmp_path, backend, f'''
import os, sys
from acq_py import _stub_{backend}
args = sys.argv[1:]
if args[0] in ("rm", "remove") or (args[0] in ("ls", "list") and os.environ["LISTING_OUTCOME"] == "unknown"):
    raise SystemExit(1)
raise SystemExit(_stub_{backend}.main(["{backend}", *args]))
''')

    rc, doc, err = _cli(backend, "rm", "box")
    if listing == "absent":
        assert rc == 0, (doc, err)
        assert doc["data"]["removed"] is True and doc["data"]["backend_absent"] is True
        assert not target.exists()
    else:
        assert rc == 1 and "host records were kept" in doc["error"]["message"]
        assert leaf.read_text() == "unreadable-schema-contents"
    assert other.read_text() == "keep unrelated records"
