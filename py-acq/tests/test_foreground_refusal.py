"""Interactive routes refuse; noninteractive exec uses only the SDK transport."""

import json

import pytest

from acq_py import cli, errors, fresh_launch, state


@pytest.mark.parametrize("command", [
    ["attach", "box"],
    ["shell", "box"],
    ["run", "box"],
], ids=["attach", "shell", "run"])
def test_public_route_refuses_without_spawning(monkeypatch, tmp_path, capsys,
                                              synthetic_msb_session, command):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb"))
    monkeypatch.setattr(fresh_launch, "_acknowledge_foreground", synthetic_msb_session)
    state.record_write("msb", "box", agent="shell", workspace="/work")
    from acq_py import _stub_msb

    _stub_msb._save({"box": "running"})
    real_spawn = fresh_launch.subprocess.Popen
    spawned = []

    def spawn(argv, *args, **kwargs):
        assert not any(str(arg).startswith("acq-launch-") for arg in argv), "foreground process spawned"
        spawned.append(argv)
        return real_spawn(argv, *args, **kwargs)

    monkeypatch.setattr(fresh_launch.subprocess, "Popen", spawn)
    # Backend controls use captured subprocess.run; the foreground must never
    # reach Popen, nor publish a durable launch attempt.
    assert cli.main(["--backend", "msb", "--json", *command]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["error"]["code"] == errors.UNSUPPORTED
    assert "foreground SDK transport is unqualified" in result["error"]["message"]
    assert all("--stream" not in argv for argv in spawned)
    assert not fresh_launch._attempts("box").exists()


def test_public_exec_uses_sdk_without_interactive_spawn(monkeypatch, tmp_path, capfd):
    from acq_py import _stub_msb
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.8.4")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb"))
    log = tmp_path / "sdk.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    _stub_msb._save({"box": "running"})
    _stub_msb._fresh_created("box", ["synthetic-legacy-image"])
    state.record_write("msb", "box", agent="shell", workspace="/work")
    monkeypatch.setattr(fresh_launch, "_acknowledge_foreground",
                        lambda *args, **kwargs: pytest.fail("interactive transport"))
    argv = ["never-host-command", "a ; $(not-host-code)", "", "--json"]
    assert cli.main(["--backend", "msb", "--json", "exec", "box", "--", *argv]) == 0
    result = json.loads(capfd.readouterr().out)
    assert result["data"] == {"name": "box", "exit_code": 0}
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(entries) == 1 and entries[0]["transport"] == "sdk"
    assert entries[0]["argv"] == argv and entries[0]["tty"] is False
    assert entries[0]["stdin"] == "eof"
    assert not fresh_launch._attempts("box").exists()
