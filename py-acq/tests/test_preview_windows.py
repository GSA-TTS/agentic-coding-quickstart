"""Windows-native preview ownership and recovery at installer function seams.

Linux PowerShell can parse these paths but cannot prove Windows filesystem,
reparse-point or Windows PowerShell 5.1 argument behavior.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.platform_windows,
    pytest.mark.skipif(sys.platform != "win32", reason="native Windows installer filesystem required"),
]


def _windows_powershell_environment():
    environment = os.environ.copy()
    # CI starts pytest from PowerShell 7. Its module search path is not the
    # Windows PowerShell 5.1 module path; let the child construct its own defaults.
    environment.pop("PSModulePath", None)
    return environment


def _ps(tmp_path, code):
    script = tmp_path / "case.ps1"
    installer = str(ROOT / "install.ps1").replace("'", "''")
    script.write_text(f"""
$ErrorActionPreference = 'Stop'
# Load built-in modules from this Windows PowerShell installation, never from
# the parent PowerShell edition's inherited module directories.
Import-Module (Join-Path $PSHOME 'Modules\\Microsoft.PowerShell.Utility\\Microsoft.PowerShell.Utility.psd1') -ErrorAction Stop
Import-Module (Join-Path $PSHOME 'Modules\\Microsoft.PowerShell.Archive\\Microsoft.PowerShell.Archive.psd1') -ErrorAction Stop
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('{installer}',[ref]$tokens,[ref]$errors)
if ($errors.Count) {{ throw 'installer parse failed' }}
# Load only preview functions, not embedded stable functions or top-level install.
foreach ($node in $ast.EndBlock.Statements) {{
 if ($node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ne 'Invoke-StableBashInstall') {{
  . ([scriptblock]::Create($node.Extent.Text))
 }}
}}
{code}
""", encoding="utf-8")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.run([str(powershell), "-NoLogo", "-NoProfile", "-File", str(script)], env=_windows_powershell_environment(), capture_output=True, timeout=60)


def _installer_entry(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.run(
        [str(powershell), "-NoLogo", "-NoProfile", "-File", str(ROOT / "install.ps1"), *args],
        capture_output=True,
        env=_windows_powershell_environment(),
        timeout=60,
    )


def _release(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    archive = release / "acq-windows-x64.zip"
    contents = {
        "acq": b"fake Bash\n", "acq.backends/common.sh": b"fake backend\n",
        "py-acq/runtime/python.exe": b"fake runtime\n",
        "py-acq/src/acq_py/__init__.py": b"", "wheelhouse/placeholder.whl": b"fake wheel\n",
    }
    for name in ("acq.ps1", "acq-python.ps1", "acq-python.cmd"):
        contents[name] = (ROOT / name).read_bytes()
    with zipfile.ZipFile(archive, "w") as z:
        for name, body in contents.items():
            z.writestr(name, body)
    provenance = release / "provenance.json"
    provenance.write_text('{"schema":1,"note":"offline fixture"}')
    (release / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (archive, provenance)))
    return release


def _variables(root, release):
    def quote(p):
        return str(p).replace("'", "''")
    return f"""
$InstallDir='{quote(root)}'; $Source='{quote(release)}'; $Version='5.0.0-rc.1'
$Channel='python'; $PackageName='acq-windows-x64.zip'; $SumsName='SHA256SUMS'
$ProvenanceName='provenance.json'; $RuntimeRelative='py-acq\\runtime\\python.exe'
$LauncherRelative='acq-python.cmd'; $NoAttestation=$true; $DryRun=$false
$RemovePreview=$false; $sha256Given=$false
"""


def test_windows_reinstall_reconciles_retained_backup_without_discarding_it(tmp_path):
    from scripts.release_acceptance import retain_previous_install
    release = _release(tmp_path)
    root = tmp_path / 'preview'
    first = _ps(tmp_path, _variables(root, release) + 'Test-PreviewOwnership; Install-AcqZip')
    assert first.returncode == 0, first.stderr
    (root / 'preserved-sentinel.txt').write_text('retain previous data')
    second = _ps(tmp_path, _variables(root, release) + 'Test-PreviewOwnership; Install-AcqZip')
    assert second.returncode == 0, second.stderr
    refused = _ps(tmp_path, _variables(root, release) + 'Test-PreviewOwnership; Install-AcqZip')
    assert refused.returncode != 0
    assert b'preview recovery backup retained' in refused.stderr
    retained = retain_previous_install(root, tmp_path)
    assert retained.is_dir()
    assert (retained / 'preserved-sentinel.txt').read_text() == 'retain previous data'
    third = _ps(tmp_path, _variables(root, release) + 'Test-PreviewOwnership; Install-AcqZip')
    assert third.returncode == 0, third.stderr
    assert retained.is_dir()
    assert (retained / 'preserved-sentinel.txt').read_text() == 'retain previous data'


def test_windows_acceptance_refuses_junction_backup(tmp_path):
    from scripts.release_acceptance import retain_previous_install
    root = tmp_path / 'preview'
    target = tmp_path / 'unrelated'
    target.mkdir()
    (target / 'sentinel').write_text('preserve')
    backup = root.with_name(root.name + '.acq-python-preview-previous')
    result = subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(backup), str(target)],
                            capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    with pytest.raises(ValueError, match='real directory'):
        retain_previous_install(root, tmp_path)
    assert backup.is_junction()
    assert (target / 'sentinel').read_text() == 'preserve'


def test_windows_preview_unknown_and_modified_files_survive_backout(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'unknown.txt') 'keep'
Set-Content (Join-Path $InstallDir 'acq-python.ps1') 'modified'
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    result = _installer_entry(root, "-Channel", "python", "-RemovePreview", "-InstallDir", str(root))
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert (root / "unknown.txt").read_text().strip() == "keep"
    assert (root / "acq-python.ps1").read_text().strip() == "modified"
    assert not (root / "bin/acq-python.cmd").exists()


def test_windows_preview_existing_root_publishes_without_recursive_copy(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'unknown.txt') 'keep'
Test-PreviewOwnership; Install-AcqZip
if (-not (Test-Path $previewBackup)) { throw 'backup missing' }
if ((Get-Content (Join-Path $previewBackup 'unknown.txt')).Trim() -ne 'keep') { throw 'unknown file changed' }
if (Test-Path (Join-Path $InstallDir 'unknown.txt')) { throw 'unknown content was recursively copied' }
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_windows_preview_publish_failure_restores_prior_root(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'unknown.txt') 'keep'
${function:originalRename} = ${function:Move-PreviewDirectoryNoClobber}
function Move-PreviewDirectoryNoClobber {
 param([string]$SourceDirectory,[string]$DestinationDirectory)
 if ((Split-Path -Leaf $SourceDirectory) -like '.acq-python-preview-stage-*') { throw 'injected publish failure' }
 originalRename $SourceDirectory $DestinationDirectory
}
try { Test-PreviewOwnership; Install-AcqZip; throw 'missing expected failure' }
catch { if ($_.Exception.Message -notlike '*injected publish failure*') { throw } }
if ((Get-Content (Join-Path $InstallDir 'unknown.txt')).Trim() -cne 'keep') { throw 'prior root not restored' }
if (Test-Path $previewBackup) { throw 'backup remains after rollback' }
if (@(Get-ChildItem -LiteralPath (Split-Path -Parent $InstallDir) -Directory -Filter '.acq-python-preview-stage-*').Count) { throw 'staging remains after rollback' }
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_windows_preview_backup_only_recovery_is_refused(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'unknown.txt') 'keep'
Move-Item -LiteralPath $InstallDir -Destination $previewBackup
try { Test-PreviewOwnership; throw 'missing expected refusal' }
catch { if ($_.Exception.Message -notlike '*preview recovery backup retained*') { throw } }
if (-not (Test-Path $previewBackup)) { throw 'backup was changed' }
if (Test-Path $InstallDir) { throw 'backup was restored' }
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_windows_preview_unproven_backup_refused_without_restore(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    backup = Path(str(root) + ".acq-python-preview-previous")
    backup.mkdir()
    (backup / ".acq-python-preview-receipt.json").write_text(json.dumps({"channel":"bash","root":str(root)}))
    result = _ps(tmp_path, _variables(root, release) + "Test-PreviewOwnership")
    assert result.returncode != 0
    assert backup.exists() and not root.exists()


def test_windows_preview_foreign_command_refused_before_install(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'bin\\acq-python.cmd') 'foreign'
try { Test-PreviewOwnership; throw 'missing expected refusal' }
catch { if ($_.Exception.Message -notlike '*foreign preview command*') { throw } }
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_windows_preview_archive_cannot_supply_ordinary_command_bin(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    archive = release / "acq-windows-x64.zip"
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("bin/acq.cmd", "foreign ordinary command")
    provenance = release / "provenance.json"
    (release / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (archive, provenance)))
    result = _ps(tmp_path, _variables(root, release) + "Test-PreviewOwnership; Install-AcqZip")
    assert result.returncode != 0 and b"must not supply bin" in result.stderr
    assert not root.exists()


def test_windows_preview_trailing_separator_reinstall_and_backout_identity(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
$InstallDir=$InstallDir+'\\'
if (-not $InstallDir.EndsWith('\\')) { throw 'separator was not appended' }
Test-PreviewOwnership; Install-AcqZip
$InstallDir=$InstallDir+'\\'
Test-PreviewOwnership; Install-AcqZip
$RemovePreview=$true; Test-PreviewOwnership
if ($previewBackup.StartsWith($InstallDir+'\\')) { throw 'backup is a child' }
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    result = _installer_entry(root, "-Channel", "python", "-RemovePreview", "-InstallDir", str(root) + "\\")
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert not (root / "bin/acq-python.cmd").exists()
    assert not (root / "bin/acq-python.ps1").exists()


def test_windows_preview_backout_never_resolves_release_source(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    # A plaintext source is rejected by Resolve-Source. Successful backout proves
    # the top-level -RemovePreview path exits before it attempts resolution.
    result = _installer_entry(
        root,
        "-Channel",
        "python",
        "-RemovePreview",
        "-InstallDir",
        str(root),
        "-Source",
        "http://example.invalid/release",
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert b"plaintext" not in result.stderr
    assert not (root / "bin/acq-python.cmd").exists()
    assert not (root / "bin/acq-python.ps1").exists()


def test_windows_preview_forged_receipt_cannot_delete_unknown_file(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Set-Content (Join-Path $InstallDir 'user-project.txt') 'keep'
$receipt=Get-Content $previewReceiptPath -Raw | ConvertFrom-Json
$receipt.files += @{path='user-project.txt';sha256=(Get-FileHash (Join-Path $InstallDir 'user-project.txt') -Algorithm SHA256).Hash}
$receipt | ConvertTo-Json -Depth 5 | Set-Content $previewReceiptPath
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    result = _installer_entry(root, "-Channel", "python", "-RemovePreview", "-InstallDir", str(root))
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert (root / "user-project.txt").read_text().strip() == "keep"


def test_windows_preview_refuses_nested_reparse_point_before_update(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    external = tmp_path / "external"
    external.mkdir()
    external_text = str(external).replace("'", "''")
    code = _variables(root, release) + f"""
Test-PreviewOwnership; Install-AcqZip
New-Item -ItemType Junction -Path (Join-Path $InstallDir 'nested-link') -Target '{external_text}' | Out-Null
try {{ Test-PreviewOwnership; throw 'missing expected refusal' }}
catch {{ if ($_.Exception.Message -notlike '*preview tree contains a link*') {{ throw }} }}
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_windows_preview_backout_removes_exact_shims_without_receipt(tmp_path):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
Remove-Item -LiteralPath $previewReceiptPath
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    result = _installer_entry(root, "-Channel", "python", "-RemovePreview", "-InstallDir", str(root))
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert not (root / "bin/acq-python.cmd").exists()
    assert (root / "acq-python.ps1").exists()


@pytest.mark.parametrize("suffix", ["\r\n", "\n"])
def test_windows_preview_backout_preserves_newline_modified_shim(tmp_path, suffix):
    release = _release(tmp_path)
    root = tmp_path / "preview"
    code = _variables(root, release) + """
Test-PreviewOwnership; Install-AcqZip
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    cmd = root / "bin/acq-python.cmd"
    before = cmd.read_bytes() + suffix.encode("ascii")
    cmd.write_bytes(before)
    result = _installer_entry(root, "-Channel", "python", "-RemovePreview", "-InstallDir", str(root))
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert cmd.read_bytes() == before
    assert not (root / "bin/acq-python.ps1").exists()
