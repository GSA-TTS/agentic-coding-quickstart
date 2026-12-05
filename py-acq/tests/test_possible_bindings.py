"""Conservative binding bookkeeping through MSB feed, removal and snapshot seams."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from acq_py import cli, kits, msb, secretstore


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
        if outcome == "success":
            return result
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


def _uncertain_rotation(monkeypatch, service="svc"):
    if service == "svc":
        secretstore.set_secret(service, None, "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    else:
        secretstore.set_secret(service, None, "synthetic-binding-value")
    msb.secret_feed(secretstore.GLOBAL, service, "")
    with monkeypatch.context() as patch:
        _effect(patch, "failure")
        with pytest.raises(msb.MsbError):
            msb.secret_feed(secretstore.GLOBAL, service, "")


def test_reconcile_rotates_uncertain_confirmed_grant_without_removal(monkeypatch, box):
    _uncertain_rotation(monkeypatch)
    monkeypatch.setenv("ACQ_MSB_STUB_REQUIRE_RESTART", "1")
    calls = _effect(monkeypatch, "success")
    assert msb.reconcile_bindings("box") == []
    assert ["--secret-rm", "SVC_KEY"] not in calls
    assert ["--secret", "SVC_KEY@api.example.gov"] in calls
    assert "SVC_KEY" in json.loads(box.read_text())["box"]
    rec = msb.held_read("box")
    assert "SVC_KEY" in rec.bindings and rec.possible_bindings == []


def test_reconcile_preserves_uncertain_held_provider_excluded_from_plan(monkeypatch, box):
    _uncertain_rotation(monkeypatch, "usai")
    with kits.provider_kits_env(""):
        kits.provenance_write("msb", "box")
    monkeypatch.setenv("ACQ_MSB_STUB_REQUIRE_RESTART", "1")
    calls = _effect(monkeypatch, "success")
    with kits.recorded_provider_selection("msb", "box"):
        assert msb.secret_bindings("box")[0] == []
        assert msb.reconcile_bindings("box") == []
    assert ["--secret-rm", "USAI_API_KEY"] not in calls
    assert ["--secret", "USAI_API_KEY@api.gsa.usai.gov"] in calls
    assert "USAI_API_KEY" in json.loads(box.read_text())["box"]
    assert "USAI_API_KEY" in msb.held_read("box").bindings


@pytest.mark.parametrize("outcome", ["failure", "interrupt", "timeout", "missing"])
def test_reconcile_unconfirmed_rotation_keeps_grant_and_marker(monkeypatch, box, outcome):
    _uncertain_rotation(monkeypatch)
    monkeypatch.setenv("ACQ_MSB_STUB_REQUIRE_RESTART", "1")
    if outcome == "missing":
        monkeypatch.setattr(secretstore, "resolve", lambda *args: None)
        calls = _effect(monkeypatch, "success")
    else:
        calls = _effect(monkeypatch, outcome)
    if outcome in ("interrupt", "timeout"):
        expected = KeyboardInterrupt if outcome == "interrupt" else subprocess.TimeoutExpired
        with pytest.raises(expected):
            msb.reconcile_bindings("box")
    else:
        assert msb.reconcile_bindings("box") == ["svc"]
    assert ["--secret-rm", "SVC_KEY"] not in calls
    assert "SVC_KEY" in json.loads(box.read_text())["box"]
    rec = msb.held_read("box")
    assert "SVC_KEY" in rec.bindings and rec.possible_bindings


@pytest.mark.parametrize("remove_fails", [False, True])
def test_reconcile_revokes_possible_only_excluded_addition(monkeypatch, box, remove_fails):
    secretstore.set_secret("usai", None, "synthetic-binding-value")
    with monkeypatch.context() as patch:
        _effect(patch, "failure")
        with pytest.raises(msb.MsbError):
            msb.secret_feed(secretstore.GLOBAL, "usai", "")
    assert msb.held_read("box").bindings == {}
    with kits.provider_kits_env(""):
        kits.provenance_write("msb", "box")
    if remove_fails:
        monkeypatch.setenv("ACQ_MSB_STUB_FAIL_RM", "box")
    calls = _effect(monkeypatch, "success")
    with kits.recorded_provider_selection("msb", "box"):
        assert msb.reconcile_bindings("box") == (["usai"] if remove_fails else [])
    assert calls == [["--secret-rm", "USAI_API_KEY"]]
    assert ("USAI_API_KEY" in json.loads(box.read_text())["box"]) == remove_fails
    assert bool(msb.held_read("box").possible_bindings) == remove_fails


def test_reconcile_conflicting_possible_endpoint_fails_without_deleting_grant(monkeypatch, box):
    _uncertain_rotation(monkeypatch)
    msb.held_update("box", lambda r: r.possible_bindings[0].update(host="other.example.gov"))
    calls = _effect(monkeypatch, "success")
    assert msb.reconcile_bindings("box") == ["svc"]
    assert calls == []
    rec = msb.held_read("box")
    assert rec.bindings["SVC_KEY"]["host"] == "api.example.gov"
    assert rec.possible_bindings[0]["host"] == "other.example.gov"
    assert "SVC_KEY" in json.loads(box.read_text())["box"]


def test_recovered_rotation_records_effective_scope_for_later_revocation(monkeypatch, box, capsys):
    _uncertain_rotation(monkeypatch)
    secretstore.set_secret("svc", "box", "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    calls = _effect(monkeypatch, "success")
    assert msb.reconcile_bindings("box") == []
    assert msb.held_read("box").bindings["SVC_KEY"]["scope"] == "sandbox"
    calls.clear()
    assert _remove(capsys, "box")[0] == 0
    assert ["--secret-rm", "SVC_KEY"] in calls


@pytest.mark.parametrize("outcome", ["failure", "interrupt", "timeout", "post-call-record"])
def test_scope_changing_recovery_retains_scoped_revocation(monkeypatch, box, capsys, outcome):
    _uncertain_rotation(monkeypatch)
    secretstore.set_secret("svc", "box", "synthetic-binding-value", "api.example.gov", "SVC_KEY")
    with monkeypatch.context() as patch:
        calls = _effect(patch, "success" if outcome == "post-call-record" else outcome)
        if outcome == "post-call-record":
            real = msb._modify

            def after_call(*args, **kwargs):
                result = real(*args, **kwargs)
                patch.setattr(msb, "_held_apply", lambda *args: (_ for _ in ()).throw(KeyboardInterrupt()))
                return result

            patch.setattr(msb, "_modify", after_call)
        if outcome == "failure":
            assert msb.reconcile_bindings("box") == ["svc"]
        else:
            expected = subprocess.TimeoutExpired if outcome == "timeout" else KeyboardInterrupt
            with pytest.raises(expected):
                msb.reconcile_bindings("box")
    rec = msb.held_read("box")
    assert rec.bindings["SVC_KEY"]["scope"] == "global"
    assert {e["scope"] for e in rec.possible_bindings} == {"global", "sandbox"}
    calls = _effect(monkeypatch, "success")
    assert _remove(capsys, "box")[0] == 0
    assert ["--secret-rm", "SVC_KEY"] in calls


@pytest.mark.parametrize("change", ["host", "env", "both"])
def test_recovery_refuses_current_value_at_obsolete_endpoint(monkeypatch, box, change):
    _uncertain_rotation(monkeypatch)
    host = "other.example.gov" if change in ("host", "both") else "api.example.gov"
    env = "NEW_KEY" if change in ("env", "both") else "SVC_KEY"
    secretstore.set_secret("svc", None, "synthetic-binding-value", host, env)
    calls = _effect(monkeypatch, "success")
    assert msb.reconcile_bindings("box") == ["svc"]
    assert calls == []
    rec = msb.held_read("box")
    assert rec.bindings["SVC_KEY"]["host"] == "api.example.gov"
    assert rec.possible_bindings
    assert "SVC_KEY" in json.loads(box.read_text())["box"]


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
