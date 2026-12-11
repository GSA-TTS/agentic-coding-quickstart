"""The Tier-3 transcript ledger foundation (ADR-0040).

A committed JSON file of metadata and hashes about recorded live runs: never the
transcripts themselves (those are attached to a release, not committed) and never
a secret. The release gate (:mod:`qualification.gate`) reads it to decide whether
each claimed cell holds a current green transcript.

Besides ``entries`` it holds ``waivers`` (a claimed cell the maintainer has
explicitly accepted without a current transcript, each with a reason and a
mandatory expiry) and ``accepted_backend_versions`` (the backend versions under
acceptance; moving one past a transcript's ``major.minor`` expires it).

Recording checks oracle commands, host, canonical bytes and Windows/MSB scope.
The gate checks committed oracle bindings and exact historical identities.
Neither proves the run happened: CODEOWNERS review and byte-for-byte evidence
audits remain required. See ADR-0040 and ADR-0066.

It lives outside the Tier-3 surface so recording a run never expires the runs it
records.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import hostexec
from .evidence import (  # Established public re-exports.
    EvidenceBlock as EvidenceBlock, audit_evidence as audit_evidence,
    evidence_blocks as evidence_blocks, verify_evidence as verify_evidence,
)
from .matrix import CELL_ORACLE, MSB, SBX, host_mismatch, version_problem
from .ledger_schema import (
    Entry, Ledger, LedgerError, Waiver as Waiver, SCHEMA_VERSION as SCHEMA_VERSION, VERDICTS as VERDICTS,
    _cell, _parse_entry, parse_ledger,
)
from .model import TRANSCRIPT_DIR_TOKEN, canonical_transcript_bytes, publishable_argv
from .transcript_validation import validated_attempts
from .scope import validate_scope

DEFAULT_LEDGER = "docs/qualification-ledger.json"
# ASCII digits only: ``\d`` also matches other scripts' digits, which int() accepts.
_FINAL_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
# A full commit id (SHA-1 or SHA-256 object format): an abbreviation can become
# ambiguous, so a recorded revision is never one.
_REV = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# argv[0] of an oracle run may be the interpreter (``qualification.host`` runs
# ``sys.executable scripts/qualify-backend-cell``) or omitted (the shebang).
_INTERPRETER = re.compile(r"python[0-9.]*(\.exe)?|py(\.exe)?", re.IGNORECASE)

# Entries recorded before entries carried an oracle binding. Each was recorded by
# ``qualification.host`` running the committed cell oracle (the ledger PR that added
# it inlines the transcript, whose ``commands`` show that). The exemption is keyed on
# the entry's whole recorded identity, not just its transcript hash: an entry is
# exempt from the binding only if every field equals the committed legacy entry's,
# so copying a listed hash onto another cell, revision, version or date earns
# nothing. The exemption also ends at ``LEGACY_UNBOUND_UNTIL`` whatever the entry
# says; by then every listed entry is older than ``MAX_AGE_DAYS`` anyway (the newest
# was recorded 2026-11-08), so after it this table can be deleted. Every other rule
# still applies to these entries. This candidate-owned evaluator can extend the
# table for itself; CODEOWNERS review is the current control. ADR-0062 defines
# the separately reviewed future publication controls.
LEGACY_FIELDS = ('backend', 'platform', 'verdict', 'backend_version', 'os_build', 'arch', 'hypervisor', 'rev', 'artifact_sha256', 'recorded_at')
LEGACY_UNBOUND_UNTIL = datetime(2027, 2, 6, tzinfo=timezone.utc)
LEGACY_UNBOUND_ENTRIES = {
    "dd35cd66098d7a05b98a1f82d6154e62d074843c294aa913de6acb29393f8545": (
        "msb", "macos-arm64", "PASS", "0.7.7", "26.7.2", "arm64", "hvf",
        "35ae5b740c132464eab3fcb0bf0c41f19faa76d3", "233aea93cd807efbb554c60f3c5587c545c32217cc66ef34f7a72509c5a4b23d", "2026-11-07T07:04:20+00:00",
    ),
    "a2c33720b5d9e8ceba97a2e7cc9ead5a44936fc6a5cb4891bdda9a8fb389ea10": (
        "sbx", "macos-arm64", "PASS", "0.51.0", "26.7.2", "arm64", "hvf",
        "35ae5b740c132464eab3fcb0bf0c41f19faa76d3", "233aea93cd807efbb554c60f3c5587c545c32217cc66ef34f7a72509c5a4b23d", "2026-11-07T07:04:20+00:00",
    ),
    "58c53763f4a5d5d013ae469178d7d4d2338e00f70980177d2579b36b3d472798": (
        "msb", "macos-arm64", "PASS", "0.7.7", "26.7.2", "arm64", "hvf",
        "afa08afb6c3102a2011ccdf392f734d4594f8898", "ae61405886581366ed844a2e493978e238c776ccb9996ee0d27eb041da834bd5", "2026-11-07T09:02:08+00:00",
    ),
    "abb5e532790297746d3c3e99821ea285012ef82f7d096320417724ca6f61521a": (
        "sbx", "macos-arm64", "PASS", "0.51.0", "26.7.2", "arm64", "hvf",
        "afa08afb6c3102a2011ccdf392f734d4594f8898", "ae61405886581366ed844a2e493978e238c776ccb9996ee0d27eb041da834bd5", "2026-11-07T09:02:19+00:00",
    ),
    "96d901c52f466933304c0a29d299cef21775eb685192e3a396889f94208330e3": (
        "msb", "windows-x64", "PASS", "0.7.11", "10.0.26200", "x86_64", "wsl2",
        "ad4f66bd6c927deefcfb5dce6791db55899f2007", "0628ca1764b1820dca7ddd4d58a157bf860a9be8fdebc76c990b4b462f25434a", "2026-11-07T18:42:57+00:00",
    ),
    "f9f4d7445ca168af06adf4160f21b36dbd3b31259b4888b07357cec2429e9e19": (
        "sbx", "windows-x64", "PASS", "0.51.0", "10.0.26200", "x86_64", "wsl2",
        "ad4f66bd6c927deefcfb5dce6791db55899f2007", "0628ca1764b1820dca7ddd4d58a157bf860a9be8fdebc76c990b4b462f25434a", "2026-11-07T18:43:10+00:00",
    ),
    "5cb1ce0b65df8908f3f56c706dba4a778582a02472bba76fce69c71b35c82b65": (
        "msb", "macos-arm64", "PASS", "0.7.7", "26.7.2", "arm64", "hvf",
        "3940a78e9b444bf6546c4053845e188afe3bad8a", "e16105d279e6993da749c0f6d363256fc28d9c5b4fe9afa26774f5fb0022e9e6", "2026-11-07T19:10:26+00:00",
    ),
    "1128ea4105921fef743ee462776d1c776bb38ea2b8c524b2685ae5ea54953bce": (
        "sbx", "macos-arm64", "PASS", "0.51.0", "26.7.2", "arm64", "hvf",
        "3940a78e9b444bf6546c4053845e188afe3bad8a", "e16105d279e6993da749c0f6d363256fc28d9c5b4fe9afa26774f5fb0022e9e6", "2026-11-07T19:10:37+00:00",
    ),
    "97810339e97d977af1fbcd110b7dfa4122cb88e3b2e3852ae0d2899a7157444a": (
        "msb", "macos-arm64", "PASS", "0.7.7", "26.7.2", "arm64", "hvf",
        "004e0f1a362051ef86f01d2dbd38dc3e4615e259", "600f6d23b58ed167fcdeb3c70c728694c63a510b0d653ba75b4fd9a9efe4b804", "2026-11-07T20:49:51+00:00",
    ),
    "1f87d7c6c70b400921d070ac314b7574ea205a155a4ad92f86a38e83807184df": (
        "sbx", "macos-arm64", "PASS", "0.51.0", "26.7.2", "arm64", "hvf",
        "004e0f1a362051ef86f01d2dbd38dc3e4615e259", "600f6d23b58ed167fcdeb3c70c728694c63a510b0d653ba75b4fd9a9efe4b804", "2026-11-07T20:50:04+00:00",
    ),
    "58e7a64074c1cc0042172145fb9fb998e30aa8f6e4f65a87eb9958a2ea44a4f3": (
        "msb", "windows-x64", "PASS", "0.7.11", "10.0.26200", "x86_64", "wsl2",
        "548ad9540f418a62a420e3cc9938c33681ea32b6", "1a04f830c378860da02ca2af4def70809867d1989d159fc9ae224c043a7cc4cb", "2026-11-07T20:55:27+00:00",
    ),
    "8982d73f45ff18f144bb1ea92d28f87b07b095250e8a3612743f9b0ae5b399a5": (
        "sbx", "windows-x64", "PASS", "0.51.0", "10.0.26200", "x86_64", "wsl2",
        "548ad9540f418a62a420e3cc9938c33681ea32b6", "1a04f830c378860da02ca2af4def70809867d1989d159fc9ae224c043a7cc4cb", "2026-11-07T20:55:38+00:00",
    ),
    "92ff5d8887a427f882d00ab548c1a99a27865609f0f01c4ab8cc78d4eac5fc7e": (
        "msb", "windows-x64", "PASS", "0.7.11", "10.0.26200", "x86_64", "wsl2",
        "a05f74d4bdaf26c9c90f437d954c7f5eaf11619a", "8f749f74f8ad0a876fd9763c3e66f53951c33c5707af7c181f52fcaadbb2669d", "2026-11-08T16:44:09+00:00",
    ),
    "c3fe63bf7a3c9c986403b39a5c0203832236941869382b6a032bec8c165c8075": (
        "sbx", "windows-x64", "PASS", "0.51.0", "10.0.26200", "x86_64", "wsl2",
        "a05f74d4bdaf26c9c90f437d954c7f5eaf11619a", "8f749f74f8ad0a876fd9763c3e66f53951c33c5707af7c181f52fcaadbb2669d", "2026-11-08T16:44:21+00:00",
    ),
    "5e42960bf04033c47de34cad8b13c06feb7e63fca233146698babc7ff018b453": (
        "msb", "macos-arm64", "PASS", "0.7.7", "26.7.2", "arm64", "hvf",
        "cb5704454e82476f8883ee6bb49acf8f20cdf83f", "d5d31ce159e368f4f36ed843876035a1f7aaceddc0375d8f23fc816cd1a2564b", "2026-11-08T16:56:59+00:00",
    ),
    "a5305f2d9ac836fa8d5bcf5cd069cac609818c681a0d6754a572c1a297c8c7ab": (
        "sbx", "macos-arm64", "PASS", "0.51.0", "26.7.2", "arm64", "hvf",
        "cb5704454e82476f8883ee6bb49acf8f20cdf83f", "d5d31ce159e368f4f36ed843876035a1f7aaceddc0375d8f23fc816cd1a2564b", "2026-11-08T16:57:11+00:00",
    ),
}

# ``(rev, path) -> SHA-256 of the file as committed at rev``, or ``None`` if git
# cannot say. Injectable so the gate's tests need no repository.
OracleDigest = Callable[[str, str], "str | None"]

_PLATFORM_TOKENS = {
    ("Darwin", "arm64"): "macos-arm64",
    ("Darwin", "x86_64"): "macos-x86_64",
    ("Linux", "x86_64"): "linux-x86_64",
    ("Linux", "aarch64"): "linux-aarch64",
    ("Linux", "arm64"): "linux-aarch64",
    ("Windows", "x86_64"): "windows-x64",
    ("Windows", "AMD64"): "windows-x64",
}


def platform_token(os_name: str, arch: str) -> str:
    """The matrix platform token for a harness ``os``/``arch`` pair."""
    try:
        return _PLATFORM_TOKENS[(os_name, arch)]
    except KeyError:
        raise LedgerError(f"cannot derive a platform from os={os_name!r} arch={arch!r}; pass --platform") from None


def load_ledger(path: str | Path) -> Ledger:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LedgerError(f"cannot read ledger {path}: {exc}") from None
    return parse_ledger(doc)


def latest_entry(ledger: Ledger, backend: str, platform: str) -> Entry | None:
    """The most recently recorded entry for a cell (latest wins, even if it failed).

    Equal timestamps fail closed: a non-PASS entry beats a PASS at the same time.
    """
    matching = [e for e in ledger.entries if (e.backend, e.platform) == (backend, platform)]
    return max(
        matching,
        key=lambda e: (datetime.fromisoformat(e.recorded_at), e.verdict != "PASS"),
        default=None,
    )


def git_oracle_digest(rev: str, path: str, cwd=None) -> str | None:
    """SHA-256 of ``path`` as committed at ``rev`` (``None`` if git cannot say).

    The committed blob, not a working-tree file, so the digest is the same on every
    OS whatever its line-ending conversion.
    """
    if not _REV.fullmatch(rev) or path.startswith("-"):
        return None
    proc = subprocess.run([*hostexec.command("git"), "cat-file", "blob", f"{rev}:{path}"], capture_output=True, cwd=cwd)
    return hashlib.sha256(proc.stdout).hexdigest() if proc.returncode == 0 else None


def _legacy_exempt(entry: Entry, now: datetime | None) -> bool:
    """Whether an unbound ``entry`` is exactly a committed legacy entry, before the cutoff."""
    if now is None or now >= LEGACY_UNBOUND_UNTIL:
        return False
    return historical_identity(entry)


def historical_identity(entry: Entry) -> bool:
    """Exact immutable pre-binding ledger identity, never a caller-supplied date cutoff."""
    legacy = LEGACY_UNBOUND_ENTRIES.get(entry.transcript_sha256)
    return (legacy is not None and tuple(getattr(entry, f) for f in LEGACY_FIELDS) == legacy
            and entry.oracle == entry.oracle_sha256 == "" and entry.scope is None)


def scope_problem(entry: Entry, *, historical: bool = False) -> str | None:
    """New Windows/MSB PASS entries need scope; only exact committed identities are exempt."""
    try:
        validate_scope(entry.scope, applicable=(entry.backend, entry.platform) == (MSB, "windows-x64"))
    except ValueError as exc:
        return str(exc)
    if (entry.backend, entry.platform, entry.verdict) == (MSB, "windows-x64", "PASS") and entry.scope is None:
        if not historical or not historical_identity(entry):
            return "Windows/MSB PASS requires schema v2 and scope; re-run with the current harness"
    return None


def binding_problem(entry: Entry, oracle_digest: OracleDigest, now: datetime | None = None) -> str | None:
    """Why ``entry`` is not evidence from the committed oracle for its own cell, or ``None``.

    What this can check is the entry against the repository: the oracle it names is
    the committed cell oracle, its ``oracle_sha256`` is that file's hash as committed
    at its ``rev``, and its arch and hypervisor are a host of its cell. It never sees
    the transcript, so it cannot tell whether the run really executed the oracle;
    that is checked when the entry is recorded (:func:`entry_from_transcript`), and
    against a hand-written entry only by review. ``now`` (timezone-aware) enables the
    legacy exemption for entries recorded before the binding existed.
    """
    if problem := scope_problem(entry, historical=True):
        return problem
    mismatch = host_mismatch(entry.platform, entry.arch, entry.hypervisor)
    if mismatch:
        return f"recorded on another host: {mismatch}"
    if not entry.oracle:
        if _legacy_exempt(entry, now):
            return None
        return "entry has no oracle binding (oracle, oracle_sha256); re-record it with this tool"
    if entry.oracle != CELL_ORACLE:
        return f"recorded oracle {entry.oracle!r} is not the committed cell oracle {CELL_ORACLE}"
    committed = oracle_digest(entry.rev, CELL_ORACLE)
    if committed is None:
        return f"{CELL_ORACLE} is not committed at revision {entry.rev[:12]}"
    if committed != entry.oracle_sha256:
        return f"oracle_sha256 does not match {CELL_ORACLE} as committed at revision {entry.rev[:12]}"
    return None


def _oracle_run(commands: object, backend: str) -> bool:
    """Whether an attempt's argv is exactly ``[<python>] CELL_ORACLE --backend <backend>``."""
    if not isinstance(commands, list) or not all(isinstance(c, str) for c in commands):
        return False
    argv = list(commands)
    if len(argv) == 4 and _INTERPRETER.fullmatch(argv[0].replace("\\", "/").rsplit("/", 1)[-1]):
        argv = argv[1:]
    if len(argv) != 3:
        return False
    path = argv[0].replace("\\", "/")
    path = path[2:] if path.startswith("./") else path
    return path == CELL_ORACLE and argv[1:] == ["--backend", backend]


def publication_problem(doc: object, raw: bytes) -> str | None:
    """Why ``raw`` (a ``transcript.json``) cannot be published verbatim as its own evidence.

    The ledger PR shows the transcript so that anyone can recompute
    ``transcript_sha256`` from it. That holds only if the file is in the harness's
    canonical byte form (:func:`qualification.model.canonical_transcript_bytes`) and
    carries nothing that must not be published: the harness records the transcript
    directory as a token and keeps only the last component of an absolute
    command-line path, because a local path names the operator's account.
    """
    if not isinstance(doc, dict) or raw != canonical_transcript_bytes(doc):
        return (
            "transcript.json is not in the harness's canonical form (sorted keys, two-space indent, "
            "ASCII, LF line endings, one trailing newline), so a published copy could not reproduce "
            "its hash; re-run the cell with the current harness"
        )
    for number, attempt in enumerate(doc.get("attempts") or [], 1):
        if not isinstance(attempt, dict):
            continue
        env = attempt.get("environment")
        try:
            validate_scope(attempt.get("scope"), applicable=isinstance(env, dict)
                           and env.get("os") == "Windows" and env.get("backend") == MSB)
        except ValueError:
            return "transcript records an invalid scope; re-run the cell with the current harness"
        if isinstance(env, dict) and env.get("transcript_dir", "none") not in ("none", TRANSCRIPT_DIR_TOKEN):
            return f"attempt {number} records a local transcript_dir; re-run the cell with the current harness"
        commands = attempt.get("commands")
        if isinstance(commands, list) and all(isinstance(c, str) for c in commands):
            if publishable_argv(commands) != commands:
                return f"attempt {number} records a host-local path in its command; re-run the cell with the current harness"
    return None


def _transcript_binding(attempts, platform, oracle_digest):
    env = asdict(attempts[0].environment)
    derived = "linux-musl" if platform == "linux-musl" and env["os"] == "Linux" else platform_token(env["os"], env["arch"])
    if platform and platform != derived:
        raise LedgerError(f"--platform {platform} is not the transcript's host ({env['os']} {env['arch']} is {derived})")
    if not all(_oracle_run(list(a.commands), str(env["backend"])) for a in attempts):
        raise LedgerError(
            f"transcript did not run the committed cell oracle: every attempt's command must be "
            f"'{CELL_ORACLE} --backend {env['backend']}' (optionally after the Python interpreter)"
        )
    digest = (oracle_digest or git_oracle_digest)(str(env["rev"]), CELL_ORACLE)
    if digest is None:
        raise LedgerError(f"{CELL_ORACLE} is not committed at revision {str(env['rev'])[:12]} in this repository")
    return env, derived, digest


def entry_from_transcript(
    doc: dict,
    raw: bytes,
    *,
    platform: str | None = None,
    recorded_at: str | None = None,
    oracle_digest: OracleDigest | None = None,
    _historical_entry: Entry | None = None,
) -> Entry:
    """Build new evidence; private historical context is used only by verification."""
    try:
        attempts, outcome = validated_attempts(doc)
    except (ValueError, TypeError) as exc:
        raise LedgerError(str(exc)) from None
    unpublishable = publication_problem(doc, raw)
    if unpublishable:
        raise LedgerError(unpublishable)
    env, derived, digest = _transcript_binding(attempts, platform, oracle_digest)
    stamp = recorded_at or attempts[-1].recorded_at
    if not stamp:
        raise LedgerError("transcript has no recorded_at (older harness); pass --recorded-at")
    entry = {key: env[key] for key in (
        "backend", "backend_version", "os_build", "arch", "hypervisor", "rev", "artifact_sha256"
    )}
    entry.update({
        "platform": derived,
        "verdict": outcome,
        "recorded_at": stamp,
        "transcript_sha256": hashlib.sha256(raw).hexdigest(),
        "oracle": CELL_ORACLE,
        "oracle_sha256": digest,
        "scope": attempts[-1].scope,
    })
    _cell(entry, "transcript")
    parsed = _parse_entry(entry, 0)
    if _historical_entry is not None and historical_identity(_historical_entry):
        from dataclasses import replace
        candidate = replace(parsed, oracle="", oracle_sha256="")
        if candidate == _historical_entry:
            return candidate  # Verification only; append still refuses scope-less Windows PASS.
    if problem := scope_problem(parsed):
        raise LedgerError(problem)
    problem = binding_problem(parsed, lambda rev, path: digest)
    if problem:
        raise LedgerError(f"transcript: {problem}")
    return parsed


def _rewrite(target: Path, mutate) -> None:
    """Re-read the ledger document, apply ``mutate(doc)``, and write it back."""
    doc = json.loads(target.read_text(encoding="utf-8"))
    mutate(doc)
    target.write_bytes((json.dumps(doc, indent=2) + "\n").encode("utf-8"))


def append_entry(path: str | Path, entry: Entry, *, retire_waiver: bool = False) -> None:
    """Append new evidence; optionally retire its cell's waiver after a green run."""
    target = Path(path)
    if problem := scope_problem(entry):
        raise LedgerError(problem)
    if any(e.transcript_sha256 == entry.transcript_sha256 for e in load_ledger(target).entries):
        raise LedgerError("this transcript is already recorded")

    def mutate(doc: dict) -> None:
        recorded = asdict(entry)
        if entry.scope is None:
            recorded.pop("scope")
        doc.setdefault("entries", []).append(recorded)
        if retire_waiver:
            doc["waivers"] = [
                w for w in doc.get("waivers", [])
                if (w.get("backend"), w.get("platform")) != (entry.backend, entry.platform)
            ]

    _rewrite(target, mutate)


def set_accepted_version(path: str | Path, backend: str, version: str) -> None:
    """Move the backend version under acceptance (expires cells recorded at the old minor)."""
    if backend not in (MSB, SBX) or not _FINAL_VERSION.fullmatch(version):
        raise LedgerError(f"cannot accept {backend} {version!r}: need msb/sbx and a final X.Y.Z version")
    problem = version_problem(backend, version)
    if problem:
        raise LedgerError(f"cannot accept {problem}")
    _rewrite(Path(path), lambda doc: doc.setdefault("accepted_backend_versions", {}).__setitem__(backend, version))
