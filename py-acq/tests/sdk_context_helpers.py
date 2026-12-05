"""Shared fake two-package payload and fresh-process loader fixtures."""

import hashlib
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

from acq_py import sdk_context_runtime as runtime

# Non-ACQ names deliberately survive the repository's environment scrub.
REAL_CONFIG = os.environ.get("PRIVATE_SDK082_PROBE_CONFIG", "")
REAL_PYTHON = os.environ.get("PRIVATE_SDK082_PROBE_PYTHON", "")
FAKE_CORE = '''"""FAKE microsandbox_core used only to test loader ordering and origin checks."""
import os
from types import SimpleNamespace
assert os.environ["MSB_PATH"] and os.environ["MSB_HOME"]
class ContextKind:
    LOCAL = "local"
    REMOTE = "remote"
class Context:
    pass
class LocalContext(Context):
    calls = 0
    last_kwargs = None
    def __init__(self, *, home=None, config_path=None):
        type(self).calls += 1
        type(self).last_kwargs = {"home": home, "config_path": config_path}
        self.kind = ContextKind.LOCAL
        self.sandboxes = SimpleNamespace(context=self)
def version():
    return "0.8.2"
def resolve_runtime():
    return SimpleNamespace(msb_path=os.environ["MSB_PATH"],
                           libkrunfw_path=os.environ["MSB_LIBKRUNFW_PATH"])
def set_default_backend(*_args, **_kwargs):
    raise AssertionError("set_default_backend must not be called")
'''
FAKE_SDK = '''"""FAKE microsandbox wrapper used only to test two-package loader checks."""
from microsandbox_core import (
    Context,
    ContextKind,
    LocalContext,
    resolve_runtime,
    set_default_backend,
    version,
)
__all__ = [
    "Context",
    "ContextKind",
    "LocalContext",
    "resolve_runtime",
    "set_default_backend",
    "version",
]
'''
SDK_METADATA = (
    "Metadata-Version: 2.1\n"
    "Name: microsandbox\n"
    "Version: 0.8.2\n"
    "Requires-Dist: microsandbox-core==0.8.2\n"
)
CORE_METADATA = (
    "Metadata-Version: 2.1\n"
    "Name: microsandbox-core\n"
    "Version: 0.8.2\n"
)


def manifest(root, *, records=None, version="0.8.2"):
    if records is None:
        records = {}
        for path in root.rglob("*"):
            if path.is_file() and path.name != runtime.MANIFEST:
                data = path.read_bytes()
                records[path.relative_to(root).as_posix()] = {
                    "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    raw = json.dumps({"schema": 1, "version": version, "files": records}).encode()
    (root / runtime.MANIFEST).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _clean_sdk_modules():
    for key in list(sys.modules):
        if (key in ("microsandbox", "microsandbox_core")
                or key.startswith(("microsandbox.", "microsandbox_core."))):
            del sys.modules[key]


@pytest.fixture
def private(tmp_path, monkeypatch):
    # Resolve the test base on macOS, where /var itself is a symlink.
    base = tmp_path.resolve()
    root = base / "payload"
    pkg_sdk = root / "microsandbox"
    pkg_core = root / "microsandbox_core"
    pkg_sdk.mkdir(parents=True)
    pkg_core.mkdir(parents=True)
    (pkg_sdk / "__init__.py").write_text(FAKE_SDK)
    (pkg_core / "__init__.py").write_text(FAKE_CORE)
    (pkg_core / "msb").write_bytes(b"fake-binary-not-executed")
    (pkg_core / "msb").chmod(0o700)
    (pkg_core / "firmware").write_bytes(b"fake-firmware-not-loaded")
    dist_sdk = root / runtime.DIST_INFO
    dist_core = root / runtime.CORE_DIST_INFO
    dist_sdk.mkdir()
    dist_core.mkdir()
    (dist_sdk / "METADATA").write_text(SDK_METADATA)
    (dist_core / "METADATA").write_text(CORE_METADATA)
    home = base / "home"
    home.mkdir()
    config_path = base / "config.json"
    config_path.write_text("{}")
    config = runtime.SDKContextRuntimeConfig(
        str(root), manifest(root), str(pkg_core / "msb"),
        str(pkg_core / "firmware"), str(home), str(config_path),
    )
    # Hosted runners export LD_LIBRARY_PATH (setup-python); the loader refuses it.
    for key in list(os.environ):
        if key.startswith(("MSB_", "LD_", "DYLD_")):
            monkeypatch.delenv(key)
    for key, value in child_environment(config).items():
        if key.startswith("MSB_"):
            monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(runtime, "_ATTEMPTED", False)
    monkeypatch.setattr(runtime, "_LOADED", None)
    previous = {
        k: v for k, v in sys.modules.items()
        if k in ("microsandbox", "microsandbox_core")
        or k.startswith(("microsandbox.", "microsandbox_core."))
    }
    _clean_sdk_modules()
    yield config
    _clean_sdk_modules()
    sys.modules.update(previous)
    importlib.invalidate_caches()


def child_environment(config):
    return {"MSB_PATH": config.msb_path, "MSB_LIBKRUNFW_PATH": config.libkrunfw_path,
            "MSB_HOME": config.home, "MSB_CONFIG_PATH": config.config_path,
            "PYTHONPATH": str(Path(runtime.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONSAFEPATH": "1",
            "HOME": config.home, "LANG": "C.UTF-8"}


def refused(config):
    with pytest.raises(runtime.SDKContextRuntimeError, match="fresh process"):
        runtime.load_private_sdk_context(config)
