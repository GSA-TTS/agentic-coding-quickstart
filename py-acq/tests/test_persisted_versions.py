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


@pytest.fixture
def admission_tree(tree, monkeypatch):
    monkeypatch.setenv("ACQ_PROVENANCE_DIR", str(tree / "provenance"))
    monkeypatch.setenv("ACQ_MSB_STUB_CATALOG", '{"pending":"running","ready":"running"}')
    return tree


@pytest.mark.skipif(os.name != "posix", reason="requires enforced POSIX permissions")
@pytest.mark.parametrize("scope", [("pending", "usai"), ("-g", "usai")])
@pytest.mark.parametrize("flag", [("--accept-unconfirmed", "pending"), ("--accept-unconfirmed=pending",)])
def test_admission_rm_trailing_accept_uses_handler_scope(admission_tree, monkeypatch, capsys, scope, flag):
    from acq_py import cli
    from acq_py.commands import secret
    from test_migration_admission import (
        _assert_pending_refusal,
        _invoke,
        _sandbox,
        _unreadable,
    )

    argv = ["secret", "rm", *scope, *flag]
    parsed = cli.build_parser().parse_args(argv)
    positionals, accepted, problem = secret._split_accept(parsed)
    normalized, service = cli.common._parse_secret_scope_service(parsed.global_scope, positionals)
    assert problem is None and accepted == ["pending"]
    assert service == "usai" and normalized.sandbox == (None if scope[0] == "-g" else "pending")
    entered = []
    monkeypatch.setattr(secret, "run_secret_rm", lambda *a, **kw: entered.append(True) or 0)
    path = _sandbox("pending")
    with _unreadable(path):
        rc, doc = _invoke(capsys, *argv)
        _assert_pending_refusal(rc, doc)
        assert entered == []


@pytest.mark.skipif(os.name != "posix", reason="requires enforced POSIX permissions")
def test_admission_backend_selection_is_bound_through_dispatch(admission_tree, monkeypatch, capsys):
    from acq_py import cli
    from acq_py.commands import session
    from test_migration_admission import _sandbox, _unreadable

    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.51.0")
    state.record_write("sbx", "pending", agent="shell", workspace=str(admission_tree))
    selections, entered = [], []

    def changing_selection(explicit):
        if explicit is not None:
            return explicit
        selected = "sbx" if not selections else "msb"
        selections.append(selected)
        return selected

    monkeypatch.setattr(cli.common, "_resolve_active_backend", changing_selection)
    monkeypatch.setattr(session, "run_attach", lambda parsed, emit_json, backend: entered.append(backend) or 0)
    path = _sandbox("pending")
    with _unreadable(path):
        rc = cli.main(["--json", "attach", "pending"])
        capsys.readouterr()
        assert rc == 0
        assert entered == ["sbx"]  # the admitted backend, never the later pending MSB target
        assert selections == ["sbx"]
        assert state.record_read("msb", "pending") is None


@pytest.mark.skipif(os.name != "posix", reason="requires enforced POSIX permissions")
def test_admission_run_existing_uses_target_not_agent_form_name(admission_tree, monkeypatch, capsys):
    from acq_py.commands import lifecycle
    from test_migration_admission import (
        _assert_pending_refusal,
        _invoke,
        _sandbox,
        _unreadable,
    )

    path = _sandbox("pending")
    _sandbox("ready")
    entered = []
    monkeypatch.setattr(lifecycle, "run_run", lambda *a, **kw: entered.append(True) or 0)
    with _unreadable(path):
        rc, doc = _invoke(capsys, "run", "pending", "--name", "ready")
        _assert_pending_refusal(rc, doc)
        assert entered == []
        assert state.record_read("msb", "ready") is not None


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX symlinks")
@pytest.mark.parametrize("level", ["root", "backend"])
@pytest.mark.parametrize("kind", ["dangling-link", "regular-file"])
def test_admission_bad_provenance_directory_stays_pending(admission_tree, level, kind):
    from pathlib import Path

    root = Path(os.environ["ACQ_PROVENANCE_DIR"])
    path = root if level == "root" else root / "msb"
    path.parent.mkdir(parents=True, exist_ok=True)
    target = admission_tree / "restored-provenance"
    if kind == "dangling-link":
        path.symlink_to(target, target_is_directory=True)
    else:
        path.write_bytes(b"not a directory\n")
    migration.migrate_tree()
    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert "sandboxes:msb" not in migration.read_import_done()
    assert "sandboxes" not in migration.read_import_done()
    assert migration.read_import_warnings()
    if kind == "dangling-link":
        target.mkdir()
    else:
        path.unlink()
        path.mkdir()
    put(legacy_bash.provenance_file("msb", "pending"), b"agent=shell\n")
    put(legacy_bash.host_config_dir("msb", "pending") / "ro-host-config", b"1\n")
    migration.migrate_tree()
    assert state.record_read("msb", "pending")["ro_host_config"] is True
    assert migration.read_generation() == migration.TARGET_GENERATION


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX FIFOs")
@pytest.mark.parametrize("argv", [("start", "pending"), ("kit", "update", "pending", "--yes")])
def test_admission_cli_config_fifo_is_bounded_before_kit_pre_step(admission_tree, argv):
    from test_migration_admission import _sandbox

    _sandbox("pending")
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(path, 0o600)
    try:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "acq_py", "--json", *argv],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
            )
        except subprocess.TimeoutExpired:
            pytest.fail("CLI blocked reading FIFO before migration; child killed and reaped")
        assert result.returncode == 1, result.stderr
        assert "Traceback" not in result.stderr
        doc = json.loads(result.stdout)
        assert doc["error"]["code"] == errors.MIGRATION_FAILED
        assert migration.read_generation() < migration.TARGET_GENERATION
        assert state.record_read("msb", "pending") is None
    finally:
        path.unlink()


@pytest.mark.skipif(os.name != "posix", reason="requires enforced POSIX permissions")
def test_admission_sbx_raw_placeholder_removal_waits_for_all_authority(admission_tree, monkeypatch, capsys):
    from acq_py import cli
    from acq_py.commands import secret
    from test_migration_admission import _assert_pending_refusal, _sandbox, _unreadable

    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.51.0")
    placeholder = "sbx-cs-placeholder"
    parsed = cli.build_parser().parse_args(["secret", "rm", placeholder])
    args, accepted, problem = secret._split_accept(parsed)
    assert args == [placeholder] and accepted is None and problem is None
    assert not parsed.global_scope and not args[0].startswith("-")
    assert hasattr(cli.common._adapter("sbx"), "secret_rm_raw")
    assert cli.common._parse_secret_scope_service(parsed.global_scope, args) == (None, None)
    removed = []
    monkeypatch.setattr(secret, "run_secret_rm_raw", lambda adapter, name, emit_json: removed.append(name) or 0)
    path = _sandbox("pending")  # another backend can hold the affected global credential
    with _unreadable(path):
        rc = cli.main(["--backend", "sbx", "--json", "secret", "rm", placeholder])
        out = capsys.readouterr().out.strip()
        doc = json.loads(out.splitlines()[-1]) if out else None
        _assert_pending_refusal(rc, doc)
        assert removed == []
    rc = cli.main(["--backend", "sbx", "--json", "secret", "rm", placeholder])
    capsys.readouterr()
    assert rc == 0
    assert removed == [placeholder]
    assert migration.read_generation() == migration.TARGET_GENERATION


@pytest.mark.skipif(os.name != "posix", reason="requires enforced POSIX permissions")
@pytest.mark.parametrize(("backend", "args"), [
    ("sbx", ("placeholder", "--accept-unconfirmed=pending")),
    ("sbx", ("placeholder", "--accept-unconfirmed")),
    ("sbx", ("pending", "usai", "extra")),
    ("msb", ("placeholder",)),
])
def test_raw_removal_admission_preserves_usage_errors(admission_tree, monkeypatch, capsys, backend, args):
    from acq_py import cli
    from acq_py.commands import secret
    from test_migration_admission import _sandbox, _unreadable

    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.51.0")
    removed = []
    monkeypatch.setattr(secret, "run_secret_rm_raw", lambda *a: removed.append(True) or 0)
    path = _sandbox("pending")
    with _unreadable(path):
        rc = cli.main(["--backend", backend, "--json", "secret", "rm", *args])
        doc = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert rc == 2
        assert doc["error"]["code"] == errors.USAGE
        assert removed == []


@pytest.mark.parametrize("seed", ["sbx", "msb", "podman"])
def test_completed_import_resolves_backend_from_newly_materialized_config(tree, monkeypatch, capsys, seed):
    from acq_py import cli
    from acq_py.commands import lifecycle

    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.51.0")
    monkeypatch.setenv("ACQ_CONFIG_SEED", f"backend: {seed}\n")
    entered = []
    monkeypatch.setattr(lifecycle, "run_rm", lambda parsed, emit_json, backend: entered.append(backend) or 0)
    assert not config.config_path().exists()
    rc = cli.main(["--json", "rm", "box"])
    out = capsys.readouterr().out.strip()
    assert config.read_field("backend") == seed
    assert migration.read_generation() == migration.TARGET_GENERATION
    if seed == "podman":
        assert rc == 1
        assert json.loads(out)["error"]["code"] == errors.BACKEND_NOT_FOUND
        assert entered == []
    else:
        assert rc == 0
        assert entered == [seed]


@pytest.mark.parametrize("generation", [None, 1, 2])
@pytest.mark.parametrize("verb", ["create", "run", "exec", "shell"])
def test_complete_authority_keeps_original_lifecycle_validation_boundary(
    tree, monkeypatch, capsys, generation, verb,
):
    from acq_py import cli
    from acq_py.commands import common

    if generation is not None:
        migration.write_generation(generation, import_done={"sandboxes"} if generation == 1 else None)
    # A malformed config list can keep generation 1 pending without any
    # incomplete sandbox authority. That must not add backend validation either.
    if generation == 1:
        put(config.config_path(), b"kit_sources: notarepo\n")
    reached = []

    def resolver(override, emit_json, command):
        reached.append((override, command))
        return None, 97

    def unexpected_validation(*args, **kwargs):
        pytest.fail("eager backend validation with no pending sandbox authority")

    monkeypatch.setattr(common, "_resolve_backend_for_lifecycle", resolver)
    monkeypatch.setattr(common, "_resolve_backend_for_mutation", unexpected_validation)
    argv = [verb, "shell", str(tree)] if verb in ("create", "run") else [verb, "box"]
    assert cli.main(["--backend", "msb", "--json", *argv]) == 97
    capsys.readouterr()
    assert reached == [("msb", verb)]
