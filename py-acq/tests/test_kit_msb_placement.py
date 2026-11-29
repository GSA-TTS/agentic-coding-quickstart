"""Execute guest placement checks locally; no native backend qualification."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import replace

import pytest

from acq_py import kit_msb, kitspec, msb, security

SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="guest placement checks require a POSIX sh")


def test_place_script_accepts_empty_regular_file(tmp_path):
    dest = tmp_path / "empty file"
    dest.touch()
    result = subprocess.run(
        [SH, "-c", kit_msb._PLACE_SCRIPT, "sh", str(dest), "", "", "0"],
        capture_output=True, timeout=5,
    )
    assert result.returncode == 0


@pytest.mark.parametrize("kind", ["missing", "truncated", "oversized", "directory", "symlink", "fifo"])
def test_place_script_rejects_invalid_copy(tmp_path, kind):
    dest = tmp_path / "copy"
    if kind == "truncated":
        dest.write_bytes(b"x")
    elif kind == "oversized":
        dest.write_bytes(b"xxx")
    elif kind == "directory":
        dest.mkdir()
    elif kind == "symlink":
        target = tmp_path / "target"
        target.write_bytes(b"xx")
        dest.symlink_to(target)
    elif kind == "fifo":
        os.mkfifo(dest)
    result = subprocess.run(
        [SH, "-c", kit_msb._PLACE_SCRIPT, "sh", str(dest), "", "", "2"],
        capture_output=True, timeout=5,
    )
    assert result.returncode == 3


def _local_guest(monkeypatch, source, dest, content, copy_results):
    """Substitute transport only; execute the actual placement script on isolated files."""
    copies = []
    commands = []
    events = []

    def copy(src, dst):
        assert src == str(source) and dst == f"box:{dest}"
        outcome = copy_results[len(copies)]
        copies.append(outcome)
        dest.parent.mkdir(exist_ok=True)
        if outcome == "complete":
            shutil.copyfile(src, dest)
        elif outcome == "truncated":
            dest.write_bytes(content[:-1])
        elif outcome == "directory":
            dest.mkdir(exist_ok=True)
        return 0  # A backend success code alone must not qualify placement.

    def execute(name, flags, argv):
        assert name == "box"
        if argv[:3] == ["sh", "-c", kit_msb._PLACE_SCRIPT]:
            assert flags == ["-u", "0"]
            result = subprocess.run([SH, *argv[1:]], capture_output=True, timeout=5)
            events.append(("placement", result.returncode))
            return result.returncode == 0
        if argv == ["start-after-placement"]:
            commands.append(argv)
            events.append(("startup", 0))
            assert kit_msb.session_env("box") == ["PLACEMENT_READY=yes"]
            assert dest.read_bytes() == content
        return True

    monkeypatch.setattr(msb, "copy", copy)
    monkeypatch.setattr(msb, "kit_exec", execute)
    return copies, commands, events


@pytest.mark.parametrize("content,copy_results", [
    (b"", ["complete"]),
    (b"\x00\xff\n", ["complete"]),
    (b"", ["missing", "complete"]),
    (b"abc", ["truncated", "complete"]),
    (b"", ["missing", "missing"]),
    (b"abc", ["truncated", "truncated"]),
    (b"", ["directory", "directory"]),
])
def test_apply_kit_checks_actual_copy_before_env_and_startup(monkeypatch, tmp_path, content, copy_results):
    root = tmp_path / "kit"
    root.mkdir()
    source = root / "source"
    source.write_bytes(content)
    dest = tmp_path / "guest" / "placed file"
    # Construct the parsed contract directly: these tests do not depend on YAML parsing.
    spec = replace(kitspec.parse_spec(b"", kit_dir=root),
                   files=(kitspec.FileEntry(str(dest), "0644", "", "source", False),),
                   env=(kitspec.EnvVar("PLACEMENT_READY", "yes"),),
                   commands=(kitspec.Command("startup", "", False, ("start-after-placement",)),))
    kit = kit_msb.Kit("placement", "extra", spec)
    monkeypatch.setenv("ACQ_STATE_DIR", str(tmp_path / "state"))
    copies, commands, events = _local_guest(monkeypatch, source, dest, content, copy_results)
    gate = kit_msb.RoGate("box", False)
    if copy_results[-1] == "complete":
        assert kit_msb.apply_kit("box", kit, ["PLACEMENT_READY=yes"], gate, force=False)
        assert commands == [["start-after-placement"]]
        assert events[-2:] == [("placement", 0), ("startup", 0)]
        assert dest.read_bytes() == content
        assert kit_msb.session_env("box") == ["PLACEMENT_READY=yes"]
    else:
        with pytest.raises(kit_msb.KitApplyFailed, match="could not place kit file"):
            kit_msb.apply_kit("box", kit, ["PLACEMENT_READY=yes"], gate, force=False)
        assert commands == []
        assert events == [("placement", 3), ("placement", 3)]
        assert not (security.host_config_dir("box") / "kit-env").exists()
    assert copies == copy_results
