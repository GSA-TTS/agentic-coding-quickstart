"""Synthetic SDK test seams must not survive their fixture's monkeypatch scope."""

import pytest

from acq_py import fresh_launch, sdk_guest_preparation
from synthetic_session import install


def test_explicit_install_restores_all_sdk_seams():
    names = ('runtime_config', 'inspect_identity', '_child', 'run_preparation')
    originals = {name: getattr(sdk_guest_preparation, name) for name in names}
    foreground = fresh_launch._acknowledge_foreground
    with pytest.MonkeyPatch.context() as patch:
        for name, value in originals.items():
            patch.setattr(sdk_guest_preparation, name, value)
        patch.setattr(fresh_launch, '_acknowledge_foreground', foreground)
        install(explicit_cli_fixture=True)
        assert all(getattr(sdk_guest_preparation, name) is not value
                   for name, value in originals.items())
    assert all(getattr(sdk_guest_preparation, name) is value for name, value in originals.items())
    assert fresh_launch._acknowledge_foreground is foreground
