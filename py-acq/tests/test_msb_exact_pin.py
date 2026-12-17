"""Offline exact-pin and pre-catalog wiring; no native qualification evidence."""

from pathlib import Path

import pytest

from acq_py import backends, msb

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("version", ["0.7.8", "0.7.11", "0.8.0", "0.8.3", "0.8.5", "0.9.0", "1.0.0"])
def test_untested_gate_before_direct_catalog_call(monkeypatch, version):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", version)
    calls = []
    monkeypatch.setattr(msb.hostexec, "run_captured", lambda *a, **k: calls.append(a))
    with pytest.raises(msb.MsbError, match="untested msb"):
        msb._run(["list", "-q"])
    assert calls == []
    problem = backends.check_version(backends.BACKENDS["msb"])
    assert "msb --version" in problem.remediation
    assert "matching binary" in problem.remediation
    assert "ADR-0079" in problem.remediation


@pytest.mark.parametrize("version", ["0.6.9", "0.6.18", "0.7.3", "0.7.7", "0.8.4"])
def test_admitted_versions(monkeypatch, version):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", version)
    assert backends.check_version(backends.BACKENDS["msb"]) is None


def test_defect_is_not_untested(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.2")
    problem = backends.check_version(backends.BACKENDS["msb"])
    assert "known-defective migration release" in problem.message
    assert "untested" not in problem.message


def test_foreground_gate_before_catalog_call(monkeypatch):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.8.5")
    calls = []
    monkeypatch.setattr(msb.hostexec, "run_foreground", lambda *a, **k: calls.append(a))
    with pytest.raises(msb.MsbError, match="untested msb"):
        msb._run_stream(["exec", "app", "true"], json_mode=False)
    assert calls == []


def test_installer_pin_carriers_lockstep():
    sh = (ROOT / "install.sh").read_text()
    ps = (ROOT / "install.ps1").read_text()
    policy = (ROOT / "acq.backends/msb-version-policy.sh").read_text()
    verifier = (ROOT / "scripts/verify-msb-pin").read_text()
    assert backends.MSB_PINNED_VERSION == (0, 8, 4)
    assert 'MSB_PINNED_VERSION="0.8.4"' in sh and 'MSB_PINNED_VERSION="0.8.4"' in policy
    stable = sh.split("stable_bash_install() (", 1)[1].split("\n)\n", 1)[0]
    assert "msb_version_supported() {" in stable
    ps_stable = ps.split("if ($Channel -cne", 1)[0]
    assert "function Test-MsbVersion {" in ps_stable
    assert '$MsbPinnedVersion = "0.8.4"' in ps
    assert 'PINNED_VERSION="0.8.4"' in verifier
    base = "https://github.com/superradcompany/microsandbox/releases/download/v0.8.4"
    assert base in sh and base in ps
    for digest in (
        "1061fdaff3012ce365ba9bbaf2efeb065d2f0eb9666e4e91253412f9b18533c0",
        "f5fde4a34c49e47aa4261787aab103fcb091023eec2c8992afb1bf8f36918472",
        "2fb3b4ef8f7b5564f9558f2e93a647f3aee23ed20eb63558717bd0509ee8f569",
    ):
        assert digest in sh
    assert "97172418b06260fde15eb3e40fa1de20e89407af9f7d86ee7abc4ed548ecf376" in ps
    assert "installed pinned msb 0.8.4" in sh and "installed pinned msb 0.8.4" in ps
    recovery = sh.split("update_msb_to_fixed() {", 1)[1].split("\n}", 1)[0]
    assert '"$blocked_msb" self update' not in recovery
    assert "install_msb_pinned ||" in recovery
    assert "Unknown or non-final active msb" in sh and "Unknown or non-final active msb" in ps
    assert "leaving binary and catalog untouched" in sh
    assert "$major -eq 0 -and $minor -eq 8 -and $patch -eq 4" in ps
    assert "$minor -eq 7 -and $patch -gt 7" in ps


def test_verifier_checks_selector_not_script_identity():
    src = (ROOT / "scripts/verify-msb-pin").read_text()
    assert "--version VERSION" in src
    assert "MSB_INSTALL_VERSION" in src
    assert "byte-identical" not in src
    assert "downloaded installer is never executed" in src


def test_admission_adr_identity_and_consumers():
    adr = ROOT / "docs/adr"
    (record,) = adr.glob("0079-*.md")
    text = record.read_text()
    assert record.name == "0079-exact-msb-admission-before-catalog-access.md"
    assert 'title: "ADR-0079: Exact MSB Admission Before Catalog Access"' in text
    assert "# ADR-0079: Exact MSB Admission Before Catalog Access" in text
    assert (adr / "README.md").read_text().count(f"]({record.name})") == 1
    assert not (adr / record.name.replace("0079", "0077")).exists()
    assert (adr / "0077-shard-precommit-and-scope-local-bats.md").is_file()
    for name in (
        "acq.backends/msb-version-policy.sh", "install.sh", "install.ps1",
        "scripts/verify-msb-pin", "py-acq/src/acq_py/backends.py",
        "py-acq/src/acq_py/msb.py", "docs/BACKEND_GUIDE.md",
        "docs/KNOWN_FAILURE_MODES.md", "docs/howto/msb.md",
        "docs/adr/0032-msb-version-policy-and-migration-recovery.md",
    ):
        consumer = (ROOT / name).read_text()
        assert "ADR-0079" in consumer, name
        assert "ADR-" + "0077" not in consumer, name
        assert "0077" + "-exact-msb-admission" not in consumer, name
