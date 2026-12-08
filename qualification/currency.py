"""Monthly advisory currency report for the Tier-3 evidence ledger (ADR-0062).

Unlike :mod:`qualification.gate`, this command does not make blocked cells fail a
scheduled monitoring run. It still fails on unusable input or an inability to run
the Git queries that establish currency; a successful advisory report must not
hide a broken evaluator environment.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from typing import Iterable

from . import hostexec
from .gate import CellStatus, ChangedPaths, evaluate, render
from .ledger import DEFAULT_LEDGER, Ledger, LedgerError, OracleDigest, latest_entry, load_ledger
from .matrix import MAX_AGE_DAYS

LOOKAHEAD_DAYS = 40


class CurrencyToolError(RuntimeError):
    """A Git failure that makes the advisory report incomplete."""


def _git(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run([*hostexec.command("git"), *args], capture_output=True)
    except OSError as exc:
        raise CurrencyToolError(f"cannot run git: {exc}") from exc


def _changed_paths(rev: str) -> Iterable[str] | None:
    """Gate-compatible paths, retaining unknown evidence revisions as blocked."""
    known = _git(["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"])
    if known.returncode == 1:
        return None
    if known.returncode != 0:
        raise CurrencyToolError(f"cannot read evidence revision {rev[:12]}")
    ancestor = _git(["merge-base", "--is-ancestor", rev, "HEAD"])
    if ancestor.returncode == 1:
        return None
    if ancestor.returncode != 0:
        raise CurrencyToolError(f"cannot compare evidence revision {rev[:12]} to HEAD")
    diff = _git(["-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", "-z", rev, "HEAD", "--"])
    if diff.returncode != 0:
        raise CurrencyToolError(f"cannot list changes since evidence revision {rev[:12]}")
    return [path for path in diff.stdout.decode("utf-8", "surrogateescape").split("\0") if path]


def _oracle_digest(rev: str, path: str) -> str | None:
    """Committed oracle digest, preserving absent evidence but not Git failures."""
    known = _git(["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"])
    if known.returncode == 1:
        return None
    if known.returncode != 0:
        raise CurrencyToolError(f"cannot read evidence revision {rev[:12]}")
    present = _git(["ls-tree", "-z", rev, "--", path])
    if present.returncode != 0:
        raise CurrencyToolError(f"cannot inspect {path} at evidence revision {rev[:12]}")
    if not present.stdout:
        return None
    result = _git(["cat-file", "blob", f"{rev}:{path}"])
    if result.returncode == 0:
        return hashlib.sha256(result.stdout).hexdigest()
    raise CurrencyToolError(f"cannot read {path} at evidence revision {rev[:12]}")


def _expiry_rows(ledger: Ledger, statuses: list[CellStatus], now: datetime, lookahead_days: int) -> list[str]:
    if lookahead_days < 0:
        raise ValueError("lookahead_days must not be negative")
    today, through = now.date(), (now + timedelta(days=lookahead_days)).date()
    rows: list[tuple[str, str, str, str]] = []
    for status in statuses:
        if status.status != "qualified":
            continue
        entry = latest_entry(ledger, status.backend, status.platform)
        if entry is None:
            continue
        expiry = (datetime.fromisoformat(entry.recorded_at) + timedelta(days=MAX_AGE_DAYS)).astimezone(timezone.utc)
        if today <= expiry.date() <= through:
            rows.append((expiry.isoformat(), status.backend, status.platform, "evidence"))
    for waiver in ledger.waivers:
        if today <= waiver.expires <= through:
            rows.append((waiver.expires.isoformat(), waiver.backend, waiver.platform, "waiver"))
    return [f"| {when} | {backend} | {platform} | {kind} |" for when, backend, platform, kind in sorted(rows)]


def report(
    ledger: Ledger,
    *,
    now: datetime,
    changed_paths: ChangedPaths,
    oracle_digest: OracleDigest,
    lookahead_days: int = LOOKAHEAD_DAYS,
) -> str:
    """Render current cells plus expiries due from ``now`` through the lookahead."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if lookahead_days < 0:
        raise ValueError("lookahead_days must not be negative")
    statuses = evaluate(ledger, now=now, changed_paths=changed_paths, oracle_digest=oracle_digest)
    rows = _expiry_rows(ledger, statuses, now, lookahead_days)
    expiry = [
        f"## Evidence and waiver expiry through {(now + timedelta(days=lookahead_days)).date()} (inclusive)",
        "",
        "| expires | backend | platform | record |",
        "|---|---|---|---|",
        *(rows or ["| — | — | — | none within lookahead |"]),
    ]
    return f"# Tier-3 qualification currency\n\n{render(statuses)}\n\n" + "\n".join(expiry)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qualification.currency", description=__doc__.split("\n")[0])
    parser.add_argument("--ledger", default=DEFAULT_LEDGER, help="qualification ledger path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        ledger = load_ledger(args.ledger)
        sys.stdout.write(report(ledger, now=datetime.now(timezone.utc), changed_paths=_changed_paths,
                                oracle_digest=_oracle_digest) + "\n")
        return 0
    except LedgerError as exc:
        sys.stderr.write(f"qualification.currency: {exc}\n")
        return 2
    except CurrencyToolError as exc:
        sys.stderr.write(f"qualification.currency: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
