"""Public CI aggregation seam, with real serial/combined branch evidence."""

from __future__ import annotations

import copy
import itertools
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def test_missing_artifact_fails_closed(tmp_path):
    from scripts.coverage_shards import aggregate

    with pytest.raises(ValueError, match="artifacts"):
        aggregate(tmp_path, "a" * 40, "123", "1", tmp_path / "config")


@pytest.mark.parametrize("head,run,attempt", [("bad", "123", "1"), ("a" * 40, "0", "1"),
                                              ("a" * 40, "123", "01")])
def test_invalid_identity_is_rejected_before_artifacts(tmp_path, head, run, attempt):
    from scripts.coverage_shards import aggregate

    with pytest.raises(ValueError, match="identity"):
        aggregate(tmp_path, head, run, attempt, tmp_path / "config")


def command(root, *args):
    result = subprocess.run(
        [sys.executable, *args], cwd=root, capture_output=True, text=True, timeout=60,
        env={**{key: value for key, value in os.environ.items()
                if not key.startswith(("COV_CORE_", "COVERAGE_"))},
             "PYTHONPATH": str(ROOT), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_fixture_children_do_not_contaminate_parent_coverage(tmp_path, monkeypatch):
    monkeypatch.setenv("COV_CORE_DATAFILE", str(tmp_path / "parent-coverage"))
    monkeypatch.setenv("COVERAGE_FILE", str(tmp_path / "parent-coverage"))
    command(tmp_path, "-c", "import os; assert not any(k.startswith(('COV_CORE_', 'COVERAGE_')) for k in os.environ)")
    assert not (tmp_path / "parent-coverage").exists()


@pytest.fixture(scope="module")
def measured_suite(tmp_path_factory):
    from scripts.coverage_shards import seal

    root = tmp_path_factory.mktemp("measured-branches")
    (root / "subject.py").write_text(
        "def choose(value):\n    if value > 0:\n        return 1\n    return -1\n"
        "\ndef uncovered(value):\n    if value:\n        return 3\n    return 4\n"
    )
    config = root / "coverage.toml"
    config.write_text('[tool.coverage.run]\nbranch = true\nsource = ["subject"]\n'
                      '[tool.coverage.report]\nfail_under = 50\n')
    for i, value in enumerate((-1, 1, -2, 2), 1):
        (root / f"test_{i}.py").write_text(
            f"from subject import choose\ndef test_branch():\n    assert choose({value}) == {1 if value > 0 else -1}\n"
        )
    command(root, "-m", "pytest", "-p", "pytest_cov", "-q", "--cov=subject",
            f"--cov-config={config}", "--cov-report=term", "--cov-fail-under=0")
    command(root, "-m", "coverage", "json", f"--rcfile={config}", "-o", "serial.json")
    artifacts = root / "artifacts"
    artifacts.mkdir()
    for i in range(1, 5):
        directory = artifacts / f"coverage-{i}of4"
        directory.mkdir()
        # pytest-cov writes its normal database in this fixture's cwd; move the
        # completed result into the same handoff layout used by the real worker.
        command(root, "-m", "pytest", "-q", "-p", "pytest_cov", "--cov=subject",
                f"--cov-config={config}", "--cov-report=term", "--cov-fail-under=0",
                "-p", "scripts.pytest_shard", "--acq-shard", f"{i}/4",
                "--acq-shard-manifest", str(directory / "collection.json"))
        shutil.move(root / ".coverage", directory / ".coverage")
        seal(directory, f"{i}of4", "a" * 40, "123", "1")
    return root, artifacts, config


def test_combined_branch_evidence_equals_actual_serial_run(measured_suite):
    from scripts.coverage_shards import aggregate

    root, artifacts, config = measured_suite
    aggregate(artifacts, "a" * 40, "123", "1", config)
    command(root, "-m", "coverage", "json", f"--rcfile={config}",
            f"--data-file={artifacts / '.combined'}", "-o", "combined.json")
    serial = json.loads((root / "serial.json").read_text())
    combined = json.loads((root / "combined.json").read_text())
    assert serial["files"] == combined["files"]
    assert serial["totals"] == combined["totals"]
    assert serial["totals"]["num_branches"] == 4
    assert serial["totals"]["missing_branches"] == 2
    # The aggregate's output is not part of the worker artifact namespace.
    (artifacts / ".combined").unlink()


def test_real_worker_cli_handoff_and_aggregate_without_pythonpath(tmp_path):
    checkout = tmp_path / "checkout"
    scripts = checkout / "scripts"
    scripts.mkdir(parents=True)
    for name in ("coverage_shards.py", "pytest_shard.py", "pytest_platform_selection.py"):
        shutil.copyfile(ROOT / "scripts" / name, scripts / name)
    package = checkout / "py-acq/src/acq_py"
    package.mkdir(parents=True)
    package.joinpath("__init__.py").write_text(
        "def choose(value):\n    if value:\n        return 1\n    return 0\n")
    tests = checkout / "py-acq/tests"
    tests.mkdir()
    for i in range(1, 5):
        tests.joinpath(f"test_{i}.py").write_text(
            f"from acq_py import choose\ndef test_choose():\n    assert choose({i % 2}) == {i % 2}\n")
    checkout.joinpath("py-acq/pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["src"]\n'
        '[tool.coverage.run]\nbranch = true\nsource = ["acq_py"]\n'
        '[tool.coverage.report]\nfail_under = 100\n')
    artifacts = checkout / "artifacts"
    artifacts.mkdir()
    for i in range(1, 5):
        directory = artifacts / f"coverage-{i}of4"
        command(checkout, str(scripts / "coverage_shards.py"), "worker", str(directory),
                "--shard", f"{i}of4", "--head", "a" * 40, "--run", "123", "--attempt", "1")
        assert {p.name for p in directory.iterdir()} == {".coverage", "manifest.json", "collection.json"}
    # No package on PYTHONPATH and a different cwd: source paths come from the
    # workers' databases, not a workflow-only environment variable.
    command(tmp_path, str(scripts / "coverage_shards.py"), "aggregate", str(artifacts),
            "--head", "a" * 40, "--run", "123", "--attempt", "1")
    assert (artifacts / ".combined").is_file()


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "invalid", "head", "hash", "shard", "run", "attempt", "extra", "symlink", "line-only", "overlap", "incomplete", "drift"])
def test_incomplete_or_wrong_artifacts_fail_closed(measured_suite, tmp_path, mutation):
    from coverage import CoverageData
    from coverage.exceptions import DataError
    from scripts.coverage_shards import aggregate

    _, artifacts, config = measured_suite
    root = tmp_path / "artifacts"
    shutil.copytree(artifacts, root)
    first = root / "coverage-1of4"
    manifest = first / "manifest.json"
    if mutation == "missing":
        shutil.rmtree(first)
    elif mutation == "duplicate":
        shutil.copytree(first, root / "coverage-1of4-copy")
    elif mutation in ("head", "hash", "shard", "run", "attempt"):
        doc = json.loads(manifest.read_text())
        field = "sha256" if mutation == "hash" else mutation
        doc[field] = "wrong"
        manifest.write_text(json.dumps(doc))
    elif mutation == "invalid":
        (first / ".coverage").write_text("not a coverage database")
    elif mutation == "extra":
        (first / "extra").write_text("unexpected")
    elif mutation == "symlink":
        manifest.unlink()
        manifest.symlink_to(root / "coverage-2of4" / "manifest.json")
    elif mutation == "line-only":
        (first / ".coverage").unlink()
        data = CoverageData(basename=str(first / ".coverage"))
        data.add_lines({"subject.py": {1}})
        data.write()
    elif mutation in ("overlap", "incomplete", "drift"):
        from scripts.coverage_shards import seal
        path = first / "collection.json"
        nodes = json.loads(path.read_text())
        if mutation == "overlap":
            nodes["selected"] = json.loads((root / "coverage-2of4/collection.json").read_text())["selected"]
        elif mutation == "incomplete":
            nodes["selected"] = [nodes["full"][-1]]
        else:
            nodes["full"].append("test_new.py::test_new")
        path.write_text(json.dumps(nodes))
        manifest.unlink()
        seal(first, "1of4", "a" * 40, "123", "1")
    with pytest.raises((ValueError, DataError)):
        aggregate(root, "a" * 40, "123", "1", config)
    assert not (root / ".combined").exists()


def test_combined_coverage_below_floor_is_failure(measured_suite, tmp_path):
    from scripts.coverage_shards import aggregate

    _, artifacts, config = measured_suite
    root = tmp_path / "artifacts"
    shutil.copytree(artifacts, root)
    floor = tmp_path / "floor.toml"
    floor.write_text(config.read_text().replace("fail_under = 50", "fail_under = 100"))
    with pytest.raises(ValueError, match="below floor"):
        aggregate(root, "a" * 40, "123", "1", floor)


@pytest.mark.parametrize("policy", ['[tool.coverage.run]\nbranch = false\n[tool.coverage.report]\nfail_under = 75\n',
                                   '[tool.coverage.run]\nbranch = true\n'])
def test_missing_branch_or_floor_policy_fails_closed(measured_suite, tmp_path, policy):
    from scripts.coverage_shards import aggregate

    _, artifacts, _ = measured_suite
    config = tmp_path / "policy.toml"
    config.write_text(policy)
    with pytest.raises(ValueError, match="configuration requires"):
        aggregate(artifacts, "a" * 40, "123", "1", config)


def workflow():
    return yaml.safe_load((ROOT / ".github/workflows/python-quality.yml").read_text())


def assert_gate(doc):
    gate = doc["jobs"]["quality"]
    assert gate["name"] == "ruff, mypy, bandit and coverage"
    assert gate["needs"] == ["static", "coverage-shards"]
    assert gate["if"] == "${{ always() }}"
    step = gate["steps"][0]
    assert step["env"] == {"STATIC_RESULT": "${{ needs.static.result }}",
                           "SHARDS_RESULT": "${{ needs.coverage-shards.result }}"}
    shell = shutil.which("sh")
    assert shell is not None
    bash = shutil.which("bash", path=str(Path(shell).parent))
    assert bash is not None
    for static, shards in itertools.product(("success", "failure", "cancelled", "skipped", ""), repeat=2):
        result = subprocess.run([bash, "-c", step["run"]], capture_output=True, timeout=10,
                                env={"PATH": os.defpath, "STATIC_RESULT": static, "SHARDS_RESULT": shards})
        assert (result.returncode == 0) == (static == shards == "success")


def test_workflow_gate_and_evidence_custody():
    doc = workflow()
    assert_gate(doc)
    jobs = doc["jobs"]
    worker = jobs["coverage-shards"]
    assert worker["strategy"] == {"fail-fast": False, "matrix": {"shard": [1, 2, 3, 4]}}
    assert not any("continue-on-error" in step or "if" in step for step in worker["steps"])
    upload = worker["steps"][-1]
    assert upload["with"]["include-hidden-files"] is True
    assert upload["with"]["if-no-files-found"] == "error"
    run = worker["steps"][-2]["run"]
    assert "set -euo pipefail" in run
    assert "python -m scripts.coverage_shards worker" in run
    assert '--shard "${SHARD}of4"' in run
    assert "--require-shipped-runtime" in run
    assert '$(git rev-parse HEAD)' in run
    assert "--run" in run and "--attempt" in run
    for job in jobs.values():
        for step in job["steps"]:
            if "uses" in step:
                assert len(step["uses"].split("@")[1]) == 40
            if step.get("name") == "Install pinned quality tools":
                assert "--require-hashes --no-deps --only-binary :all:" in step["run"]
            if "scripts.coverage_shards" in step.get("run", ""):
                assert "--require-shipped-runtime" in step["run"]
    download = next(step for step in jobs["quality"]["steps"] if "download-artifact@" in step.get("uses", ""))
    assert download["with"]["pattern"] == "coverage-*"
    assert not download["with"].get("merge-multiple", False)
    assert doc["env"]["ACQ_BUILD_RUNTIME_VERSION"] == "3.14.10"


def test_gate_mutations_cannot_ignore_failure():
    for variable in ("STATIC_RESULT", "SHARDS_RESULT"):
        doc = copy.deepcopy(workflow())
        step = doc["jobs"]["quality"]["steps"][0]
        step["run"] = step["run"].replace(f'test "${variable}" = success', "true")
        with pytest.raises(AssertionError):
            assert_gate(doc)


def test_worker_uses_shared_selection_and_seals_only_success(tmp_path, monkeypatch):
    from scripts.coverage_shards import worker
    from scripts.pytest_platform_selection import EXPRESSIONS

    observed = []
    def fail(args, **kwargs):
        observed.append((args, kwargs))
        raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        worker(tmp_path / "coverage-1of4", "1of4", "a" * 40, "123", "1")
    args, kwargs = observed[0]
    assert args[args.index("-m", 3) + 1] == EXPRESSIONS["linux-neutral"]
    assert args[args.index("--acq-shard") + 1] == "1/4"
    assert "--cov-config=py-acq/pyproject.toml" in args
    assert "--cov-fail-under=0" in args
    assert kwargs["check"] is True
    assert not (tmp_path / "coverage-1of4/manifest.json").exists()


@pytest.mark.parametrize("jobs", [0, 5, -1])
def test_local_invalid_parallelism_fails_before_workers(tmp_path, jobs):
    from scripts.coverage_shards import local

    with pytest.raises(ValueError, match="jobs"):
        local(tmp_path / "artifacts", jobs)
    assert not (tmp_path / "artifacts").exists()


def test_local_worker_failure_never_combines(tmp_path, monkeypatch):
    import scripts.coverage_shards as runner

    observed = []
    def failing_worker(directory, shard, *context):
        observed.append(shard)
        if shard == "2of4":
            raise subprocess.CalledProcessError(1, "pytest")
    def forbidden_combine(*args):
        pytest.fail("failed workers must never aggregate")
    monkeypatch.setattr(runner, "worker", failing_worker)
    monkeypatch.setattr(runner, "aggregate", forbidden_combine)
    with pytest.raises(subprocess.CalledProcessError):
        runner.local(tmp_path / "artifacts", 2)
    assert set(observed) == set(runner.SHARDS)


def test_shipped_runtime_guard_fails_honestly_when_unavailable():
    result = subprocess.run(
        [sys.executable, "-m", "scripts.coverage_shards", "static", "--require-shipped-runtime"],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    if sys.version_info[:3] != (3, 14, 10):
        assert result.returncode == 2
        assert "requires shipped Python 3.14.10" in result.stderr


@pytest.mark.parametrize("arguments", [["worker"], ["aggregate"],
                                       ["worker", "tmp/unused-coverage", "--head", "a" * 40]])
def test_cli_missing_identity_fails_before_execution(arguments):
    result = subprocess.run([sys.executable, "-m", "scripts.coverage_shards", *arguments],
                            cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    assert "error:" in result.stderr
