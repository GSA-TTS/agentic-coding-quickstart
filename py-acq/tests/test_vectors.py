"""Tier-1 contract vectors: run every vector in the corpus as a subprocess.

Each vector is one pytest case. Platform/backend scoping follows ADR-0061:
a vector whose declared platform is not the current one, or whose declared
backend is not available in this slice, is skipped rather than run.
"""

from __future__ import annotations

import pytest

import vector_engine as engine
from conftest import VECTORS_DIR

VECTORS = [(vid, p) for vid, p in engine.discover_vectors(VECTORS_DIR) if not vid.startswith("negative/")]


@pytest.mark.parametrize("vec_id,path", VECTORS, ids=[v[0] for v in VECTORS])
def test_vector(vec_id, path, tmp_path, acq_cmd, python_exe, monkeypatch):
    # Admission is an explicit per-vector declaration, never inherited from the
    # runner environment. Unknown capability/isolation fields still fail closed.
    monkeypatch.delenv("ACQ_VECTOR_ADMISSION_FIXTURE", raising=False)
    vector = engine.load_vector(path)

    platform = vector.get("platform", "any")
    if platform not in ("any", "all", engine.current_platform()):
        pytest.skip(f"platform {platform!r} != {engine.current_platform()!r}")

    engine.run_vector(
        vector,
        acq_cmd=acq_cmd,
        python_exe=python_exe,
        corpus_root=VECTORS_DIR,
        workdir=tmp_path,
    )


def test_production_refusal_vectors_never_request_synthetic_admission():
    for name in ("attach-json", "attach-missing", "shell-json", "shell-exit-code",
                 "lifecycle-run", "run-stopped-interactive-refusal"):
        vector = engine.load_vector(VECTORS_DIR / "cli" / f"{name}.json")
        assert "ACQ_VECTOR_ADMISSION_FIXTURE" not in vector["invoke"].get("env", {})
        assert vector["expect"]["exit"] == 1
