"""SDK exec retains fresh preparation and locked identity/quarantine checks."""

import base64
import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

import test_fresh_launch as fresh_fixtures
from acq_py import fresh_launch, kit_msb, lock, msb, sdk_guest_preparation, state
from acq_py.commands import common, session
from acq_py.sdk_context_runtime import SDKContextRuntimeConfig

fresh_operational = fresh_fixtures.operational
selection = fresh_fixtures.selection


@pytest.fixture
def sdk_route(fresh_operational, monkeypatch):
    operational = fresh_operational
    events = operational.events
    record = {"agent": "opencode", "image": common.OPENCODE_DEVENV_IMAGE,
              "workspace": "/work"}
    held = []

    @contextmanager
    def locked(*args):
        assert not held
        held.append(True)
        events.append("lock")
        try:
            yield
        finally:
            events.append("unlock")
            held.clear()

    def read(*args):
        assert held and "store-enter" in events and "store-exit" not in events
        return dict(record)

    monkeypatch.setattr(lock, "sandbox_lock", locked)
    monkeypatch.setattr(state, "record_read", read)
    monkeypatch.setattr(session, "_session_readiness", lambda *args: None)
    monkeypatch.setattr(common, "_trusted_gate", lambda *args: None)
    monkeypatch.setattr(session, "session_env", lambda *args: [])
    monkeypatch.setattr(kit_msb, "session_env", lambda *args: [])
    monkeypatch.setattr(msb, "start_directory", lambda *args: None)
    original_held = msb.held_read
    def held_read(name):
        value = original_held(name)
        value.candidates = lambda: []
        return value
    monkeypatch.setattr(msb, "held_read", held_read)
    monkeypatch.setattr(kit_msb, "cli_kits_read", lambda *args: ([], []))
    monkeypatch.setattr(sdk_guest_preparation, "runtime_config", lambda:
        SDKContextRuntimeConfig("/synthetic", "1" * 64, "/synthetic/msb",
                                "/synthetic/fw", "/trusted/msb", "/synthetic/config"))
    monkeypatch.setattr(sdk_guest_preparation, "inspect_identity", lambda *args: "native-instance")
    monkeypatch.setattr(fresh_launch, "_acknowledge_foreground",
                        lambda *args, **kwargs: pytest.fail("interactive foreground"))
    monkeypatch.setattr(session, "prepare_session", lambda *args: pytest.fail("CLI setup"))
    return record, held


@pytest.mark.parametrize("ending", ["normal", "before-lock", "during-worker", "quarantined",
                                    "preparation-failed", "prepared-check", "worker-loss"])
def test_sdk_exec_prepares_checks_and_closes_under_locks(
        fresh_operational, sdk_route, monkeypatch, capfd, ending):
    operational = fresh_operational
    record, held = sdk_route
    events = operational.events
    argv = ["never-host-command", "spaces ; $(not-host-code)", "", "--json"]
    if ending == "before-lock":
        operational.snapshot.instance = "i:" + "2" * 32
        record["workspace"] = "/replacement"
    if ending == "quarantined":
        kit_msb.hc_write("box", "fresh-quarantine", "1")
    if ending in ("preparation-failed", "prepared-check"):
        original = operational.producer
        def producer(*args):
            result = original(*args)
            if ending == "prepared-check":
                operational.doc["created_at"] = "replacement"
                return result
            from acq_py.runtime_preparation import parse_result
            return parse_result(args[2], returncode=1, stdout=(
                b'{"schemaVersion":"acq-runtime-model-outcome/v1","outcome":"failure",'
                b'"stage":"membership","reason":"authentication","failureClass":"hard"}'))
        monkeypatch.setattr(fresh_launch.msb_preparation, "_run_job", producer)

    def child(request, config, timeout, **kwargs):
        assert held and "producer" in events and "store-exit" not in events
        assert kit_msb.hc_has("box", "fresh-quarantine")
        doc = json.loads(request)
        assert doc["operation"] == "exec" and doc["argv"] == argv
        assert doc["cwd"] == record["workspace"]
        ca = doc["env"]["SSL_CERT_FILE"]
        assert doc["env"]["NODE_EXTRA_CA_CERTS"] == ca
        assert doc["env"]["NODE_TLS_REJECT_UNAUTHORIZED"] == "1"
        assert (operational.host / ca.rsplit("/", 1)[1]).read_bytes() == b"public-certificate-fixture"
        events.append("sdk-worker")
        if ending == "during-worker":
            operational.snapshot.instance = "i:" + "3" * 32
        if ending == "worker-loss":
            raise OSError("synthetic worker loss")
        return json.dumps(dict(ok=True, uncertain=False, started=True, terminal=True,
            closed=True, exit_code=7, stdout=base64.b64encode(b"guest bytes").decode(),
            stderr="")).encode()

    monkeypatch.setattr(sdk_guest_preparation, "_child", child)
    rc = session.run_exec(SimpleNamespace(name="box", cmd=argv), True, "msb")
    out, err = capfd.readouterr()
    assert not held and events[-2:] == ["store-exit", "unlock"]
    assert not fresh_launch._attempts("box").exists()
    assert not list(operational.host.glob("preparation-ca-*"))
    if ending in ("normal", "before-lock"):
        assert rc == 7 and json.loads(out)["data"]["exit_code"] == 7
        assert err == "guest bytes"
        assert events.index("producer") < events.index("sdk-worker") < events.index("store-exit")
        assert not kit_msb.hc_has("box", "fresh-quarantine")
    else:
        assert rc == 1 and "error" in json.loads(out) and "data" not in json.loads(out)
        assert "guest bytes" not in out + err
        assert kit_msb.hc_has("box", "fresh-quarantine") is (ending in (
            "quarantined", "during-worker", "worker-loss"))
        if ending in ("quarantined", "preparation-failed", "prepared-check"):
            assert "sdk-worker" not in events
