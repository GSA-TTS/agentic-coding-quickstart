"""Explicit preview switches via real launchers; synthetic assets, not qualification.

The managed POSIX runtime fixture delegates to the test interpreter. Its bytes,
source identity and provenance differ per release. No ACQ_RUNTIME override or
direct Python invocation is used to observe the installed public command.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from test_install import _ARCHIVES, _make_release, _run_raw_installer

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX installer and launcher")
OLD = "5.0.0-rc.2"
NEW = "5.0.0-rc.3"
REVISIONS = {OLD: "2" * 40, NEW: "3" * 40}


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _release(tmp_path, version, *, fault=None, trap=None):
    assets = tmp_path / version
    release = _make_release(assets)
    stage = assets / "stage"
    shutil.copy2(ROOT / "acq-python", stage / "acq-python")
    runtime = stage / "py-acq/runtime/bin/python3"
    runtime.write_text(
        f"#!/bin/sh\n# fixture runtime for {version}\n"
        f"exec {shlex.quote(sys.executable)} \"$@\"\n"
    )
    runtime.chmod(0o755)
    package = stage / "py-acq/src/acq_py"
    (package / "__init__.py").write_text(f'__version__ = "{version}"\n')
    data = {"impl": "python", "acq_version": version,
            "source_revision": REVISIONS[version]}
    if fault == "identity":
        data["acq_version"] = OLD
    (package / "__main__.py").write_text(
        "import json, sys\n"
        f"data = {data!r}\n"
        "data['argv'] = sys.argv[1:]\n"
        "print(json.dumps({'schema_version': 1, 'command': 'version', 'data': data}))\n"
        "raise SystemExit(23 if 'fixture-exit' in sys.argv else 0)\n"
    )
    if fault == "launcher":
        # Selection verifies bytes, not whether this launcher can run.
        (stage / "acq-python").write_text("#!/bin/sh\nexit 19\n")
    if trap is not None:
        body = f"#!/bin/sh\nprintf executed > {shlex.quote(str(trap))}\nexit 97\n"
        runtime.write_text(body)
        (stage / "acq-python").write_text(body)
    (stage / "acq-python").chmod(0o755)
    provenance = release / "provenance.json"
    provenance.write_text(json.dumps({"schema": 1, "acq": {
        "acq_version": version, "source_revision": REVISIONS[version]}}))
    for name in _ARCHIVES:
        with tarfile.open(release / name, "w:gz") as archive:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    archive.add(path, arcname=path.relative_to(stage).as_posix())
    files = [*(release / name for name in _ARCHIVES), provenance]
    (release / "SHA256SUMS").write_text(
        "".join(f"{_digest(path)}  {path.name}\n" for path in files)
    )
    return release


def _paths(tmp_path):
    root = tmp_path / "home/.local/share/acq-python-preview"
    return root, tmp_path / "home/.local/bin/acq-python"


def _version_dir(root, version):
    return root.with_name(root.name + ".versions") / version


def _legacy(tmp_path, release):
    """Materialize the historical flat layout independently of the new installer."""
    root, command = _paths(tmp_path)
    shutil.copytree(release.parent / "stage", root)
    shutil.copy2(release / "provenance.json", root / "provenance.json")
    receipt = (f"channel=python\nversion={OLD}\nroot={root}\ncommand={command}\n"
               f"source={release}\narchive={_ARCHIVES[1]}\n"
               f"sha256={_digest(release / _ARCHIVES[1])}\n")
    (root / ".acq-python-preview-receipt").write_text(receipt)
    (root / ".acq-python-preview-files").write_text("")
    command.parent.mkdir(parents=True)
    command.symlink_to(root / "acq-python")
    (command.parent / "acq").write_text("keep stable Bash command\n")
    (root / "unknown.txt").write_text("keep user file\n")
    # A differing-version switch must retain this modification, not merge it.
    (root / "wheelhouse/placeholder.whl").write_text("user modified wheel\n")
    _identity(command, OLD)
    return root, command


def _snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*") if path.is_file()}


def _identity(command, version, *args, code=0):
    env = dict(os.environ)
    for name in tuple(env):
        if name.startswith("ACQ_") or name in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(name)
    result = subprocess.run([str(command), "version", "--json", *args],
                            env=env, capture_output=True, timeout=30)
    assert result.returncode == code, result.stderr.decode(errors="replace")
    data = json.loads(result.stdout)["data"]
    assert (data["impl"], data["acq_version"], data["source_revision"]) == (
        "python", version, REVISIONS[version])
    assert data["argv"] == ["version", "--json", *args]


def _install(tmp_path, release, version, *args):
    return _run_raw_installer(
        tmp_path, "--channel", "python", "--ref", version,
        "--source", str(release), "--sha256", _digest(release / "SHA256SUMS"),
        "--yes", "--no-prereq-check", *args,
    )


def test_preview_distinct_upgrade_and_verified_rollback_preserve_flat_tree(tmp_path):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    before = _snapshot(root)
    for version, release in ((NEW, new), (OLD, old), (NEW, new)):
        result = _install(tmp_path, release, version)
        assert result.returncode == 0, result.stderr.decode()
        _identity(command, version, "", "a b", 'a"b', "tail\\", "fixture-exit", code=23)
        target = _version_dir(root, version)
        assert command.resolve() == target / "acq-python"
        assert (target / "provenance.json").read_bytes() == (release / "provenance.json").read_bytes()
        assert _snapshot(root) == before
        assert (command.parent / "acq").read_text() == "keep stable Bash command\n"
    assert _version_dir(root, OLD).is_dir() and _version_dir(root, NEW).is_dir()


def test_preview_same_version_modified_destination_still_refused(tmp_path):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    result = _install(tmp_path, new, NEW)
    assert result.returncode == 0, result.stderr.decode()
    target = _version_dir(root, NEW)
    (target / "wheelhouse/placeholder.whl").write_text("modified candidate\n")
    before = _snapshot(target)
    result = _install(tmp_path, new, NEW)
    assert result.returncode != 0
    assert b"non-identical existing preview file" in result.stderr
    assert _snapshot(target) == before
    _identity(command, NEW)


@pytest.mark.parametrize("fault", ["launcher", "identity"])
def test_preview_selection_does_not_certify_runtime_identity(tmp_path, fault):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW, fault=fault)
    root, command = _legacy(tmp_path, old)
    before = _snapshot(root)
    result = _install(tmp_path, new, NEW)
    assert result.returncode == 0, result.stderr.decode()
    target = _version_dir(root, NEW)
    assert command.resolve() == target / "acq-python"
    for name in ("acq-python", "py-acq/src/acq_py/__main__.py"):
        assert (target / name).read_bytes() == (new.parent / "stage" / name).read_bytes()
    assert _snapshot(root) == before


@pytest.mark.parametrize("generated", [False, True], ids=["checkout", "generated"])
def test_preview_installer_never_executes_fresh_or_retained_candidate(tmp_path, monkeypatch, generated):
    marker = tmp_path / "candidate-executed"
    old = _release(tmp_path, OLD)
    new = _release(tmp_path, NEW, trap=marker)
    root, command = _legacy(tmp_path, old)
    before = _snapshot(root)
    if generated:
        import test_install
        from scripts.release_installers import generate
        for version, release in ((OLD, old), (NEW, new)):
            (release / "acq-windows-x64.zip").write_bytes(b"unused Windows fixture")
            generate(release, version, REVISIONS[version])
    for version, release in ((NEW, new), (OLD, old), (NEW, new)):
        if generated:
            monkeypatch.setattr(test_install, "INSTALL_SH", release / "install.sh")
        result = _install(tmp_path, release, version)
        assert result.returncode == 0, result.stderr.decode()
        assert not marker.exists()
        assert command.resolve() == _version_dir(root, version) / "acq-python"
        assert _snapshot(root) == before
        assert (command.parent / "acq").read_text() == "keep stable Bash command\n"


@pytest.mark.parametrize("fault", ["archive-checksum", "provenance-checksum", "malformed-archive"])
def test_preview_unverified_or_malformed_upgrade_preserves_old_command(tmp_path, fault):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    before, link = _snapshot(root), os.readlink(command)
    if fault == "provenance-checksum":
        (new / "provenance.json").write_text("changed provenance")
    else:
        for name in _ARCHIVES:
            (new / name).write_bytes(b"not an archive")
        if fault == "malformed-archive":
            files = [*(new / name for name in _ARCHIVES), new / "provenance.json"]
            (new / "SHA256SUMS").write_text("".join(
                f"{_digest(path)}  {path.name}\n" for path in files))
    result = _install(tmp_path, new, NEW)
    assert result.returncode != 0
    if fault.endswith("checksum"):
        assert b"checksum mismatch" in result.stderr
    else:
        assert b"could not extract" in result.stderr
    assert _snapshot(root) == before and os.readlink(command) == link
    assert not _version_dir(root, NEW).exists()


@pytest.mark.parametrize("versioned", [False, True])
def test_preview_directory_command_target_is_refused_without_mutation(tmp_path, versioned):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    if versioned:
        result = _install(tmp_path, new, NEW)
        assert result.returncode == 0, result.stderr.decode()
    target = command.resolve()
    target.unlink()
    target.mkdir()
    (target / "sentinel").write_text("retain directory contents\n")
    retained = target.parent
    before, link = _snapshot(retained), os.readlink(command)
    result = _install(tmp_path, old if versioned else new, OLD if versioned else NEW)
    assert result.returncode != 0
    assert b"refusing foreign or dangling" in result.stderr
    assert os.readlink(command) == link
    assert _snapshot(retained) == before
    assert sorted(p.name for p in target.iterdir()) == ["sentinel"]


def test_preview_activation_requires_replacement_postcondition(tmp_path, monkeypatch):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    before, link = _snapshot(root), os.readlink(command)
    tools = tmp_path / "tools"
    tools.mkdir()
    mv = shutil.which("mv")
    assert mv is not None
    # Simulate a utility claiming success but not publishing the requested link.
    (tools / "mv").write_text(
        "#!/bin/sh\n"
        f"for arg do\n if [ \"$arg\" = {shlex.quote(str(command))} ]; then\n"
        '  for src do case "$src" in */.acq-preview-command.*/acq-python) rm "$src";; esac; done\n'
        "  exit 0\n fi\ndone\n"
        f"exec {shlex.quote(mv)} \"$@\"\n")
    (tools / "mv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    result = _install(tmp_path, new, NEW)
    assert result.returncode != 0
    assert b"postcondition failed" in result.stderr
    assert os.readlink(command) == link and _snapshot(root) == before


def test_preview_absent_command_does_not_nest_link_in_raced_directory(tmp_path, monkeypatch):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    command.unlink()
    before = _snapshot(root)
    tools = tmp_path / "tools"
    tools.mkdir()
    ln = shutil.which("ln")
    assert ln is not None
    (tools / "ln").write_text(
        "#!/bin/sh\n"
        f"for arg do\n if [ \"$arg\" = {shlex.quote(str(command.parent) + '/')} ]; then\n"
        f"  mkdir {shlex.quote(str(command))}\n"
        f"  printf keep > {shlex.quote(str(command / 'sentinel'))}\n fi\ndone\n"
        f"exec {shlex.quote(ln)} \"$@\"\n")
    (tools / "ln").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    result = _install(tmp_path, new, NEW)
    assert result.returncode != 0
    assert b"preview command appeared" in result.stderr
    assert command.is_dir() and not command.is_symlink()
    assert sorted(p.name for p in command.iterdir()) == ["sentinel"]
    assert (command / "sentinel").read_text() == "keep"
    assert _snapshot(root) == before


def test_preview_interrupted_command_switch_keeps_old_launcher(tmp_path, monkeypatch):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    before = _snapshot(root)
    shim = tmp_path / "tools"
    shim.mkdir()
    witness = tmp_path / "activation-interrupted"
    mv = shutil.which("mv")
    assert mv is not None
    (shim / "mv").write_text(
        "#!/bin/sh\n"
        f"for arg do\n if [ \"$arg\" = {shlex.quote(str(command))} ]; then\n"
        f"  printf interrupted > {shlex.quote(str(witness))}\n  exit 71\n fi\ndone\n"
        f"exec {shlex.quote(mv)} \"$@\"\n"
    )
    (shim / "mv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")
    result = _install(tmp_path, new, NEW)
    assert witness.exists(), result.stderr.decode()
    assert witness.read_text() == "interrupted"
    assert result.returncode != 0
    assert _version_dir(root, NEW).is_dir()
    assert _snapshot(root) == before
    _identity(command, OLD)


def test_preview_rollback_reverifies_retained_target_not_just_receipt(tmp_path):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    for version, release in ((NEW, new), (OLD, old), (NEW, new)):
        result = _install(tmp_path, release, version)
        assert result.returncode == 0, result.stderr.decode()
    target = _version_dir(root, OLD)
    (target / "py-acq/src/acq_py/__main__.py").write_text("raise SystemExit(0)\n")
    before = _snapshot(target)
    result = _install(tmp_path, old, OLD)
    assert result.returncode != 0
    assert b"non-identical existing preview file" in result.stderr
    assert _snapshot(target) == before
    _identity(command, NEW)


def test_preview_switch_dry_run_changes_neither_trees_nor_command(tmp_path):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    before, link = _snapshot(root), os.readlink(command)
    result = _install(tmp_path, new, NEW, "--dry-run")
    assert result.returncode == 0, result.stderr.decode()
    output = result.stdout + result.stderr
    assert b"verify archive/provenance checksums and retained bytes" in output
    assert b"runtime acceptance is separate" in output
    assert b"validate real launcher" not in output
    assert not _version_dir(root, NEW).exists()
    assert _snapshot(root) == before and os.readlink(command) == link
    _identity(command, OLD)


def test_preview_retained_nonexecutable_runtime_refused_with_healthy_path_python(tmp_path, monkeypatch):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    for version, release in ((NEW, new), (OLD, old)):
        result = _install(tmp_path, release, version)
        assert result.returncode == 0, result.stderr.decode()
    target = _version_dir(root, NEW)
    runtime = target / "py-acq/runtime/bin/python3"
    before = _snapshot(target)
    runtime.chmod(runtime.stat().st_mode & ~0o111)
    mode = runtime.stat().st_mode
    assert not os.access(runtime, os.X_OK)
    assert _snapshot(target) == before, "mode-only damage must leave hashes identical"

    # The real launcher can fall back to this healthy interpreter. A successful
    # version report alone therefore cannot prove that the managed runtime ran.
    tools = tmp_path / "healthy-path-python"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    _identity(target / "acq-python", NEW)
    link = os.readlink(command)
    result = _install(tmp_path, new, NEW)
    assert result.returncode != 0, "activated a retained runtime without execute permission"
    assert os.readlink(command) == link
    assert runtime.stat().st_mode == mode, "must refuse rather than repair retained permissions"
    assert _snapshot(target) == before
    _identity(command, OLD)


def test_preview_foreign_command_never_adopted(tmp_path):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    command.unlink()
    command.write_text("foreign command\n")
    before = _snapshot(root)
    result = _install(tmp_path, new, NEW)
    assert result.returncode != 0
    assert command.read_text() == "foreign command\n"
    assert _snapshot(root) == before


def test_preview_remove_preserves_versions_and_explicit_reactivation(tmp_path):
    old, new = _release(tmp_path, OLD), _release(tmp_path, NEW)
    root, command = _legacy(tmp_path, old)
    result = _install(tmp_path, new, NEW)
    assert result.returncode == 0, result.stderr.decode()
    before = _snapshot(_version_dir(root, NEW))
    result = _run_raw_installer(tmp_path, "--channel", "python", "--remove-preview")
    assert result.returncode == 0, result.stderr.decode()
    assert not os.path.lexists(command)
    assert _snapshot(_version_dir(root, NEW)) == before
    result = _install(tmp_path, old, OLD)
    assert result.returncode == 0, result.stderr.decode()
    _identity(command, OLD)
