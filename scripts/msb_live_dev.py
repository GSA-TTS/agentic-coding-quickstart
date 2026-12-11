"""Session and one-job MSB live-development mailbox (ADR-0079).

Run with an interpreter; this is not an executable entry point. Candidate code
runs on the host: validated requests are not a host security boundary.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from msb_live_runtime import bash_command, diagnostics, error_excerpt, source_observations, wait_process

ROOT = Path(__file__).resolve().parent.parent
ORACLES = ("scripts/qualify-backend-cell", "scripts/qualify-msb-ro-mount")
SOURCE = "py-acq/src/acq_py"
BASH_SCRIPTS = ("acq", "scripts/verify-backends", "scripts/setup-provider-input-validator",
                *(f"scripts/provider-input-validator-requirements{suffix}.txt"
                  for suffix in ("", "-linux", "-macos", "-windows")))
SCENARIOS = ("qualify-msb", "bash-msb", "source-msb")
MAX_BYTES = 32 * 1024 * 1024
MAX_FILES = 2000
MAX_OUTPUT = 1024 * 1024
TOKEN = re.compile(r"[0-9a-f]{32}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")


def stamp() -> str:
    return datetime.now(UTC).isoformat()


def regular(path: Path) -> bytes:
    """Reject symlink traversal and non-files before reading bounded content."""
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("symlinks are not accepted")
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("expected a bounded regular file")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("file exceeds size limit")
    return data


def inventory(root: Path, scenario: str = "qualify-msb") -> dict[str, bytes]:
    if scenario not in SCENARIOS:
        raise ValueError("unsupported scenario")
    paths = list((root / (SOURCE if scenario == "qualify-msb" else "acq.backends")).rglob("*"))
    files = list(ORACLES if scenario == "qualify-msb" else BASH_SCRIPTS)
    if scenario == "source-msb":
        files.append("scripts/msb_live_source.py")
    for path in paths:
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        if path.is_symlink():
            raise ValueError("source symlinks are not accepted")
        if not path.is_dir():
            files.append(path.relative_to(root).as_posix())
    data = {name: regular(root / name) for name in sorted(files)}
    if len(data) > MAX_FILES or sum(map(len, data.values())) > MAX_BYTES:
        raise ValueError("snapshot exceeds limits")
    return data


def manifest(data: dict[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(value).hexdigest() for name, value in data.items()}


def identity(files: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def write_json(path: Path, value: dict) -> None:
    """Publish only complete JSON, without overwriting another job's file."""
    payload = json.dumps(value, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(payload.encode())
    try:
        os.link(temporary, path)
    finally:
        temporary.unlink()


def mailbox(root: Path) -> Path:
    base = root / "tmp/live-dev"
    for name in ("requests", "results", "snapshots", "status", "cancellations"):
        directory = base / name
        if any(p.is_symlink() for p in (directory, *directory.parents)):
            raise ValueError("mailbox symlinks are not accepted")
        directory.mkdir(parents=True, exist_ok=True)
    return base


def submit(root: Path, scenario: str = "qualify-msb") -> str:
    base = mailbox(root)
    data = inventory(root, scenario)
    if data != inventory(root, scenario):
        raise ValueError("source changed during snapshot; submit after edits settle")
    token = uuid.uuid4().hex
    destination = base / "snapshots" / token
    destination.mkdir()
    for name, contents in data.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    files = manifest(data)
    request = {"schema": 1, "id": token, "scenario": scenario,
               "submitted_at": stamp(), "files": files, "source_sha256": identity(files)}
    write_json(base / "requests" / f"{token}.json", request)
    return token


def validate(path: Path) -> dict:
    request = json.loads(regular(path))
    fields = {"schema", "id", "scenario", "submitted_at", "files", "source_sha256"}
    if not isinstance(request, dict) or set(request) != fields:
        raise ValueError("invalid request fields")
    token = request["id"]
    if not isinstance(token, str) or not TOKEN.fullmatch(token) or path.stem != token:
        raise ValueError("invalid request identity")
    if type(request["schema"]) is not int or request["schema"] != 1:
        raise ValueError("unsupported schema")
    if request["scenario"] not in SCENARIOS:
        raise ValueError("unsupported scenario")
    if not isinstance(request["submitted_at"], str):
        raise ValueError("invalid timestamp")
    datetime.fromisoformat(request["submitted_at"])
    files = request["files"]
    if not isinstance(files, dict) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError("invalid manifest")
    for name, digest in files.items():
        if not isinstance(name, str):
            raise ValueError("invalid source path")
        parts = Path(name).parts
        allowed = (name in ORACLES or name.startswith(SOURCE + "/")) if request["scenario"] == "qualify-msb" else (
            name in BASH_SCRIPTS or name.startswith("acq.backends/") or
            (request["scenario"] == "source-msb" and name == "scripts/msb_live_source.py"))
        if not allowed or ".." in parts or "\\" in name or Path(name).is_absolute():
            raise ValueError("invalid source path")
        if Path(name).as_posix() != name or not isinstance(digest, str) or not SHA.fullmatch(digest):
            raise ValueError("invalid manifest entry")
    required = ORACLES if request["scenario"] == "qualify-msb" else BASH_SCRIPTS
    if request["scenario"] == "source-msb":
        required = (*required, "scripts/msb_live_source.py")
    if not set(required).issubset(files) or request["source_sha256"] != identity(files):
        raise ValueError("incomplete or inconsistent manifest")
    return request


def copy_snapshot(base: Path, request: dict, destination: Path) -> None:
    total = 0
    for name, digest in request["files"].items():
        data = regular(base / "snapshots" / request["id"] / name)
        total += len(data)
        if total > MAX_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("snapshot exceeds limits or differs from request")
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if manifest(inventory(destination, request["scenario"])) != request["files"]:
        raise ValueError("private snapshot verification failed")
    if request["scenario"] != "qualify-msb":
        (destination / "acq").chmod(0o755)
        (destination / "scripts/setup-provider-input-validator").chmod(0o755)


def environment() -> dict[str, str]:
    """Do not forward tokens, SSH agents, Python settings or acq overrides."""
    names = ("HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                 if p and Path(p).is_absolute())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def drain(stream, record: dict) -> None:
    digest = hashlib.sha256()
    kept = bytearray()
    count = 0
    try:
        while chunk := stream.read(8192):
            count += len(chunk)
            digest.update(chunk)
            kept.extend(chunk[:max(0, MAX_OUTPUT - len(kept))])
    finally:
        stream.close()
    record.update(sha256=digest.hexdigest(), bytes=count, retained=bytes(kept))


def execute(snapshot: Path, timeout: float = 1800, scenario: str = "qualify-msb", cancel=None) -> dict:
    if scenario != "qualify-msb":
        parent = "/tmp/opencode" if Path("/tmp/opencode").is_dir() else "/tmp"
        with tempfile.TemporaryDirectory(prefix="am-", dir=parent) as temporary:
            home = Path(temporary).resolve()
            if len(os.fsencode(home)) > 40:
                raise ValueError("private MSB_HOME exceeds socket path budget")
            if cancel is None:
                return execute_process(snapshot, timeout, scenario, home)
            return execute_process(snapshot, timeout, scenario, home, cancel=cancel)
    return execute_process(snapshot, timeout, scenario, cancel=cancel)


def execute_process(snapshot: Path, timeout: float, scenario: str, msb_home: Path | None = None,
                    cancel=None) -> dict:
    env = environment()
    if msb_home is not None:
        env["MSB_HOME"] = str(msb_home)
    env["ACQ_QUALIFY_DEADLINE"] = str(time.time() + max(1, timeout - 120))
    command = [sys.executable, "-P", "-s", str(snapshot / ORACLES[0]), "--backend", "msb"]
    if scenario == "bash-msb":
        command = bash_command(snapshot, env)
    elif scenario == "source-msb":
        command = [sys.executable, "-P", "-s", str(snapshot / "scripts/msb_live_source.py")]
    process = subprocess.Popen(command, cwd=snapshot, env=env, start_new_session=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    records: list[dict] = [{}, {}]
    threads = [threading.Thread(target=drain, args=(stream, record), daemon=True)
               for stream, record in zip((process.stdout, process.stderr), records, strict=True)]
    for thread in threads:
        thread.start()
    timed_out, cancelled = wait_process(process, timeout, cancel)
    for thread in threads:
        thread.join(timeout=10)
    complete = all(not thread.is_alive() for thread in threads)
    passed = complete and any(b"qualify-backend-cell: PASS backend=msb" in
                             r.get("retained", b"").splitlines() for r in records)
    observations = diagnostics(records)
    if scenario == "bash-msb":
        counts = observations["summary"]
        passed = complete and counts is not None and counts["passed"] > 0 and counts["failed"] == 0
    source_result = None
    if scenario == "source-msb":
        source_result = source_observations(records)
        passed = complete and source_result is not None and source_result["outcome"] == "PASS"
    bounded = complete and all(r["bytes"] <= MAX_OUTPUT for r in records)
    outcome = {0: "PASS", 1: "FAIL", 2: "BLOCKED"}.get(process.returncode, "BLOCKED")
    if cancelled or timed_out or not bounded or (outcome == "PASS" and not passed):
        outcome = "BLOCKED"
    return {"outcome": outcome, "exit_status": process.returncode, "timed_out": timed_out,
            "cancelled": cancelled,
            "oracle_pass_observed": passed, "output_complete_and_bounded": bounded,
            "output": [{k: v for k, v in r.items() if k != "retained"} for r in records],
            "diagnostics": observations,
            "source_observations": source_result,
            "error_excerpt": error_excerpt(records) if outcome != "PASS" else None,
            "cleanup": "oracle teardown attempted; resource absence not independently checked"}


def work(base: Path, path: Path, timeout: float = 1800, cancel=None) -> dict:
    started = time.monotonic()
    request = validate(path)
    result = {"id": request["id"], "scenario": request["scenario"], "started_at": stamp(),
              "source_sha256": request["source_sha256"], "python_version": sys.version.split()[0],
              "ai_assisted": True, "evidence_kind": "development-only"}
    phase = "snapshot verification"
    try:
        parent = "/tmp/opencode" if Path("/tmp/opencode").is_dir() else "/tmp"
        if request["scenario"] != "qualify-msb":
            parent = str(Path.home() / ".cache/acq-live-dev")
            Path(parent).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="job-", dir=parent) as temporary:
            snapshot = Path(temporary).resolve() / "source"
            snapshot.mkdir()
            copy_snapshot(base, request, snapshot)
            phase = "MSB prerequisite"
            msb = shutil.which("msb", path=environment().get("PATH", ""))
            if not msb:
                raise ValueError("host MSB prerequisite unavailable")
            probe = subprocess.run([msb, "--version"], env=environment(),
                                   capture_output=True, timeout=10, check=False)
            version = re.fullmatch(rb"msb (\d+\.\d+\.\d+)\s*", probe.stdout)
            if probe.returncode or not version:
                raise ValueError("host MSB version unavailable")
            result["msb_version"] = version[1].decode("ascii")
            phase = "oracle execution"
            if cancel is not None and cancel():
                result.update(outcome="BLOCKED", cancelled=True, error="cancelled before execution")
            else:
                result.update(execute(snapshot, timeout=timeout, scenario=request["scenario"], cancel=cancel))
    except (OSError, ValueError, subprocess.SubprocessError):
        result.update(outcome="BLOCKED", error=f"{phase} failed")
    result.update(finished_at=stamp(), elapsed_seconds=round(time.monotonic() - started, 3))
    write_json(base / "results" / f"{request['id']}.json", result)
    return result


def worker(root: Path, wait: float) -> dict:
    base = mailbox(root)
    lock = base / "worker.lock"
    if lock.is_symlink():
        raise ValueError("worker lock symlinks are not accepted")
    with lock.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deadline = time.monotonic() + wait
        while True:
            for path in sorted((base / "requests").glob("*.json")):
                if not TOKEN.fullmatch(path.stem):
                    raise ValueError("invalid request filename")
                if not (base / "results" / path.name).exists():
                    return work(base, path)
            if time.monotonic() >= deadline:
                raise ValueError("no pending request before wait deadline")
            time.sleep(0.5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("submit").add_argument("--scenario", choices=SCENARIOS, default="qualify-msb")
    run = commands.add_parser("worker")
    run.add_argument("--once", required=True, action="store_true")
    run.add_argument("--wait", type=int, default=300, choices=range(1, 3601), metavar="SECONDS")
    status = commands.add_parser("result")
    status.add_argument("id")
    for name in ("status", "cancel"):
        commands.add_parser(name).add_argument("id")
    serve = commands.add_parser("serve")
    serve.add_argument("--workspace", type=Path, required=True)
    serve.add_argument("--expires-in", required=True)
    serve.add_argument("--scenario", action="append", choices=SCENARIOS, required=True)
    args = parser.parse_args()
    try:
        if args.command == "submit":
            print(submit(ROOT, args.scenario))
            return 0
        if args.command in ("serve", "status", "cancel"):
            from msb_live_session import session, job_status, cancel_job, duration
            if args.command == "serve":
                signal.signal(signal.SIGTERM, interrupted)
                session(sys.modules[__name__], args.workspace, duration(args.expires_in), set(args.scenario))
            else:
                action = job_status if args.command == "status" else cancel_job
                print(json.dumps(action(sys.modules[__name__], ROOT, args.id), indent=2, sort_keys=True))
            return 0
        if args.command == "worker":
            signal.signal(signal.SIGTERM, interrupted)
            result = worker(ROOT, args.wait)
        else:
            if not TOKEN.fullmatch(args.id):
                raise ValueError("invalid result identity")
            result = json.loads(regular(mailbox(ROOT) / "results" / f"{args.id}.json"))
        print(json.dumps(result, indent=2, sort_keys=True))
        return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[result["outcome"]]
    except (OSError, ValueError, KeyError):
        print("msb-live-dev: BLOCKED: invalid mailbox, request, or prerequisite", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("msb-live-dev: BLOCKED: interrupted; inspect host cleanup", file=sys.stderr)
        return 2


def interrupted(signum, frame) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    raise SystemExit(main())
