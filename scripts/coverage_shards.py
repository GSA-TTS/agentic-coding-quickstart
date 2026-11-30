"""CI-only, fail-closed coverage artifact handoff (ADR-0055m)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from coverage import Coverage, CoverageData
from coverage.results import should_fail_under

SHARDS = tuple(f"{index}of4" for index in range(1, 5))
ROOT = Path(__file__).resolve().parents[1]


def identity(head: str, run: str, attempt: str) -> dict[str, str]:
    """Validate the checkout and same-run identity supplied by Actions."""
    if not re.fullmatch(r"[0-9a-f]{40}", head) or not all(
        re.fullmatch(r"[1-9][0-9]*", value) for value in (run, attempt)
    ):
        raise ValueError("invalid coverage run identity")
    return {"head": head, "run": run, "attempt": attempt}


def evidence(path: Path, shard: str, context: dict[str, str]) -> dict[str, str]:
    if shard not in SHARDS or path.is_symlink() or not path.is_file():
        raise ValueError("invalid coverage database or shard")
    data = CoverageData(basename=str(path))
    data.read()
    if not data.has_arcs() or not data.measured_files():
        raise ValueError("coverage database must contain measured branch data")
    return {**context, "shard": shard, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def collection(path: Path) -> dict[str, list[str]]:
    if path.is_symlink():
        raise ValueError("invalid collection evidence")
    doc = json.loads(path.read_text())
    if not isinstance(doc, dict) or set(doc) != {"full", "selected"}:
        raise ValueError("invalid collection evidence")
    for nodes in doc.values():
        if not isinstance(nodes, list) or not nodes or not all(isinstance(n, str) for n in nodes):
            raise ValueError("invalid collection nodes")
        if len(set(nodes)) != len(nodes):
            raise ValueError("duplicate collection nodes")
    if not set(doc["selected"]) <= set(doc["full"]):
        raise ValueError("selected nodes outside full collection")
    return doc


def seal(directory: Path, shard: str, head: str, run: str, attempt: str) -> None:
    """Bind a successful worker's actual branch database to its identity."""
    manifest = evidence(directory / ".coverage", shard, identity(head, run, attempt))
    manifest["collection_sha256"] = hashlib.sha256((directory / "collection.json").read_bytes()).hexdigest()
    collection(directory / "collection.json")
    with (directory / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, sort_keys=True)


def aggregate(root: Path, head: str, run: str, attempt: str, config: Path) -> float:
    """Validate exactly four artifacts, combine them, and enforce config's floor."""
    context = identity(head, run, attempt)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("invalid coverage artifacts directory")
    expected = {f"coverage-{shard}" for shard in SHARDS}
    if {path.name for path in root.iterdir()} != expected:
        raise ValueError("expected exactly four coverage artifacts")
    databases = []
    full = None
    selected: set[str] = set()
    for shard in SHARDS:
        directory = root / f"coverage-{shard}"
        if directory.is_symlink() or not directory.is_dir() or {
            path.name for path in directory.iterdir()
        } != {".coverage", "manifest.json", "collection.json"}:
            raise ValueError("invalid coverage artifact contents")
        manifest = directory / "manifest.json"
        expected_manifest = evidence(directory / ".coverage", shard, context)
        expected_manifest["collection_sha256"] = hashlib.sha256((directory / "collection.json").read_bytes()).hexdigest()
        if manifest.is_symlink() or json.loads(manifest.read_text()) != expected_manifest:
            raise ValueError("coverage artifact identity or hash mismatch")
        nodes = collection(directory / "collection.json")
        if full is None:
            full = set(nodes["full"])
        if full != set(nodes["full"]) or selected.intersection(nodes["selected"]):
            raise ValueError("shard collections differ or overlap")
        selected.update(nodes["selected"])
        databases.append(str(directory / ".coverage"))
    if selected != full:
        raise ValueError("shards do not cover the complete collection")
    if not config.is_file():
        raise ValueError("missing coverage configuration")
    coverage = Coverage(config_file=str(config), data_file=str(root / ".combined"))
    if not coverage.config.branch or coverage.config.fail_under <= 0:
        raise ValueError("coverage configuration requires branches and a positive floor")
    coverage.combine(databases, strict=True, keep=True)
    coverage.save()
    total = coverage.report()
    # Use coverage's own rounding/precision semantics, as pytest-cov does.
    if should_fail_under(total, coverage.config.fail_under, coverage.config.precision):
        raise ValueError(f"coverage {total:.2f} below floor {coverage.config.fail_under}")
    return total


def static_checks() -> None:
    """Run the same source-only static policy locally and in CI."""
    for tool, arguments in (
        ("ruff", ["check", "--no-cache", "--output-format=github", "src"]),
        ("mypy", ["--no-incremental"]),
        ("bandit", ["-c", "pyproject.toml", "-r", "src"]),
    ):
        subprocess.run([sys.executable, "-m", tool, *arguments], cwd=ROOT / "py-acq", check=True)


def worker(directory: Path, shard: str, head: str, run: str, attempt: str) -> None:
    """Execute one complete-file shard using the unchanged Linux-neutral policy."""
    from scripts.pytest_platform_selection import EXPRESSIONS

    identity(head, run, attempt)
    if shard not in SHARDS:
        raise ValueError("invalid coverage shard")
    directory.mkdir(parents=True, exist_ok=False)
    subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "pytest_cov", "-p", "scripts.pytest_shard", "py-acq/tests",
         "--acq-shard", f"{shard[0]}/4", "-q", "--tb=short", "-ra", "--show-capture=no",
         "--acq-shard-manifest", str(directory.resolve() / "collection.json"),
         "--cov", "--cov-config=py-acq/pyproject.toml", "--cov-report=term",
         "--cov-fail-under=0", "-m", EXPRESSIONS["linux-neutral"]],
        cwd=ROOT, env={**os.environ, "COVERAGE_FILE": str(directory.resolve() / ".coverage")},
        check=True,
    )
    seal(directory, shard, head, run, attempt)


def local(directory: Path, jobs: int) -> float:
    """Bounded local fan-out, with exactly the same workers and aggregation."""
    if jobs not in range(1, 5):
        raise ValueError("local coverage jobs must be 1..4")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    directory.mkdir(parents=True, exist_ok=False)
    # All workers finish; any exception prevents aggregation, never a partial pass.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(worker, directory / f"coverage-{shard}", shard, head, "1", "1")
                   for shard in SHARDS]
        for future in futures:
            future.result()
    return aggregate(directory, head, "1", "1", ROOT / "py-acq/pyproject.toml")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("static", "worker", "local", "aggregate"))
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--head")
    parser.add_argument("--run")
    parser.add_argument("--attempt")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--require-shipped-runtime", action="store_true")
    parser.add_argument("--shard", choices=SHARDS)
    args = parser.parse_args()
    if args.require_shipped_runtime and sys.version_info[:3] != (3, 14, 10):
        parser.error(f"requires shipped Python 3.14.10, got {sys.version.split()[0]}")
    print(f"Python quality runtime: {sys.version.split()[0]} (shipped: 3.14.10)", flush=True)
    if args.operation == "static":
        static_checks()
        return
    if args.directory is None:
        parser.error("coverage modes require a fresh output directory")
    if args.operation == "local":
        local(args.directory.resolve(), args.jobs)
        return
    if not all((args.head, args.run, args.attempt)):
        parser.error("worker/aggregate require --head, --run and --attempt")
    if args.operation == "worker":
        if args.shard is None:
            parser.error("worker requires --shard")
        worker(args.directory.resolve(), args.shard, args.head, args.run, args.attempt)
    else:
        aggregate(args.directory, args.head, args.run, args.attempt, ROOT / "py-acq/pyproject.toml")


if __name__ == "__main__":
    main()
