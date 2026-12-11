"""Controlled Git source lifecycle against a real MSB guest (ADR-0079).

Only the fixture remote's transport is redirected to local Git objects. Backend,
fetch verification, registration, snapshot persistence and guest execution are real.
This does not test remote authentication or the interactive picker UI.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "github.com/acq-live-fixture/kits"
SELECTION = f"source/{REPO}/tool"
MARKER = "/home/agent/acq-live-source-marker"


class ScenarioError(Exception):
    """A measured step did not satisfy its contract."""


def run(command: list[str], env: dict, cwd: Path, timeout: int = 120,
        data: str | None = None) -> subprocess.CompletedProcess:
    # Backend daemons can inherit descriptors. Files let us wait for the command
    # itself rather than for every descendant to close a capture pipe.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as inp:
        if data is not None:
            inp.write(data.encode())
        inp.seek(0)
        process = subprocess.Popen(command, env=env, cwd=cwd, stdin=inp,
                                   stdout=out, stderr=err, start_new_session=True)
        try:
            process.wait(timeout=timeout)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=10)
            except ProcessLookupError:
                pass
            out.seek(0); err.seek(0)
            print(out.read(1048576).decode("utf-8", "replace"), file=sys.stderr)
            print(err.read(1048576).decode("utf-8", "replace"), file=sys.stderr)
            print("scenario: command interrupted or timed out", file=sys.stderr)
            raise
        out.seek(0); err.seek(0)
        stdout, stderr = out.read(1048577), err.read(1048577)
        if max(len(stdout), len(stderr)) > 1048576:
            raise ScenarioError("command output exceeds diagnostic limit")
        result = subprocess.CompletedProcess(command, process.returncode,
                    stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace"))
    if result.returncode:
        # The outer worker publishes only a bounded sanitized excerpt.
        print(result.stdout, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        raise ScenarioError(f"command exit {result.returncode}")
    return result


def git_fixture(base: Path, env: dict) -> tuple[Path, dict]:
    git = shutil.which("git", path=env["PATH"])
    if not git:
        raise ScenarioError("Git unavailable")
    repo = base / "fixture"
    repo.mkdir()
    run([git, "init", "-q", str(repo)], env, base)
    run([git, "checkout", "-qb", "feature/team"], env, repo)
    transport = base / "transport"
    transport.mkdir()
    wrapper = transport / "git"
    wrapper.write_text('''#!/usr/bin/env bash
args=("$@")
while [ "$#" -gt 0 ]; do
  case "$1" in
    -c) shift 2 ;;
    -C) cd "$2" || exit 1; shift 2 ;;
    *) break ;;
  esac
done
if [ "$*" = 'remote add origin https://github.com/acq-live-fixture/kits.git' ]; then
  exec "$LIVE_REAL_GIT" remote add origin "$LIVE_SOURCE_FIXTURE"
fi
remote=$("$LIVE_REAL_GIT" config --get remote.origin.url)
if [ "${1:-}" = fetch ] && [ "$remote" = "$LIVE_SOURCE_FIXTURE" ]; then
  GIT_ALLOW_PROTOCOL=file exec "$LIVE_REAL_GIT" "${args[@]}"
fi
exec "$LIVE_REAL_GIT" "${args[@]}"
''')
    wrapper.chmod(0o755)
    env = dict(env, LIVE_REAL_GIT=git, LIVE_SOURCE_FIXTURE=str(repo),
               PATH=str(transport) + os.pathsep + env["PATH"])
    return repo, env


def advance(repo: Path, env: dict, marker: str) -> str:
    kit = repo / "tool"
    kit.mkdir(exist_ok=True)
    (kit / "spec.yaml").write_text(
        'schemaVersion: "hybrid/v1"\nkind: mixin\nname: tool\n'
        'files:\n  - path: ' + MARKER + '\n    source: revision\n    mode: "0644"\n'
    )
    (kit / "revision").write_text(marker + "\n")
    git = env["LIVE_REAL_GIT"]
    run([git, "add", "."], env, repo)
    run([git, "-c", "user.name=fixture", "-c", "user.email=fixture@example.test",
         "-c", "commit.gpgsign=false", "commit", "-qm", marker], env, repo)
    return run([git, "rev-parse", "HEAD"], env, repo).stdout.strip()


def source_call(bash: str, env: dict, expression: str, *args: str) -> str:
    command = [bash, "-c", 'ACQ_SOURCE_ONLY=1 ACQ_SCRIPT_DIR="$1" . "$1/acq"; '
               'shift; ' + expression, "fixture", str(ROOT), *args]
    return run(command, env, ROOT).stdout.strip()


def verify_record(bash: str, env: dict, name: str, commit: str) -> None:
    text = source_call(bash, env, 'cat "$(_acq_cli_kits_file msb "$1")"', name)
    expected = f"source={SELECTION}|~feature/team|.|{commit}"
    if expected not in text.splitlines():
        raise ScenarioError("recorded source commit differs from expected")


def lifecycle(base: Path, env: dict, observations: list[dict]) -> None:
    bash = shutil.which("bash", path=env["PATH"])
    if not bash:
        raise ScenarioError("Bash unavailable")
    repo, env = git_fixture(base, env)
    acq = [bash, str(ROOT / "acq"), "--backend", "msb"]
    name = "source-" + secrets.token_hex(4)
    workspace = base / "workspace"
    workspace.mkdir()
    current = "prepare"
    try:
        a = advance(repo, env, "A")
        current = "register"
        run([*acq, "kit", "source", "add", REPO, "--allow-unpinned",
             "--ref", "feature/team", "--dir", "."], env, ROOT)
        current = "discover"
        catalog = run([*acq, "kit", "list"], env, ROOT).stdout
        if SELECTION not in catalog:
            raise ScenarioError("fixture kit not discovered")
        observations.append({"step": current, "status": "PASS"})
        current = "select"
        # Persist the same qualified selection used by the picker, without
        # claiming that this unattended scenario exercises terminal interaction.
        source_call(bash, env, '_acq_config_write_field extra_kits "$1"', SELECTION)
        run([*acq, "secret", "set", "-g", "usai"], env, ROOT,
            data="acq-live-synthetic-usai\n")
        current = "create"
        run([*acq, "create", "shell", "--name", name, str(workspace)], env, ROOT, timeout=600)
        verify_record(bash, env, name, a)
        current = "installed-A"
        probe(acq, env, name, "A")
        observations.append({"step": current, "status": "PASS", "marker": "A", "commit": a})
        b = advance(repo, env, "B")
        current = "resume-A"
        run([*acq, "stop", name], env, ROOT)
        run([*acq, "start", name], env, ROOT, timeout=300)
        probe(acq, env, name, "A")
        verify_record(bash, env, name, a)
        observations.append({"step": current, "status": "PASS", "marker": "A", "commit": a})
        current = "update-B"
        run([*acq, "kit", "update", name, "--yes"], env, ROOT, timeout=600)
        probe(acq, env, name, "B")
        verify_record(bash, env, name, b)
        observations.append({"step": current, "status": "PASS", "marker": "B", "commit": b})
    except (ScenarioError, subprocess.TimeoutExpired, OSError):
        observations.append({"step": current, "status": "FAIL"})
        raise
    finally:
        cleanup(acq, env, name, observations)


def cleanup(acq: list[str], env: dict, name: str, observations: list[dict]) -> None:
    succeeded = False
    try:
        run([*acq, "rm", name], env, ROOT, timeout=120)
        succeeded = True
    finally:
        observations.append({"step": "cleanup", "status": "PASS" if succeeded else "FAIL"})


def probe(acq: list[str], env: dict, name: str, marker: str) -> None:
    actual = run([*acq, "exec", name, "--", "cat", MARKER], env, ROOT).stdout.strip()
    if actual != marker:
        raise ScenarioError(f"guest marker differs from {marker}")


def interrupted(signum, frame) -> None:
    raise ScenarioError("interrupted")


def main() -> int:
    base = ROOT.parent
    env = dict(os.environ)
    for key in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        env[key] = str(base / key.lower())
    env.update(ACQ_IMPL="bash", ACQ_NO_PROMPT="1", ACQ_SECRET_NO_LIVE_REFEED="1",
               ACQ_SECRET_FORCE_FILE="1", ACQ_STATE_DIR=str(base / "state"),
               ACQ_PROVENANCE_DIR=str(base / "provenance"), ACQ_SECRET_STORE_DIR=str(base / "secrets"))
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    # The existing prepared runtime is read-only tooling, not a credential store.
    env["ACQ_PROVIDER_INPUT_DATA_DIR"] = str(Path.home() / ".local/share/acq/provider-input-validator")
    observations: list[dict] = []
    signal.signal(signal.SIGTERM, interrupted)
    try:
        lifecycle(base, env, observations)
        outcome = "PASS"
    except (ScenarioError, subprocess.TimeoutExpired, OSError):
        outcome = "FAIL"
    print("SOURCE_RESULT " + json.dumps({"outcome": outcome, "steps": observations}, sort_keys=True))
    return 0 if outcome == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
