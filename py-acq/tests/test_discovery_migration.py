"""Bash discovery intent survives the one-time import (ADRs 0059 and 0074)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from acq_py import config, kits, kitspec, legacy_bash, migration, state

TEAM = "github.com/acme/team-kits"
FLOATING = "github.com/acme/floating-kits"
SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER_SHA = "fedcba9876543210fedcba9876543210fedcba98"
TEAM_ENTRY = f"{TEAM}@{SHA}|kits"
CONTROL = kits.CONTROL_PLANE_REPO


@pytest.fixture
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ACQ_PROVENANCE_DIR", str(tmp_path / "provenance"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def _config(text: str) -> Path:
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("schema: 1\n" + text, encoding="utf-8")
    return path


def _repositories() -> list[str]:
    return [source["repository"] for source in kits.discovery_sources()]


def _assert_builtin_trust() -> None:
    assert kits.all_sources()[0] == {
        "repository": CONTROL,
        "ref": kits.CONTROL_PLANE_REF,
        "directory": kits.CONTROL_PLANE_DIR,
    }
    assert kitspec.builtin_kit_ref("opencode") == kits.control_plane_ref() + "/opencode"
    assert kitspec.provider_kit_refs({}) == [kits.control_plane_ref() + "/usai-provider"]
    assert kits.owner_prefix(CONTROL) in kits.kit_source_prefixes()


@pytest.mark.parametrize("text", [
    None,
    "backend: msb\n",
    "kit_sources:\n",
    "kit_sources:   \t\n",
    'kit_sources: ""\n',
    "kit_sources: ''\n",
    "kit_sources: # retain the default\n",
    "# kit_sources: none\n",
])
def test_absent_blank_and_comment_values_keep_default_discovery(tree, text):
    if text is not None:
        _config(text)

    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert kits.default_discovery_registered()
    assert _repositories() == [CONTROL]
    _assert_builtin_trust()


@pytest.mark.parametrize("value", ["none", "None", "NONE", '"none"', "'None' # opt out"])
def test_explicit_none_imports_discovery_optout_without_changing_builtins(tree, value):
    path = _config(f"kit_sources: {value}\n")
    before = path.read_bytes()

    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert not kits.default_discovery_registered()
    assert _repositories() == []
    assert kits.kit_source_ls_data()["sources"] == []
    assert path.read_bytes() == before
    _assert_builtin_trust()


@pytest.mark.parametrize("extra", ["", f" {FLOATING}@main|kits", f" {FLOATING}|kits"])
def test_list_omitting_control_plane_imports_only_pinned_team_sources(tree, extra):
    _config(f"kit_sources: {TEAM_ENTRY}{extra}\n")

    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert not kits.default_discovery_registered()
    assert _repositories() == [TEAM]
    assert kits.source_record(TEAM) == {
        "schema": kits.KIT_SCHEMA, "repository": TEAM, "ref": SHA, "directory": "kits",
    }
    assert kits.source_record(FLOATING) is None
    assert [source["repository"] for source in kits.kit_source_ls_data()["sources"]] == [TEAM]
    _assert_builtin_trust()


@pytest.mark.parametrize("control_entry", [
    CONTROL,
    "github.com/gsa-tts/AGENTIC-CODING-PATTERNS",
    f"github.com/GSA-TTS/Agentic-Coding-Patterns@{OTHER_SHA}|different",
])
@pytest.mark.parametrize("python_optout", [False, True])
def test_control_plane_in_list_keeps_default_unless_python_already_opted_out(
    tree, control_entry, python_optout,
):
    _config(f"kit_sources: {TEAM_ENTRY} {control_entry}\n")
    if python_optout:
        assert kits.remove_source(CONTROL)
    marker = kits._default_discovery_marker()
    before = marker.read_bytes() if python_optout else None

    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert kits.default_discovery_registered() is not python_optout
    assert _repositories() == ([TEAM] if python_optout else [CONTROL, TEAM])
    if python_optout:
        assert marker.read_bytes() == before
    assert [record["repository"] for record in kits.list_source_records()] == [TEAM]
    _assert_builtin_trust()


@pytest.mark.parametrize("value", ["none", TEAM_ENTRY])
def test_import_optout_preserves_existing_python_registry_bytes(tree, value):
    _config(f"kit_sources: {value}\n")
    # Imported discovery intent must not call user removal, which deletes
    # old control-plane registration records as well as setting the opt-out.
    for repo in (CONTROL, "github.com/gsa-tts/Agentic-Coding-Patterns", TEAM):
        kits.set_source(repo, OTHER_SHA, "existing")
    root = kits._default_discovery_marker().parent
    before = {path.name: path.read_bytes() for path in root.glob("*.json")}

    migration.migrate_tree()

    assert not kits.default_discovery_registered()
    assert {path.name: path.read_bytes() for path in root.glob("*.json")} == before
    assert _repositories() == [TEAM]
    _assert_builtin_trust()


@pytest.mark.parametrize("bad", ["not-a-source", "none", f"{FLOATING}@bad^ref"])
def test_malformed_list_leaves_no_partial_source_or_optout_and_retries(tree, bad):
    path = _config(f"kit_sources: {TEAM_ENTRY} {bad}\n")
    before = path.read_bytes()

    migration.migrate_tree()

    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert "kit_sources" not in migration.read_import_done()
    assert {"sandboxes", "provider_credentials"} <= migration.read_import_done()
    assert migration.read_import_warnings()
    assert kits.default_discovery_registered()
    assert kits.source_record(TEAM) is None
    assert path.read_bytes() == before

    _config(f"kit_sources: {TEAM_ENTRY}\n")
    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert _repositories() == [TEAM]
    assert not kits.default_discovery_registered()
    _assert_builtin_trust()


def test_unreadable_config_keeps_source_import_pending_then_retries(tree, monkeypatch):
    path = _config("kit_sources: none\n")
    done = {"sandboxes", "provider_credentials"}
    migration.write_generation(migration.RECORDS_GENERATION, import_done=done)
    original_bytes, original_text, original_open = Path.read_bytes, Path.read_text, os.open

    def open_input(target, *args, **kwargs):
        if Path(target) == path:
            raise PermissionError("fixture: config is unreadable")
        return original_open(target, *args, **kwargs)

    def read_bytes(target):
        if target == path:
            raise PermissionError("fixture: config is unreadable")
        return original_bytes(target)

    def read_text(target, *args, **kwargs):
        if target == path:
            raise PermissionError("fixture: config is unreadable")
        return original_text(target, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", read_bytes)
        patch.setattr(Path, "read_text", read_text)
        patch.setattr(os, "open", open_input)
        # Exercise the source import boundary, independently of config-schema
        # migration's earlier read and the separate strict-read repair.
        assert migration.import_bash_state() is False

    assert migration.read_import_done() == done
    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert migration.read_import_warnings()
    assert kits.default_discovery_registered()
    migration.migrate_tree()
    assert migration.read_generation() == migration.TARGET_GENERATION
    assert _repositories() == []


def test_optout_publish_failure_is_atomic_pending_and_retryable(tree, monkeypatch):
    _config("kit_sources: none\n")
    kits.set_source(CONTROL, OTHER_SHA, "existing")
    record = kits._source_path(CONTROL)
    before = record.read_bytes()
    marker = kits._default_discovery_marker()
    done = {"sandboxes", "provider_credentials"}
    migration.write_generation(migration.RECORDS_GENERATION, import_done=done)
    original_link, original_replace = os.link, os.replace

    def publish(original, source, destination, *args, **kwargs):
        if Path(destination) == marker:
            assert not marker.exists()
            assert Path(source).read_text(encoding="utf-8") == "disabled\n"
            raise PermissionError("fixture: cannot publish discovery opt-out")
        return original(source, destination, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", lambda *a, **kw: publish(original_link, *a, **kw))
        patch.setattr(os, "replace", lambda *a, **kw: publish(original_replace, *a, **kw))
        with pytest.raises(migration.MigrationError):
            migration.migrate_tree()

    assert migration.read_import_done() == done
    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert kits.default_discovery_registered()
    assert record.read_bytes() == before
    assert not list(marker.parent.glob(".*.tmp"))
    migration.migrate_tree()
    assert migration.read_generation() == migration.TARGET_GENERATION
    assert not kits.default_discovery_registered()
    assert record.read_bytes() == before
    _assert_builtin_trust()


@pytest.mark.parametrize("value", ["none", TEAM_ENTRY])
@pytest.mark.parametrize("marker_kind", ["dangling-symlink", "directory"])
def test_ambiguous_existing_optout_marker_is_preserved_and_import_retries(tree, value, marker_kind):
    _config(f"kit_sources: {value}\n")
    kits.set_source(CONTROL, OTHER_SHA, "existing")
    record = kits._source_path(CONTROL)
    before = record.read_bytes()
    marker = kits._default_discovery_marker()
    target = tree / "missing-marker-target"
    if marker_kind == "dangling-symlink":
        marker.symlink_to(target)
    else:
        marker.mkdir()
        (marker / "retained").write_bytes(b"preserve this directory\n")
    done = {"sandboxes", "provider_credentials"}
    migration.write_generation(migration.RECORDS_GENERATION, import_done=done)

    with pytest.raises(migration.MigrationError):
        migration.migrate_tree()

    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert migration.read_import_done() == done
    assert record.read_bytes() == before
    assert kits.source_record(TEAM) is None
    assert not list(marker.parent.glob(".*.tmp"))
    if marker_kind == "dangling-symlink":
        assert marker.is_symlink()
        assert marker.readlink() == target
        assert not target.exists()
        assert kits.default_discovery_registered()
    else:
        assert marker.is_dir()
        assert (marker / "retained").read_bytes() == b"preserve this directory\n"

    # Model an operator repair without destroying the ambiguous prior object.
    saved = marker.with_name(marker.name + ".saved")
    marker.rename(saved)
    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert marker.is_file() and not marker.is_symlink()
    assert marker.read_bytes() == b"disabled\n"
    assert not kits.default_discovery_registered()
    assert _repositories() == ([] if value == "none" else [TEAM])
    assert record.read_bytes() == before
    _assert_builtin_trust()


@pytest.mark.parametrize("generation", [migration.RECORDS_GENERATION, migration.TARGET_GENERATION])
def test_completed_source_import_is_not_replayed_from_changed_bash_config(tree, generation):
    _config(f"kit_sources: {TEAM_ENTRY}\n")
    kits.set_source(TEAM, SHA, "kits")
    assert kits.remove_source(TEAM)
    if generation == migration.RECORDS_GENERATION:
        migration.write_generation(generation, import_done={"kit_sources"})
    else:
        migration.write_generation(generation)

    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert kits.source_record(TEAM) is None
    assert kits.default_discovery_registered()
    assert _repositories() == [CONTROL]


def test_pending_other_part_does_not_reimport_sources_or_reset_python_optout(tree):
    _config(f"kit_sources: {TEAM_ENTRY}\nprovider_credential_bindings: malformed\n")
    migration.migrate_tree()
    assert "kit_sources" in migration.read_import_done()
    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert kits.remove_source(TEAM)
    # A Python user's opt-out must remain authoritative during a later retry,
    # even if the untouched Bash source list now includes the shipped source.
    if kits.default_discovery_registered():
        assert kits.remove_source(CONTROL)
    marker = kits._default_discovery_marker()
    before = marker.read_bytes()
    _config(f"kit_sources: {CONTROL} {TEAM_ENTRY}\n")

    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert kits.source_record(TEAM) is None
    assert marker.read_bytes() == before
    assert _repositories() == []
    _assert_builtin_trust()


@pytest.mark.parametrize("kind", ["directory", "dangling-symlink", "oversized"])
def test_strict_source_read_failure_cannot_publish_optout_and_retries(tree, kind):
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "directory":
        path.mkdir()
    elif kind == "dangling-symlink":
        path.symlink_to(tree / "missing-config")
    else:
        with path.open("wb") as stream:
            stream.write(b"schema: 1\nkit_sources: none\n")
            stream.seek(16 * 1024 * 1024)
            stream.write(b"\n")
    done = {"sandboxes", "provider_credentials"}
    migration.write_generation(migration.RECORDS_GENERATION, import_done=done)

    # Isolate the import read after config-schema validation: a subsequent
    # failure must not be mistaken for an absent list or a completed opt-out.
    assert migration.import_bash_state() is False
    assert migration.read_import_done() == done
    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert migration.read_import_warnings()
    assert not kits._default_discovery_marker().exists()
    assert _repositories() == [CONTROL]

    path.rename(path.with_name("config.saved"))
    _config("kit_sources: none\n")
    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert kits._default_discovery_marker().read_bytes() == b"disabled\n"
    assert _repositories() == []
    _assert_builtin_trust()


@pytest.mark.parametrize("value", ["none", TEAM_ENTRY])
def test_source_entries_and_optout_use_one_bounded_config_snapshot(tree, monkeypatch, value):
    path = _config(f"kit_sources: {CONTROL}\nkit_sources: '{value}' # last key wins\n")
    original_read = config.read_regular_bytes
    reads = []

    def changing_config(target):
        raw = original_read(target)
        if target == path:
            reads.append(target)
            _config(f"kit_sources: {CONTROL}\n")
        return raw

    with monkeypatch.context() as patch:
        patch.setattr(config, "read_regular_bytes", changing_config)
        assert migration._import_kit_sources() == (int(value != "none"), True)

    assert reads == [path]
    assert config.read_field("kit_sources") == CONTROL
    assert kits._default_discovery_marker().read_bytes() == b"disabled\n"
    assert _repositories() == ([] if value == "none" else [TEAM])
    _assert_builtin_trust()


@pytest.mark.parametrize("value", ["none", TEAM_ENTRY])
def test_optout_and_sandbox_checkpoints_survive_strict_fallback_retry(tree, value):
    _config(f"kit_sources: {value}\n")
    for name in ("a-ready", "b-pending"):
        env = legacy_bash.provenance_file("msb", name)
        env.parent.mkdir(parents=True, exist_ok=True)
        env.write_text("agent=shell\n" if name == "a-ready" else "schema=1\n", encoding="utf-8")
        fallback = legacy_bash.host_config_dir("msb", name) / "agent"
        fallback.parent.mkdir(parents=True)
        fallback.write_bytes(b"\xff\n")

    migration.migrate_tree()

    assert migration.read_generation() == migration.RECORDS_GENERATION
    assert {"sandboxes:msb:a-ready", "kit_sources"} <= migration.read_import_done()
    assert "sandboxes:msb:b-pending" not in migration.read_import_done()
    assert state.record_read("msb", "a-ready")["agent"] == "shell"
    assert state.record_read("msb", "b-pending") is None
    migration.assert_authority_complete("msb", ["a-ready"])
    with pytest.raises(migration.MigrationError):
        migration.assert_authority_complete("msb", ["b-pending"])
    assert _repositories() == ([] if value == "none" else [TEAM])
    marker = kits._default_discovery_marker()
    before = marker.read_bytes()
    assert before == b"disabled\n"
    state.record_remove("msb", "a-ready")
    if value != "none":
        assert kits.remove_source(TEAM)
    _config(f"kit_sources: {CONTROL} {TEAM_ENTRY}\n")
    migration.migrate_tree()  # still pending; neither completed import may replay
    assert state.record_read("msb", "a-ready") is None
    assert kits.source_record(TEAM) is None
    assert marker.read_bytes() == before

    (legacy_bash.host_config_dir("msb", "b-pending") / "agent").write_bytes(b"claude\n")
    migration.migrate_tree()

    assert migration.read_generation() == migration.TARGET_GENERATION
    assert state.record_read("msb", "b-pending")["agent"] == "claude"
    assert state.record_read("msb", "a-ready") is None
    assert (legacy_bash.host_config_dir("msb", "a-ready") / "agent").read_bytes() == b"\xff\n"
    assert migration.read_import_warnings() == []
    assert kits.source_record(TEAM) is None
    assert marker.read_bytes() == before
    assert _repositories() == []
    _assert_builtin_trust()
