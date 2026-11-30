"""Present malformed provider records never authorize the shipped destination."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from acq_py import errors, msb, provider_creds, provider_input, sbx, secretstore, state


def _record(monkeypatch, tmp_path, *, schema="missing"):
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    doc = {"provider": "usai", "key_env": "USAI_API_KEY", "hosts": ["alternate.example.gov"]}
    if schema != "missing":
        doc["schema"] = schema
    path = provider_creds._binding_path("usai")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_markerless_pin_is_not_absence_at_the_resolver(monkeypatch, tmp_path):
    path = _record(monkeypatch, tmp_path)
    before = path.read_bytes()
    assert provider_creds.provider_env_hosts("usai") is None
    with pytest.raises(state.StateSchemaError, match="schema"):
        provider_creds.get_binding("usai")
    assert path.read_bytes() == before


@pytest.mark.parametrize("schema", ["missing", None, False, "1", 99])
def test_malformed_present_pin_never_becomes_an_msb_binding(monkeypatch, tmp_path, schema):
    path = _record(monkeypatch, tmp_path, schema=schema)
    before = path.read_bytes()
    assert msb.service_binding("usai") is None
    assert path.read_bytes() == before


def _sbx_default_entry(monkeypatch, host="api.gsa.usai.gov"):
    monkeypatch.setenv("ACQ_SBX_BIN", "__stub__")
    monkeypatch.setenv("ACQ_SBX_VERSION", "0.51.0")
    monkeypatch.setenv("ACQ_SBX_STUB_CUSTOM_SECRETS", json.dumps([
        {"scope": "global", "env": "USAI_API_KEY", "placeholder": "sbx-cs-synthetic",
         "targets": [host]},
    ]))


@pytest.mark.parametrize("schema", ["missing", None, False, "1", 99])
def test_malformed_present_pin_never_accepts_sbx_default_entry(monkeypatch, tmp_path, schema):
    path = _record(monkeypatch, tmp_path, schema=schema)
    before = path.read_bytes()
    _sbx_default_entry(monkeypatch)
    with pytest.raises(sbx.SbxError) as exc:
        sbx.secret_has(secretstore.GLOBAL, "usai")
    assert exc.value.code == errors.VALIDATION_FAILED
    assert path.read_bytes() == before


@pytest.mark.parametrize("schema", ["missing", None, False, "1", 99])
@pytest.mark.parametrize("host", ["api.gsa.usai.gov", "alternate.example.gov"])
def test_malformed_present_pin_never_authorizes_kit_facts(monkeypatch, tmp_path, schema, host):
    path = _record(monkeypatch, tmp_path, schema=schema)
    before = path.read_bytes()
    facts = provider_input.Facts("usai", "USAI_API_KEY", host, f"https://{host}/v1", "openai")
    with pytest.raises(provider_input.ProviderInputError) as exc:
        provider_input.check_pin(facts)
    assert exc.value.code == errors.VALIDATION_FAILED
    assert "not pinned" in exc.value.message
    assert path.read_bytes() == before


@pytest.mark.parametrize("record", ["absent", "current", "env-over-markerless"])
def test_absence_current_schema_and_env_precedence_controls(monkeypatch, tmp_path, record):
    host = "api.gsa.usai.gov"
    if record == "current":
        _record(monkeypatch, tmp_path, schema=1)
        host = "alternate.example.gov"
    elif record == "env-over-markerless":
        _record(monkeypatch, tmp_path)
        monkeypatch.setenv(provider_creds.BINDINGS_ENV, "usai=USAI_API_KEY@override.example.gov")
        host = "override.example.gov"
    assert provider_creds.provider_env_hosts("usai") == ("USAI_API_KEY", host)
    assert msb.service_binding("usai") == ("USAI_API_KEY", host)
    facts = provider_input.Facts("usai", "USAI_API_KEY", host, f"https://{host}/v1", "openai")
    assert provider_input.check_pin(facts) is None
    _sbx_default_entry(monkeypatch)
    assert sbx.secret_has(secretstore.GLOBAL, "usai") is (record == "absent")
    _sbx_default_entry(monkeypatch, host)
    assert sbx.secret_has(secretstore.GLOBAL, "usai") is True


def test_unreadable_pin_refuses_without_defeating_explicit_env_precedence(monkeypatch, tmp_path):
    path = _record(monkeypatch, tmp_path, schema=1)
    real_read = Path.read_text

    def deny(self, *args, **kwargs):
        if self == path:
            raise PermissionError("synthetic unreadable pin")
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", deny)
    with pytest.raises(PermissionError):
        provider_creds.get_binding("usai")
    assert provider_creds.provider_env_hosts("usai") is None
    assert msb.service_binding("usai") is None
    _sbx_default_entry(monkeypatch)
    with pytest.raises(sbx.SbxError):
        sbx.secret_has(secretstore.GLOBAL, "usai")
    facts = provider_input.Facts("usai", "USAI_API_KEY", "api.gsa.usai.gov",
                                 "https://api.gsa.usai.gov/v1", "openai")
    with pytest.raises(provider_input.ProviderInputError):
        provider_input.check_pin(facts)
    monkeypatch.setenv(provider_creds.BINDINGS_ENV, "usai=USAI_API_KEY@api.gsa.usai.gov")
    assert provider_creds.provider_env_hosts("usai") == ("USAI_API_KEY", "api.gsa.usai.gov")
    assert msb.service_binding("usai") == ("USAI_API_KEY", "api.gsa.usai.gov")
    assert sbx.secret_has(secretstore.GLOBAL, "usai") is True
    assert provider_input.check_pin(facts) is None
