"""Offline contract tests for the advisory Tier-3 currency monitor."""

import hashlib
import json
import subprocess
from datetime import UTC, datetime, timedelta, timezone

import pytest
from qualification import currency
from qualification.ledger import parse_ledger
from qualification.scope import fixed_scope

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)
ORACLE = "scripts/qualify-backend-cell"
ORACLE_SHA = "e" * 64
CLAIMED = (
    ("msb", "linux-x86_64", "x86_64", "kvm"),
    ("msb", "linux-aarch64", "aarch64", "kvm"),
    ("msb", "macos-arm64", "arm64", "hvf"),
    ("msb", "windows-x64", "x86_64", "wsl2"),
    ("sbx", "linux-x86_64", "x86_64", "kvm"),
    ("sbx", "macos-arm64", "arm64", "hvf"),
    ("sbx", "windows-x64", "x86_64", "wsl2"),
)


def entry(backend, platform, arch, hypervisor, recorded_at=NOW - timedelta(days=1)):
    result = {
        "backend": backend,
        "platform": platform,
        "verdict": "PASS",
        "backend_version": "0.7.7" if backend == "msb" else "0.51.0",
        "os_build": "1",
        "arch": arch,
        "hypervisor": hypervisor,
        "rev": "a" * 40,
        "artifact_sha256": "b" * 64,
        "recorded_at": recorded_at.isoformat(),
        "transcript_sha256": hashlib.sha256(f"{backend}{platform}{recorded_at}".encode()).hexdigest(),
        "oracle": ORACLE,
        "oracle_sha256": ORACLE_SHA,
    }
    if (backend, platform) == ("msb", "windows-x64"):
        result["scope"] = fixed_scope()
    return result


def ledger(entries=(), waivers=()):
    # Transcript v2 scope is retained on entries; the ledger itself stays v1.
    return parse_ledger({
        "schema_version": 1,
        "accepted_backend_versions": {"msb": "0.7.7", "sbx": "0.51.0"},
        "entries": list(entries),
        "waivers": list(waivers),
    })


def digest(rev, path):
    return ORACLE_SHA if path == ORACLE else None


def report(doc, now=NOW, lookahead=40):
    return currency.report(
        doc,
        now=now,
        changed_paths=lambda rev: [],
        oracle_digest=digest,
        lookahead_days=lookahead,
    )


def test_report_includes_inclusive_evidence_and_waiver_expiry():
    green = ledger([entry(*cell, NOW - timedelta(days=50)) for cell in CLAIMED])
    output = report(green)
    assert "7 claimed cells: 7 qualified, 0 waived, 0 blocked. Gate passes." in output
    assert "2026-12-17T12:00:00+00:00 | msb | linux-x86_64 | evidence" in output
    waived = ledger(waivers=[
        {"backend": "msb", "platform": "linux-x86_64", "reason": "today", "expires": "2026-11-07"},
        {"backend": "sbx", "platform": "linux-x86_64", "reason": "edge", "expires": "2026-12-17"},
        {"backend": "msb", "platform": "linux-aarch64", "reason": "later", "expires": "2026-12-18"},
    ])
    output = report(waived)
    assert "2026-11-07 | msb | linux-x86_64 | waiver" in output
    assert "2026-12-17 | sbx | linux-x86_64 | waiver" in output
    assert "2026-12-18 | msb | linux-aarch64 | waiver" not in output


@pytest.mark.parametrize("expiry, expected", [
    ("2026-12-18T00:30:00+14:00", "2026-12-17T10:30:00+00:00"),
    ("2026-12-17T23:30:00-12:00", None),
    ("2026-11-08T00:30:00+14:00", "2026-11-07T10:30:00+00:00"),
    ("2026-11-06T23:30:00-12:00", "2026-11-07T11:30:00+00:00"),
])
def test_evidence_expiry_dates_use_utc_at_both_boundaries(expiry, expected):
    # Use midnight for the lower edge so evidence expiring today is still current.
    now = NOW.replace(hour=0)
    recorded = datetime.fromisoformat(expiry) - timedelta(days=90)
    output = report(ledger([entry(*CLAIMED[0], recorded)]), now=now)
    if expected is None:
        assert "none within lookahead" in output
    else:
        assert f"| {expected} | msb | linux-x86_64 | evidence |" in output


@pytest.mark.parametrize("offset", [14, -12])
def test_report_clock_is_normalized_to_utc(offset):
    now = NOW.replace(hour=23).astimezone(timezone(timedelta(hours=offset)))
    doc = ledger(waivers=[
        {"backend": "msb", "platform": "linux-x86_64", "reason": "edge", "expires": "2026-12-17"},
    ])
    assert report(doc, now=now) == report(doc, now=now.astimezone(UTC))


def test_future_and_age_boundaries_are_handled_exactly():
    future = ledger([entry(*cell, NOW + timedelta(days=1)) for cell in CLAIMED])
    assert "7 claimed cells: 0 qualified, 0 waived, 7 blocked. Gate FAILS." in report(future)
    exact = ledger([entry(*cell, NOW - timedelta(days=90)) for cell in CLAIMED])
    assert "7 claimed cells: 7 qualified" in report(exact)
    waiver = {"backend": "msb", "platform": "linux-x86_64", "reason": "grace", "expires": "2026-11-07"}
    older = ledger([entry(*CLAIMED[0], NOW - timedelta(days=90, seconds=1))], [waiver])
    assert "| msb | linux-x86_64 | waived |" in report(older)
    assert "| msb | linux-x86_64 | blocked |" in report(older, NOW + timedelta(days=1))


def test_report_validates_clock_and_lookahead():
    with pytest.raises(ValueError, match="timezone-aware"):
        report(ledger(), NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="lookahead_days"):
        report(ledger(), lookahead=-1)


def test_cli_exit_codes(tmp_path, capsys, monkeypatch):
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "accepted_backend_versions": {"msb": "0.7.7", "sbx": "0.51.0"},
    }))
    assert currency.main(["--ledger", str(path)]) == 0
    path.write_text("{bad")
    assert currency.main(["--ledger", str(path)]) == 2
    path.write_text(json.dumps({
        "schema_version": 1,
        "accepted_backend_versions": {"msb": "0.7.7", "sbx": "0.51.0"},
        "entries": [entry(*CLAIMED[0])],
    }))
    monkeypatch.setattr(currency, "_oracle_digest", digest)
    monkeypatch.setattr(
        currency,
        "_changed_paths",
        lambda rev: (_ for _ in ()).throw(currency.CurrencyToolError("git broke")),
    )
    assert currency.main(["--ledger", str(path)]) == 1
    assert "git broke" in capsys.readouterr().err


def test_unknown_revision_nonancestor_and_missing_oracle_are_blocked(monkeypatch):
    monkeypatch.setattr(currency, "_git", lambda args: subprocess.CompletedProcess(args, 1))
    assert currency._changed_paths("a" * 40) is None
    def nonancestor(args):
        return subprocess.CompletedProcess(args, 0 if args[0] == "rev-parse" else 1)
    monkeypatch.setattr(currency, "_git", nonancestor)
    assert currency._changed_paths("a" * 40) is None
    def missing_oracle(args):
        return subprocess.CompletedProcess(args, 0, stdout=b"" if args[0] == "ls-tree" else b"x")
    monkeypatch.setattr(currency, "_git", missing_oracle)
    assert currency._oracle_digest("a" * 40, ORACLE) is None


@pytest.mark.parametrize("failed", ["rev-parse", "diff", "ls-tree", "cat-file"])
def test_git_failures_are_operational_errors(monkeypatch, failed):
    def git(args):
        if failed in args:
            return subprocess.CompletedProcess(args, 128)
        return subprocess.CompletedProcess(args, 0, stdout=b"blob\x00oracle\x00")

    monkeypatch.setattr(currency, "_git", git)
    if failed == "diff":
        function, args = currency._changed_paths, ("a" * 40,)
    else:
        function, args = currency._oracle_digest, ("a" * 40, ORACLE)
    with pytest.raises(currency.CurrencyToolError):
        function(*args)


def test_missing_git_executable_is_operational_error(monkeypatch):
    def missing_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(currency.subprocess, "run", missing_git)
    with pytest.raises(currency.CurrencyToolError, match="cannot run git"):
        currency._changed_paths("a" * 40)


def test_changed_paths_returns_the_successful_git_diff(monkeypatch):
    def git(args):
        if args[0] == "rev-parse":
            return subprocess.CompletedProcess(args, 0)
        if args[0] == "merge-base":
            return subprocess.CompletedProcess(args, 0)
        return subprocess.CompletedProcess(args, 0, stdout=b"one\x00two\x00")

    monkeypatch.setattr(currency, "_git", git)
    assert list(currency._changed_paths("a" * 40)) == ["one", "two"]


def test_oracle_digest_hashes_the_successful_committed_blob(monkeypatch):
    blob = b"#!/bin/sh\nexit 0\n"

    def git(args):
        if args[0] == "ls-tree":
            return subprocess.CompletedProcess(args, 0, stdout=b"100755 blob\x00oracle\x00")
        if args[0] == "cat-file":
            return subprocess.CompletedProcess(args, 0, stdout=blob)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(currency, "_git", git)
    assert currency._oracle_digest("a" * 40, ORACLE) == hashlib.sha256(blob).hexdigest()
