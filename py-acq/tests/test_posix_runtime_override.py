"""Direct POSIX launcher/dispatcher tests for explicit runtime selection."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BASH = os.environ.get("POSIX_TEST_BASH", shutil.which("bash") or "bash")
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX launchers")


def _runtime(path: Path, label: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '#!/bin/sh\nprintf "%s\\n" ' + shlex.quote(label) + ' "$@" >> "$RUNTIME_LOG"\n'
        '[ "$1" = "-I" ] && exit 0\nprintf "%s\\n" "selected:' + label + '"\nexit 23\n'
    )
    path.chmod(0o755)


@pytest.fixture(params=["launcher", "dispatcher-launcher", "dispatcher-fallback"])
def launch(tmp_path, request, managed):
    root = tmp_path / "install"
    root.mkdir()
    seam = request.param
    if seam != "dispatcher-fallback":
        shutil.copy2(REPO_ROOT / "acq-python", root / "acq-python")
    if seam != "launcher":
        shutil.copy2(REPO_ROOT / "acq", root / "acq")
        shutil.copytree(REPO_ROOT / "acq.backends", root / "acq.backends")
    path_bin = tmp_path / "path-bin"
    _runtime(path_bin / "python3", "path")
    _runtime(path_bin / "python", "path-python")
    log = tmp_path / "runtime.log"
    if managed:
        _runtime(root / "py-acq" / "runtime" / managed, "managed")
    env = dict(os.environ)
    env.pop("ACQ_IMPL", None)
    env.pop("ACQ_RUNTIME", None)
    env.update(PATH=f"{path_bin}:/usr/bin:/bin", RUNTIME_LOG=str(log))
    argv = [str(root / "acq-python")] if seam == "launcher" else [BASH, str(root / "acq")]
    if seam != "launcher":
        env["ACQ_IMPL"] = "python"

    def run(override, *args):
        if override is not None:
            env["ACQ_RUNTIME"] = override
        return subprocess.run(
            [*argv, *(args or ("version",))], cwd=tmp_path, env=env,
            capture_output=True, text=True, timeout=30,
        )

    return run, root, log


@pytest.fixture(params=[None, "bin/python3", "python.exe"])
def managed(request):
    return request.param


@pytest.mark.parametrize("invalid", ["missing", "directory", "nonexecutable", "relative", "dot-relative"])
def test_invalid_explicit_runtime_never_falls_back(launch, invalid):
    run, root, log = launch
    override = root / "explicit-python"
    message = "ACQ_RUNTIME does not name an existing file"
    if invalid == "directory":
        override.mkdir()
    elif invalid == "nonexecutable":
        _runtime(override, "explicit")
        override.chmod(0o644)
        message = "ACQ_RUNTIME is not executable"
    elif invalid in ("relative", "dot-relative"):
        _runtime(root.parent / "explicit-python", "relative")
        override = "explicit-python" if invalid == "relative" else "./explicit-python"
        message = "ACQ_RUNTIME must be an absolute path"
    proc = run(str(override))
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert message in proc.stderr
    if invalid not in ("relative", "dot-relative"):
        assert "unset ACQ_RUNTIME" in proc.stderr
    assert not log.exists(), "an invalid override invoked an interpreter"


def test_valid_absolute_override_wins_and_forwards_arguments(launch):
    run, root, log = launch
    override = root / "explicit python"
    _runtime(override, "explicit")
    proc = run(str(override), "argument with spaces", "", "--json")
    assert proc.returncode == 23, proc.stderr
    assert proc.stdout == "selected:explicit\n"
    lines = log.read_text().splitlines()
    assert lines == [
        "explicit", "-I", "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)",
        "explicit", "-P", "-m", "acq_py", "argument with spaces", "", "--json",
    ]


def test_preview_isolated_version_probe_disables_bytecode(launch):
    run, root, log = launch
    (root / '.acq-python-preview-receipt').write_text('channel=python\n')
    override = root / 'explicit python'
    _runtime(override, 'explicit')
    proc = run(str(override), 'version', '--json')
    assert proc.returncode == 23, proc.stderr
    assert log.read_text().splitlines() == [
        'explicit', '-I', '-B', '-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)',
        'explicit', '-P', '-m', 'acq_py', 'version', '--json',
    ]


@pytest.mark.parametrize("suffix", [r"\033[31m", r"\n", r"\c", "\x1b[31m", "\n", "\r"])
@pytest.mark.parametrize("invalid", ["missing", "nonexecutable"])
def test_invalid_override_diagnostics_do_not_emit_control_bytes(launch, suffix, invalid):
    run, root, log = launch
    override = root / ("explicit-python" + suffix)
    if invalid == "nonexecutable":
        _runtime(override, "explicit")
        override.chmod(0o644)
    proc = run(str(override))
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert not log.exists(), "an invalid override invoked an interpreter"
    assert "unset ACQ_RUNTIME to use runtime discovery" in proc.stderr
    assert len(proc.stderr.splitlines()) == 2
    assert all(ord(char) >= 32 or char == "\n" for char in proc.stderr)
    if suffix.startswith("\\"):
        assert suffix in proc.stderr, "a printable backslash escape was interpreted"


@pytest.mark.parametrize("override", [None, ""])
def test_unset_or_empty_override_preserves_discovery(launch, managed, override):
    run, _, log = launch
    proc = run(override)
    label = "managed" if managed else "path"
    assert proc.returncode == 23, proc.stderr
    assert proc.stdout == f"selected:{label}\n"
    assert log.read_text().splitlines().count(label) == 2
