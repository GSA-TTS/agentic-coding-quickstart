"""Tier-2 regressions for retryable Bash migration reads (ADR-0059).

These exercise real files and migration, not a replacement importer. Permission
injection also covers runners that bypass mode bits; mode-000 cases probe an
actual read and explicitly skip when the filesystem cannot enforce the failure.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from acq_py import (
    config,
    doctor,
    errors,
    kits,
    legacy_bash,
    migration,
    provider_creds,
    state,
)

SHA = "0123456789abcdef0123456789abcdef01234567"
REPOSITORY = "github.com/acme/kits"
SOCK = "/home/agent/.acq/ssh-agent.sock"


@pytest.fixture
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ACQ_PROVENANCE_DIR", str(tmp_path / "provenance"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def _put(path: Path, raw: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def _config(schema: bool = False) -> Path:
    text = ("schema: 1\n" if schema else "") + (
        f"kit_sources: {REPOSITORY}@{SHA}|kits\n"
        "provider_credential_bindings: example=EXAMPLE_KEY@models.example.gov\n"
    )
    return _put(config.config_path(), text.encode())


def _sandbox(name: str, backend: str = "msb", *, fallback_agent: bool = False) -> Path:
    text = (
        "schema=1\n" + ("" if fallback_agent else "agent=shell\n")
        + f"workspace_source=host\nworkspace={state.state_dir().parent / name}\n"
        + f"applied_ref={SHA}\napplied_at=2026-11-09T01:02:03Z\n"
        + "provider_selection=explicit\nprovider_kits=/kits/example\n"
    )
    path = _put(legacy_bash.provenance_file(backend, name), text.encode())
    directory = legacy_bash.host_config_dir(backend, name)
    for key, value in (("agent", "shell"), ("ro-host-config", "1"), ("ssh-auth-sock", SOCK)):
        _put(directory / key, (value + "\n").encode())
    return path


@contextmanager
def _unreadable(path: Path, kind: str, monkeypatch):
    """Fail only this input's read, restoring it even after an assertion or skip."""
    if kind == "permission-error":
        real_open = Path.open
        real_os_open = os.open

        def deny(candidate, *args, **kwargs):
            if candidate == path:
                raise PermissionError(errno.EACCES, "permission denied", str(path))
            return real_open(candidate, *args, **kwargs)

        def deny_fd(candidate, *args, **kwargs):
            if Path(candidate) == path:
                raise PermissionError(errno.EACCES, "permission denied", str(path))
            return real_os_open(candidate, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", deny)
            patch.setattr(os, "open", deny_fd)
            yield
    elif kind == "invalid-utf8":
        raw = path.read_bytes()
        path.write_bytes(b"\xff\n")
        try:
            yield
        finally:
            path.write_bytes(raw)
    else:
        if os.name != "posix":
            pytest.skip("mode-000 read failures require POSIX permissions")
        mode = stat.S_IMODE(path.stat().st_mode)
        path.chmod(0)
        try:
            try:
                path.read_bytes()
            except PermissionError:
                pass
            else:
                pytest.skip("runner can still read mode-000 files")
            yield
        finally:
            path.chmod(mode)


def _assert_imported(name: str, backend: str = "msb") -> None:
    record = state.record_read(backend, name)
    assert record is not None
    assert record["imported_from"] == "bash"
    assert record["agent"] == "shell"
    assert record["workspace"] == str(state.state_dir().parent / name)
    assert record["ro_host_config"] is True
    assert record["ssh_auth_sock"] == SOCK
    provenance = kits.provenance_read(backend, name)
    assert provenance is not None
    assert provenance["applied_ref"] == SHA
    assert provenance["recorded_at"] == "2026-11-09T01:02:03Z"
    assert kits.provider_selection_read(backend, name) == ("explicit", "/kits/example")


@pytest.mark.parametrize("kind", ["permission-error", "mode-000"])
@pytest.mark.parametrize("schema", [False, True], ids=["legacy-config", "current-config"])
def test_unreadable_config_refuses_migration_until_repaired(tree, monkeypatch, kind, schema):
    path = _config(schema)
    before = path.read_bytes()
    with _unreadable(path, kind, monkeypatch):
        # Ordinary callers retain their deliberately lenient default behavior.
        assert config.read_field("kit_sources") is None
        with pytest.raises(migration.MigrationError) as caught:
            migration.migrate_tree()
        assert caught.value.code == errors.MIGRATION_FAILED
        assert "config.yaml" in str(caught.value)
        assert caught.value.remediation
        assert migration.read_generation() < migration.TARGET_GENERATION
        assert "kit_sources" not in migration.read_import_done()
        assert "provider_credentials" not in migration.read_import_done()
    assert path.read_bytes() == before

    migration.migrate_tree()
    assert kits.source_record(REPOSITORY)["ref"] == SHA
    assert provider_creds.get_binding("example")["hosts"] == ["models.example.gov"]
    assert migration.read_generation() == migration.TARGET_GENERATION
    kits.remove_source(REPOSITORY)
    provider_creds.remove_binding("example")
    migration.migrate_tree()
    assert kits.source_record(REPOSITORY) is None
    assert provider_creds.get_binding("example") is None


def test_config_import_read_failure_after_schema_pass_stays_pending(tree, monkeypatch):
    path = _config(schema=True)
    migration.write_generation(migration.RECORDS_GENERATION)
    # Access can change after migrate_config verified the file. The import's
    # own reads must distinguish failure from genuinely absent optional lists.
    with _unreadable(path, "permission-error", monkeypatch):
        assert migration.import_bash_state() is False
        assert migration.read_import_done() == {"sandboxes"}
        assert kits.source_record(REPOSITORY) is None
        assert provider_creds.get_binding("example") is None
        check = doctor.bash_import_check()
        assert check["status"] == "warn"
        assert "kit_sources" in check["message"]
        assert "provider_credentials" in check["message"]
        assert "config.yaml" in check["message"]
    migration.migrate_tree()
    assert kits.source_record(REPOSITORY)["ref"] == SHA
    assert provider_creds.get_binding("example")["key_env"] == "EXAMPLE_KEY"
    assert migration.read_generation() == migration.TARGET_GENERATION


@pytest.mark.parametrize("kind", ["permission-error", "mode-000", "invalid-utf8"])
@pytest.mark.parametrize("input_name", ["env", "agent", "ro-host-config", "ssh-auth-sock"])
@pytest.mark.parametrize("action", ["modify", "delete"])
def test_mixed_backend_retry_preserves_completed_sandbox(
    tree, monkeypatch, capsys, kind, input_name, action,
):
    _config()
    _sandbox("a-ready")
    env = _sandbox("b-pending", fallback_agent=input_name == "agent")
    _sandbox("other-backend", "sbx")
    path = env if input_name == "env" else legacy_bash.host_config_dir("msb", "b-pending") / input_name
    with _unreadable(path, kind, monkeypatch):
        migration.migrate_tree()
        _assert_imported("a-ready")
        _assert_imported("other-backend", "sbx")
        assert state.record_read("msb", "b-pending") is None
        assert kits.provenance_read("msb", "b-pending") is None
        assert migration.read_generation() == migration.RECORDS_GENERATION
        assert "sandboxes" not in migration.read_import_done()
        assert {"sandboxes:sbx", "kit_sources", "provider_credentials"} <= migration.read_import_done()
        check = doctor.bash_import_check()
        assert check["status"] == "warn"
        assert "sandboxes" in check["message"] and path.name in check["message"]
        assert check["remediation"]
        capsys.readouterr()
        state.record_remove("sbx", "other-backend")
        kits.provenance_remove("sbx", "other-backend")
        kits.remove_source(REPOSITORY)
        provider_creds.remove_binding("example")
        if action == "delete":
            state.record_remove("msb", "a-ready")
            kits.provenance_remove("msb", "a-ready")
        else:
            state.record_write("msb", "a-ready", agent="claude", workspace=str(tree / "newer"))
            kits.provenance_write("msb", "a-ready")
        expected = (state.record_read("msb", "a-ready"), kits.provenance_read("msb", "a-ready"))
        migration.migrate_tree()  # still unreadable: completed work must not be replayed
        assert (state.record_read("msb", "a-ready"), kits.provenance_read("msb", "a-ready")) == expected
        assert capsys.readouterr().err == ""
        assert doctor.bash_import_check()["status"] == "warn"
    for _ in range(2):
        migration.migrate_tree()
        _assert_imported("b-pending")
        assert (state.record_read("msb", "a-ready"), kits.provenance_read("msb", "a-ready")) == expected
        assert state.record_read("sbx", "other-backend") is None
        assert kits.provenance_read("sbx", "other-backend") is None
        assert kits.source_record(REPOSITORY) is None
        assert provider_creds.get_binding("example") is None
        assert migration.read_generation() == migration.TARGET_GENERATION
        assert doctor.bash_import_check()["status"] == "pass"
        assert migration.read_import_warnings() == []


@pytest.mark.parametrize("after_write", [False, True], ids=["before-provenance", "after-provenance"])
def test_sandbox_checkpoint_waits_for_both_writes(tree, monkeypatch, after_write):
    _sandbox("a-ready")
    pending = _sandbox("b-pending")
    real_import = kits.provenance_import

    def crash(backend, name, *args, **kwargs):
        if after_write:
            real_import(backend, name, *args, **kwargs)
        raise OSError("simulated interruption at provenance write")

    with _unreadable(pending, "permission-error", monkeypatch):
        with monkeypatch.context() as patch:
            patch.setattr(kits, "provenance_import", crash)
            with pytest.raises(migration.MigrationError):
                migration.migrate_tree()
        assert state.record_read("msb", "a-ready")["imported_from"] == "bash"
        assert (kits.provenance_read("msb", "a-ready") is not None) is after_write
        assert migration.read_generation() == migration.RECORDS_GENERATION
        migration.migrate_tree()
        _assert_imported("a-ready")
        assert state.record_read("msb", "b-pending") is None
        state.record_remove("msb", "a-ready")
        kits.provenance_remove("msb", "a-ready")
        migration.migrate_tree()
        assert state.record_read("msb", "a-ready") is None
        assert kits.provenance_read("msb", "a-ready") is None
    migration.migrate_tree()
    _assert_imported("b-pending")
    assert state.record_read("msb", "a-ready") is None
    assert kits.provenance_read("msb", "a-ready") is None
    assert migration.read_generation() == migration.TARGET_GENERATION


def test_missing_optional_inputs_are_not_read_failures(tree):
    assert not config.config_path().exists()
    _put(legacy_bash.provenance_file("msb", "env-only"), b"agent=shell\n")
    _put(legacy_bash.host_config_dir("msb", "config-only") / "agent", b"claude\n")
    legacy_bash.host_config_dir("msb", "unfinished").mkdir(parents=True)
    migration.migrate_tree()
    assert state.record_read("msb", "env-only")["agent"] == "shell"
    assert state.record_read("msb", "config-only")["agent"] == "claude"
    assert state.record_read("msb", "unfinished") is None
    assert migration.read_generation() == migration.TARGET_GENERATION
    assert migration.read_import_warnings() == []


def test_completed_generation_is_not_reimported_after_access_repair(tree, monkeypatch):
    path = _sandbox("omitted-or-deleted")
    _config()
    migration.write_generation(migration.TARGET_GENERATION)
    marker = migration.generation_path().read_bytes()
    with _unreadable(path, "permission-error", monkeypatch):
        migration.migrate_tree()
    migration.migrate_tree()
    assert state.record_read("msb", "omitted-or-deleted") is None
    assert kits.provenance_read("msb", "omitted-or-deleted") is None
    assert kits.source_record(REPOSITORY) is None
    assert provider_creds.get_binding("example") is None
    assert migration.generation_path().read_bytes() == marker


def test_lenient_legacy_readers_still_tolerate_unreadable_inputs(tree, monkeypatch):
    path = _sandbox("box")
    with _unreadable(path, "permission-error", monkeypatch):
        assert legacy_bash.read_env("msb", "box") == {}
        assert legacy_bash.workspace_record_read("msb", "box") is None
    path = legacy_bash.host_config_dir("msb", "box") / "agent"
    with _unreadable(path, "permission-error", monkeypatch):
        assert legacy_bash.host_config_read("msb", "box", "agent") is None


def test_non_utf8_unrelated_config_bytes_survive_import(tree):
    path = _config()
    original = path.read_bytes() + b"unrelated: \xff\n"
    path.write_bytes(original)
    migration.migrate_tree()
    assert path.read_bytes() == b"schema: 1\n" + original
    assert kits.source_record(REPOSITORY)["ref"] == SHA
    assert provider_creds.get_binding("example")["key_env"] == "EXAMPLE_KEY"
    assert migration.read_generation() == migration.TARGET_GENERATION


@pytest.mark.parametrize("mark", [
    "sandboxes:unknown:box", "sandboxes:msb:", "sandboxes:msb:../box",
    "sandboxes:msb:box:extra", "sandboxes:msb:box\n", "kit_sources:box", True,
])
def test_invalid_sandbox_checkpoint_is_refused_before_mutation(tree, mark):
    path = _config()
    before = path.read_bytes()
    marker = _put(migration.generation_path(), json.dumps({
        "schema": 1, "generation": 1, "bash_import_done": [mark],
    }).encode())
    checkpoint = marker.read_bytes()
    with pytest.raises(migration.MigrationError) as caught:
        migration.migrate_tree()
    assert caught.value.code == errors.STATE_SCHEMA_UNSUPPORTED
    assert marker.read_bytes() == checkpoint
    assert path.read_bytes() == before


def test_sandbox_progress_survives_later_sandbox_write_failure(tree, monkeypatch):
    _sandbox("a-ready")
    _sandbox("b-pending")
    real_import = kits.provenance_import

    def fail_second(backend, name, *args, **kwargs):
        if name == "b-pending":
            raise OSError("simulated later provenance failure")
        return real_import(backend, name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(kits, "provenance_import", fail_second)
        with pytest.raises(migration.MigrationError):
            migration.migrate_tree()
    _assert_imported("a-ready")
    assert "sandboxes:msb:a-ready" in migration.read_import_done()
    assert "sandboxes:msb:b-pending" not in migration.read_import_done()
    state.record_remove("msb", "a-ready")
    kits.provenance_remove("msb", "a-ready")
    migration.migrate_tree()
    _assert_imported("b-pending")
    assert state.record_read("msb", "a-ready") is None
    assert kits.provenance_read("msb", "a-ready") is None
    assert migration.read_generation() == migration.TARGET_GENERATION


def test_checkpoint_write_failure_does_not_claim_sandbox_completion(tree, monkeypatch):
    _sandbox("box")
    real_write = migration.write_generation

    def fail_checkpoint(generation, **kwargs):
        if "sandboxes:msb:box" in kwargs.get("import_done", set()):
            raise OSError("simulated checkpoint write failure")
        return real_write(generation, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(migration, "write_generation", fail_checkpoint)
        with pytest.raises(migration.MigrationError):
            migration.migrate_tree()
    assert "sandboxes:msb:box" not in migration.read_import_done()
    assert migration.read_generation() == migration.RECORDS_GENERATION
    _assert_imported("box")
    migration.migrate_tree()
    _assert_imported("box")
    assert migration.read_generation() == migration.TARGET_GENERATION


def test_native_record_needs_no_read_of_obsolete_bash_input(tree, monkeypatch):
    path = _sandbox("box")
    state.record_write("msb", "box", agent="claude", workspace=str(tree / "newer"))
    before = state.record_path("msb", "box").read_bytes()
    with _unreadable(path, "permission-error", monkeypatch):
        migration.migrate_tree()
        assert state.record_path("msb", "box").read_bytes() == before
        assert kits.provenance_read("msb", "box") is None
        assert migration.read_generation() == migration.TARGET_GENERATION
    state.record_remove("msb", "box")
    migration.migrate_tree()
    assert state.record_read("msb", "box") is None
    assert kits.provenance_read("msb", "box") is None


_NATIVE_READ_CLI = """
import sys
from pathlib import Path
from acq_py import cli
effects = Path(sys.argv.pop(1))
original = cli.run_backend_set
def handler(*args, **kwargs):
    effects.write_text("handler entered")
    return original(*args, **kwargs)
def audit(event, args):
    if event == "subprocess.Popen":
        argv = args[1]
        # Config locking may inspect its own process identity with ps on macOS.
        if (isinstance(argv, (list, tuple)) and len(argv) == 5
                and Path(argv[0]).name == "ps" and argv[1:4] == ["-o", "lstart=", "-p"]
                and str(argv[4]).isdigit()):
            return
        effects.write_text("unexpected backend process")
        raise AssertionError("migration refusal must precede backend effects")
cli.run_backend_set = handler
sys.addaudithook(audit)
raise SystemExit(cli.main(sys.argv[1:]))
"""


def _native_read_cli(tree, emit_json):
    """Bound the real CLI; subprocess.run kills and reaps a timed-out child."""
    try:
        return subprocess.run(
            [sys.executable, "-c", _NATIVE_READ_CLI, str(tree / "effects"),
             *(["--json"] if emit_json else []), "backend", "set", "msb"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=5, check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("native record read blocked; CLI child killed and reaped")


def _native_read_setup():
    _config(schema=True)
    _sandbox("a-ready")  # its completed record was deliberately deleted
    _sandbox("b-pending")
    migration.write_generation(migration.RECORDS_GENERATION, import_done={
        "sandboxes:sbx", "sandboxes:msb:a-ready", "kit_sources", "provider_credentials",
    })
    # Include persistent lock files in the baseline; only transient locks may change.
    _put(migration.lock_path(), b"\0")
    _put(config.config_lock_path(), b"\0")
    path = state.record_path("msb", "b-pending")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _snapshot(tree):
    result = {}
    for path in tree.rglob("*"):
        mode = path.lstat().st_mode
        # Never read a FIFO (or follow a link to one) while taking evidence.
        value = path.read_bytes() if stat.S_ISREG(mode) else None
        if stat.S_ISLNK(mode):
            value = os.readlink(path)
        result[str(path.relative_to(tree))] = (mode, value)
    return result


def _assert_native_refusal(result, path, emit_json, code):
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "Traceback" not in result.stderr
    assert "UnicodeDecodeError" not in result.stderr
    if emit_json:
        doc = json.loads(result.stdout)  # exactly one complete JSON document
        assert doc["error"]["code"] == code
        assert str(path) in doc["error"]["message"]
        assert doc["error"]["remediation"]
    else:
        assert result.stdout == ""
        assert str(path) in result.stderr
        assert "retry" in result.stderr


def _assert_native_repair_retry(tree, path, emit_json):
    state.record_write("msb", "b-pending", agent="claude", workspace=str(tree / "newer"))
    repaired = path.read_bytes()
    result = _native_read_cli(tree, emit_json)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert (tree / "effects").read_text() == "handler entered"
    assert path.read_bytes() == repaired
    assert state.record_read("msb", "a-ready") is None
    assert kits.provenance_read("msb", "a-ready") is None
    assert kits.provenance_read("msb", "b-pending") is None
    assert migration.read_generation() == migration.TARGET_GENERATION
    assert config.read_field("backend") == "msb"


@pytest.mark.skipif(os.name != "posix", reason="FIFO requires POSIX")
@pytest.mark.parametrize("symlink", [False, True], ids=["fifo", "symlink-to-fifo"])
def test_native_record_fifo_refuses_without_blocking_or_effects(tree, symlink):
    path = _native_read_setup()
    fifo = tree / "native-fifo" if symlink else path
    os.mkfifo(fifo, 0o600)
    if symlink:
        path.symlink_to(fifo)
    before = _snapshot(tree)
    result = _native_read_cli(tree, True)
    _assert_native_refusal(result, path, True, errors.MIGRATION_FAILED)
    assert _snapshot(tree) == before
    assert not (tree / "effects").exists()
    # Remove only the temporary fixture's FIFO/link, not a user record.
    path.unlink()
    if symlink:
        fifo.unlink()
    _assert_native_repair_retry(tree, path, True)


@pytest.mark.parametrize("emit_json", [False, True], ids=["human", "json"])
@pytest.mark.parametrize("raw", [b'{"schema": 1, "agent": "\xff"}\n', b"[" * 2000 + b"0" + b"]" * 2000],
                         ids=["invalid-utf8", "excessive-nesting"])
def test_native_record_invalid_utf8_refuses_then_repair_retries(tree, emit_json, raw):
    path = _native_read_setup()
    path.write_bytes(raw)
    before = _snapshot(tree)
    result = _native_read_cli(tree, emit_json)
    _assert_native_refusal(result, path, emit_json, errors.STATE_SCHEMA_UNSUPPORTED)
    assert _snapshot(tree) == before
    assert not (tree / "effects").exists()
    _assert_native_repair_retry(tree, path, emit_json)


@pytest.mark.parametrize("boundary", ["native", "admission"])
@pytest.mark.parametrize("raw", [b"\xff", b"{broken", b"[]", b'{"schema": true}',
                                  b'{"schema": 2}', b'{"schema": 1, "min_reader": 2}',
                                  b"[" * 2000 + b"0" + b"]" * 2000])
def test_native_record_invalid_content_has_migration_error_boundary(tree, boundary, raw):
    path = _native_read_setup()
    path.write_bytes(raw)
    before = _snapshot(tree)
    with pytest.raises(migration.MigrationError) as caught:
        if boundary == "native":
            migration._native_record("msb", "b-pending")
        else:
            migration.assert_authority_complete("msb", ["b-pending"])
    assert caught.value.code == errors.STATE_SCHEMA_UNSUPPORTED
    assert caught.value.path == str(path)
    assert caught.value.remediation
    assert _snapshot(tree) == before


@pytest.mark.parametrize("boundary", ["native", "admission"])
def test_native_record_permission_error_is_not_optional_absence(tree, monkeypatch, boundary):
    path = _native_read_setup()
    path.write_bytes(b'{"schema": 1}')
    before = _snapshot(tree)
    with _unreadable(path, "permission-error", monkeypatch):
        with pytest.raises(migration.MigrationError) as caught:
            if boundary == "native":
                migration._native_record("msb", "b-pending")
            else:
                migration.assert_authority_complete("msb", ["b-pending"])
    assert caught.value.code == errors.MIGRATION_FAILED
    assert caught.value.path == str(path)
    assert caught.value.step == "read"
    assert caught.value.remediation
    assert _snapshot(tree) == before


@pytest.mark.parametrize(("record", "native"), [
    (None, False), ({}, False), ({"schema": 1}, True),
    ({"schema": 1, "imported_from": "bash"}, False),
    ({"schema": 1, "min_reader": 1}, True),
])
def test_native_record_retains_optional_absence_and_schema_checks(tree, record, native):
    if record is not None:
        _put(state.record_path("msb", "box"), json.dumps(record).encode())
    assert migration._native_record("msb", "box") is native


def test_unused_fallback_agent_is_not_consumed(tree, monkeypatch):
    _sandbox("box")  # .env already supplies agent=shell
    path = legacy_bash.host_config_dir("msb", "box") / "agent"
    with _unreadable(path, "invalid-utf8", monkeypatch):
        migration.migrate_tree()
        _assert_imported("box")
        assert migration.read_generation() == migration.TARGET_GENERATION
        assert migration.read_import_warnings() == []
