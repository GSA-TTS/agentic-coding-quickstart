"""Advisory Tier-3 workflow contract; not live qualification (ADR-0062)."""

import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github/workflows/tier3-release-gate.yml"
EVALUATION = '''rc=0
PYTHONPATH="$GITHUB_WORKSPACE" python -P -m qualification.gate check > gate.md 2>&1 || rc=$?
cat gate.md
{
  echo '### Tier-3 release gate'
  echo
  cat gate.md
} >> "$GITHUB_STEP_SUMMARY"
exit "$rc"'''


def _assert_contract(workflow):
    triggers = workflow.get("on", workflow.get(True))  # PyYAML's YAML 1.1 'on'
    assert triggers == {
        "workflow_call": None, "workflow_dispatch": None,
        "schedule": [{"cron": "17 6 1 * *"}],
    }
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"gate"}
    job = workflow["jobs"]["gate"]
    assert job.get("permissions", workflow["permissions"]) == {"contents": "read"}
    assert "continue-on-error" not in job and "if" not in job
    assert job["timeout-minutes"] == 10
    steps = job["steps"]
    assert len(steps) == 3  # one candidate checkout; no base-worktree or hidden execution
    checkout, setup, evaluation = steps
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {
        "ref": "${{ github.sha }}", "fetch-depth": 0, "persist-credentials": False,
    }
    assert setup["uses"].startswith("actions/setup-python@")
    assert evaluation["name"] == "Evaluate the gate"
    assert set(evaluation) == {"name", "run"}  # no condition or failure suppression
    assert evaluation["run"].strip() == EVALUATION
    for step in steps:
        assert "continue-on-error" not in step and "if" not in step
        if "uses" in step:
            revision = step["uses"].split("@", 1)[1]
            assert len(revision) == 40 and all(c in "0123456789abcdef" for c in revision)


def test_release_gate_runs_on_demand_or_monthly_at_the_invocation_revision():
    _assert_contract(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))


@pytest.mark.parametrize("mutation", [
    "write-permission", "persist-credentials", "continue-on-error", "exit-zero",
    "comment-only", "base-worktree", "step-continue-on-error", "old-triggers", "weekly",
])
def test_contract_rejects_review_regressions(mutation):
    workflow = deepcopy(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))
    job = workflow["jobs"]["gate"]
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
    elif mutation == "weekly":
        workflow[True]["schedule"] = [{"cron": "17 6 * * 1"}]
    else:
        workflow[True] = {"pull_request": None, "push": None, "schedule": []}
    with pytest.raises(AssertionError):
        _assert_contract(workflow)


@pytest.mark.parametrize("returncode", [0, 1, 2])
def test_evaluation_propagates_real_command_exit_status(tmp_path, returncode):
    # Exercise the actual parsed shell step with a local evaluator stub, not a backend.
    python = tmp_path / "python"
    python.write_text(f"#!/bin/sh\necho 'synthetic gate report'\nexit {returncode}\n")
    python.chmod(0o755)
    summary = tmp_path / "summary"
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    run = workflow["jobs"]["gate"]["steps"][-1]["run"]
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run], cwd=tmp_path,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_WORKSPACE": str(tmp_path),
             "GITHUB_STEP_SUMMARY": str(summary)}, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == returncode
    assert "synthetic gate report" in result.stdout
    assert "synthetic gate report" in summary.read_text()


def test_codeowners_protects_the_gate_rules_and_the_oracles():
    owners = (REPO_ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8")
    for path in ("/qualification/", "/scripts/qualify-backend-cell", "/scripts/qualify-msb-ro-mount",
                 "/docs/qualification-ledger.json", "/.github/workflows/", "/.github/CODEOWNERS"):
        assert f"\n{path} @GSA-TTS/agentic-coding-admins" in owners, path
