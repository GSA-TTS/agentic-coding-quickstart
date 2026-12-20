"""Select only the authenticated SDK shipped beside the application runtime."""

from __future__ import annotations

import importlib
import os
import platform
import re
from pathlib import Path

from .runtime_preparation import PreparationError
from .sdk_context_runtime import (
    SDKContextRuntimeConfig,
    _absolute,
    _json,
    _payload,
    _private,
    _read,
    require_no_managed_policy,
)


def verify_layout(root: Path, digest: str, target: str) -> SDKContextRuntimeConfig:
    firmware = 'libkrunfw.5.dylib' if target == 'macos-arm64' else 'libkrunfw.so.5.6.1'
    payload = root / 'sdk'
    config = SDKContextRuntimeConfig(str(payload), digest,
        str(payload / 'microsandbox/_bundled/bin/msb'),
        str(payload / 'microsandbox/_bundled/lib' / firmware), '', str(root / 'sdk-config.json'))
    _, files = _payload(config)
    for value in (config.msb_path, config.libkrunfw_path):
        path = _absolute(value)
        _private(path)
        if path.relative_to(payload).as_posix() not in files:
            raise ValueError('SDK runtime file absent from authenticated payload')
    if not os.access(config.msb_path, os.X_OK):
        raise ValueError('SDK CLI is not executable')
    _, raw = _read(_absolute(config.config_path), 4096)
    if not isinstance(raw, bytes) or _json(raw) != {}:
        raise ValueError('SDK configuration must be private and empty')
    return config


def select_runtime() -> SDKContextRuntimeConfig:
    """Return a verified template; the locked target supplies its home later."""
    try:
        _build_info = importlib.import_module('acq_py._build_info')
        digest = _build_info.SDK_MANIFEST_SHA256
        target = _build_info.SDK_PLATFORM
        if (type(digest) is not str or not re.fullmatch('[0-9a-f]{64}', digest)
                or target not in ('macos-arm64', 'linux-aarch64', 'linux-x86_64')):
            raise ValueError
        native = ('macos' if platform.system() == 'Darwin' else 'linux') + '-' + platform.machine()
        if platform.system() not in ('Darwin', 'Linux') or native != target:
            raise ValueError
        root = Path(__file__).resolve().parents[2]
        require_no_managed_policy()
        return verify_layout(root, digest, target)
    except (ImportError, AttributeError, OSError, ValueError):
        raise PreparationError('authenticated private SDK unavailable; no CLI fallback') from None
