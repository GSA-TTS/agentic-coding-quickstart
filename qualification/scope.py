"""Fixed Windows/MSB control scope (ADR-0066); never retain oracle text."""

SCOPE_LINE = b"QUALIFY-SCOPE skipped=ro_host_config,ro_effect basis=canary"


def windows_msb(environment) -> bool:
    return environment.os == "Windows" and environment.backend == "msb"


def fixed_scope() -> dict:
    return {"skipped": ["ro_host_config", "ro_effect"], "basis": "canary"}


def validate_scope(value, *, applicable: bool) -> None:
    """Only the fixed statement is publishable, on its own cell; null means absent."""
    if value is not None and (not applicable or value != fixed_scope()):
        raise ValueError("scope must be the fixed Windows/MSB skipped-control statement")


def extract_scope(stderr: bytes) -> tuple[dict | None, str | None]:
    """Exact ASCII line, optionally CRLF; malformed/duplicate markers fail closed.

    No decoding or input text enters the result, even for huge or hostile lines.
    Other output is ignored. A marker anywhere in a line reserves that line for
    this protocol, so control-character prefixes cannot disguise a malformed one.
    """
    found = False
    for line in stderr.split(b"\n"):
        if b"QUALIFY-SCOPE" not in line:
            continue
        if found:
            return None, "duplicate Windows/MSB scope line"
        if line.removesuffix(b"\r") != SCOPE_LINE:
            return None, "malformed Windows/MSB scope line"
        found = True
    return (fixed_scope(), None) if found else (None, "missing Windows/MSB scope line")


def pr_scope_lines(recorded) -> list[str]:
    """Render only validated, fixed scope, visibly outside collapsed transcripts."""
    import json
    from .ledger import publication_problem
    from .transcript_validation import validated_attempts

    lines = []
    for result in recorded:
        if result.transcript is None:
            continue
        try:
            raw = result.transcript.read_bytes()
            doc = json.loads(raw)
            attempts, _ = validated_attempts(doc)
        except (OSError, ValueError, TypeError):
            lines += [f"<!-- {result.backend}: scope unavailable; inspect transcript diagnostic below -->", ""]
            continue
        if publication_problem(doc, raw):
            continue
        if any(attempt.scope is not None for attempt in attempts):
            lines += ["**Windows/MSB scope:** skipped `ro_host_config`, `ro_effect`; "
                      "read-only enforcement basis: standalone canary (not acq's cell mount).", ""]
    return lines
