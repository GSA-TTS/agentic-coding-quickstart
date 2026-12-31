"""Migration admission and bounded input reads (ADR-0059).

All filesystem changes are confined to temporary homes. FIFO probes run in a
child with a timeout: subprocess.run kills and waits for a timed-out child, so
the failure cannot strand the pytest process behind a migration lock.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
from contextlib import contextmanager

import pytest

from acq_py import (
    cli,
    config,
    errors,
    kit_msb,
    kits,
    legacy_bash,
    migration,
    state,
)
from acq_py.commands import creds, kit, lifecycle, secret, session

POSIX_ONLY = pytest.mark.skipif(os.name != "posix", reason="requires POSIX modes, symlinks and FIFOs")
SHA = "0123456789abcdef0123456789abcdef01234567"
REPOSITORY = "github.com/acme/kits"


@pytest.fixture
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ACQ_PROVENANCE_DIR", str(tmp_path / "provenance"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb-home"))
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.7")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("ACQ_MSB_STUB_CATALOG", json.dumps({"pending": "running", "ready": "running"}))
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", json.dumps({"pending": "missing", "ready": "ok"}))
    return tmp_path


def _put(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def _sandbox(name):
    _put(legacy_bash.provenance_file("msb", name), b"agent=shell\n")
    directory = legacy_bash.host_config_dir("msb", name)
    _put(directory / "ro-host-config", b"1\n")
    return _put(directory / "ssh-auth-sock", b"/home/agent/.acq/ssh-agent.sock\n")


@contextmanager
def _unreadable(path):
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


def _invoke(capsys, *argv):
    rc = cli.main(["--backend", "msb", "--json", *argv])
    out = capsys.readouterr().out.strip()
    return rc, json.loads(out.splitlines()[-1]) if out else None


def _assert_pending_refusal(rc, doc):
    assert rc == 1, doc
    assert doc["error"]["code"] == errors.MIGRATION_FAILED
    assert "pending" in doc["error"]["message"]
    assert doc["error"]["remediation"]
    assert state.record_read("msb", "pending") is None
    assert migration.read_generation() == migration.RECORDS_GENERATION


@POSIX_ONLY
def test_pending_authority_blocks_kit_apply_but_not_completed_target(tree, monkeypatch, capsys):
    path = _sandbox("pending")
    _sandbox("ready")
    applied = []
    monkeypatch.setattr(kit_msb, "apply_single", lambda name, *a, **kw: applied.append(name) or True)
    with _unreadable(path):
        # Host-only mutations can retain useful progress while a sandbox waits.
        rc, doc = _invoke(capsys, "backend", "set", "msb")
        assert rc == 0, doc
        assert state.record_read("msb", "ready")["ro_host_config"] is True
        assert state.record_read("msb", "pending") is None
        rc, doc = _invoke(capsys, "kit", "apply", "ready", "opencode")
        assert rc == 0, doc
        assert applied == ["ready"]
        rc, doc = _invoke(capsys, "kit", "apply", "pending", "opencode")
        _assert_pending_refusal(rc, doc)
        assert applied == ["ready"]
        assert kits.kit_applied_read("msb", "pending") is None
    # Repair restores the real requirement, not permission to bypass the mount.
    rc, doc = _invoke(capsys, "kit", "apply", "pending", "opencode")
    assert rc == 1 and doc["error"]["code"] == errors.SECURITY_EXCEPTION
    assert state.record_read("msb", "pending")["ro_host_config"] is True
    assert applied == ["ready"]
    monkeypatch.setenv("ACQ_SECURITY_MOUNT_STATE", '{"pending":"ok","ready":"ok"}')
    rc, doc = _invoke(capsys, "kit", "apply", "pending", "opencode")
    assert rc == 0, doc
    assert applied == ["ready", "pending"]


@POSIX_ONLY
@pytest.mark.parametrize(("argv", "module", "handler"), [
    (("attach", "pending"), session, "run_attach"),
    (("shell", "pending"), session, "run_shell"),
    (("exec", "pending", "--", "true"), session, "run_exec"),
    (("run", "pending"), lifecycle, "run_run"),
    (("rm", "pending"), lifecycle, "run_rm"),
    (("start", "pending"), lifecycle, "run_start"),
    (("restart", "pending"), lifecycle, "run_restart"),
    (("cp", "pending:/source", "/destination"), session, "run_cp"),
    (("cp", "/source", "pending:/destination"), session, "run_cp"),
    (("kit", "update", "pending", "--yes"), kit, "run_kit_update"),
    (("provider-credential", "set", "example", "EXAMPLE_KEY", "--host", "models.example.gov"),
     creds, "run_provider_credential_set"),
    (("provider-credential", "rm", "example"), creds, "run_provider_credential_rm"),
    (("secret", "set", "pending", "usai"), secret, "run_secret_set"),
    (("secret", "set", "-g", "usai"), secret, "run_secret_set"),
    (("secret", "rm", "pending", "usai"), secret, "run_secret_rm"),
    (("secret", "rm", "-g", "usai"), secret, "run_secret_rm"),
])
def test_pending_authority_refuses_before_session_or_credential_handler(
    tree, monkeypatch, capsys, argv, module, handler,
):
    path = _sandbox("pending")
    _sandbox("ready")
    entered = []
    # Handler sentinels locate admission precisely; no credential/backend writes.
    monkeypatch.setattr(module, handler, lambda *a, **kw: entered.append(handler) or 0)
    monkeypatch.setattr(cli.common, "_read_secret_value", lambda *a: "test-only-not-a-credential")
    with _unreadable(path):
        migration.migrate_tree()
        rc, doc = _invoke(capsys, *argv)
        _assert_pending_refusal(rc, doc)
        assert entered == []
        assert state.record_read("msb", "ready")["ro_host_config"] is True


@POSIX_ONLY
@pytest.mark.parametrize(("argv", "module", "handler"), [
    (("rm", "ready"), lifecycle, "run_rm"),
    (("start", "ready"), lifecycle, "run_start"),
    (("restart", "ready"), lifecycle, "run_restart"),
    (("cp", "ready:/source", "/destination"), session, "run_cp"),
    (("cp", "/source", "ready:/destination"), session, "run_cp"),
    (("kit", "update", "ready", "--yes"), kit, "run_kit_update"),
    (("secret", "set", "ready", "usai"), secret, "run_secret_set"),
    (("secret", "rm", "ready", "usai"), secret, "run_secret_rm"),
])
def test_completed_target_is_admitted_while_another_waits(tree, monkeypatch, capsys, argv, module, handler):
    path = _sandbox("pending")
    _sandbox("ready")
    entered = []
    monkeypatch.setattr(module, handler, lambda *a, **kw: entered.append(handler) or 0)
    monkeypatch.setattr(cli.common, "_read_secret_value", lambda *a: "test-only-not-a-credential")
    with _unreadable(path):
        rc, _ = _invoke(capsys, *argv)
        assert rc == 0
        assert entered == [handler]
        assert state.record_read("msb", "pending") is None
        assert state.record_read("msb", "ready")["ro_host_config"] is True
        assert migration.read_generation() == migration.RECORDS_GENERATION


@POSIX_ONLY
def test_rotation_refuses_pending_authority_then_retries_after_repair(tree, monkeypatch, capsys):
    path = _sandbox("pending")
    _sandbox("ready")
    stored, refed = [], []
    monkeypatch.setattr(cli.common, "_read_secret_value", lambda *a: "test-only-not-a-credential")
    monkeypatch.setattr(creds, "_rotation_backends", lambda backend: ([], []))
    monkeypatch.setattr(creds.secretstore, "store_locked", lambda *a: stored.append(True))
    monkeypatch.setattr(creds, "_rotate_refeed_all", lambda *a: refed.append(True) or [])
    with _unreadable(path):
        # Start before the first migration, then repeat with a persisted pending
        # marker. Neither route may reach credential writes or backend re-feed.
        for _ in range(2):
            rc, doc = _invoke(capsys, "usai-rotate-api-key")
            _assert_pending_refusal(rc, doc)
            assert stored == refed == []
            assert state.record_read("msb", "ready")["ro_host_config"] is True
    rc, doc = _invoke(capsys, "usai-rotate-api-key")
    assert rc == 0 and doc["data"]["rotated"] is True
    assert stored == refed == [True]
    assert state.record_read("msb", "pending")["ro_host_config"] is True
    assert migration.read_generation() == migration.TARGET_GENERATION


@POSIX_ONLY
def test_pending_authority_does_not_block_read_only_diagnostics(tree, capsys):
    path = _sandbox("pending")
    with _unreadable(path):
        migration.migrate_tree()
        before = migration.generation_path().read_bytes()
        rc, doc = _invoke(capsys, "doctor")
        assert rc == 0, doc
        checks = {check["id"]: check for check in doc["data"]["checks"]}
        assert checks["bash-import"]["status"] == "warn"
        rc, doc = _invoke(capsys, "ls")
        assert rc == 0, doc
        assert migration.generation_path().read_bytes() == before


@POSIX_ONLY
@pytest.mark.parametrize("nested", [False, True], ids=["direct-parent", "ancestor"])
def test_dangling_config_parent_is_not_optional_absence(tree, nested):
    target = tree / "restored-config"
    parent = config.config_path().parent
    link = parent.parent if nested else parent
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(migration.MigrationError) as caught:
        migration.migrate_tree()
    assert caught.value.code == errors.MIGRATION_FAILED
    assert migration.read_generation() < migration.TARGET_GENERATION
    target.mkdir()
    _put(config.config_path(), f"kit_sources: {REPOSITORY}@{SHA}|kits\n".encode())
    migration.migrate_tree()
    assert kits.source_record(REPOSITORY)["ref"] == SHA
    assert migration.read_generation() == migration.TARGET_GENERATION


@POSIX_ONLY
def test_dangling_sandbox_config_parent_stays_pending_until_repaired(tree):
    _put(legacy_bash.provenance_file("msb", "pending"), b"agent=shell\n")
    directory = legacy_bash.host_config_dir("msb", "pending")
    target = tree / "restored-host-config"
    directory.symlink_to(target, target_is_directory=True)
    migration.migrate_tree()
    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert state.record_read("msb", "pending") is None
    assert migration.read_import_warnings()
    _put(target / "ro-host-config", b"1\n")
    _put(target / "ssh-auth-sock", b"/home/agent/.acq/ssh-agent.sock\n")
    migration.migrate_tree()
    record = state.record_read("msb", "pending")
    assert record["ro_host_config"] is True
    assert record["ssh_auth_sock"] == "/home/agent/.acq/ssh-agent.sock"
    assert migration.read_generation() == migration.TARGET_GENERATION


_MIGRATE_CHILD = """
import json
from acq_py import migration
code = None
try:
    migration.migrate_tree()
except migration.MigrationError as exc:
    code = exc.code
print(json.dumps({'code': code, 'generation': migration.read_generation(),
                  'warnings': migration.read_import_warnings()}))
"""


def _bounded_migration():
    try:
        result = subprocess.run(
            [sys.executable, "-c", _MIGRATE_CHILD], capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=5, check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("migration blocked on a FIFO without a writer; child killed and reaped")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@POSIX_ONLY
@pytest.mark.parametrize("input_name", ["config", "env", "socket"])
@pytest.mark.parametrize("symlink", [False, True], ids=["fifo", "symlink-to-fifo"])
def test_nonregular_migration_input_is_refused_without_blocking(tree, input_name, symlink):
    if input_name == "config":
        path = config.config_path()
        repaired = f"kit_sources: {REPOSITORY}@{SHA}|kits\n".encode()
    else:
        socket = _sandbox("pending")
        path = legacy_bash.provenance_file("msb", "pending") if input_name == "env" else socket
        repaired = path.read_bytes()
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    fifo = tree / "input-fifo" if symlink else path
    os.mkfifo(fifo, 0o600)
    if symlink:
        path.symlink_to(fifo)
    try:
        result = _bounded_migration()
        assert result["generation"] < migration.TARGET_GENERATION
        if input_name == "config":
            assert result["code"] == errors.MIGRATION_FAILED
        else:
            assert result["warnings"]
            assert state.record_read("msb", "pending") is None
    finally:
        path.unlink()
        if symlink:
            fifo.unlink()
    _put(path, repaired)
    result = _bounded_migration()  # the earlier refusal released the global lock
    assert result["code"] is None
    assert result["generation"] == migration.TARGET_GENERATION
    if input_name == "config":
        assert kits.source_record(REPOSITORY)["ref"] == SHA
    else:
        assert state.record_read("msb", "pending")["ro_host_config"] is True


@POSIX_ONLY
def test_regular_file_symlinks_remain_supported(tree):
    path = _sandbox("ready")
    raw = path.read_bytes()
    target = _put(tree / "socket-value", raw)
    path.unlink()
    path.symlink_to(target)
    cfg_target = _put(tree / "config-value", f"kit_sources: {REPOSITORY}@{SHA}|kits\n".encode())
    config.config_path().parent.mkdir(parents=True)
    config.config_path().symlink_to(cfg_target)
    migration.migrate_tree()
    assert state.record_read("msb", "ready")["ssh_auth_sock"] == raw.decode().strip()
    assert kits.source_record(REPOSITORY)["ref"] == SHA
    assert config.config_path().is_symlink() and path.is_symlink()
    assert migration.read_generation() == migration.TARGET_GENERATION


@pytest.mark.parametrize("input_name", ["config", "socket"])
def test_oversized_migration_input_refuses_without_completing(tree, input_name):
    path = config.config_path() if input_name == "config" else _sandbox("pending")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        stream.truncate(16 * 1024 * 1024 + 1)
    if input_name == "config":
        with pytest.raises(migration.MigrationError) as caught:
            migration.migrate_tree()
        assert caught.value.code == errors.MIGRATION_FAILED
    else:
        migration.migrate_tree()
        assert state.record_read("msb", "pending") is None
        assert migration.read_import_warnings()
    assert migration.read_generation() < migration.TARGET_GENERATION


@POSIX_ONLY
def test_regular_input_replaced_by_fifo_at_open_is_bounded(tree):
    path = _put(config.config_path(), b"schema: 1\n")
    script = """
import os
from acq_py import config, migration
real_open = os.open
path = config.config_path()
replaced = False
def swap(candidate, flags, *args, **kwargs):
    global replaced
    if candidate == path and not replaced:
        replaced = True
        path.unlink()
        os.mkfifo(path, 0o600)
    return real_open(candidate, flags, *args, **kwargs)
os.open = swap
""" + _MIGRATE_CHILD
    try:
        try:
            result = subprocess.run(
                [sys.executable, "-c", script], capture_output=True, text=True,
                stdin=subprocess.DEVNULL, timeout=5, check=False,
            )
        except subprocess.TimeoutExpired:
            pytest.fail("FIFO substitution blocked migration; child killed and reaped")
        assert result.returncode == 0, result.stderr
        doc = json.loads(result.stdout)
        assert doc["code"] == errors.MIGRATION_FAILED
        assert doc["generation"] < migration.TARGET_GENERATION
    finally:
        path.unlink()


_NO_SUBPROCESS_CLI = """
import runpy
import sys
from pathlib import Path
calls = Path(sys.argv.pop(1))
def audit(event, args):
    if event == "subprocess.Popen":
        calls.write_text("unexpected subprocess call")
        raise AssertionError("preflight must not invoke a backend")
sys.addaudithook(audit)
sys.argv[0] = "acq_py"
runpy.run_module("acq_py", run_name="__main__")
"""


def _tree_snapshot(tree):
    result = {}
    for entry in tree.rglob("*"):
        mode = entry.lstat().st_mode
        digest = hashlib.sha256(entry.read_bytes()).hexdigest() if stat.S_ISREG(mode) else None
        result[str(entry.relative_to(tree))] = (mode, digest)
    return result


@pytest.mark.parametrize("command", ["create", "run"])
@pytest.mark.parametrize("kind", ["fifo", "oversized"])
def test_kit_preflight_rejects_unbounded_input(tree, command, kind):
    """Actual CLI must refuse before backend work, without blocking on a pipe."""
    if kind == "fifo" and os.name != "posix":
        pytest.skip("FIFO needs POSIX")
    _put(config.config_path(), f"kit_sources: {REPOSITORY}@{SHA}|kits\n".encode())
    _sandbox("pending")
    _sandbox("ready")
    path = legacy_bash.cli_kits_file("msb", "pending")
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "fifo":
        os.mkfifo(path)
    else:
        path.write_bytes(b"#" * (16 * 1024 * 1024 + 1))
    environment = dict(os.environ)
    environment.update(ACQ_MSB_BIN="__stub__", ACQ_MSB_INSTALLED="1", ACQ_MSB_VERSION="0.8.4")
    calls = tree / "subprocess-calls"
    before = _tree_snapshot(tree)
    try:
        result = subprocess.run(
            [
                sys.executable, "-c", _NO_SUBPROCESS_CLI, str(calls), "--backend", "msb", "--json", command,
                "shell", str(tree), "--name", "pending", "--no-provider-kits",
            ],
            env=environment,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("kit preflight blocked; child killed and reaped")
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "state_schema_unsupported"
    assert not calls.exists()
    assert _tree_snapshot(tree) == before
