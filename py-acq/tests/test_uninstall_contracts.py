"""Recovery against current state producers and the real offline preview installer."""

import hashlib
import json
import os
import random
import subprocess
import tarfile
from pathlib import Path

import pytest

from acq_py import apply_record, config, migration, msb, secret_revision, state
from test_install import _bin_dir, _install_dir, _make_release, _run_installer

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX recovery engine")


def recovery(tmp_path, *args, before="", transform=None):
    """Build real recovery; isolate host discovery/keyrings, not cleanup bodies."""
    script = tmp_path / "recovery.command"
    bash = os.environ.get("ACQ_TEST_RECOVERY_BASH", "bash")
    subprocess.run([bash, str(ROOT / "scripts/build-uninstaller"), str(script)], check=True)
    text = script.read_text()
    if transform is not None:
        text = transform(text)
    isolation = """
id() { if [ "${1:-}" = -u ]; then printf '1000\\n'; else /usr/bin/id "$@"; fi; }
command() {
  if [ "${1:-}" = -v ]; then
    case "${2:-}" in npm|brew|msb|sbx|secret-tool) return 1 ;; esac
  fi
  builtin command "$@"
}
uninstall_macos_secrets() { :; }
uninstall_secret_tool_available() { return 1; }
"""
    script.write_text(text.replace('uninstall_main "$@"\n', isolation + before + '\nuninstall_main "$@"\n'))
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    return subprocess.run([bash, str(script), *args], env=env, capture_output=True, timeout=30)


def test_current_binding_writer_allows_preview_and_removal(tmp_path, monkeypatch):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    msb.HeldRecord("example", complete=True).save()
    path = msb.held_path("example")
    assert json.loads(path.read_text())["schema"] == 2
    assert msb.held_read("example").complete
    proc = recovery(tmp_path, "--dry-run")
    assert proc.returncode == 0, proc.stderr.decode()
    assert path.exists()
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 0, proc.stderr.decode()
    assert not root.exists()


@pytest.mark.parametrize("relative", [False, True])
def test_current_config_writer_symlink_preview_and_removal(tmp_path, monkeypatch, relative):
    path = tmp_path / "home/.config/acq/config.yaml"
    target = tmp_path / "home/dotfiles/acq-config"
    target.parent.mkdir(parents=True)
    target.write_text("schema: 1\nbackend: sbx\n")
    path.parent.mkdir(parents=True)
    path.symlink_to("../../dotfiles/acq-config" if relative else target)
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.setattr(state, "state_dir", lambda: tmp_path / "home/.local/state/acq")
    config.write_field("backend", "msb")
    assert path.is_symlink()
    assert config.config_schema() == config.CONFIG_SCHEMA
    before = target.read_bytes(), target.stat().st_mode, target.stat().st_mtime_ns
    for mode in ("--dry-run", "--yes"):
        proc = recovery(tmp_path, mode, before="uninstall_python_available() { return 1; }")
        assert proc.returncode == 0, proc.stderr.decode()
        assert (target.read_bytes(), target.stat().st_mode, target.stat().st_mtime_ns) == before
        assert path.is_symlink() == (mode == "--dry-run")
    assert not os.path.lexists(path)


@pytest.mark.parametrize("case", ["valid", "future", "no-parser"])
def test_hidden_binding_writer_is_preflighted(tmp_path, monkeypatch, case):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    msb.HeldRecord(".example", complete=True).save()
    path = msb.held_path(".example")
    assert path.name.startswith(".")
    if case == "future":
        doc = json.loads(path.read_text())
        doc["schema"] = 999
        path.write_text(json.dumps(doc))
        with pytest.raises(msb.MsbError):
            msb.held_read(".example")
    else:
        assert msb.held_read(".example").complete
    before = path.read_bytes()
    override = "uninstall_python_available() { return 1; }" if case == "no-parser" else ""
    for mode in ("--dry-run", "--yes"):
        proc = recovery(tmp_path, mode, before=override)
        assert proc.returncode == (0 if case == "valid" else 1), proc.stderr.decode()
        if mode == "--dry-run" or case != "valid":
            assert path.read_bytes() == before
    if case == "valid":
        assert not root.exists()


@pytest.mark.parametrize("backend", ["msb", "sbx"])
@pytest.mark.parametrize("legacy", [{}, {"agent": "opencode", "workspace": "/fixture"}, {"schema": None}])
def test_mixed_generation_zero_legacy_sandbox_recovery(tmp_path, monkeypatch, backend, legacy):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    state.record_write(backend, "current", agent="opencode", workspace="/fixture")
    path = state.record_path(backend, "legacy")
    state.atomic_write_text(path, json.dumps(legacy))
    migration.write_generation(0)
    assert state.record_read(backend, "legacy") is None
    assert migration._record_schema(migration._load_record(path), path) == 0
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    # Recovery must not migrate or mutate records during inventory.
    proc = recovery(tmp_path, "--dry-run")
    assert proc.returncode == 0, proc.stderr.decode()
    assert all(p.read_bytes() == raw for p, raw in before.items())
    proc = recovery(tmp_path, "--yes", "--confirm-no-sbx-sandboxes")
    assert proc.returncode == 0, proc.stderr.decode()
    assert not root.exists()


@pytest.mark.parametrize("relative", ["kit-sources/.hidden.json", "provider-credentials/.hidden.json",
    "github-scope/.scope/.hidden.json", "provenance/.scope/.hidden.json",
    "kit-consent/.scope/.hidden.json", "kit-applied/.scope/.hidden.json", "secret-rev/.hidden.json",
    "msb/.hidden.json", "sbx/.hidden.json"])
def test_hidden_records_in_all_preflight_families_refuse_future_schema(tmp_path, relative):
    path = tmp_path / "home/.local/state/acq" / relative
    path.parent.mkdir(parents=True)
    raw = '{"schema":999}'
    path.write_text(raw)
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert path.read_text() == raw


@pytest.mark.parametrize("relative", ["kit-sources/example.json", "provider-credentials/example.json",
    "msb-secret-bindings/example.json", "provenance/msb/example.json", "kit-consent/msb/example.json"])
def test_schema_less_non_sandbox_family_is_refused(tmp_path, relative):
    path = tmp_path / "home/.local/state/acq" / relative
    path.parent.mkdir(parents=True)
    path.write_text('{}')
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert path.read_text() == '{}'


@pytest.mark.parametrize("raw", ['[]', 'not json', '{"schema":999}', '{"min_reader":2}'])
def test_legacy_sandbox_malformed_future_and_min_reader_refused(tmp_path, raw):
    path = tmp_path / "home/.local/state/acq/msb/legacy.json"
    path.parent.mkdir(parents=True)
    path.write_text(raw)
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert path.read_text() == raw


@pytest.mark.parametrize("raw", [
    '{"schema":1,"generation":1,"generation":2}',
    '{"schema":1,"generation":3}',
    '{"schema":1,"generation":true}',
    '{"schema":1,"generation":0,"bash_import_done":[]}',
    '{"schema":1,"generation":1,"bash_import_done":["unknown"]}',
    '{"schema":1,"generation":1,"bash_import_warned":false}',
    '{"schema":1,"generation":1,"bash_import_warnings":[1]}',
])
def test_invalid_generation_matches_authoritative_reader(tmp_path, monkeypatch, raw):
    root = tmp_path / "home/.local/state/acq"
    root.mkdir(parents=True)
    monkeypatch.setattr(state, "state_dir", lambda: root)
    path = root / "generation"
    path.write_text(raw)
    with pytest.raises(migration.MigrationError):
        migration.read_generation()
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert path.read_text() == raw


@pytest.mark.parametrize("doc", [
    {"schema": 2, "committed": None, "pending": None, "authority": {"value": None, "metadata": None}},
    {"schema": 1, "committed": "invalid", "pending": None, "authority": {"value": None, "metadata": None}},
    {"schema": 1, "committed": None, "pending": None, "authority": {"value": {}, "metadata": None}},
])
def test_invalid_revision_matches_authoritative_reader(tmp_path, monkeypatch, doc):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    path = secret_revision.path_for("acq.usai")
    secret_revision.write(path, doc)
    with pytest.raises(state.StateSchemaError):
        secret_revision.read("acq.usai")
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert json.loads(path.read_text()) == doc


def test_current_generation_and_revision_writers_allow_recovery(tmp_path, monkeypatch):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    migration.write_generation(1, import_done={"sandboxes:msb", "kit_sources"},
                               import_warned="nonsecret digest", import_warnings=["fixture warning"])
    revision = {"schema": 1, "committed": secret_revision.token("r"), "pending": None,
                "authority": {"value": None, "metadata": None}}
    secret_revision.write(secret_revision.path_for("acq.usai"), revision)
    assert migration.read_generation() == 1
    assert secret_revision.read("acq.usai") == revision
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 0, proc.stderr.decode()
    assert not root.exists()


@pytest.mark.parametrize("schema", [1, 2, 3, True])
def test_binding_schemas_are_family_specific(tmp_path, monkeypatch, schema):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    msb.HeldRecord("example").save()
    path = msb.held_path("example")
    doc = json.loads(path.read_text())
    doc["schema"] = schema
    path.write_text(json.dumps(doc))
    proc = recovery(tmp_path, "--dry-run")
    assert proc.returncode == (0 if type(schema) is int and schema in (1, 2) else 1)
    assert path.exists()


@pytest.mark.parametrize("schema", [1, 2])
@pytest.mark.parametrize("populated", [False, True])
def test_binding_writer_structures_match_reader(tmp_path, monkeypatch, schema, populated):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    monkeypatch.setattr(msb, "HELD_SCHEMA", schema)
    rec = msb.HeldRecord("box with spaces", complete=True)
    if populated:
        rec.bindings = {"EXAMPLE_KEY": {"service": "example", "host": "example.invalid", "scope": "global"}}
        rec.services = ["example"]
        identity = apply_record.EffectiveIdentity("environment", None, "EXAMPLE_KEY", "example.invalid",
                                                 {"value": None, "endpoint": None}, None)
        rec.apply = {"example": apply_record.apply_entry(identity, status="unknown")}
        rec.possible_bindings = [{"env": "EXAMPLE_KEY", "service": "example", "host": "example.invalid",
                                  "scope": "sandbox"}]
    rec.save()
    assert msb.held_read(rec.name).bindings == rec.bindings
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 0, proc.stderr.decode()
    assert not root.exists()


@pytest.mark.parametrize("damage", ["minimal", "bindings", "missing-sandbox", "filename", "duplicate",
                                        "instance", "apply", "possible", "complete", "services", "env"])
def test_invalid_binding_structure_preserves_state(tmp_path, monkeypatch, damage):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    msb.HeldRecord("example").save()
    path = msb.held_path("example")
    doc = json.loads(path.read_text())
    if damage == "minimal":
        doc = {"schema": 2}
    elif damage == "missing-sandbox":
        del doc["sandbox"]
    elif damage == "filename":
        doc["sandbox"] = "different"
    elif damage == "duplicate":
        pass
    else:
        field, value = {"bindings": ("bindings", []), "instance": ("instance", "invalid"),
                        "apply": ("apply", {"example": {}}), "possible": ("possible_bindings", [{}]),
                        "complete": ("complete", 1), "services": ("services", [1]),
                        "env": ("bindings", {"PATH": {"service": "example", "host": "", "scope": ""}})}[damage]
        doc[field] = value
    raw = json.dumps(doc)
    if damage == "duplicate":
        raw = raw[:-1] + ',"schema":2}'
    path.write_text(raw)
    if damage != "duplicate":
        with pytest.raises(msb.MsbError):
            msb.held_read("example")
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert path.read_text() == raw


@pytest.mark.parametrize("status", ["applied", "pending", "failed", "unknown"])
@pytest.mark.parametrize("source", ["global", "sandbox", "environment"])
def test_binding_writer_apply_semantics_match_reader(tmp_path, monkeypatch, status, source):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    value = {"kind": "file", "id": secret_revision.token("a"), "location": "0" * 64}
    identity = apply_record.EffectiveIdentity(source, "box" if source == "sandbox" else None,
        "EXAMPLE_KEY", "example.invalid", {"value": value, "endpoint": "builtin-v1"},
        None if source == "environment" else secret_revision.token("r"))
    rec = msb.HeldRecord("box", apply={"example": apply_record.apply_entry(identity, status=status)})
    rec.save()
    assert msb.held_read("box").apply == rec.apply
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 0, proc.stderr.decode()


@pytest.mark.parametrize("field,value", [
    ("status", "invalid"), ("source", "invalid"), ("scope", "unexpected"), ("env", "LD_PRELOAD"),
    ("host", ""), ("authority", {}), ("revision", "invalid"), ("attempt", "invalid"),
    ("status_at", "invalid"), ("applied_revision", "r:" + "0" * 32),
    ("revision", "r:" + "0" * 32), ("status", "applied"),
])
def test_invalid_binding_apply_semantics_preserve_state(tmp_path, monkeypatch, field, value):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    identity = apply_record.EffectiveIdentity("environment", None, "EXAMPLE_KEY", "example.invalid",
                                             {"value": None, "endpoint": None}, None)
    entry = apply_record.apply_entry(identity, status="unknown")
    entry[field] = value
    rec = msb.HeldRecord("example", apply={"example": entry})
    rec.save()
    with pytest.raises(msb.MsbError):
        msb.held_read("example")
    path = msb.held_path("example")
    before = path.read_bytes()
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert path.read_bytes() == before


def test_parser_unavailable_preserves_producer_records(tmp_path, monkeypatch):
    root = tmp_path / "home/.local/state/acq"
    monkeypatch.setattr(state, "state_dir", lambda: root)
    msb.HeldRecord("example").save()
    proc = recovery(tmp_path, "--yes", before="uninstall_python_available() { return 1; }")
    assert proc.returncode == 1
    assert b"working system Python 3 parser" in proc.stderr
    assert msb.held_path("example").exists()


@pytest.mark.parametrize("damage", ["missing-receipt", "traversal", "unknown-pending"])
def test_preview_invalid_ownership_blocks_before_cleanup(tmp_path, damage):
    release = _make_release(tmp_path / "assets")
    proc = _run_installer(tmp_path, "--source", str(release), "--yes", "--no-prereq-check")
    assert proc.returncode == 0
    root = _install_dir(tmp_path)
    if damage == "missing-receipt":
        (root / ".acq-python-preview-receipt").unlink()
    elif damage == "traversal":
        (root / ".acq-python-preview-files").write_text("0" * 64 + " ../../outside\n")
    else:
        pending = root / ".acq-uninstall-pending"
        pending.mkdir()
        (pending / "unknown").write_text("unowned")
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1
    assert (root / "acq-python").exists()
    assert (_bin_dir(tmp_path) / "acq-python").is_symlink()


def release_with_runtime_alias(tmp_path):
    release = _make_release(tmp_path / "assets")
    stage = release.parent / "stage"
    alias = stage / "py-acq/runtime/bin/python"
    alias.symlink_to("python3")
    sums = []
    for archive in sorted(release.glob("*.tar.gz")):
        with tarfile.open(archive, "w:gz") as tar:
            for path in sorted(stage.rglob("*")):
                if path.is_file() or path.is_symlink():
                    tar.add(path, arcname=path.relative_to(stage).as_posix())
        sums.append(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    provenance = release / "provenance.json"
    sums.append(f"{hashlib.sha256(provenance.read_bytes()).hexdigest()}  provenance.json\n")
    (release / "SHA256SUMS").write_text("".join(sums))
    return release


def installed_preview_with_preserved_files(tmp_path):
    release = release_with_runtime_alias(tmp_path)
    proc = _run_installer(tmp_path, "--source", str(release), "--yes", "--no-prereq-check")
    assert proc.returncode == 0, proc.stderr.decode()
    root = _install_dir(tmp_path)
    assert not (root / ".acq-v1-install").exists()
    keep = root / "py-acq/user-document"
    keep.write_text("unowned\n")
    modified = root / "wheelhouse/placeholder.whl"
    modified.write_text("user-modified\n")
    runtime = root / "py-acq/runtime/bin/python3"
    runtime.unlink()  # recovery cannot depend on the private interpreter
    assert (root / "py-acq/runtime/bin/python").is_symlink()
    proc = recovery(tmp_path, "--dry-run")
    assert proc.returncode == 0, proc.stderr.decode()
    assert (root / "acq-python").exists()
    # Relinquish the modified wheel before injecting failure into another claim;
    # its diagnostic must not masquerade as recovery of the pending payload.
    manifest = root / ".acq-python-preview-files"
    inventory = manifest.read_text().splitlines()
    inventory.sort(key=lambda entry: entry.split(" ", 1)[1] != "wheelhouse/placeholder.whl")
    manifest.write_text("\n".join(inventory) + "\n")
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == 1, proc.stderr.decode()
    assert f"Preview file changed; restored and preserved: {modified}".encode() in proc.stderr
    assert keep.read_text() == "unowned\n"
    assert modified.read_text() == "user-modified\n"
    return root, keep, modified


def ordered_preview_claims(inventory, selected, order):
    remainder = [entry for entry in inventory if entry.split(" ", 1)[1] != selected.split(" ", 1)[1]]
    if order == "reversed":
        remainder.reverse()
    elif order == "shuffled":
        random.Random(713).shuffle(remainder)
    return [selected] + remainder


@pytest.mark.parametrize("order", ["native", "reversed", "shuffled"])
@pytest.mark.parametrize("changed_pending", [False, True])
def test_real_preview_installer_recovery_preserves_nested_unowned_and_retry(tmp_path, order, changed_pending):
    root, keep, modified = installed_preview_with_preserved_files(tmp_path)
    manifest = root / ".acq-python-preview-files"
    inventory = manifest.read_text().splitlines()
    # Select a real regular-file claim, independently of find/extraction order.
    line = min(entry for entry in inventory if not entry.startswith("- ")
               and (root / entry.split(" ", 1)[1]).is_file())
    digest, selected = line.split(" ", 1)
    recreated = root / selected
    original = recreated.read_text()
    assert hashlib.sha256(recreated.read_bytes()).hexdigest() == digest
    inventory = ordered_preview_claims(inventory, line, order)
    manifest.write_text("\n".join(inventory) + "\n")
    proc = recovery(tmp_path, "--yes", before="uninstall_preview_manifest_drop() { return 1; }")
    assert proc.returncode == 1, proc.stderr.decode()
    pending = root / ".acq-uninstall-pending" / selected.replace("/", ":")
    assert pending.is_file() and not pending.is_symlink()
    assert pending.read_text() == original
    assert line in manifest.read_text().splitlines()
    recreated.write_text("recreated user file\n")
    if changed_pending:
        pending.write_text("changed pending payload\n")
        proc = recovery(tmp_path, "--yes")
        assert proc.returncode == 1, proc.stderr.decode()
        assert f"pending payload retained for manual recovery: {pending}".encode() in proc.stderr
        assert pending.read_text() == "changed pending payload\n"
        assert recreated.read_text() == "recreated user file\n"
        assert line in manifest.read_text().splitlines()
        recreated.unlink()  # free only the fixture destination, never overwrite it
    proc = recovery(tmp_path, "--yes")
    assert proc.returncode == (1 if changed_pending else 0), proc.stderr.decode()
    diagnostic = f"Preview file changed; restored and preserved: {recreated}".encode()
    assert (diagnostic in proc.stderr) == changed_pending
    assert not pending.is_file()
    assert line not in manifest.read_text().splitlines()
    assert modified.read_text() == "user-modified\n"
    for _ in range(2):
        proc = recovery(tmp_path, "--yes")
        assert proc.returncode == 0, proc.stderr.decode()
        assert keep.read_text() == "unowned\n"
        assert modified.read_text() == "user-modified\n"
        assert recreated.read_text() == ("changed pending payload\n" if changed_pending else "recreated user file\n")
    assert not (root / "acq-python").exists()
    assert not (root / "py-acq/runtime/bin/python").is_symlink()
    assert not (_bin_dir(tmp_path) / "acq-python").is_symlink()
