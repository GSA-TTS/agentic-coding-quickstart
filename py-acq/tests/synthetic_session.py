"""Offline CLI transport opt-in; never native SDK qualification evidence."""

from __future__ import annotations

import os


def allow_interactive_admission(monkeypatch):
    """Explicit downstream-test opt-in, never an autouse or production bypass.

    Retain the real session-version/protocol prerequisite on every invocation.
    This models admission only; it does not qualify a foreground transport.
    """
    from acq_py import fresh_launch

    monkeypatch.setattr(fresh_launch, "require_interactive_backend", _session_prerequisite)


def _session_prerequisite():
    from acq_py import fresh_launch

    fresh_launch.require_session_backend()


def install(*, explicit_cli_fixture=False, explicit_interactive_admission=False):
    """Select the historical transport only for the explicit bundled MSB fake."""
    from acq_py import fresh_launch, msb_preparation, sdk_guest_preparation

    original = fresh_launch._acknowledge_foreground
    if explicit_interactive_admission:
        if not explicit_cli_fixture:
            raise ValueError("synthetic admission requires an explicit CLI fixture")
        fresh_launch.require_interactive_backend = _session_prerequisite
    preparation = fresh_launch.sdk_guest_preparation.run_preparation
    child = sdk_guest_preparation._child
    config = sdk_guest_preparation.runtime_config
    inspect = sdk_guest_preparation.inspect_identity

    def enabled():
        return explicit_cli_fixture or os.environ.get("ACQ_MSB_BIN") == "__stub__"

    def runtime_config():
        if not enabled():
            return config()
        from acq_py.sdk_context_runtime import SDKContextRuntimeConfig
        return SDKContextRuntimeConfig('/synthetic', '1' * 64, '/synthetic/msb',
            '/synthetic/fw', os.environ['MSB_HOME'], '/synthetic/config')

    def inspect_identity(*args):
        return 'synthetic-native-instance' if enabled() else inspect(*args)

    def exec_child(request, config, timeout, **kwargs):
        import json
        if not enabled() or json.loads(request).get('operation') != 'exec':
            return child(request, config, timeout, **kwargs)
        from synthetic_sdk_worker import supervised
        return supervised(request, timeout, **kwargs)

    def foreground(*args, **kwargs):
        if explicit_cli_fixture or os.environ.get("ACQ_MSB_BIN") == "__stub__":
            return fresh_launch._unqualified_cli_foreground(*args, **kwargs)
        return original(*args, **kwargs)

    def prepare(name, identity, *, recheck, target_home="", target_id="", **paths):
        if (enabled()
                and os.environ.get("ACQ_MSB_STUB_FRESH") == "1"):
            return msb_preparation.run_preparation(name, identity, **paths)
        return preparation(name, identity, recheck=recheck, target_home=target_home,
                           target_id=target_id, **paths)

    fresh_launch._acknowledge_foreground = foreground
    fresh_launch.sdk_guest_preparation.run_preparation = prepare
    sdk_guest_preparation.runtime_config = runtime_config
    sdk_guest_preparation.inspect_identity = inspect_identity
    sdk_guest_preparation._child = exec_child
