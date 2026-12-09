"""Advisory Tier-3 workflow contract; not live qualification (ADR-0062)."""

import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github/workflows/tier3-release-gate.yml"
MONITOR = REPO_ROOT / ".github/workflows/qualification-currency.yml"
EVALUATION = '''rc=0
PYTHONPATH="$GITHUB_WORKSPACE" python -P -m qualification.gate check > gate.md 2>&1 || rc=$?
cat gate.md
{
  echo '### Tier-3 release gate'
  echo
  cat gate.md
} >> "$GITHUB_STEP_SUMMARY"
exit "$rc"'''
CURRENCY = '''rc=0
PYTHONPATH="$GITHUB_WORKSPACE" python -P -m qualification.currency > currency.md 2>&1 || rc=$?
cat currency.md
{
  echo '### Tier-3 qualification currency'
  echo
  cat currency.md
} >> "$GITHUB_STEP_SUMMARY"
exit "$rc"'''


def _assert_contract(workflow, *, monitor=False):
    triggers = workflow.get("on", workflow.get(True))  # PyYAML's YAML 1.1 'on'
    assert triggers == ({"schedule": [{"cron": "17 6 1 * *"}]} if monitor else
                        {"workflow_call": None, "workflow_dispatch": None})
    assert workflow["permissions"] == {"contents": "read"}
    # Keep evaluations of distinct candidate commits separate and retain every
    # invocation's result for the evidence-currency monitor.
    prefix = "tier3-qualification-currency" if monitor else "tier3-release-gate"
    assert workflow["concurrency"] == {
        "group": prefix + "-${{ github.sha }}",
        "cancel-in-progress": False,
    }
    assert set(workflow["jobs"]) == {"currency" if monitor else "gate"}
    job = next(iter(workflow["jobs"].values()))
    assert job.get("permissions", workflow["permissions"]) == {"contents": "read"}
    assert "continue-on-error" not in job and "if" not in job
    assert job["timeout-minutes"] == 10
    assert "env" not in job  # no caller-event or caller-input routing
    steps = job["steps"]
    assert len(steps) == 3
    checkout, setup, evaluation = steps
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {
        "ref": "${{ github.sha }}",
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    assert setup["uses"].startswith("actions/setup-python@")
    assert setup["with"] == {"python-version": "3.12"}
    assert evaluation["name"] == ("Evaluate qualification currency" if monitor else "Evaluate the gate")
    assert set(evaluation) == {"name", "run"}  # unconditional, no failure suppression
    assert evaluation["run"].strip() == (CURRENCY if monitor else EVALUATION)
    for step in steps:
        assert "continue-on-error" not in step
        assert "if" not in step
        if "uses" in step:
            revision = step["uses"].split("@", 1)[1]
            assert len(revision) == 40 and all(c in "0123456789abcdef" for c in revision)


@pytest.mark.parametrize("monitor", [False, True])
def test_separate_workflows_run_at_the_invocation_revision(monitor):
    path = MONITOR if monitor else WORKFLOW
    _assert_contract(yaml.safe_load(path.read_text(encoding="utf-8")), monitor=monitor)


@pytest.mark.parametrize("mutation", [
    "write-permission", "persist-credentials", "continue-on-error", "exit-zero",
    "comment-only", "base-worktree", "step-continue-on-error", "old-triggers",
    "non-sha-concurrency-group", "cancel-in-progress", "event-routing",
])
@pytest.mark.parametrize("monitor", [False, True])
def test_contract_rejects_review_regressions(mutation, monitor):
    path = MONITOR if monitor else WORKFLOW
    workflow = deepcopy(yaml.safe_load(path.read_text(encoding="utf-8")))
    job = next(iter(workflow["jobs"].values()))
    evaluation = job["steps"][-1]
    if mutation == "write-permission":
        workflow["permissions"]["contents"] = "write"
    elif mutation == "persist-credentials":
        job["steps"][0]["with"]["persist-credentials"] = True
    elif mutation == "continue-on-error":
        job["continue-on-error"] = True
    elif mutation == "step-continue-on-error":
        evaluation["continue-on-error"] = True
    elif mutation == "exit-zero":
        evaluation["run"] = evaluation["run"].replace('exit "$rc"', "exit 0")
    elif mutation == "comment-only":
        evaluation["run"] = evaluation["run"].replace("PYTHONPATH=", "# PYTHONPATH=")
    elif mutation == "base-worktree":
        job["steps"].insert(2, {"run": 'git worktree add --detach "$RUNNER_TEMP/base" HEAD^'})
    elif mutation == "non-sha-concurrency-group":
        workflow["concurrency"]["group"] = "tier3-release-gate"
    elif mutation == "cancel-in-progress":
        workflow["concurrency"]["cancel-in-progress"] = True
    elif mutation == "event-routing":
        evaluation["if"] = "${{ github.event_name != 'schedule' }}"
    else:
        workflow[True] = {"pull_request": None, "push": None, "schedule": []}
    with pytest.raises(AssertionError):
        _assert_contract(workflow, monitor=monitor)


@pytest.mark.parametrize("invocation", [
    (MONITOR, "schedule", "-P -m qualification.currency"),
    (WORKFLOW, "workflow_dispatch", "-P -m qualification.gate check"),
    (WORKFLOW, "schedule", "-P -m qualification.gate check"),
    (WORKFLOW, "push", "-P -m qualification.gate check"),
])
@pytest.mark.parametrize("returncode", [0, 1, 2])
def test_selected_evaluation_propagates_real_command_exit_status(tmp_path, invocation, returncode):
    path, event, expected = invocation
    python = tmp_path / "python"
    arguments = tmp_path / "arguments"
    summary = tmp_path / "summary"
    python.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" > {arguments}\necho 'synthetic report'\nexit {returncode}\n"
    )
    python.chmod(0o755)
    job = next(iter(yaml.safe_load(path.read_text())["jobs"].values()))
    run = job["steps"][-1]["run"]
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
        cwd=tmp_path,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_WORKSPACE": str(tmp_path),
             "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_EVENT_NAME": event},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == returncode
    assert arguments.read_text().strip() == expected
    assert "synthetic report" in result.stdout
    assert "synthetic report" in summary.read_text()


def test_scheduled_reusable_caller_fails_with_real_blocked_evidence(tmp_path):
    # A reusable workflow sees the caller's schedule event, not workflow_call.
    # Execute all unconditional run steps from the actual parsed gate workflow.
    import os
    import sys

    python = tmp_path / "python"
    python.symlink_to(sys.executable)
    summary = tmp_path / "summary"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/qualification-ledger.json").write_text(json.dumps({
        "schema_version": 1,
        "accepted_backend_versions": {"msb": "0.7.7", "sbx": "0.51.0"},
    }))
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["gate"]
    assert "if" not in job
    steps = [step for step in job["steps"] if "run" in step]
    assert len(steps) == 1 and "if" not in steps[0]
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", steps[0]["run"]],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
             "GITHUB_WORKSPACE": str(REPO_ROOT), "GITHUB_STEP_SUMMARY": str(summary),
             "GITHUB_EVENT_NAME": "schedule"},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 1
    assert "0 qualified, 0 waived, 7 blocked" in result.stdout
    assert "Gate FAILS" in summary.read_text()


def test_codeowners_protects_the_gate_rules_and_the_oracles():
    owners = (REPO_ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8")
    for path in ("/qualification/", "/scripts/qualify-backend-cell", "/scripts/qualify-msb-ro-mount",
                 "/docs/qualification-ledger.json", "/.github/workflows/", "/.github/CODEOWNERS"):
        assert f"\n{path} @GSA-TTS/agentic-coding-admins" in owners, path
