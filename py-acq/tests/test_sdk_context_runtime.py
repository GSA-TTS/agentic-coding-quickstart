"""Private 0.8.2 explicit-context loader fixtures use FAKE two-package modules.

Run only in the workspace sandbox. The optional real-wheel probe loads both
packages and constructs LocalContext without opening the SQLite catalog or
starting a sandbox.
"""

import importlib
import io
import json
import os
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path
from types import ModuleType

import pytest

from acq_py import sdk_context_runtime as runtime
from sdk_context_helpers import (
    FAKE_CORE, REAL_CONFIG, REAL_PYTHON, child_environment, manifest, private, refused,
)

def test_machine_policy_refuses_before_import_even_when_empty(private, tmp_path, monkeypatch):
    policy = tmp_path / "managed.json"
    policy.write_text("{}")
    monkeypatch.setattr(runtime, "managed_policy_path", lambda: policy)
    refused(private)
    assert "microsandbox" not in sys.modules
    assert list(Path(private.home).iterdir()) == []


def test_fake_load_is_idempotent_local_context_and_does_not_mutate_environment_or_home(private):
    before = dict(os.environ)
    loaded = runtime.load_private_sdk_context(private)
    assert loaded.sdk.LocalContext.calls == 1
    assert loaded.sdk.LocalContext.last_kwargs == {
        "home": private.home,
        "config_path": private.config_path,
    }
    assert runtime.load_private_sdk_context(private) is loaded
    assert loaded.config == private
    assert loaded.context.kind == "local"
    assert loaded.context.sandboxes.context is loaded.context
    assert dict(os.environ) == before
    assert os.listdir(private.home) == []
    assert Path(loaded.sdk.__file__).is_relative_to(Path(private.payload_root) / "microsandbox")
    assert Path(loaded.core.__file__).is_relative_to(
        Path(private.payload_root) / "microsandbox_core"
    )
    assert importlib.metadata.version("microsandbox") == "0.8.2"
    assert importlib.metadata.version("microsandbox-core") == "0.8.2"
    refused(replace(private, home=private.home + "-different"))
    assert runtime.load_private_sdk_context(private) is loaded


@pytest.mark.parametrize("name", [
    "microsandbox",
    "microsandbox._microsandbox",
    "microsandbox.orphan",
    "microsandbox_core",
    "microsandbox_core._native",
    "microsandbox_core.orphan",
])
@pytest.mark.parametrize("module", [None, ModuleType("ambient")])
def test_ambient_module_or_submodule_refused(private, name, module):
    sys.modules[name] = module
    refused(private)
    del sys.modules[name]
    refused(private)


def test_import_failure_poison_no_retry(private):
    path = Path(private.payload_root) / "microsandbox_core/__init__.py"
    path.write_text("raise RuntimeError('diagnostic-canary')")
    config = replace(private, manifest_sha256=manifest(Path(private.payload_root)))
    with pytest.raises(runtime.SDKContextRuntimeError) as error:
        runtime.load_private_sdk_context(config)
    assert "canary" not in str(error.value)
    path.write_text(FAKE_CORE)
    refused(replace(private, manifest_sha256=manifest(Path(private.payload_root))))


@pytest.mark.parametrize("field,value", [
    ("payload_root", "relative"), ("manifest_sha256", "0" * 64),
    ("manifest_sha256", "A" * 64), ("manifest_sha256", None),
    ("msb_path", "/missing"), ("libkrunfw_path", "/missing"),
    ("home", "/missing"), ("config_path", "/missing"),
])
def test_invalid_explicit_config(private, field, value):
    refused(replace(private, **{field: value}))
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


@pytest.mark.parametrize("key", ["MSB_PATH", "MSB_LIBKRUNFW_PATH", "MSB_HOME", "MSB_CONFIG_PATH"])
def test_environment_must_already_match(private, monkeypatch, key):
    monkeypatch.delenv(key)
    refused(private)
    assert "microsandbox" not in sys.modules
    assert "microsandbox_core" not in sys.modules


def test_unknown_msb_environment_refused(private, monkeypatch):
    monkeypatch.setenv("MSB_PROFILE", "ambient")
    refused(private)


def test_bytecode_writes_must_be_disabled(private, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    refused(private)


@pytest.mark.parametrize("content", ["", "[]", '{"home":"/ambient"}', '{"x":1,"x":2}', "NaN"])
def test_only_explicit_empty_json_config(private, content):
    Path(private.config_path).write_text(content)
    refused(private)


def test_probe_accepts_only_fixed_bounded_json(private, monkeypatch):
    for raw in (b"{}", b'{"operation":"exec","config":{}}',
                b" " * (runtime.MAX_PROBE + 1), b'{"operation":1,"operation":2}'):
        stdin = type("Input", (), {"buffer": io.BytesIO(raw)})()
        stdout = io.StringIO()
        monkeypatch.setattr(sys, "stdin", stdin)
        monkeypatch.setattr(sys, "stdout", stdout)
        assert runtime._probe() == 1
        assert json.loads(stdout.getvalue()) == {
            "ok": False,
            "error": "sdk-context-runtime-refused",
        }
        assert len(stdout.getvalue()) < 128


def test_probe_refuses_if_catalog_created_in_home(private, monkeypatch):
    (Path(private.home) / "db").mkdir()
    raw = json.dumps({"operation": "load", "config": asdict(private)}).encode()
    stdin = type("Input", (), {"buffer": io.BytesIO(raw)})()
    stdout = io.StringIO()
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    assert runtime._probe() == 1
    assert json.loads(stdout.getvalue()) == {
        "ok": False,
        "error": "sdk-context-runtime-refused",
    }


def run_probe(config, executable):
    request = json.dumps({"operation": "load", "config": asdict(config)}).encode()
    # Timeout here belongs to the parent test harness, not a generic RPC layer.
    result = subprocess.run([executable, "-B", "-s", "-P", "-m", "acq_py.sdk_context_runtime"],
                            input=request, capture_output=True, timeout=30,
                            env=child_environment(config), check=False)
    assert len(result.stdout) <= 1024 and len(result.stderr) <= 4096
    assert result.returncode == 0, "isolated 0.8.2 load-only context probe refused"
    assert json.loads(result.stdout) == {"ok": True, "version": "0.8.2", "context": "local"}


def test_fake_probe_fresh_subprocess(private):
    run_probe(private, sys.executable)
    assert os.listdir(private.home) == []


@pytest.mark.skipif(not REAL_CONFIG, reason="explicit private 0.8.2 SDK probe config not supplied")
def test_optional_actual_082_wheels_load_only():
    assert REAL_PYTHON, "supply explicit PRIVATE_SDK082_PROBE_PYTHON"
    path = Path(REAL_CONFIG)
    assert path.is_absolute() and path.stat().st_size <= runtime.MAX_PROBE
    config = runtime.SDKContextRuntimeConfig(**json.loads(path.read_bytes()))
    run_probe(config, REAL_PYTHON)
    assert os.listdir(config.home) == []
