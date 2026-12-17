"""Offline CLI transport opt-in; never native SDK qualification evidence."""

from __future__ import annotations

import os


def install(*, explicit_cli_fixture=False):
    """Select the historical transport only for the explicit bundled MSB fake."""
    from acq_py import fresh_launch, msb_preparation

    original = fresh_launch._acknowledge_foreground
    preparation = fresh_launch.sdk_guest_preparation.run_preparation

    def foreground(*args, **kwargs):
        if explicit_cli_fixture or os.environ.get("ACQ_MSB_BIN") == "__stub__":
            return fresh_launch._unqualified_cli_foreground(*args, **kwargs)
        return original(*args, **kwargs)

    def prepare(name, identity, *, recheck, target_home="", target_id="", **paths):
        if (os.environ.get("ACQ_MSB_BIN") == "__stub__"
                and os.environ.get("ACQ_MSB_STUB_FRESH") == "1"):
            return msb_preparation.run_preparation(name, identity, **paths)
        return preparation(name, identity, recheck=recheck, target_home=target_home,
                           target_id=target_id, **paths)

    fresh_launch._acknowledge_foreground = foreground
    fresh_launch.sdk_guest_preparation.run_preparation = prepare
