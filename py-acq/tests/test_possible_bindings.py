"""Conservative binding bookkeeping through MSB feed, removal and snapshot seams."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from acq_py import cli, msb, secretstore


@pytest.fixture
def box(monkeypatch, tmp_path):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.7")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb"))
    for name in ("USAI_API_KEY", "GITHUB_TOKEN", "ACQ_SECRET_NO_LIVE_REFEED"):
        monkeypatch.delenv(name, raising=False)
    catalog = tmp_path / "msb" / ".microsandbox" / "catalog.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({"box": "running"}))
    msb.HeldRecord("box", complete=True).save()
    return catalog.parent / "secrets.json"


def _remove(capsys, scope="-g"):
    rc = cli.main(["--backend", "msb", "secret", "rm", scope, "svc", "--json"])
    out, err = capsys.readouterr()
    assert "synthetic-binding-value" not in out + err
    return rc, json.loads(out)


def _effect(monkeypatch, outcome):
    real = msb._modify
    calls = []

    def modify(name, flags, secret_env=None, timeout=None):
        calls.append(list(flags))
        result = real(name, flags, secret_env, timeout)
        if "--secret" in flags:
            assert result
            if outcome == "failure":
                return False
            if outcome == "interrupt":
                raise KeyboardInterrupt
            raise subprocess.TimeoutExpired(["modify", name], 1)
        return result

    monkeypatch.setattr(msb, "_modify", modify)
    return calls


@pytest.mark.parametrize("outcome", ["failure", "interrupt", "timeout"])
@pytest.mark.parametrize("remove_fails", [False, True])
@pytest.mark.parametrize("scope", ["-g", "box"])
def test_uncertain_add_is_revoked_before_removal_confirms(monkeypatch, box, capsys, outcome, remove_fails, scope):
    sandbox = None if scope == "-g" else scope
    secretstore.set_secret("svc", sandbox, "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    calls = _effect(monkeypatch, outcome)
    expected = {"failure": msb.MsbError, "interrupt": KeyboardInterrupt, "timeout": subprocess.TimeoutExpired}[outcome]
    with pytest.raises(expected):
        msb.secret_feed(secretstore.GLOBAL if sandbox is None else secretstore.sandbox_scope(sandbox), "svc", "")
    assert "SVC_KEY" in json.loads(box.read_text())["box"]
    snapshot = msb.held_apply_snapshot("box")
    assert snapshot.services["svc"].status != "applied" and snapshot.reuse_eligible is False
    calls.clear()
    if remove_fails:
        monkeypatch.setenv("ACQ_MSB_STUB_FAIL_RM", "box")
    rc, doc = _remove(capsys, scope)
    assert ["--secret-rm", "SVC_KEY"] in calls
    assert rc == (1 if remove_fails else 0)
    if remove_fails:
        assert doc["error"]["code"] == "unbind_failed"
        assert secretstore.exists("svc", sandbox)
        monkeypatch.delenv("ACQ_MSB_STUB_FAIL_RM")
        calls.clear()
        assert _remove(capsys, scope)[0] == 0
        assert ["--secret-rm", "SVC_KEY"] in calls
    assert "SVC_KEY" not in json.loads(box.read_text())["box"]
    assert not secretstore.exists("svc", sandbox)


@pytest.mark.parametrize("boundary", ["before-call", "after-call"])
def test_interrupt_at_record_boundaries_preserves_removal(monkeypatch, box, capsys, boundary):
    secretstore.set_secret("svc", None, "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    real = msb._modify
    calls = []

    def interrupt(name, flags, secret_env=None, timeout=None):
        calls.append(list(flags))
        if "--secret" in flags:
            rec = msb.held_read(name)
            assert rec.possible_bindings == [{"env": "SVC_KEY", "service": "svc",
                                               "host": "api.example.gov", "scope": "global"}]
            assert rec.apply["svc"]["status"] == "pending"
            if boundary == "after-call":
                assert real(name, flags, secret_env, timeout)
            raise KeyboardInterrupt
        return real(name, flags, secret_env, timeout)

    monkeypatch.setattr(msb, "_modify", interrupt)
    with pytest.raises(KeyboardInterrupt):
        msb.secret_feed(secretstore.GLOBAL, "svc", "")
    assert _remove(capsys)[0] == 0
    assert ["--secret-rm", "SVC_KEY"] in calls
    assert msb.held_read("box").possible_bindings == []


@pytest.mark.parametrize("change", ["rotation", "rename", "host", "scope"])
def test_replacement_uncertainty_keeps_every_removal_target(monkeypatch, box, capsys, change):
    secretstore.set_secret("svc", None, "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    msb.secret_feed(secretstore.GLOBAL, "svc", "")
    env = "NEW_KEY" if change == "rename" else "SVC_KEY"
    host = "new.example.gov" if change == "host" else "api.example.gov"
    sandbox = "box" if change == "scope" else None
    secretstore.set_secret("svc", sandbox, "synthetic-binding-value", host, env)
    calls = _effect(monkeypatch, "failure")
    with pytest.raises(msb.MsbError):
        msb.secret_feed(secretstore.GLOBAL if sandbox is None else secretstore.sandbox_scope(sandbox), "svc", "")
    if change in ("rename", "host"):
        assert ["--secret-rm", "SVC_KEY"] in calls
    calls.clear()
    assert _remove(capsys, "box" if sandbox else "-g")[0] == 0
    assert ["--secret-rm", env] in calls
    if change == "scope":
        assert all(e["scope"] == "global" for e in msb.held_read("box").possible_bindings)
        calls.clear()
        assert _remove(capsys)[0] == 0
        assert ["--secret-rm", env] in calls
    assert msb.held_read("box").possible_bindings == []


def test_previous_schema_two_record_loads_without_possible_inventory(box):
    path = msb.held_path("box")
    doc = json.loads(path.read_text())
    doc.pop("possible_bindings", None)
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    assert msb.held_read("box").possible_bindings == []
    assert path.read_bytes() == before


@pytest.mark.parametrize("entry", [None, {}, {"env": "PATH", "service": "svc", "host": "api.example.gov",
                                            "scope": "global"}])
def test_invalid_possible_inventory_is_refused(box, entry):
    path = msb.held_path("box")
    doc = json.loads(path.read_text())
    doc["possible_bindings"] = [entry]
    path.write_text(json.dumps(doc))
    with pytest.raises(msb.MsbError):
        msb.held_read("box")
    assert msb.rotate_holds_key() is None


def test_possible_binding_cannot_report_or_promote_delivery(monkeypatch, box):
    secretstore.set_secret("svc", None, "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    identity = msb.effective_identity("svc", "box")

    def mutate(rec):
        rec.bindings["SVC_KEY"] = {"service": "svc", "host": "api.example.gov", "scope": "global"}
        rec.possible_bindings = [{"env": "SVC_KEY", **rec.bindings["SVC_KEY"]}]
        rec.apply["svc"] = msb.apply_entry(identity, status="applied")

    msb.held_update("box", mutate)
    assert msb.held_apply_snapshot("box").services["svc"].status == "unknown"
    msb._begin_start_attempts("box")
    assert msb.confirm_delivery("box") == []
    assert msb.held_apply_snapshot("box").reuse_eligible is False


@pytest.mark.parametrize("boundary", ["before-call", "after-call"])
def test_process_death_keeps_revocation_identity(monkeypatch, box, capsys, boundary):
    import threading

    secretstore.set_secret("svc", None, "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    script = '''
import sys
from acq_py import msb, secretstore
real = msb._modify
def pause(name, flags, secret_env=None, timeout=None):
    if sys.argv[1] == "after-call":
        assert real(name, flags, secret_env, timeout)
    print("boundary", flush=True)
    sys.stdin.read(1)
msb._modify = pause
msb.secret_feed(secretstore.GLOBAL, "svc", "")
'''
    child = subprocess.Popen([sys.executable, "-c", script, boundary], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    observed = []
    reader = threading.Thread(target=lambda: observed.append(child.stdout.readline()), daemon=True)
    reader.start()
    try:
        reader.join(30)
        assert observed == ["boundary\n"]
        child.kill()
        child.wait(timeout=15)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=15)
        for stream in (child.stdin, child.stdout, child.stderr):
            stream.close()
    assert msb.held_read("box").possible_bindings
    calls = _effect(monkeypatch, "failure")
    assert _remove(capsys)[0] == 0
    assert ["--secret-rm", "SVC_KEY"] in calls
