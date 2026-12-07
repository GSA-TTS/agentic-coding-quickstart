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
CURRENCY = '''rc=0
PYTHONPATH="$GITHUB_WORKSPACE" python -P -m qualification.currency > currency.md 2>&1 || rc=$?
cat currency.md
{
  echo '### Tier-3 qualification currency'
  echo
  cat currency.md
} >> "$GITHUB_STEP_SUMMARY"
exit "$rc"'''


def _assert_contract(workflow):
    triggers = workflow.get("on", workflow.get(True))  # PyYAML's YAML 1.1 'on'
    assert triggers == {
        "workflow_call": None,
        "workflow_dispatch": None,
        "schedule": [{"cron": "17 6 1 * *"}],
    }
    assert workflow["permissions"] == {"contents": "read"}
    # Keep evaluations of distinct candidate commits separate and retain every
    # invocation's result for the evidence-currency monitor.
    assert workflow["concurrency"] == {
        "group": "tier3-release-gate-${{ github.sha }}",
        "cancel-in-progress": False,
    }
    assert set(workflow["jobs"]) == {"gate"}
    job = workflow["jobs"]["gate"]
    assert job.get("permissions", workflow["permissions"]) == {"contents": "read"}
    assert "continue-on-error" not in job and "if" not in job
    assert job["timeout-minutes"] == 10
    assert job.get("env") == {"GITHUB_EVENT_NAME": "${{ github.event_name }}"}
    steps = job["steps"]
    assert len(steps) == 4  # one candidate checkout; mutually exclusive report or strict gate
    checkout, setup, currency, evaluation = steps
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {
        "ref": "${{ github.sha }}",
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    assert setup["uses"].startswith("actions/setup-python@")
    assert currency["name"] == "Evaluate qualification currency"
    assert currency["if"] == "${{ env.GITHUB_EVENT_NAME == 'schedule' }}"
    assert set(currency) == {"name", "if", "run"}  # no failure suppression
    assert currency["run"].strip() == CURRENCY
    assert evaluation["name"] == "Evaluate the gate"
    assert evaluation["if"] == "${{ env.GITHUB_EVENT_NAME != 'schedule' }}"
    assert set(evaluation) == {"name", "if", "run"}  # no failure suppression
    assert evaluation["run"].strip() == EVALUATION
    for step in steps:
        assert "continue-on-error" not in step
        if "if" in step:
            assert step in (currency, evaluation)
        if "uses" in step:
            revision = step["uses"].split("@", 1)[1]
            assert len(revision) == 40 and all(c in "0123456789abcdef" for c in revision)


def test_release_gate_runs_on_demand_or_monthly_at_the_invocation_revision():
    _assert_contract(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))


@pytest.mark.parametrize("mutation", [
    "write-permission", "persist-credentials", "continue-on-error", "exit-zero",
    "comment-only", "base-worktree", "step-continue-on-error", "old-triggers", "weekly",
    "non-sha-concurrency-group", "cancel-in-progress", "no-event-name", "currency-comment-only",
    "currency-failure-suppression", "currency-exit-zero", "both-steps-run",
])
def test_contract_rejects_review_regressions(mutation):
    workflow = deepcopy(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))
    job = workflow["jobs"]["gate"]
    currency, evaluation = job["steps"][-2:]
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
    elif mutation == "non-sha-concurrency-group":
        workflow["concurrency"]["group"] = "tier3-release-gate"
    elif mutation == "cancel-in-progress":
        workflow["concurrency"]["cancel-in-progress"] = True
    elif mutation == "no-event-name":
        del job["env"]
    elif mutation == "currency-comment-only":
        currency["run"] = currency["run"].replace("PYTHONPATH=", "# PYTHONPATH=")
    elif mutation == "currency-failure-suppression":
        currency["continue-on-error"] = True
    elif mutation == "currency-exit-zero":
        currency["run"] = currency["run"].replace('exit "$rc"', "exit 0")
    elif mutation == "both-steps-run":
        currency["if"] = "${{ env.GITHUB_EVENT_NAME != 'schedule' }}"
    else:
        workflow[True] = {"pull_request": None, "push": None, "schedule": []}
    with pytest.raises(AssertionError):
        _assert_contract(workflow)


@pytest.mark.parametrize("event, expected", [
    ("schedule", "-P -m qualification.currency"),
    ("workflow_dispatch", "-P -m qualification.gate check"),
    ("workflow_call", "-P -m qualification.gate check"),
])
@pytest.mark.parametrize("returncode", [0, 1, 2])
def test_selected_evaluation_propagates_real_command_exit_status(tmp_path, event, expected, returncode):
    python = tmp_path / "python"
    arguments = tmp_path / "arguments"
    summary = tmp_path / "summary"
    python.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" > {arguments}\necho 'synthetic report'\nexit {returncode}\n"
    )
    python.chmod(0o755)
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["gate"]["steps"]
    run = steps[-2]["run"] if event == "schedule" else steps[-1]["run"]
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


def test_codeowners_protects_the_gate_rules_and_the_oracles():
    owners = (REPO_ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8")
    for path in ("/qualification/", "/scripts/qualify-backend-cell", "/scripts/qualify-msb-ro-mount",
                 "/docs/qualification-ledger.json", "/.github/workflows/", "/.github/CODEOWNERS"):
        assert f"\n{path} @GSA-TTS/agentic-coding-admins" in owners, path
