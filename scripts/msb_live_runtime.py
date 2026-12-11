"""Runtime commands and bounded observations for the trusted sibling worker."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path


def stop(process: subprocess.Popen) -> None:
    """Give the existing oracle time to clean up before killing its group."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=180)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        process.wait(timeout=10)


def bash_command(snapshot: Path, env: dict) -> list[str]:
    bash = shutil.which("bash", path=env.get("PATH", ""))
    if not bash:
        raise ValueError("host Bash unavailable")
    cache = snapshot.parent / "cache"
    cache.mkdir()
    env.update(ACQ_IMPL="bash", XDG_CACHE_HOME=str(cache))
    return [bash, str(snapshot / "scripts/verify-backends"), "--only", "msb", "--verbose"]


def wait_process(process: subprocess.Popen, timeout: float, cancel=None) -> tuple[bool, bool]:
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if cancel is not None and cancel():
                stop(process)
                return False, True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                stop(process)
                return True, False
            try:
                process.wait(timeout=min(0.2, remaining))
            except subprocess.TimeoutExpired:
                continue
    except BaseException:
        stop(process)
        raise
    return False, False


def diagnostics(records: list[dict]) -> dict:
    output = b"\n".join(r.get("retained", b"") for r in records)
    categories = {"workspace_protection": b"inside acq's own directory",
                  "validator_bootstrap_not_executable": b"this install lacks its offline bootstrap",
                  "validator_wheelhouse_missing": b"validator wheelhouse is missing",
                  "validator_dependency_mismatch": b"requires PyYAML 6.0.3 and jsonschema 4.26.0",
                  "validator_runtime_not_published": b"bootstrap did not publish a runtime",
                  "msb_socket_path_too_long": b"sandbox runtime socket path is too long",
                  "provisioning": b"provision (acq create",
                  "capture_failure": b"output capture failed"}
    summary = re.search(rb"passed: (\d+)\s+failed: (\d+)\s+skipped: (\d+)\s+warnings: (\d+)", output)
    steps = re.findall(rb"# ([a-z][a-z0-9-]{0,60})\s*$", output, re.MULTILINE)
    return {"categories": [name for name, marker in categories.items() if marker in output],
            "step_labels": [s.decode("ascii") for s in steps[:100]],
            "summary": dict(zip(("passed", "failed", "skipped", "warnings"),
                                map(int, summary.groups()), strict=True)) if summary else None}


def error_excerpt(records: list[dict]) -> dict:
    """Best-effort bounded diagnostics, not a boundary for malicious output."""
    text = b"\n".join(r.get("retained", b"") for r in records).decode("utf-8", "replace")
    text = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", text)
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    lines = text.splitlines()
    selected = set()
    for index, line in enumerate(lines):
        if re.search(r"error|fail|missing|unavailable|denied|not found|cannot", line, re.I):
            selected.update(range(max(0, index - 2), min(len(lines), index + 4)))
    redacted = 0
    output = []
    for index in sorted(selected)[:60]:
        line = lines[index]
        if re.search(r"secret|token|password|credential|api[_ -]?key|authorization|bearer", line, re.I):
            line = "[credential-bearing line redacted]"
            redacted += 1
        line = re.sub(r"(?:TIER3_MARKER_|acq-verify-usai-)[A-Za-z0-9_-]+", "[synthetic redacted]", line)
        line = re.sub(r"https?://\S+", "<url>", line)
        line = re.sub(r"(?<![\w])/(?:[^\s:'\"<>]+/?)+", "<path>", line)
        output.append(line[:400])
    excerpt = "\n".join(output)
    return {"text": excerpt[:12000], "redacted_lines": redacted,
            "truncated": len(selected) > 60 or len(excerpt) > 12000,
            "sanitization": "best-effort; trusted synthetic-credential scenarios only"}


def source_observations(records: list[dict]) -> dict | None:
    """Publish only closed fixture fields, never arbitrary candidate strings."""
    names = {"prepare", "register", "discover", "select", "create", "installed-A",
             "resume-A", "update-B", "cleanup"}
    for record in records:
        for line in record.get("retained", b"").splitlines():
            if not line.startswith(b"SOURCE_RESULT "):
                continue
            try:
                value = json.loads(line[len(b"SOURCE_RESULT "):])
                if value["outcome"] not in ("PASS", "FAIL") or len(value["steps"]) > 20:
                    return None
                for step in value["steps"]:
                    if set(step) - {"step", "status", "marker", "commit"}:
                        return None
                    if step["step"] not in names or step["status"] not in ("PASS", "FAIL"):
                        return None
                    if "marker" in step and step["marker"] not in ("A", "B"):
                        return None
                    if "commit" in step and not re.fullmatch(r"[0-9a-f]{40}", step["commit"]):
                        return None
                if set(value) != {"outcome", "steps"}:
                    return None
                required = {"discover", "installed-A", "resume-A", "update-B", "cleanup"}
                if value["outcome"] == "PASS" and (
                    {s["step"] for s in value["steps"]} != required or
                    any(s["status"] != "PASS" for s in value["steps"])):
                    return None
                return value
            except (ValueError, KeyError, TypeError):
                return None
    return None
