"""Collision validation must abort publication in the installer shell itself."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from test_install import _make_release

INSTALLER = Path(__file__).resolve().parents[2] / "install.sh"


@pytest.fixture(params=["default-sh", "bash32-as-sh"])
def installer_shell(request, tmp_path):
    shell = shutil.which("sh")
    if request.param == "bash32-as-sh":
        bash32 = os.environ.get("PREVIEW_TEST_BASH32")
        if not bash32:
            pytest.skip(
                "set PREVIEW_TEST_BASH32 to execute the real Bash 3.2.57 regression"
            )
        version = subprocess.check_output([bash32, "-c", 'printf %s "$BASH_VERSION"'])
        assert version.startswith(b"3.2.57("), version
        shell = tmp_path / "sh"
        shell.symlink_to(bash32)
    assert shell
    return str(shell)


def _assert_collision_aborts(tmp_path, shell, installer):
    release = _make_release(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home)}
    for name in tuple(env):
        if name.startswith("ACQ_INSTALL_") or name == "XDG_DATA_HOME":
            env.pop(name)
    command = [
        shell,
        str(installer),
        "--channel",
        "python",
        "--ref",
        "5.0.0-rc.1",
        "--source",
        str(release),
    ]
    first = subprocess.run(command, env=env, capture_output=True, timeout=30)
    assert first.returncode == 0, first.stderr.decode()
    root = home / ".local/share/acq-python-preview"
    launcher = root / "acq-python"
    launcher.write_bytes(b"user replacement\n")
    unknown = root / "user-project.txt"
    unknown.write_bytes(b"preserve\n")
    receipt = (root / ".acq-python-preview-receipt").read_bytes()
    result = subprocess.run(command, env=env, capture_output=True, timeout=30)
    assert launcher.read_bytes() == b"user replacement\n", (
        "collision overwrote user launcher"
    )
    assert result.returncode == 1, result.stderr.decode()
    assert b"non-identical existing preview file: acq-python" in result.stderr
    assert (root / ".acq-python-preview-receipt").read_bytes() == receipt
    assert unknown.read_bytes() == b"preserve\n"
    assert not root.with_name(root.name + ".acq-python-preview-previous").exists()
    assert (home / ".local/bin/acq-python").resolve() == launcher


def test_collision_rejection_aborts_before_publication(tmp_path, installer_shell):
    installer = Path(os.environ.get("PREVIEW_TEST_INSTALLER", INSTALLER))
    _assert_collision_aborts(tmp_path, installer_shell, installer)


def test_pipeline_guard_mutation_is_caught(tmp_path, installer_shell):
    source = INSTALLER.read_text()
    start = 'while IFS= read -r file; do\n  rel="${file#"$staging"/}"'
    end = 'done < "$tmpdir/preview-archive-files"\nfor entry'
    assert source.count(start) == 2 and source.count(end) == 1
    mutant = tmp_path / "pipeline-install.sh"
    mutant.write_text(
        source.replace(start, 'find "$staging" -type f -print | ' + start, 1).replace(
            end, "done\nfor entry", 1
        )
    )
    if "PREVIEW_TEST_BASH32" not in os.environ or Path(installer_shell).name != "sh":
        pytest.skip("pipeline failure witness requires actual Bash 3.2 as sh")
    # Modern default shells may already propagate this pipeline error. The
    # historical interpreter must kill the mutant on the actual overwrite.
    if installer_shell == shutil.which("sh"):
        pytest.skip("pipeline mutation witness is specific to Bash 3.2 as sh")
    with pytest.raises(AssertionError, match="collision overwrote user launcher"):
        _assert_collision_aborts(tmp_path, installer_shell, mutant)


def test_failed_archive_enumeration_aborts(tmp_path, installer_shell):
    release = _make_release(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    shim = tmp_path / "shim"
    shim.mkdir()
    find = shim / "find"
    find.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        '  *" -type f -print") exit 1 ;;\n'
        'esac\nexec /usr/bin/find "$@"\n'
    )
    find.chmod(0o755)
    env = {**os.environ, "HOME": str(home), "PATH": f"{shim}:{os.environ['PATH']}"}
    for name in tuple(env):
        if name.startswith("ACQ_INSTALL_") or name == "XDG_DATA_HOME":
            env.pop(name)
    result = subprocess.run(
        [
            installer_shell,
            str(INSTALLER),
            "--channel",
            "python",
            "--ref",
            "5.0.0-rc.1",
            "--source",
            str(release),
        ],
        env=env,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert b"could not enumerate preview archive files" in result.stderr
    assert not (home / ".local/share/acq-python-preview").exists()
    assert not (home / ".local/bin/acq-python").exists()
