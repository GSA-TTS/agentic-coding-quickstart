"""Publishable transcript blocks preserving byte-for-byte ledger evidence."""

import hashlib
import json

from .ledger import publication_problem


def transcript_evidence(recorded) -> list[str]:
    """Inline only canonical publishable bytes, which reproduce transcript_sha256."""
    blocks = []
    for r in recorded:
        if r.transcript is None:
            continue
        try:
            raw = r.transcript.read_bytes()
            doc = json.loads(raw)
        except (OSError, ValueError) as exc:
            # Never exception text: OSError carries the operator's local path.
            reason = (exc.strerror if isinstance(exc, OSError) else None) or type(exc).__name__
            blocks += [f"<!-- {r.backend}: transcript unreadable ({reason}) -->", ""]
            continue
        problem = publication_problem(doc, raw)
        if problem:
            blocks += [f"<!-- {r.backend}: transcript not inlined: {problem} -->", ""]
            continue
        digest = hashlib.sha256(raw).hexdigest()
        blocks += [
            f"<details><summary><code>transcript.json</code> — {r.backend} "
            f"(sha256 <code>{digest}</code>)</summary>",
            "", "```json", raw.decode("ascii").removesuffix("\n"), "```", "",
            "</details>", "",
        ]
    return blocks
