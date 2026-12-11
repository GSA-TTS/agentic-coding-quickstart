"""Session-scoped coordination; authorization lives in the host process.

The mailbox and trusted-candidate execution are not host containment boundaries.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

HEARTBEAT_SECONDS = 30


def log(live, event: str, **fields) -> None:
    """Emit JSON lifecycle events, never raw candidate subprocess output."""
    print(json.dumps({"timestamp": live.stamp(), "event": event, **fields},
                     sort_keys=True), flush=True)


def log_result(live, token: str, result: dict) -> None:
    log(live, "job finished", id=token, outcome=result["outcome"],
        elapsed_seconds=result.get("elapsed_seconds"), cancelled=result.get("cancelled", False),
        cleanup=result.get("cleanup"))
    diagnostics = result.get("diagnostics", {})
    if diagnostics.get("summary"):
        log(live, "baseline summary", id=token, **diagnostics["summary"])
    for step in (result.get("source_observations") or {}).get("steps", []):
        log(live, "source observation", id=token, **step)
    if result["outcome"] != "PASS":
        log(live, "job diagnostics", id=token, categories=diagnostics.get("categories", []),
            excerpt=result.get("error_excerpt"), error=result.get("error"))


def duration(value: str) -> float:
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h)", value)
    if not match:
        raise ValueError("expiry must be a positive duration such as 30m or 2h")
    seconds = int(match[1]) * {"s": 1, "m": 60, "h": 3600}[match[2]]
    if seconds > 8 * 3600:
        raise ValueError("session expiry must not exceed eight hours")
    return seconds


def publish(live, base: Path, token: str, state: str, **fields) -> None:
    directory = base / "status"
    value = {"id": token, "state": state, "updated_at": live.stamp(), **fields}
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(json.dumps(value, indent=2, sort_keys=True).encode())
    try:
        os.replace(temporary, directory / f"{token}.json")
    finally:
        temporary.unlink(missing_ok=True)


def job_status(live, root: Path, token: str) -> dict:
    if not live.TOKEN.fullmatch(token):
        raise ValueError("invalid job identity")
    base = live.mailbox(root)
    result = base / "results" / f"{token}.json"
    if result.exists():
        value = json.loads(live.regular(result))
        return {"id": token, "state": "cancelled" if value.get("cancelled") else "finished",
                "result": value}
    request = base / "requests" / f"{token}.json"
    live.validate(request)
    status = base / "status" / request.name
    if status.exists():
        return json.loads(live.regular(status))
    return {"id": token, "state": "queued", "note": "not yet accepted by a worker"}


def cancel_job(live, root: Path, token: str) -> dict:
    value = job_status(live, root, token)
    if value["state"] in ("finished", "cancelled", "excluded"):
        return value
    base = live.mailbox(root)
    path = base / "cancellations" / f"{token}.json"
    if not path.exists():
        live.write_json(path, {"id": token})
    return {"id": token, "state": "cancellation-requested"}


def cancelled(live, base: Path, token: str) -> bool:
    path = base / "cancellations" / f"{token}.json"
    if not path.exists():
        return False
    if json.loads(live.regular(path)) != {"id": token}:
        raise ValueError("invalid cancellation request")
    return True


def run_job(live, base: Path, path: Path, deadline: float) -> None:
    request = live.validate(path)
    token = request["id"]
    publish(live, base, token, "running", source_sha256=request["source_sha256"])
    started = time.monotonic()
    heartbeat = started + HEARTBEAT_SECONDS
    log(live, "job accepted", id=token, scenario=request["scenario"],
        source_sha256=request["source_sha256"])
    stop_requested = threading.Event()
    outcome = []
    errors = []

    def run():
        try:
            outcome.append(live.work(base, path, timeout=min(1800, max(0, deadline - time.monotonic())),
                                     cancel=lambda: stop_requested.is_set() or
                                     time.monotonic() >= deadline or cancelled(live, base, token)))
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=run)
    thread.start()
    try:
        while thread.is_alive():
            thread.join(timeout=0.2)
            now = time.monotonic()
            if thread.is_alive() and now >= heartbeat:
                log(live, "worker monitoring", id=token, elapsed_seconds=round(now - started, 1),
                    note="worker alive; backend progress not independently observed")
                heartbeat = now + HEARTBEAT_SECONDS
    except BaseException:
        log(live, "shutdown requested", id=token, note="waiting for active-job cleanup")
        stop_requested.set()
        thread.join()
        if outcome:
            publish(live, base, token, "cancelled", outcome=outcome[0]["outcome"],
                    source_sha256=request["source_sha256"])
            log_result(live, token, outcome[0])
        raise
    if errors:
        log(live, "job aborted", id=token, note="worker error; inspect cleanup before retrying")
        raise errors[0]
    result = outcome[0]
    publish(live, base, token, "cancelled" if result.get("cancelled") else "finished",
            outcome=result["outcome"], source_sha256=request["source_sha256"])
    log_result(live, token, result)


def session(live, root: Path, seconds: float, scenarios: set[str]) -> None:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("workspace must be an existing real directory")
    if not 0 < seconds <= 8 * 3600 or not scenarios or not scenarios.issubset(live.SCENARIOS):
        raise ValueError("invalid session authorization")
    base = live.mailbox(root.resolve())
    lock = base / "worker.lock"
    if lock.is_symlink():
        raise ValueError("worker lock symlinks are not accepted")
    with lock.open("a") as stream:
        live.fcntl.flock(stream, live.fcntl.LOCK_EX | live.fcntl.LOCK_NB)
        excluded = {path.name for path in (base / "requests").glob("*.json")}
        for name in excluded:
            if live.TOKEN.fullmatch(Path(name).stem) and not (base / "results" / name).exists():
                publish(live, base, Path(name).stem, "excluded", reason="predates this session")
        deadline = time.monotonic() + seconds
        log(live, "session ready", expires_in_seconds=seconds, scenarios=sorted(scenarios),
            note="new requests only; trusted candidates only")
        while time.monotonic() < deadline:
            for path in sorted((base / "requests").glob("*.json")):
                if path.name in excluded or (base / "results" / path.name).exists():
                    continue
                request = live.validate(path)
                if request["scenario"] not in scenarios:
                    excluded.add(path.name)
                    publish(live, base, request["id"], "excluded", reason="scenario not authorized")
                    log(live, "job excluded", id=request["id"], reason="scenario not authorized")
                    continue
                if time.monotonic() >= deadline:
                    break
                run_job(live, base, path, deadline)
            time.sleep(min(0.2, max(0, deadline - time.monotonic())))
        log(live, "session expired", note="worker stopped")
