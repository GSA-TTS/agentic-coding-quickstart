"""Real offline POSIX reinstall must not write through reserved metadata links."""

import os
from pathlib import Path

import pytest

from test_install import _make_release, _run_raw_installer


@pytest.mark.parametrize("metadata", ["files", "receipt"])
@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_reinstall_metadata_links_leave_unrelated_target_unchanged(
    tmp_path, metadata, link_kind
):
    release = _make_release(tmp_path)
    args = ("--channel", "python", "--ref", "5.0.0-rc.1", "--source", str(release))
    first = _run_raw_installer(tmp_path, *args)
    assert first.returncode == 0, first.stderr.decode()
    root = tmp_path / "home/.local/share/acq-python-preview"
    reserved = root / f".acq-python-preview-{metadata}"
    target = tmp_path / "unrelated-target"
    # A receipt hardlink must still pass the existing ownership check.
    original = (
        reserved.read_bytes() if metadata == "receipt" else b"unrelated user data\n"
    )
    target.write_bytes(original)
    reserved.unlink()
    if link_kind == "symlink":
        reserved.symlink_to(target)
    else:
        os.link(target, reserved)
    unknown = root / "user-project.txt"
    unknown.write_text("preserve\n")
    result = _run_raw_installer(tmp_path, *args)
    assert target.read_bytes() == original, (
        "reinstall overwrote unrelated metadata link target"
    )
    assert unknown.read_text() == "preserve\n"
    if metadata == "receipt" and link_kind == "symlink":
        assert result.returncode == 1 and b"symlink" in result.stderr
        assert reserved.is_symlink(), "receipt ownership validation must not be relaxed"
    else:
        assert result.returncode == 0, result.stderr.decode()
        assert not reserved.is_symlink()
        assert reserved.stat().st_nlink == 1
        assert not os.path.samefile(reserved, target)
        assert (
            _run_raw_installer(
                tmp_path, "--channel", "python", "--remove-preview"
            ).returncode
            == 0
        )
        assert target.read_bytes() == original
        assert unknown.read_text() == "preserve\n"


@pytest.mark.parametrize("metadata", ["files", "receipt"])
@pytest.mark.parametrize("replacement", ["symlink", "hardlink", "directory"])
def test_raced_reserved_metadata_fails_without_overwrite(
    tmp_path, monkeypatch, metadata, replacement
):
    release = _make_release(tmp_path)
    args = ("--channel", "python", "--ref", "5.0.0-rc.1", "--source", str(release))
    assert _run_raw_installer(tmp_path, *args).returncode == 0
    root = tmp_path / "home/.local/share/acq-python-preview"
    receipt = (root / ".acq-python-preview-receipt").read_bytes()
    (root / "unknown").write_text("preserve\n")
    target = tmp_path / "unrelated-target"
    target.write_text("untouched\n")
    shim = tmp_path / "shim"
    shim.mkdir()
    # Inject at the publication syscall boundary, after preservation/validation.
    launcher = shim / "ln"
    launcher.write_text(
        '#!/bin/sh\ncase "$1" in\n'
        f"  */.acq-python-preview-{metadata})\n"
        '    dest="$2${1##*/}"\n'
        '    case "$REPLACEMENT" in\n'
        '      symlink) /bin/ln -s "$TARGET" "$dest" ;;\n'
        '      hardlink) /bin/ln "$TARGET" "$dest" ;;\n'
        '      directory) mkdir "$dest" ;;\n'
        '    esac ;;\nesac\nexec /bin/ln "$@"\n'
    )
    launcher.chmod(0o755)
    copier = shim / "cp"
    copier.write_text(
        launcher.read_text()
        .replace('dest="$2${1##*/}"', 'dest="$2"')
        .replace('exec /bin/ln "$@"', 'exec /bin/cp "$@"')
    )
    copier.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")
    monkeypatch.setenv("TARGET", str(target))
    monkeypatch.setenv("REPLACEMENT", replacement)
    result = _run_raw_installer(tmp_path, *args)
    assert target.read_text() == "untouched\n", "publication overwrote unrelated target"
    assert result.returncode == 1, result.stderr.decode()
    assert b"could not publish preview" in result.stderr
    assert target.read_text() == "untouched\n"
    assert (root / ".acq-python-preview-receipt").read_bytes() == receipt
    assert (root / "unknown").read_text() == "preserve\n"
    assert not root.with_name(root.name + ".acq-python-preview-previous").exists()


def test_overwrite_guard_mutation_detects_real_installer_regression(
    tmp_path, monkeypatch
):
    installer = Path(__file__).resolve().parents[2] / "install.sh"
    source = installer.read_text()
    safe = 'ln "$stage_root/.acq-python-preview-files" "$publish/"'
    unsafe = 'cp "$stage_root/.acq-python-preview-files" "$publish/.acq-python-preview-files"'
    assert source.count(safe) == 1
    mutant = tmp_path / "unsafe-install.sh"
    mutant.write_text(source.replace(safe, unsafe))
    import test_install

    monkeypatch.setattr(test_install, "INSTALL_SH", mutant)
    with pytest.raises(AssertionError, match="publication overwrote unrelated target"):
        test_raced_reserved_metadata_fails_without_overwrite(
            tmp_path, monkeypatch, "files", "symlink"
        )
