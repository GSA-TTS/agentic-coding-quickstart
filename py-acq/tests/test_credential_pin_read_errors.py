"""Unreadable destination pins must never restore the shipped trust anchor."""

from __future__ import annotations

import errno
import os
import subprocess
from pathlib import Path

import pytest

from acq_py import errors, msb, provider_creds, provider_input, sbx, secretstore, state


@pytest.fixture
def pin(monkeypatch, tmp_path):
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv(provider_creds.BINDINGS_ENV, raising=False)
    monkeypatch.delenv(provider_creds.SEED_ENV, raising=False)
    monkeypatch.setattr(secretstore, "meta_resolve", lambda *args: None)
    monkeypatch.setattr(secretstore, "meta_resolve_exact", lambda *args: None)
    provider_creds.set_binding("usai", "USAI_API_KEY", ["models.example.gov"])
    return provider_creds._binding_path("usai")


def _deny_read(monkeypatch, pin, error):
    real_read = Path.read_text

    def read(path, *args, **kwargs):
        if path == pin:
            raise error
        return real_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)


def _check_default_refused():
    facts = provider_input.Facts(
        "usai", "USAI_API_KEY", "api.gsa.usai.gov",
        "https://api.gsa.usai.gov/api/v1", "openai",
    )
    with pytest.raises(provider_input.ProviderInputError) as exc:
        provider_input.check_pin(facts)
    assert exc.value.code == errors.VALIDATION_FAILED
    assert "not pinned" in exc.value.message


@pytest.mark.parametrize("error", [
    PermissionError(errno.EACCES, "Permission denied"),
    OSError(errno.EIO, "Input/output error"),
    IsADirectoryError(errno.EISDIR, "Is a directory"),
])
def test_strict_pin_read_propagates_nonabsence_errors(monkeypatch, pin, error):
    _deny_read(monkeypatch, pin, error)
    with pytest.raises(type(error)) as exc:
        provider_creds.get_binding("usai")
    assert exc.value is error
    assert provider_creds._read_record(pin, strict=False, label="usai") is None


@pytest.mark.parametrize("error", [
    PermissionError(errno.EACCES, "Permission denied"),
    OSError(errno.EIO, "Input/output error"),
    IsADirectoryError(errno.EISDIR, "Is a directory"),
])
def test_resolver_and_binding_refuse_unreadable_pin(monkeypatch, pin, error):
    _deny_read(monkeypatch, pin, error)
    assert provider_creds.provider_env_hosts("usai") is None
    _check_default_refused()
    assert msb.service_binding("usai") is None


def test_binding_does_not_retry_a_failed_pin_read(monkeypatch, pin):
    real_read = Path.read_text
    calls = []

    def read(path, *args, **kwargs):
        if path == pin:
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError(errno.EACCES, "Permission denied")
            raise FileNotFoundError(errno.ENOENT, "No such file")
        return real_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    assert msb.service_binding("usai") is None
    assert calls == [pin]


def test_genuine_absence_retains_usai_anchor(pin):
    pin.unlink()
    assert provider_creds.get_binding("usai") is None
    assert provider_creds.provider_env_hosts("usai") == ("USAI_API_KEY", "api.gsa.usai.gov")
    assert msb.service_binding("usai") == msb.SecretBinding("USAI_API_KEY", "api.gsa.usai.gov")
    assert provider_creds.provider_env_hosts("unregistered") is None


@pytest.mark.parametrize("raw", ["{not json", "[]", '{"schema":99}', '{"schema":true}'])
def test_malformed_pin_still_fails_closed(pin, raw):
    pin.write_text(raw, encoding="utf-8")
    with pytest.raises(state.StateSchemaError):
        provider_creds.get_binding("usai")
    assert provider_creds.provider_env_hosts("usai") is None
    _check_default_refused()
    assert msb.service_binding("usai") is None


@pytest.mark.parametrize("unreadable", ["file", "parent"])
def test_real_nonroot_unreadable_pin(pin, unreadable):
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("requires nonroot POSIX permission enforcement")
    target = pin if unreadable == "file" else pin.parent
    original_mode = target.stat().st_mode
    target.chmod(0)
    try:
        with pytest.raises(PermissionError):
            pin.read_text(encoding="utf-8")
        with pytest.raises(PermissionError):
            provider_creds.get_binding("usai")
        assert provider_creds.provider_env_hosts("usai") is None
        _check_default_refused()
        assert msb.service_binding("usai") is None
    finally:
        target.chmod(original_mode)


def test_explicit_env_pin_keeps_precedence(monkeypatch, pin):
    _deny_read(monkeypatch, pin, PermissionError(errno.EACCES, "Permission denied"))
    monkeypatch.setenv(provider_creds.BINDINGS_ENV, "usai=USAI_API_KEY@explicit.example.gov")
    assert provider_creds.provider_env_hosts("usai") == ("USAI_API_KEY", "explicit.example.gov")
    assert msb.service_binding("usai") == msb.SecretBinding("USAI_API_KEY", "explicit.example.gov")


@pytest.fixture
def no_sbx_children(monkeypatch):
    calls = []

    def unexpected(argv, **kwargs):
        calls.append(argv)
        pytest.fail("refused destination must not reach the backend")

    monkeypatch.setattr(sbx, "_run", unexpected)
    return calls


def _sbx_refused(no_sbx_children, operation_index=None):
    operations = (
        lambda: sbx._provider_binding("usai"),
        lambda: sbx._rotate_route(),
        lambda: sbx.secret_preflight(secretstore.GLOBAL, "usai"),
        lambda: sbx.secret_feed(secretstore.GLOBAL, "usai", "synthetic-only"),
        lambda: sbx.rotate_preflight(),
        lambda: sbx.rotate_refeed("synthetic-only"),
    )
    selected = operations if operation_index is None else (operations[operation_index],)
    for operation in selected:
        with pytest.raises(sbx.SbxError) as exc:
            operation()
        assert exc.value.code == errors.VALIDATION_FAILED
    assert no_sbx_children == []


@pytest.mark.parametrize("error", [
    PermissionError(errno.EACCES, "Permission denied"),
    OSError(errno.EIO, "Input/output error"),
    IsADirectoryError(errno.EISDIR, "Is a directory"),
])
@pytest.mark.parametrize("operation_index", range(6), ids=[
    "provider-binding", "rotation-route", "secret-preflight", "secret-feed", "rotation-preflight", "rotation-refeed",
])
def test_sbx_refuses_unreadable_pin_before_backend(monkeypatch, pin, error, no_sbx_children, operation_index):
    _deny_read(monkeypatch, pin, error)
    _sbx_refused(no_sbx_children, operation_index)


@pytest.mark.parametrize("raw", [
    "{not json", "[]", '{"schema":99}', '{"schema":true}',
    '{"schema":1,"key_env":"USAI_API_KEY","hosts":[]}',
    '{"schema":1,"key_env":"USAI_API_KEY","hosts":["https://bad.example.gov"]}',
])
def test_sbx_refuses_malformed_pin_before_backend(pin, raw, no_sbx_children):
    pin.write_text(raw, encoding="utf-8")
    _sbx_refused(no_sbx_children)


@pytest.mark.parametrize("unreadable", ["file", "parent"])
def test_sbx_real_nonroot_unreadable_pin(pin, unreadable, no_sbx_children):
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("requires nonroot POSIX permission enforcement")
    target = pin if unreadable == "file" else pin.parent
    original_mode = target.stat().st_mode
    target.chmod(0)
    try:
        with pytest.raises(PermissionError):
            pin.read_text(encoding="utf-8")
        _sbx_refused(no_sbx_children)
    finally:
        target.chmod(original_mode)


def test_sbx_genuine_absence_retains_anchor(pin):
    pin.unlink()
    assert sbx._provider_binding("usai") == ("api.gsa.usai.gov", "USAI_API_KEY")
    assert sbx._rotate_route() == (["api.gsa.usai.gov"], "USAI_API_KEY")
    assert sbx._provider_binding("unregistered") is None


def test_sbx_explicit_env_precedence(monkeypatch, pin):
    _deny_read(monkeypatch, pin, PermissionError(errno.EACCES, "Permission denied"))
    monkeypatch.setenv(provider_creds.BINDINGS_ENV, "usai=USAI_API_KEY@explicit.example.gov")
    assert sbx._provider_binding("usai") == ("explicit.example.gov", "USAI_API_KEY")
    assert sbx._rotate_route() == (["explicit.example.gov"], "USAI_API_KEY")


def test_sbx_env_pin_overrides_readable_record(monkeypatch, pin):
    monkeypatch.setenv(provider_creds.BINDINGS_ENV,
                       "usai=USAI_API_KEY@first.example.gov usai=USAI_API_KEY@last.example.gov")
    assert sbx._provider_binding("usai") == ("last.example.gov", "USAI_API_KEY")


def test_sbx_rotation_never_restores_default_after_no_pin(monkeypatch, pin, no_sbx_children):
    monkeypatch.setattr(sbx, "_provider_binding", lambda service: None)
    for operation in (sbx._rotate_route, sbx.rotate_preflight):
        with pytest.raises(sbx.SbxError) as exc:
            operation()
        assert exc.value.code == errors.VALIDATION_FAILED
    assert no_sbx_children == []


@pytest.mark.parametrize("explicit", [False, True])
def test_sbx_feed_uses_only_resolved_destination(monkeypatch, pin, explicit):
    if explicit:
        monkeypatch.setenv(provider_creds.BINDINGS_ENV, "usai=USAI_API_KEY@explicit.example.gov")
    else:
        pin.unlink()
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(sbx, "_run", run)
    sbx.secret_feed(secretstore.GLOBAL, "usai", "synthetic-only")
    [(argv, kwargs)] = calls
    host = "explicit.example.gov" if explicit else "api.gsa.usai.gov"
    assert argv == ["secret", "set-custom", "--host", host, "--env", "USAI_API_KEY", "--value-stdin"]
    assert kwargs["input_text"] == "synthetic-only"
    assert "synthetic-only" not in argv
