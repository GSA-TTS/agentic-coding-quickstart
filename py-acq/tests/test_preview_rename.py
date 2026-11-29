"""No-clobber preview directory transitions and Windows-native race coverage."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_preview_rename_uses_native_no_replace_and_no_copy_flags():
    source = (ROOT / "install.ps1").read_text()
    body = source.split("function Move-PreviewDirectoryNoClobber {", 1)[1].split(
        "\nfunction Get-PreviewCmdText", 1
    )[0]
    assert 'EntryPoint = "MoveFileExW"' in body
    assert "SetLastError = true" in body
    assert "[AcqPreview.NativeRename]::Move($sourceFull, $destinationFull, 0)" in body
    assert "Move-Item" not in "\n".join(
        line for line in body.splitlines() if not line.lstrip().startswith("#")
    )


@pytest.mark.platform_windows
@pytest.mark.skipif(sys.platform != "win32", reason="requires native Win32 directory rename")
@pytest.mark.parametrize("collision", ["directory", "file"])
def test_native_preview_rename_refuses_concurrent_destination(tmp_path, collision):
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    (source / "original.txt").write_text("original")
    if collision == "directory":
        destination.mkdir()
        (destination / "foreign.txt").write_text("foreign")
    else:
        destination.write_text("foreign")
    installer = str(ROOT / "install.ps1").replace("'", "''")
    script = tmp_path / "rename.ps1"
    script.write_text(
        f"""
$ErrorActionPreference='Stop'
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('{installer}',[ref]$tokens,[ref]$errors)
if($errors.Count){{throw 'parse failed'}}
foreach($node in $ast.EndBlock.Statements){{
 if($node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -in @('Test-AbsolutePath','Test-PreviewPath','Move-PreviewDirectoryNoClobber')){{
  . ([scriptblock]::Create($node.Extent.Text))
 }}
}}
try {{ Move-PreviewDirectoryNoClobber '{source}' '{destination}'; throw 'missing collision refusal' }}
catch {{ if($_.Exception.Message -notlike '*no-clobber rename failed*'){{throw}} }}
""",
        encoding="utf-8",
    )
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-File", str(script)],
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert (source / "original.txt").read_text() == "original"
    if collision == "directory":
        assert (destination / "foreign.txt").read_text() == "foreign"
        assert not (destination / "source").exists()
    else:
        assert destination.read_text() == "foreign"


@pytest.mark.platform_windows
@pytest.mark.skipif(sys.platform != "win32", reason="requires native Win32 publication")
@pytest.mark.parametrize("point", ["backup", "publication"])
def test_late_destination_creation_preserves_both_trees(tmp_path, point):
    from test_preview_windows import _ps, _release, _variables

    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + f"""
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'unknown.txt') 'keep'
${{function:originalRename}} = ${{function:Move-PreviewDirectoryNoClobber}}
function Move-PreviewDirectoryNoClobber {{
 param([string]$SourceDirectory,[string]$DestinationDirectory)
 if ('{point}' -ceq 'backup' -and $DestinationDirectory -ceq $previewBackup) {{
  New-Item -ItemType Directory -Path $DestinationDirectory | Out-Null
  Set-Content (Join-Path $DestinationDirectory 'foreign.txt') 'foreign'
 }}
 if ('{point}' -ceq 'publication' -and (Split-Path -Leaf $SourceDirectory) -like '.acq-python-preview-stage-*') {{
  New-Item -ItemType Directory -Path $DestinationDirectory | Out-Null
  Set-Content (Join-Path $DestinationDirectory 'foreign.txt') 'foreign'
 }}
 originalRename $SourceDirectory $DestinationDirectory
}}
try {{ Test-PreviewOwnership; Install-AcqZip; throw 'missing refusal' }}
catch {{
 if ('{point}' -ceq 'backup' -and $_.Exception.Message -notlike '*no-clobber rename failed*') {{ throw }}
 if ('{point}' -ceq 'publication' -and $_.Exception.Message -notlike '*publication and rollback failed*') {{ throw }}
}}
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    backup = Path(str(root) + ".acq-python-preview-previous")
    if point == "backup":
        assert (root / "unknown.txt").read_text().strip() == "keep"
        assert (backup / "foreign.txt").read_text().strip() == "foreign"
    else:
        assert (backup / "unknown.txt").read_text().strip() == "keep"
        assert (root / "foreign.txt").read_text().strip() == "foreign"


@pytest.mark.platform_windows
@pytest.mark.skipif(sys.platform != "win32", reason="requires native Win32 publication")
def test_first_install_failure_does_not_adopt_foreign_backup(tmp_path):
    from test_preview_windows import _ps, _release, _variables

    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership
${function:originalRename} = ${function:Move-PreviewDirectoryNoClobber}
function Move-PreviewDirectoryNoClobber {
 param([string]$SourceDirectory,[string]$DestinationDirectory)
 if ((Split-Path -Leaf $SourceDirectory) -like '.acq-python-preview-stage-*') {
  New-Item -ItemType Directory -Path $previewBackup | Out-Null
  Set-Content (Join-Path $previewBackup 'foreign.txt') 'foreign'
  throw 'injected first-install failure'
 }
 originalRename $SourceDirectory $DestinationDirectory
}
try { Install-AcqZip; throw 'missing failure' }
catch { if ($_.Exception.Message -notlike '*injected first-install failure*') { throw } }
if (Test-Path $InstallDir) { throw 'foreign backup adopted' }
if ((Get-Content (Join-Path $previewBackup 'foreign.txt')).Trim() -cne 'foreign') { throw 'foreign backup changed' }
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
