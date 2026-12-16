"""Closed-payload, metadata and origin validation for the fake private SDK."""

import hashlib
import importlib
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from acq_py import sdk_context_runtime as runtime
from sdk_context_helpers import (
    CORE_METADATA, FAKE_CORE, FAKE_SDK, SDK_METADATA, manifest, private, refused,
)


@pytest.mark.parametrize("kind", [
    "extra", "missing", "missing_core", "hash", "pth",
    "pycache", "pycache_core", "symlink", "fifo",
])
def test_closed_payload_refuses_changes_before_import(private, kind):
    root = Path(private.payload_root)
    path = root / "microsandbox_core/firmware"
    if kind == "extra":
        (root / "microsandbox/extra.py").write_text("raise AssertionError")
    elif kind == "missing":
        path.unlink()
    elif kind == "missing_core":
        (root / "microsandbox_core/__init__.py").unlink()
        refused(replace(private, manifest_sha256=manifest(root)))
        assert "microsandbox" not in sys.modules
        assert "microsandbox_core" not in sys.modules
        return
    elif kind == "hash":
        path.write_bytes(b"tamper")
    elif kind == "pth":
        (root / "unsafe.pth").write_text("import unsafe")
    elif kind == "pycache":
        (root / "microsandbox/__pycache__").mkdir()
    elif kind == "pycache_core":
        (root / "microsandbox_core/__pycache__").mkdir()
    elif kind == "symlink":
        path.unlink()
        path.symlink_to(root / "microsandbox_core/msb")
    else:
        path.unlink()
        os.mkfifo(path)
    refused(private)
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


@pytest.mark.parametrize("target", [
    "", "microsandbox", "microsandbox_core",
    "microsandbox/__init__.py", "microsandbox_core/__init__.py", runtime.MANIFEST,
])
def test_writable_payload_refused(private, target):
    path = Path(private.payload_root) / target
    path.chmod(path.stat().st_mode | 0o020)
    refused(private)


def test_root_symlink_refused(private):
    root = Path(private.payload_root)
    alias = root.parent / "alias"
    alias.symlink_to(root, target_is_directory=True)
    refused(replace(private, payload_root=str(alias)))


def test_hardlink_refused(private):
    root = Path(private.payload_root)
    os.link(root / "microsandbox_core/msb", root.parent / "binary-alias")
    refused(private)


@pytest.mark.parametrize("name", [
    "../escape", "/absolute", "microsandbox/../escape",
    "microsandbox/x.pth", "microsandbox_core/x.pyc", "other/a", "microsandbox/a\\b",
])
def test_even_trusted_manifest_cannot_expand_path_policy(private, name):
    root = Path(private.payload_root)
    records = {name: {"size": 0, "sha256": hashlib.sha256(b"").hexdigest()}}
    refused(replace(private, manifest_sha256=manifest(root, records=records)))


@pytest.mark.parametrize("budget", ["MAX_MANIFEST", "MAX_FILE", "MAX_TOTAL", "MAX_FILES"])
def test_budgets_refuse_before_sdk_import(private, monkeypatch, budget):
    monkeypatch.setattr(runtime, budget, 1)
    refused(private)
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


@pytest.mark.parametrize("sdk_meta,core_meta", [
    (
        "Metadata-Version: 2.1\nName: microsandbox\nVersion: 0.8.4\n",
        CORE_METADATA,
    ),
    (
        "Metadata-Version: 2.1\nName: microsandbox\nVersion: 0.8.4\n"
        "Requires-Dist: microsandbox-core==0.8.1\n",
        CORE_METADATA,
    ),
    (
        SDK_METADATA + "Requires-Dist: extra==1.0\n",
        CORE_METADATA,
    ),
    (
        SDK_METADATA,
        CORE_METADATA + "Requires-Dist: unexpected==1.0\n",
    ),
    (
        "Metadata-Version: 2.1\nName: microsandbox\nVersion: 0.8.1\n"
        "Requires-Dist: microsandbox-core==0.8.4\n",
        CORE_METADATA,
    ),
    (
        SDK_METADATA,
        "Metadata-Version: 2.1\nName: microsandbox-core\nVersion: 0.8.1\n",
    ),
    (
        "Metadata-Version: 2.1\nName: unrelated\nVersion: 0.8.4\n",
        CORE_METADATA,
    ),
    (
        "Name: microsandbox\nName: microsandbox\nVersion: 0.8.4\n"
        "Requires-Dist: microsandbox-core==0.8.4\n",
        CORE_METADATA,
    ),
])
def test_metadata_and_dependency_closure_exact(private, sdk_meta, core_meta):
    root = Path(private.payload_root)
    (root / runtime.DIST_INFO / "METADATA").write_text(sdk_meta)
    (root / runtime.CORE_DIST_INFO / "METADATA").write_text(core_meta)
    refused(replace(private, manifest_sha256=manifest(root)))
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


def test_previous_082_payload_version_refused_before_import(private):
    # A fully coherent 0.8.2 payload (manifest, both dist-info names and METADATA,
    # and the SDK's own reported version) would load if the runtime still pinned
    # 0.8.2, so this fails when the pin is reverted.
    root = Path(private.payload_root)
    for old, new in ((runtime.DIST_INFO, "microsandbox-0.8.2.dist-info"),
                     (runtime.CORE_DIST_INFO, "microsandbox_core-0.8.2.dist-info")):
        (root / old).rename(root / new)
    (root / "microsandbox-0.8.2.dist-info" / "METADATA").write_text(
        SDK_METADATA.replace("0.8.4", "0.8.2"))
    (root / "microsandbox_core-0.8.2.dist-info" / "METADATA").write_text(
        CORE_METADATA.replace("0.8.4", "0.8.2"))
    core_init = root / "microsandbox_core" / "__init__.py"
    assert 'return "0.8.4"' in core_init.read_text()
    core_init.write_text(core_init.read_text().replace('return "0.8.4"', 'return "0.8.2"'))
    refused(replace(private, manifest_sha256=manifest(root, version="0.8.2")))
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


def test_missing_core_dist_info_or_extra_dist_info_refused(private):
    root = Path(private.payload_root)
    extra = root / "extra-0.8.4.dist-info"
    extra.mkdir()
    (extra / "METADATA").write_text("Name: extra\nVersion: 0.8.4\n")
    refused(replace(private, manifest_sha256=manifest(root)))
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


def test_ambient_metadata_not_selected(private, tmp_path, monkeypatch):
    ambient = tmp_path / "ambient"
    for dist_dir, pkg_name in (
        ("microsandbox-9.9.dist-info", "microsandbox"),
        ("microsandbox_core-9.9.dist-info", "microsandbox-core"),
    ):
        dist = ambient / dist_dir
        dist.mkdir(parents=True)
        (dist / "METADATA").write_text(f"Name: {pkg_name}\nVersion: 9.9\n")
    monkeypatch.syspath_prepend(str(ambient))
    runtime.load_private_sdk_context(private)
    assert importlib.metadata.version("microsandbox") == "0.8.4"
    assert importlib.metadata.version("microsandbox-core") == "0.8.4"


@pytest.mark.parametrize("target_pkg,suffix", [
    ("microsandbox", '\n__file__ = "/ambient/__init__.py"\n'),
    ("microsandbox", '\n__path__ = ["/ambient"]\n'),
    ("microsandbox_core", '\n__file__ = "/ambient/__init__.py"\n'),
    ("microsandbox_core", '\n__path__ = ["/ambient"]\n'),
    (
        "microsandbox",
        '\nimport sys, types\nm = types.ModuleType("microsandbox.cross")\n'
        'm.__file__ = __file__.replace("/microsandbox/", "/microsandbox_core/")\n'
        'sys.modules["microsandbox.cross"] = m\n',
    ),
    ("microsandbox_core", '\ndef version():\n    return "0.8.1"\n'),
    (
        "microsandbox_core",
        '\nclass _PositionalOnly(Context):\n'
        '    def __init__(self, home=None, config_path=None, /):\n'
        '        self.kind = ContextKind.LOCAL\n'
        '        self.sandboxes = SimpleNamespace(context=self)\n'
        'LocalContext = _PositionalOnly\n',
    ),
    (
        "microsandbox_core",
        '\nclass LocalContext:\n'
        '    def __init__(self, *, home=None, config_path=None):\n'
        '        self.kind = "local"\n',
    ),
    (
        "microsandbox_core",
        '\nclass _Bad(Context):\n'
        '    def __init__(self, *, home=None, config_path=None):\n'
        '        self.kind = "remote"\n'
        '        self.sandboxes = SimpleNamespace(context=self)\n'
        'LocalContext = _Bad\n',
    ),
    (
        "microsandbox_core",
        '\nclass _BadSb(Context):\n'
        '    def __init__(self, *, home=None, config_path=None):\n'
        '        self.kind = ContextKind.LOCAL\n'
        '        self.sandboxes = SimpleNamespace(context=SimpleNamespace(kind="remote"))\n'
        'LocalContext = _BadSb\n',
    ),
    (
        "microsandbox_core",
        '\ndef resolve_runtime():\n'
        '    return SimpleNamespace(msb_path="/wrong", libkrunfw_path="/wrong")\n',
    ),
])
def test_origin_or_context_selection_mismatch_poison(private, target_pkg, suffix):
    root = Path(private.payload_root)
    base_code = FAKE_SDK if target_pkg == "microsandbox" else FAKE_CORE
    (root / target_pkg / "__init__.py").write_text(base_code + suffix)
    config = replace(private, manifest_sha256=manifest(root))
    refused(config)
    refused(config)
