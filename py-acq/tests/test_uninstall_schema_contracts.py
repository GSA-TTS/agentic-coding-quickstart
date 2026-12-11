"""Standalone recovery compatibility for config and credential authority markers."""

import json
import os

import pytest

from acq_py import config, secret_revision, state
from test_uninstall_contracts import recovery

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX recovery engine")


def assert_recovery(tmp_path, path, valid, *, no_parser=False):
    """Both modes preflight without mutating any state before a refusal."""
    sentinel = tmp_path / "home/.local/share/acq/keep-until-preflight"
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.write_text("nonsecret fixture")
    raw = path.read_bytes()
    override = "uninstall_python_available() { return 1; }" if no_parser else ""
    for mode in ("--dry-run", "--yes"):
        proc = recovery(tmp_path, mode, before=override)
        assert proc.returncode == (0 if valid else 1), proc.stderr.decode()
        if mode == "--dry-run" or not valid:
            assert path.read_bytes() == raw
            assert sentinel.read_text() == "nonsecret fixture"
        if not valid:
            assert b"ACQ and Microsandbox have been removed." not in proc.stdout
    if valid:
        assert not path.exists()


@pytest.mark.parametrize("kind,directory", [("file", "secrets"), ("metadata", "secret-meta")])
@pytest.mark.parametrize("case", ["writer", "stale", "future", "bool-schema", "null", "bad-id",
                                      "bad-location", "extra", "malformed", "no-parser"])
def test_authority_marker_preflight(tmp_path, kind, directory, case):
    directory = tmp_path / "home/.local/share/acq" / directory
    authority = secret_revision.authority(directory, kind, establish=True)
    path = directory / f".acq-authority-{kind}.json"
    doc = json.loads(path.read_text())
    if case == "future":
        doc["schema"] = 999
    elif case == "bool-schema":
        doc["schema"] = True
    elif case == "null":
        doc["authority"] = None
    elif case == "bad-id":
        doc["authority"]["id"] = "invalid"
    elif case == "bad-location":
        doc["authority"]["location"] = "invalid"
    elif case == "stale":
        doc["authority"]["location"] = "0" * 64
    elif case == "extra":
        doc["extra"] = True
    path.write_text("not json" if case == "malformed" else json.dumps(doc))
    valid = case in ("writer", "stale", "no-parser")
    if valid:
        assert secret_revision.authority(directory, kind) == (None if case == "stale" else authority)
    else:
        with pytest.raises(state.StateSchemaError):
            secret_revision.authority(directory, kind)
    assert_recovery(tmp_path, path, valid and case != "no-parser", no_parser=case == "no-parser")


@pytest.mark.parametrize("raw,valid", [
    ("schema: 1\nbackend: msb\n", True),
    ("schema:\t01 # supported\r\nschema: 1\n", True),
    ("backend: msb\n", True),
    ("  schema: 999\nbackend: msb\n", True),
    ("schema: 999\n", False),
    ("schema: 1\nschema: 999\n", False),
    ("schema: 999\nschema: 1\n", False),
    ("schema: '1'\n", False),
    ("schema: true\n", False),
    ("schema:\n", False),
    ("schema\v: 1\n", False),
    ("schema: 1\nschema: invalid\n", False),
    ("", True),
    ("\ufeffschema: 999\r\n", True),
    ("schema\r: 1\n", False),
    ("schema:\u00a01\u2003# comment\r\n", True),
    ("schema: 1\x1c\n", True),
    ("schema: 1 # arbitrary\x00comment\n", True),
    ("schema: 1\x00\n", False),
    ("schema: 0\n", False),
    ("schema: +1\n", False),
    ("schema: 1 trailing\n", False),
    ("schema: " + "0" * 4300 + "1\n", False),
    *[(f"schema:{chr(code)}1{chr(code)}# comment\n", True)
      for code in (9, 11, 12, 13, 28, 29, 30, 31, 32, 0x85, 0xa0, 0x1680,
                   *range(0x2000, 0x200b), 0x2028, 0x2029, 0x202f, 0x205f, 0x3000)],
    ("schema: 1\udcff\n", False),
    ("schema: 1 #\udcff\n", True),
    ("schema: 1\n\ufeffschema: 999\n", True),
    ("schema: 1", True),
    ("schema\t: 0001\t#comment\r\n", True),
])
def test_config_marker_preflight_matches_reader(tmp_path, monkeypatch, raw, valid):
    path = tmp_path / "home/.config/acq/config.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(raw.encode("utf-8", "surrogateescape"))
    monkeypatch.setattr(config, "config_path", lambda: path)
    if valid:
        assert config.config_schema() in (config.LEGACY_SCHEMA, config.CONFIG_SCHEMA)
    else:
        with pytest.raises(config.ConfigSchemaError):
            config.config_schema()
    assert_recovery(tmp_path, path, valid, no_parser=True)


@pytest.mark.parametrize("no_parser", [False, True])
def test_current_config_writer_preflight(tmp_path, monkeypatch, no_parser):
    path = tmp_path / "home/.config/acq/config.yaml"
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.setattr(state, "state_dir", lambda: tmp_path / "home/.local/state/acq")
    config.write_field("backend", "msb")
    assert config.config_schema() == config.CONFIG_SCHEMA
    assert_recovery(tmp_path, path, True, no_parser=no_parser)


def test_legacy_config_without_python(tmp_path):
    path = tmp_path / "home/.config/acq/config.yaml"
    path.parent.mkdir(parents=True)
    path.write_text("backend: msb\n")
    assert_recovery(tmp_path, path, True, no_parser=True)


@pytest.mark.parametrize("relative,needle", [
    (".config/acq/config.yaml", '"${uninstall_config:-$HOME/.config/acq}/config.yaml"'),
    (".local/share/acq/secrets/.acq-authority-file.json",
     '"${uninstall_secrets:-$HOME/.local/share/acq/secrets}/.acq-authority-file.json"'),
    (".local/share/acq/secret-meta/.acq-authority-metadata.json",
     '"${uninstall_meta:-$HOME/.local/share/acq/secret-meta}/.acq-authority-metadata.json"'),
])
def test_each_new_enumeration_check_has_a_destructive_mutation_control(tmp_path, relative, needle):
    path = tmp_path / "home" / relative
    path.parent.mkdir(parents=True)
    raw = "schema: 999\n" if path.suffix == ".yaml" else '{"schema":999,"authority":null}'
    path.write_text(raw)
    assert recovery(tmp_path, "--yes").returncode == 1
    assert path.read_text() == raw

    def omit_check(text):
        assert text.count(needle) >= 1
        return text.replace(needle, '"$HOME/absent-mutation-control"')

    # A generated-script-only mutation revives the exact false success. Never
    # alter the maintained sources or run a destructive probe outside this HOME.
    assert recovery(tmp_path, "--dry-run", transform=omit_check).returncode == 0
    assert path.read_text() == raw
    proc = recovery(tmp_path, "--yes", transform=omit_check)
    assert proc.returncode == 0
    assert not path.exists()
    assert b"ACQ and Microsandbox have been removed." in proc.stdout


@pytest.mark.parametrize("case", ["dangling", "chain", "directory", "ancestor-link", "cancelled-link", "newline", "outside-home", "cleanup-root", "oversize", "future", "malformed"])
def test_config_symlink_unsafe_or_incompatible_target_is_preserved(tmp_path, case):
    path = tmp_path / "home/.config/acq/config.yaml"
    target = tmp_path / "home/dotfiles/config"
    path.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    target.write_text("schema: 1\n")
    if case == "dangling":
        target.unlink()
    elif case == "chain":
        other = target.with_name("other")
        target.rename(other)
        target.symlink_to(other)
    elif case == "directory":
        target.unlink()
        target.mkdir()
    elif case == "ancestor-link":
        real = target.parent.with_name("real")
        target.parent.rename(real)
        target.parent.symlink_to(real, target_is_directory=True)
    elif case == "outside-home":
        target = tmp_path / "outside"
        target.write_text("schema: 1\n")
    elif case == "cancelled-link":
        alias = target.parent / "alias"
        alias.symlink_to(target.parent, target_is_directory=True)
        target = target.parent / "alias/../config"
    elif case == "cleanup-root":
        target = tmp_path / "home/.local/share/acq/target"
        target.parent.mkdir(parents=True)
        target.write_text("schema: 1\n")
    elif case == "newline":
        target = target.with_name("config\n")
        target.write_text("schema: 999\n")
    elif case == "oversize":
        target.write_bytes(b"#" * (1048576 + 1))
    elif case in ("future", "malformed"):
        target.write_text("schema: 999\n" if case == "future" else "schema: invalid\n")
    path.symlink_to(target)
    before = target.read_bytes() if target.is_file() else None
    for mode in ("--dry-run", "--yes"):
        proc = recovery(tmp_path, mode)
        assert proc.returncode == 1
        assert path.is_symlink()
        assert os.readlink(path) == str(target)
        if before is not None:
            assert target.read_bytes() == before


def test_absent_config_matches_reader(tmp_path, monkeypatch):
    path = tmp_path / "home/.config/acq/config.yaml"
    monkeypatch.setattr(config, "config_path", lambda: path)
    assert config.config_schema() is None
    for mode in ("--dry-run", "--yes"):
        assert recovery(tmp_path, mode, before="uninstall_python_available() { return 1; }").returncode == 0
        assert not os.path.lexists(path)


@pytest.mark.parametrize("size,valid", [(1048576, True), (1048577, False)])
def test_flat_config_recovery_size_bound(tmp_path, size, valid):
    path = tmp_path / "home/.config/acq/config.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"#" * size)
    assert_recovery(tmp_path, path, valid, no_parser=True)


def test_config_symlink_acceptance_has_a_mutation_control(tmp_path):
    path = tmp_path / "home/.config/acq/config.yaml"
    target = tmp_path / "home/dotfiles/config"
    path.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    target.write_text("backend: msb\n")
    path.symlink_to(target)
    assert recovery(tmp_path, "--dry-run").returncode == 0

    def reject_supported_link(text):
        needle = 'if [ -L "$file" ]; then\n    file=$(uninstall_config_target "$file")'
        assert text.count(needle) == 1
        return text.replace(needle, 'if [ -L "$file" ]; then\n    return 1\n    file=$(uninstall_config_target "$file")')

    assert recovery(tmp_path, "--yes", transform=reject_supported_link).returncode == 1
    assert path.is_symlink()
    assert target.read_text() == "backend: msb\n"


def test_flat_config_python_independence_has_a_mutation_control(tmp_path):
    path = tmp_path / "home/.config/acq/config.yaml"
    path.parent.mkdir(parents=True)
    path.write_text("backend: msb\n")
    no_python = "uninstall_python_available() { return 1; }"
    assert recovery(tmp_path, "--dry-run", before=no_python).returncode == 0

    def require_python(text):
        needle = "uninstall_config_marker() {\n"
        assert text.count(needle) == 1
        return text.replace(needle, needle + "  uninstall_python_available /usr/bin/python3 || return 1\n")

    for mode in ("--dry-run", "--yes"):
        assert recovery(tmp_path, mode, before=no_python, transform=require_python).returncode == 1
        assert path.read_text() == "backend: msb\n"


def test_config_symlink_readlink_without_option_separator(tmp_path):
    path = tmp_path / "home/.config/acq/config.yaml"
    target = tmp_path / "home/dotfiles/config"
    path.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    target.write_text("schema: 1\nbackend: msb\n")
    path.symlink_to(target)
    # Recovery's existing injection seam permits utility shims without changing
    # host binaries or the isolated PATH. Pin an absolute, option-free operand.
    shim = '''
readlink() {
  [ "$#" = 1 ] || return 2
  case "$1" in /*) ;; *) return 2 ;; esac
  /usr/bin/readlink "$1"
}
'''
    for mode in ("--dry-run", "--yes"):
        proc = recovery(tmp_path, mode, before=shim)
        assert proc.returncode == 0, proc.stderr.decode()
        assert target.read_text() == "schema: 1\nbackend: msb\n"
        assert path.is_symlink() == (mode == "--dry-run")
    assert not os.path.lexists(path)
