"""Windows-native preview ownership and recovery at installer function seams.

Linux PowerShell can parse these paths but cannot prove Windows filesystem,
reparse-point or Windows PowerShell 5.1 argument behavior.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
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


def _installer_diagnostic_script(args, installer_path=None):
    # Literal parameter tokens preserve script binding (splatting a string array
    # would treat named parameters as positional values). This private harness
    # accepts only the flags used by these tests, never arbitrary PowerShell code.
    switches = {"-RemovePreview", "-Yes", "-NoPrereqCheck", "-DryRun", "-NoAttestation"}
    values = {"-Channel", "-Version", "-InstallDir", "-Source", "-Sha256"}
    tokens = []
    remaining = iter(args)
    for flag in remaining:
        assert flag in switches | values, f"unsupported fixture option: {flag}"
        tokens.append(flag)
        if flag in values:
            tokens.append("'" + next(remaining).replace("'", "''") + "'")
    installer = str(installer_path or ROOT / "install.ps1").replace("'", "''")
    # No Utility/Archive imports: retain the cold-entry reproduction. Restrict
    # Get-Command to already imported commands so diagnostics cannot autoload
    # Get-FileHash and hide the very failure being investigated.
    return f"""
$beforeHash = Get-Command Get-FileHash -ListImported -ErrorAction SilentlyContinue
$beforeIdentity = 'Get-FileHash before invocation: not imported'
if ($beforeHash) {{
 $beforeIdentity = 'Get-FileHash before invocation: type=' + $beforeHash.CommandType +
  '; module=' + $beforeHash.ModuleName + '; path=' + $beforeHash.Module.Path
}}
try {{
 & '{installer}' {' '.join(tokens)}
 if ($null -ne $LASTEXITCODE) {{
  if ($LASTEXITCODE -ne 0) {{ [Console]::Error.WriteLine($beforeIdentity) }}
  exit $LASTEXITCODE
 }}
 exit 0
}} catch {{
 [Console]::Error.WriteLine($beforeIdentity)
 [Console]::Error.WriteLine('Exception: ' + $_.Exception.Message)
 [Console]::Error.WriteLine('Position: ' + $_.InvocationInfo.PositionMessage)
 [Console]::Error.WriteLine('ScriptStackTrace: ' + $_.ScriptStackTrace)
 exit 1
}}
"""


def _installer_entry(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with tempfile.TemporaryDirectory(prefix="installer-diagnostics-", dir=root.parent) as temporary:
        wrapper = Path(temporary) / "entry.ps1"
        wrapper.write_text(_installer_diagnostic_script(args), encoding="utf-8")
        result = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-File", str(wrapper)],
            capture_output=True,
            env=_windows_powershell_environment(),
            timeout=60,
        )
    if result.returncode:
        # Existing assertions report stderr; include the captured progress only
        # on failure, without dumping the environment or changing successful output.
        result.stderr += b"\n--- installer stdout ---\n" + result.stdout
    return result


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


# Independent historical bytes: new shim generation must not redefine what the
# old public commands looked like and thereby make migration tests vacuous.
_LEGACY_CMD = "\r\n".join([
    '@echo off', 'setlocal', 'set "ACQ_IMPL=python"',
    'if not defined SystemRoot (',
    '  echo acq-python: SystemRoot is not set; cannot locate Windows PowerShell 1>&2',
    '  exit /b 1', ')', 'set "NoDefaultCurrentDirectoryInExePath=1"',
    'set "ACQ_POWERSHELL=%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"',
    'if not exist "%ACQ_POWERSHELL%" (',
    '  echo acq-python: Windows PowerShell not found at "%ACQ_POWERSHELL%" 1>&2',
    '  exit /b 1', ')',
    '"%ACQ_POWERSHELL%" -NoLogo -NoProfile -File "%~dp0..\\acq.ps1" %*',
    'exit /b %errorlevel%', '',
]).encode("ascii")
_LEGACY_PS1 = b'& (Join-Path $PSScriptRoot "..\\acq-python.ps1") @args; exit $LASTEXITCODE'
_UPGRADE_OLD = "5.0.0-rc.2"
_UPGRADE_NEW = "5.0.0-rc.3"


@pytest.fixture(scope="module")
def upgrade_runtime(tmp_path_factory):
    """Native runtime for explicit launcher/argv tests, not installer execution."""
    base = Path(sys.base_prefix)
    assert (base / "python.exe").is_file(), "native base Python is required"
    assert not list(base.glob("python*._pth")), "fixture requires the standard Python layout"
    runtime = tmp_path_factory.mktemp("upgrade-runtime")
    shutil.copy2(base / "python.exe", runtime / "python.exe")
    for dll in base.glob("*.dll"):
        shutil.copy2(dll, runtime / dll.name)
    shutil.copytree(base / "Lib", runtime / "Lib", ignore=shutil.ignore_patterns(
        "site-packages", "__pycache__", "test", "tests", "idlelib", "tkinter"))
    if (base / "DLLs").is_dir():
        shutil.copytree(base / "DLLs", runtime / "DLLs")
    return runtime


def _upgrade_release(tmp_path, runtime, version, *, fault=None):
    release = tmp_path / version
    release.mkdir()
    revision = ("2" if version == _UPGRADE_OLD else "3") * 40
    data = {"impl": "python", "acq_version": version, "source_revision": revision}
    if fault == "identity":
        data["source_revision"] = "0" * 40
    main = ("import json, sys\n" f"data = {data!r}\n"
            "data['argv'] = sys.argv[1:]\n"
            "print(json.dumps({'schema_version': 1, 'command': 'version', 'data': data}))\n"
            "raise SystemExit(23 if 'fixture-exit' in sys.argv else 0)\n")
    archive = release / "acq-windows-x64.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for path in runtime.rglob("*"):
            if path.is_file():
                z.write(path, "py-acq/runtime/" + path.relative_to(runtime).as_posix())
        for name in ("acq", "acq.ps1", "acq-python.ps1", "acq-python.cmd"):
            body = (ROOT / name).read_bytes()
            if fault == "launcher" and name == "acq-python.ps1":
                body = b"exit 19\n"
            z.writestr(name, body)
        z.writestr("acq.backends/common.sh", "# fixture backend\n")
        z.writestr("py-acq/src/acq_py/__init__.py", f'__version__ = "{version}"\n')
        z.writestr("py-acq/src/acq_py/__main__.py", main)
        z.writestr("wheelhouse/placeholder.whl", f"fixture wheel {version}\n")
        z.writestr("py-acq/runtime/fixture-release.txt", version)
    provenance = release / "provenance.json"
    provenance.write_text(json.dumps({"schema": 1, "acq": {
        "acq_version": version, "source_revision": revision}}))
    (release / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in (archive, provenance)))
    return release


def _upgrade_legacy(tmp_path, release):
    root = tmp_path / "preview with spaces"
    with zipfile.ZipFile(release / "acq-windows-x64.zip") as z:
        z.extractall(root)
    shutil.copy2(release / "provenance.json", root / "provenance.json")
    (root / "bin").mkdir()
    (root / "bin/acq-python.cmd").write_bytes(_LEGACY_CMD)
    (root / "bin/acq-python.ps1").write_bytes(_LEGACY_PS1)
    (root / ".acq-python-preview-receipt.json").write_text(json.dumps({
        "channel": "python", "version": _UPGRADE_OLD, "root": str(root), "files": []}))
    (root / "unknown.txt").write_text("retain user file\n")
    (root / "wheelhouse/placeholder.whl").write_text("user modified wheel\n")
    return root


def _upgrade_install(root, release, version):
    pin = hashlib.sha256((release / "SHA256SUMS").read_bytes()).hexdigest()
    return _installer_entry(root, "-Channel", "python", "-Version", version,
                            "-InstallDir", str(root), "-Source", str(release),
                            "-Sha256", pin, "-Yes", "-NoPrereqCheck")


def _upgrade_identity(root, version, *, via, tricky=False):
    args = ["version", "--json"]
    if tricky:
        args += ["", "a b", 'a"b', "tail\\", "fixture-exit"]
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if via == "cmd":
        cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
        # cmd's outer quote pair is separate from the MSVCRT argument quoting.
        line = subprocess.list2cmdline([str(root / "bin/acq-python.cmd"), *args])
        invocation = f'"{cmd}" /d /s /c "{line}"'
    else:
        invocation = [str(powershell), "-NoLogo", "-NoProfile", "-File",
                      str(root / "bin/acq-python.ps1"), *args]
    env = _windows_powershell_environment()
    for name in tuple(env):
        if name.startswith("ACQ_") or name in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(name)
    result = subprocess.run(invocation, env=env, capture_output=True, timeout=60)
    assert result.returncode == (23 if tricky else 0), result.stderr.decode(errors="replace")
    data = json.loads(result.stdout)["data"]
    assert (data["impl"], data["acq_version"], data["source_revision"]) == (
        "python", version, ("2" if version == _UPGRADE_OLD else "3") * 40)
    assert data["argv"] == args


def _upgrade_snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and p.parent != root / "bin"}


def test_windows_distinct_upgrade_rollback_and_shim_argv(tmp_path, upgrade_runtime):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    for via in ("cmd", "ps1"):
        _upgrade_identity(root, _UPGRADE_OLD, via=via, tricky=True)
    for version, release in ((_UPGRADE_NEW, new), (_UPGRADE_OLD, old), (_UPGRADE_NEW, new)):
        result = _upgrade_install(root, release, version)
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        for via in ("cmd", "ps1"):
            _upgrade_identity(root, version, via=via, tricky=True)
        assert _upgrade_snapshot(root) == before
        target = root.with_name(root.name + ".versions") / version
        assert (target / "provenance.json").read_bytes() == (release / "provenance.json").read_bytes()


@pytest.mark.parametrize("fault", ["launcher", "identity"])
def test_windows_selection_does_not_certify_runtime_identity(tmp_path, upgrade_runtime, fault):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW, fault=fault)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    result = _upgrade_install(root, new, _UPGRADE_NEW)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert _upgrade_snapshot(root) == before
    target = root.with_name(root.name + ".versions") / _UPGRADE_NEW
    with zipfile.ZipFile(new / "acq-windows-x64.zip") as archive:
        for name in ("acq-python.ps1", "py-acq/src/acq_py/__main__.py"):
            assert (target / name).read_bytes() == archive.read(name)
    assert (root / "bin/acq-python.ps1").read_bytes().startswith(
        f"# acq-preview-version={_UPGRADE_NEW}\r\n".encode())


def test_windows_interrupted_ps1_activation_keeps_delegating_cmd_usable(tmp_path, upgrade_runtime):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    def quote(path):
        return str(path).replace("'", "''")
    # Read sharing allows ownership verification, but denies replacing the PS1.
    # CMD conversion must leave this still-old PS1 executable throughout.
    code = _variables(root, new) + f"""
$Version='{_UPGRADE_NEW}'
$handle=[IO.File]::Open('{quote(root / 'bin/acq-python.ps1')}', 'Open', 'Read', 'Read')
try {{
 try {{ Test-PreviewOwnership; Install-AcqZip; throw 'missing expected activation failure' }}
 catch {{ if ($_.Exception.Message -eq 'missing expected activation failure') {{ throw }} }}
}} finally {{ $handle.Dispose() }}
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert (root / "bin/acq-python.cmd").read_bytes() != _LEGACY_CMD, "did not reach CMD conversion"
    assert (root / "bin/acq-python.ps1").read_bytes() == _LEGACY_PS1
    assert _upgrade_snapshot(root) == before
    for via in ("cmd", "ps1"):
        _upgrade_identity(root, _UPGRADE_OLD, via=via, tricky=True)


@pytest.mark.parametrize("name", ["acq-python.cmd", "acq-python.ps1"])
def test_windows_upgrade_requires_exact_owned_old_shims(tmp_path, upgrade_runtime, name):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    command = root / "bin" / name
    command.write_bytes(command.read_bytes() + b"\r\n")
    before = {p.name: p.read_bytes() for p in (root / "bin").iterdir()}
    result = _upgrade_install(root, new, _UPGRADE_NEW)
    assert result.returncode != 0
    assert {p.name: p.read_bytes() for p in (root / "bin").iterdir()} == before


def test_windows_same_version_collision_and_removal_preserve_versions(tmp_path, upgrade_runtime):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    result = _upgrade_install(root, new, _UPGRADE_NEW)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    target = root.with_name(root.name + ".versions") / _UPGRADE_NEW
    (target / "wheelhouse/placeholder.whl").write_text("modified candidate\n")
    retained = _upgrade_snapshot(target)
    result = _upgrade_install(root, new, _UPGRADE_NEW)
    assert result.returncode != 0
    assert b"non-identical existing preview file" in result.stderr
    for via in ("cmd", "ps1"):
        _upgrade_identity(root, _UPGRADE_NEW, via=via)
    result = _installer_entry(root, "-Channel", "python", "-RemovePreview", "-InstallDir", str(root))
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert not (root / "bin/acq-python.cmd").exists()
    assert not (root / "bin/acq-python.ps1").exists()
    assert _upgrade_snapshot(root) == before
    assert _upgrade_snapshot(target) == retained


@pytest.mark.parametrize("exit_code", [0, 23])
def test_windows_generated_version_shim_feeds_powershell_pipeline(tmp_path, upgrade_runtime, exit_code):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    target = root.with_name(root.name + ".versions") / _UPGRADE_NEW
    with zipfile.ZipFile(new / "acq-windows-x64.zip") as archive:
        archive.extractall(target)
    (target / ".acq-python-preview-receipt.json").write_text('{"channel":"python"}')
    public = str(root / "bin/acq-python.ps1").replace("'", "''")
    extra = " 'fixture-exit'" if exit_code else ""
    # Load installer functions only. Generate the actual new shim without going
    # through activation so File.Replace cannot mask a pipeline regression.
    code = f"""
$public='{public}'
$legacy = & $public version --json{extra} | ConvertFrom-Json
if ($LASTEXITCODE -ne {exit_code} -or $legacy.data.acq_version -cne '{_UPGRADE_OLD}') {{
 throw 'legacy pipeline fixture failed'
}}
[IO.File]::WriteAllText($public, (Get-PreviewVersionPs1Text '{_UPGRADE_NEW}'), [Text.Encoding]::ASCII)
$reports = @(& $public version --json{extra} | ConvertFrom-Json)
if ($LASTEXITCODE -ne {exit_code}) {{ throw 'delegated pipeline exit code changed' }}
if ($reports.Count -ne 1) {{ throw 'delegated stdout did not enter the PowerShell pipeline' }}
$report = $reports[0]
if ($report.command -cne 'version' -or $report.data.impl -cne 'python' -or
 $report.data.acq_version -cne '{_UPGRADE_NEW}' -or $report.data.source_revision -cne '{'3' * 40}') {{
 throw 'delegated pipeline identity mismatch'
}}
Write-Output 'pipeline received verified identity'
exit 0
"""
    result = _ps(tmp_path, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert result.stdout.decode().strip() == "pipeline received verified identity"


def test_windows_owned_shim_replace_uses_null_backup_path_on_powershell51(tmp_path):
    command = tmp_path / "acq-python.ps1"
    command.write_bytes(_LEGACY_PS1)
    path = str(command).replace("'", "''")
    result = _ps(tmp_path, f"""
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {{
 throw 'this regression requires Windows PowerShell 5.1'
}}
$path='{path}'
$before=Get-PreviewPs1Text
$after=Get-PreviewVersionPs1Text '{_UPGRADE_NEW}'
Set-PreviewOwnedShim $path $before $after
if (-not (Test-PreviewShim $path $after)) {{ throw 'replacement did not publish the exact shim' }}
""")
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert command.read_bytes().startswith(f"# acq-preview-version={_UPGRADE_NEW}\r\n".encode())
    assert sorted(path.name for path in tmp_path.iterdir()) == ["acq-python.ps1", "case.ps1"]


@pytest.mark.parametrize("shim", ["legacy", "versioned"])
def test_windows_inprocess_prompt_is_visible_before_input(tmp_path, upgrade_runtime, shim):
    release = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    root = _upgrade_legacy(tmp_path, release)
    target = root
    if shim == "versioned":
        target = root.with_name(root.name + ".versions") / _UPGRADE_OLD
        with zipfile.ZipFile(release / "acq-windows-x64.zip") as archive:
            archive.extractall(target)
        (target / ".acq-python-preview-receipt.json").write_text('{"channel":"python"}')
        public = str(root / "bin/acq-python.ps1").replace("'", "''")
        result = _ps(tmp_path, f"""
[IO.File]::WriteAllText('{public}', (Get-PreviewVersionPs1Text '{_UPGRADE_OLD}'), [Text.Encoding]::ASCII)
""")
        assert result.returncode == 0, result.stderr.decode(errors="replace")
    (target / "py-acq/src/acq_py/__main__.py").write_text(
        "import sys\n"
        "sys.stdout.write('fixture prompt> '); sys.stdout.flush()\n"
        "answer = sys.stdin.readline().strip()\n"
        "print('accepted:' + answer, flush=True)\n"
        "raise SystemExit(23 if answer == 'continue' else 24)\n"
    )
    public = str(root / "bin/acq-python.ps1").replace("'", "''")
    outer = tmp_path / "inprocess-console.ps1"
    outer.write_text(f"& '{public}'\nexit $LASTEXITCODE\n", encoding="utf-8")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = _windows_powershell_environment()
    for name in tuple(env):
        if name.startswith("ACQ_") or name in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(name)
    _observe_prompt_then_answer(powershell, outer, env)


def _observe_prompt_then_answer(powershell, outer, env):
    """Bounded supervisor: do not send input until the un-terminated prompt arrives."""
    child = subprocess.Popen(
        [str(powershell), "-NoLogo", "-NoProfile", "-File", str(outer)],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    prompt = b"fixture prompt> "
    observed = queue.Queue()
    reader = threading.Thread(target=lambda: observed.put(child.stdout.read(len(prompt))), daemon=True)
    reader.start()
    try:
        try:
            actual = observed.get(timeout=15)
        except queue.Empty:
            pytest.fail("unterminated prompt was not visible before input; possible stdout buffering")
        assert actual == prompt
        reader.join(timeout=1)
        assert not reader.is_alive()
        output, error = child.communicate(input=b"continue\n", timeout=15)
        assert child.returncode == 23, error.decode(errors="replace")
        assert output.strip() == b"accepted:continue"
    finally:
        if child.poll() is None:
            # Terminate the entire launcher/runtime chain, not only the outer
            # supervisor, so a regression cannot leave a process waiting on input.
            taskkill = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
            try:
                subprocess.run([str(taskkill), "/PID", str(child.pid), "/T", "/F"],
                               capture_output=True, timeout=10, check=False)
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=10)
        reader.join(timeout=2)
        for stream in (child.stdin, child.stdout, child.stderr):
            stream.close()


@pytest.mark.parametrize("generated", [False, True], ids=["checkout", "generated"])
def test_windows_installer_never_executes_candidate(tmp_path, generated):
    # A tiny native executable catches even a direct runtime invocation, while
    # PS1/CMD traps catch launcher invocation before it can reach the runtime.
    runtime = tmp_path / "trap-runtime"
    runtime.mkdir()
    marker = tmp_path / "candidate-executed"
    exe = str(runtime / "python.exe").replace("'", "''")
    quoted_marker = str(marker).replace("'", "''")
    literal = str(marker).replace('"', '""')
    result = _ps(tmp_path, f'''
Add-Type -OutputAssembly '{exe}' -OutputType ConsoleApplication -TypeDefinition @'
public static class ExecutionTrap {{
 public static int Main() {{ System.IO.File.WriteAllText(@"{literal}", "executed"); return 97; }}
}}
'@
''')
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    old = _upgrade_release(tmp_path, runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, runtime, _UPGRADE_NEW)
    archive = new / "acq-windows-x64.zip"
    with zipfile.ZipFile(archive) as z:
        contents = {name: z.read(name) for name in z.namelist()}
    contents["acq-python.ps1"] = (
        f"[IO.File]::WriteAllText('{quoted_marker}', 'executed'); exit 97\n"
    ).encode()
    contents["acq-python.cmd"] = f'@echo off\r\necho executed>"{marker}"\r\nexit /b 97\r\n'.encode()
    with zipfile.ZipFile(archive, "w") as z:
        for name, body in contents.items():
            z.writestr(name, body)
    (new / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in (archive, new / "provenance.json")))
    installer = ROOT / "install.ps1"
    if generated:
        from scripts.release_installers import generate
        spec = json.loads((ROOT / "installer/assets.json").read_text())
        for platform in spec["platforms"].values():
            path = new / platform["archive"]
            if not path.exists():
                path.write_bytes(b"unused non-Windows fixture")
        generate(new, _UPGRADE_NEW, "3" * 40)
        installer = new / "install.ps1"
    root = _upgrade_legacy(tmp_path, old)
    stable = tmp_path / "stable-bin/acq.cmd"
    stable.parent.mkdir()
    stable.write_bytes(b"unrelated stable command\r\n")
    before = _upgrade_snapshot(root)
    for _ in range(2):  # Fresh publication, then retained-file verification.
        args = ("-Channel", "python", "-Version", _UPGRADE_NEW, "-InstallDir", str(root),
                "-Source", str(new), "-Sha256", hashlib.sha256((new / "SHA256SUMS").read_bytes()).hexdigest(),
                "-Yes", "-NoPrereqCheck")
        result = _ps(tmp_path, _installer_diagnostic_script(args, installer))
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        assert not marker.exists()
        assert _upgrade_snapshot(root) == before
        assert stable.read_bytes() == b"unrelated stable command\r\n"
        assert (root / "bin/acq-python.ps1").read_bytes().startswith(
            f"# acq-preview-version={_UPGRADE_NEW}\r\n".encode())
        target = root.with_name(root.name + ".versions") / _UPGRADE_NEW
        for name, body in contents.items():
            assert (target / name).read_bytes() == body


@pytest.mark.parametrize("fault", ["archive-checksum", "provenance-checksum", "malformed-archive"])
def test_windows_unverified_or_malformed_upgrade_preserves_commands(tmp_path, fault):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "python.exe").write_bytes(b"not executed")
    old = _upgrade_release(tmp_path, runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    commands = {p.name: p.read_bytes() for p in (root / "bin").iterdir()}
    archive, provenance = new / "acq-windows-x64.zip", new / "provenance.json"
    if fault == "provenance-checksum":
        provenance.write_text("changed provenance")
    else:
        archive.write_bytes(b"not an archive")
        if fault == "malformed-archive":
            (new / "SHA256SUMS").write_text("".join(
                f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                for p in (archive, provenance)))
    result = _upgrade_install(root, new, _UPGRADE_NEW)
    assert result.returncode != 0
    if fault == "archive-checksum":
        assert b"SHA-256 verification failed" in result.stderr
    elif fault == "provenance-checksum":
        assert b"checksum mismatch for provenance.json" in result.stderr
    assert _upgrade_snapshot(root) == before
    assert {p.name: p.read_bytes() for p in (root / "bin").iterdir()} == commands
    assert not (root.with_name(root.name + ".versions") / _UPGRADE_NEW).exists()


def test_windows_switch_dry_run_describes_selection_without_execution(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "python.exe").write_bytes(b"not executed")
    old = _upgrade_release(tmp_path, runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    commands = {p.name: p.read_bytes() for p in (root / "bin").iterdir()}
    args = ("-Channel", "python", "-Version", _UPGRADE_NEW, "-InstallDir", str(root),
            "-Source", str(new), "-Yes", "-NoPrereqCheck", "-DryRun")
    result = _installer_entry(root, *args)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    output = result.stdout + result.stderr
    assert b"verify archive/provenance checksums and retained bytes" in output
    assert b"runtime acceptance is separate" in output
    assert b"validate real launcher" not in output
    assert _upgrade_snapshot(root) == before
    assert {p.name: p.read_bytes() for p in (root / "bin").iterdir()} == commands
    assert not (root.with_name(root.name + ".versions") / _UPGRADE_NEW).exists()


def test_windows_activation_checks_final_selector_bytes(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "python.exe").write_bytes(b"not executed")
    old = _upgrade_release(tmp_path, runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, runtime, _UPGRADE_NEW)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    # A no-op replacement must not produce a success announcement.
    result = _ps(tmp_path, _variables(root, new) + f"""
$Version='{_UPGRADE_NEW}'
function Set-PreviewOwnedShim {{ param($Path, $Expected, $Replacement) }}
try {{ Test-PreviewOwnership; Install-AcqZip; throw 'missing expected failure' }}
catch {{ if ($_.Exception.Message -notlike '*postcondition failed*') {{ throw }} }}
""")
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert (root / "bin/acq-python.cmd").read_bytes() == _LEGACY_CMD
    assert (root / "bin/acq-python.ps1").read_bytes() == _LEGACY_PS1
    assert _upgrade_snapshot(root) == before
