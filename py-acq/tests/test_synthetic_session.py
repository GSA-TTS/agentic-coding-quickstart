"""The shared fixture must not qualify real backends or alter SDK arguments."""

import pytest

from acq_py import fresh_launch


def test_real_backend_retains_typed_foreground_refusal(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "/real/msb")
    with pytest.raises(fresh_launch.ForegroundTransportUnqualified):
        fresh_launch._acknowledge_foreground("box", None, [], lambda: None,
            json_mode=False, ownership=fresh_launch.LaunchOwnership("box"))


def test_bundled_stub_selects_only_synthetic_foreground(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    seen = []
    monkeypatch.setattr(fresh_launch, "_unqualified_cli_foreground",
                        lambda *args, **kwargs: seen.append((args, kwargs)))
    owner = fresh_launch.LaunchOwnership("box")
    fresh_launch._acknowledge_foreground("box", None, [], None,
                                       json_mode=False, ownership=owner)
    assert seen == [(("box", None, [], None), {"json_mode": False, "ownership": owner})]


def test_real_sdk_preparation_keeps_keyword_only_context(monkeypatch):
    from synthetic_session import install

    monkeypatch.setenv("ACQ_MSB_BIN", "/real/msb")
    seen = []

    def sdk(name, identity, *, recheck, target_home, target_id, **paths):
        seen.append((name, identity, recheck, target_home, target_id, paths))
        return "result"

    monkeypatch.setattr(fresh_launch.sdk_guest_preparation, "run_preparation", sdk)
    install()
    def check():
        return None
    assert fresh_launch.sdk_guest_preparation.run_preparation("box", "identity",
        recheck=check, target_home="/real/home", target_id="native-id", node="node") == "result"
    assert seen == [("box", "identity", check, "/real/home", "native-id", {"node": "node"})]
