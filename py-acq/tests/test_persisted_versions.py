"""Real CLI regressions for persisted-version refusal and byte preservation."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from acq_py import config, errors, legacy_bash, migration, state


@pytest.fixture
def tree(monkeypatch, tmp_path):
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.7")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb-home"))
    return tmp_path


def invoke(*args):
    result = subprocess.run(
        [sys.executable, "-m", "acq_py", *args, "--json"],
        env=dict(os.environ), capture_output=True, text=True, timeout=30,
    )
    assert "Traceback" not in result.stderr
    return result.returncode, json.loads(result.stdout)


def put(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


@pytest.mark.parametrize("raw", [
    b"schema: nope\nbackend: msb\n",
    b"schema: -1\nbackend: msb\n",
    b"schema: true\nbackend: msb\n",
    b"schema: 1\nschema: 99\nbackend: msb\n",
    b"schema: 1\nschema: nope\nbackend: msb\n",
    b"schema : nope\nbackend: msb\n",
    b"schema: 99\nschema: 1\nbackend: msb\n",
    b"schema:\nbackend: msb\n",
])
def test_config_invalid_marker_refused_without_mutation(tree, raw):
    path = put(config.config_path(), raw)
    backup = put(path.with_name("config.yaml.bak.0"), b"keep backup\n")
    rc, doc = invoke("backend", "set", "sbx")
    assert rc == 1, doc
    assert doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert path.read_bytes() == raw
    assert backup.read_bytes() == b"keep backup\n"
    assert not migration.generation_path().exists()


@pytest.mark.parametrize("raw", [
    b"not json", b"[]", b'\xff',
    b'{"schema":99,"generation":2}',
    b'{"schema":true,"generation":2}',
    b'{"generation":2}',
    b'{"schema":1,"generation":-1}',
    b'{"schema":1,"generation":99}',
    b'{"schema":1,"generation":true}',
    b'{"schema":1,"generation":"2"}',
    b'{"schema":1,"generation":1,"bash_import_done":"sandboxes"}',
    b'{"schema":1,"generation":1,"bash_import_done":[true]}',
    b'{"schema":99,"schema":1,"generation":2}',
    b'{"schema":1,"generation":99,"generation":2}',
    b'{"schema":1,"generation":0,"bash_import_done":["sandboxes"]}',
])
def test_invalid_checkpoint_refused_before_config_or_import(tree, raw):
    marker = put(migration.generation_path(), raw)
    config_file = put(config.config_path(), b"backend: msb\n")
    legacy = put(legacy_bash.host_config_dir("msb", "removed") / "agent", b"shell")
    rc, doc = invoke("backend", "set", "sbx")
    assert rc == 1, doc
    assert doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert marker.read_bytes() == raw
    assert config_file.read_bytes() == b"backend: msb\n"
    assert legacy.read_bytes() == b"shell"
    assert not state.record_path("msb", "removed").exists()


def test_unreadable_checkpoint_is_not_absent(tree):
    marker = migration.generation_path()
    marker.mkdir(parents=True)
    config_file = put(config.config_path(), b"backend: msb\n")
    rc, doc = invoke("backend", "set", "sbx")
    assert rc == 1, doc
    assert doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert config_file.read_bytes() == b"backend: msb\n"
    assert marker.is_dir()


@pytest.mark.parametrize("command", ["restart", "start", "run"])
@pytest.mark.parametrize("raw", [b"schema=99\n", b"schema=nope\n", b"schema=1\nschema=99\n",
                                  b"\xff", b"garbage\n", b"schema =99\n"])
def test_invalid_kits_refused_before_backend_changes(tree, command, raw):
    migration.write_generation(2)
    record = put(state.record_path("msb", "box"),
                 b'{"schema":1,"name":"box","backend":"msb","agent":"shell","ro_host_config":true}')
    record_before = record.read_bytes()
    path = put(legacy_bash.cli_kits_file("msb", "box"), raw)
    config_file = put(config.config_path(), b"backend: msb\n")
    catalog = put(tree / "msb-home" / ".microsandbox" / "catalog.json",
                  b'{"box":"running"}')
    before = catalog.read_bytes()
    rc, doc = invoke("--backend", "msb", command, "box")
    assert rc == 1, doc
    assert doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert path.read_bytes() == raw
    assert config_file.read_bytes() == b"backend: msb\n"
    assert catalog.read_bytes() == before
    assert record.read_bytes() == record_before


@pytest.mark.parametrize("raw", [b"backend: msb\n", b"schema: 1\nbackend: msb\n",
                                  b"schema: 1\nschema: 1 # same\nbackend: msb\n"])
def test_valid_legacy_and_current_config_still_mutate(tree, raw):
    path = put(config.config_path(), raw)
    rc, doc = invoke("backend", "set", "sbx")
    assert rc == 0, doc
    assert b"backend: sbx\n" in path.read_bytes()
    assert path.read_bytes().startswith(b"schema: 1\n")


@pytest.mark.parametrize("generation", [None, 0, 1, 2])
def test_valid_checkpoint_preserves_completed_import_history(tree, generation):
    put(legacy_bash.host_config_dir("msb", "removed") / "agent", b"shell")
    if generation is not None:
        migration.write_generation(generation, import_done={"sandboxes"} if generation == 1 else None)
    rc, doc = invoke("backend", "set", "msb")
    assert rc == 0, doc
    assert migration.read_generation() == 2
    assert state.record_path("msb", "removed").exists() == (generation in (None, 0))


@pytest.mark.parametrize("raw", [b"", b"schema=1\n"])
def test_valid_legacy_and_current_kits_reach_restart(tree, raw):
    migration.write_generation(2)
    put(state.record_path("msb", "box"), b'{"schema":1,"name":"box","backend":"msb","agent":"shell"}')
    path = put(legacy_bash.cli_kits_file("msb", "box"), raw)
    catalog = put(tree / "msb-home" / ".microsandbox" / "catalog.json", b'{"box":"running"}')
    rc, doc = invoke("--backend", "msb", "restart", "box")
    assert rc == 0, doc
    assert doc["data"]["was_running"] is False
    assert json.loads(catalog.read_bytes()) == {"box": "running"}
    assert path.read_bytes() == raw


def test_doctor_reports_invalid_checkpoint_without_mutation(tree):
    path = put(migration.generation_path(), b"\xff")
    rc, doc = invoke("doctor")
    assert rc == 0 and doc["data"]["status"] == "fail", doc
    assert path.read_bytes() == b"\xff"


def test_dangling_checkpoint_is_not_absent(tree):
    path = migration.generation_path()
    path.parent.mkdir(parents=True)
    path.symlink_to(path.with_name("missing-checkpoint"))
    config_file = put(config.config_path(), b"backend: msb\n")
    rc, doc = invoke("backend", "set", "sbx")
    assert rc == 1 and doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert path.is_symlink()
    assert config_file.read_bytes() == b"backend: msb\n"


def test_invalid_unrelated_kits_do_not_block_config_change(tree):
    path = put(legacy_bash.cli_kits_file("msb", "other"), b"schema=99\n")
    rc, doc = invoke("backend", "set", "msb")
    assert rc == 0, doc
    assert path.read_bytes() == b"schema=99\n"


def test_oversized_config_marker_refuses_without_traceback(tree):
    raw = b"schema: " + b"9" * 5000 + b"\nbackend: msb\n"
    path = put(config.config_path(), raw)
    rc, doc = invoke("backend", "set", "sbx")
    assert rc == 1 and doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert path.read_bytes() == raw


def test_sbx_reattach_refuses_invalid_kits_before_config_writes(tree, monkeypatch):
    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.38.0")
    monkeypatch.setenv("SBX_HOME", str(tree / "sbx-home"))
    migration.write_generation(2)
    put(state.record_path("sbx", "box"), b'{"schema":1,"name":"box","backend":"sbx","agent":"shell"}')
    path = put(legacy_bash.cli_kits_file("sbx", "box"), b"schema=99\n")
    config_file = put(config.config_path(), b"backend: sbx\n")
    catalog = put(tree / "sbx-home" / ".docker-sbx" / "catalog.json", b'{"box":"running"}')
    rc, doc = invoke("--backend", "sbx", "run", "box")
    assert rc == 1 and doc["error"]["code"] == errors.STATE_SCHEMA_UNSUPPORTED
    assert path.read_bytes() == b"schema=99\n"
    assert config_file.read_bytes() == b"backend: sbx\n"
    assert catalog.read_bytes() == b'{"box":"running"}'
