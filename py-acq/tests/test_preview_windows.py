"""Windows-native preview ownership and recovery at installer function seams.

Linux PowerShell can parse these paths but cannot prove Windows filesystem,
reparse-point or Windows PowerShell 5.1 argument behavior.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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
    """A cached native test runtime ZIP, not a supplier-runtime qualification claim."""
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
    return _upgrade_runtime_archive(runtime, runtime.with_suffix(".zip"))


def _upgrade_runtime_archive(runtime, archive):
    """Compress runtime files only; release-specific files must never enter the cache."""
    assert not (runtime / "fixture-release.txt").exists(), "reserved fixture version marker"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path in runtime.rglob("*"):
            if path.is_file():
                z.write(path, "py-acq/runtime/" + path.relative_to(runtime).as_posix())
    return archive


def _upgrade_release(tmp_path, runtime, version, *, fault=None, fixture_directory=None):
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
    if fixture_directory is not None:
        main = _probe_fixture_main(data, fault, fixture_directory)
    archive = release / "acq-windows-x64.zip"
    if runtime.is_dir():
        # Retain directory-based helper callers; native cases use the module ZIP.
        _upgrade_runtime_archive(runtime, archive)
    else:
        # A real copy, never a hard link: appending a case must not mutate the cache.
        shutil.copyfile(runtime, archive)
    with zipfile.ZipFile(archive, "a", compression=zipfile.ZIP_DEFLATED) as z:
        for name in ("acq", "acq.ps1", "acq-python.ps1", "acq-python.cmd"):
            body = (ROOT / name).read_bytes()
            if fault == "launcher" and name == "acq-python.ps1":
                body = b"exit 19\n"
            if fault == "cmd-report" and name == "acq-python.cmd":
                body = b"@echo off\r\necho {not json\r\nexit /b 0\r\n"
            if fault in ("cmd-held-stdout", "cmd-closed", "cmd-grandchild", "cmd-nonzero-descendant") and name == "acq-python.cmd":
                # Only the fixture launcher selects the adverse behavior. PS1
                # must complete first through the unmodified real launcher.
                assert body.count(b"setlocal") == 1
                body = body.replace(b"setlocal", b'setlocal\r\nset "ACQ_FIXTURE_CMD_FAULT=1"', 1)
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
def test_windows_invalid_upgrade_preserves_old_commands(tmp_path, upgrade_runtime, fault):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW, fault=fault)
    root = _upgrade_legacy(tmp_path, old)
    before = _upgrade_snapshot(root)
    result = _upgrade_install(root, new, _UPGRADE_NEW)
    assert result.returncode != 0
    assert b"non-identical existing preview file" not in result.stderr
    assert _upgrade_snapshot(root) == before
    for via in ("cmd", "ps1"):
        _upgrade_identity(root, _UPGRADE_OLD, via=via)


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


@pytest.fixture(params=["powershell51", "pwsh7"])
def probe_shell(request, pwsh_test_settings):
    if request.param == "powershell51":
        return Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    configured, required = pwsh_test_settings
    path = configured or shutil.which("pwsh")
    if not path:
        if required:
            pytest.fail("PowerShell 7 is required by ACQ_TEST_REQUIRE_PWSH")
        pytest.skip("PowerShell 7 is not installed")
    return Path(path).resolve()


class _FixtureJob:
    """Independent test containment; assignment precedes the file-gated script.

    Do not use the installer helper to clean up its own regression fixtures.
    Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION is 144 bytes, with the
    basic LimitFlags DWORD at offset 16; accounting ActiveProcesses is at 40.
    """

    def __init__(self):
        from ctypes import wintypes
        assert ctypes.sizeof(ctypes.c_void_p) == 8, "Windows x64 fixture required"
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            "QueryInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p], wintypes.BOOL),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(self.api, name)
            function.argtypes, function.restype = arguments, result
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ctypes.create_string_buffer(144)
        ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000
        if not self.api.SetInformationJobObject(self.handle, 9, limits, len(limits)):
            self.api.CloseHandle(self.handle)
            raise ctypes.WinError(ctypes.get_last_error())

    def active(self):
        accounting = ctypes.create_string_buffer(48)
        if not self.api.QueryInformationJobObject(self.handle, 1, accounting, len(accounting), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.c_uint32.from_buffer(accounting, 40).value

    def close(self):
        try:
            self.api.TerminateJobObject(self.handle, 1)
            deadline = time.monotonic() + 5
            while self.active() and time.monotonic() < deadline:
                time.sleep(.01)
            assert self.active() == 0, "independent fixture cleanup unconfirmed"
        finally:
            self.api.CloseHandle(self.handle)


class _LiveProbeDescendants(AssertionError):
    """The probe returned while its still-live supervisor owned descendants."""


def _bounded_probe_entry(tmp_path, shell, script, *, verify_before_exit=False):
    """No communicate/EOF wait; file-gated assignment and independent 55s watchdog."""
    gate = tmp_path / "start-probe"
    wrapper = tmp_path / "bounded-probe.ps1"
    quoted = str(gate).replace("'", "''")
    returned = tmp_path / "probe-returned"
    release = tmp_path / "release-supervisor"
    if verify_before_exit:
        # Keep the process holding the inner job handle alive. Its exit must not
        # supply the kill-on-close action that this oracle is meant to verify.
        script += f"""
[IO.File]::WriteAllText('{str(returned).replace("'", "''")}', 'returned')
$exitWait=[Diagnostics.Stopwatch]::StartNew()
while (-not [IO.File]::Exists('{str(release).replace("'", "''")}')) {{
 if ($exitWait.Elapsed.TotalSeconds -gt 10) {{ throw 'supervisor release timed out' }}
 Start-Sleep -Milliseconds 10
}}
"""
    wrapper.write_text(
        "$ErrorActionPreference='Stop'\n"
        "$wait=[Diagnostics.Stopwatch]::StartNew()\n"
        f"while (-not [IO.File]::Exists('{quoted}')) {{\n"
        " if ($wait.Elapsed.TotalSeconds -gt 10) { exit 98 }; Start-Sleep -Milliseconds 10\n"
        "}\n" + script, encoding="utf-8")
    job = _FixtureJob()
    child = None
    start = time.monotonic()
    out, err = tmp_path / "probe.out", tmp_path / "probe.err"
    try:
        with out.open("wb") as stdout, err.open("wb") as stderr:
            child = subprocess.Popen(
                [str(shell), "-NoLogo", "-NoProfile", "-File", str(wrapper)],
                stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                env=_windows_powershell_environment())
            if not job.api.AssignProcessToJobObject(job.handle, int(child._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
            gate.touch()
            if verify_before_exit:
                deadline = start + 55
                while not returned.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(.01)
                assert returned.exists(), "probe did not reach the live-supervisor handshake"
                assert child.poll() is None, "supervisor exited before descendant observation"
                # Job termination is asynchronous; permit one bounded reap turn.
                deadline = min(deadline, time.monotonic() + 1)
                active = job.active()
                while active != 1 and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(.01)
                    active = job.active()
                assert child.poll() is None, "supervisor exited during descendant observation"
                assert active >= 1, "outer job did not account for the live supervisor"
                if active > 1:
                    raise _LiveProbeDescendants(
                        f"probe returned with {active - 1} live descendants before supervisor exit")
                release.touch()
            child.wait(timeout=max(.01, start + 55 - time.monotonic()))
        elapsed = time.monotonic() - start
        # Before fixture cleanup: escaped inner-job descendants must fail the test.
        deadline = time.monotonic() + 1
        while job.active() and time.monotonic() < deadline:
            time.sleep(.01)
        assert job.active() == 0, "candidate returned with live descendants"
        with out.open("rb") as stream:
            output = stream.read(131072)
        with err.open("rb") as stream:
            error = stream.read(131072)
        return subprocess.CompletedProcess([], child.returncode, output, error), elapsed
    finally:
        try:
            job.close()
        finally:
            if child is not None and child.poll() is None:
                child.kill()  # Covers failure to assign the still-gated supervisor.
                child.wait(timeout=5)


def _probe_fixture_main(data, fault, directory):
    report = json.dumps({"schema_version": 1, "command": "version", "data": data})
    prefix = "import os, pathlib, subprocess, sys, time\n"
    if fault in ("cmd-held-stdout", "cmd-closed", "cmd-grandchild", "cmd-nonzero-descendant"):
        fault = fault.removeprefix("cmd-")
        prefix += ("if os.environ.get('ACQ_FIXTURE_CMD_FAULT') != '1':\n"
                   f" pathlib.Path({str(directory / 'ps1-succeeded')!r}).write_text('PS1')\n"
                   f" print({report!r}, flush=True)\n raise SystemExit(0)\n")
    if fault and fault.startswith("boundary-"):
        _, stream, size = fault.split("-")
        # Binary writes avoid CRT newline expansion; stdout remains one valid
        # JSON object even in the one-byte-overflow case.
        payload = report.encode() if stream == "stdout" else b""
        return (prefix + f"payload={payload!r} + b' ' * {int(size) - len(payload)}\n"
                + f"sys.{stream}.buffer.write(payload); sys.{stream}.flush()\n"
                + (f"print({report!r})\n" if stream == "stderr" else ""))
    if fault == "malformed":
        return prefix + "print('{not json}')\n"
    if fault == "multi":
        return prefix + f"print({report!r}); print({report!r})\n"
    if fault == "array":
        return prefix + f"print({('[' + report + ',' + report + ']')!r})\n"
    if fault in ("stdout", "stderr"):
        return prefix + f"sys.{fault}.write('x' * 65537); sys.{fault}.flush()\n"
    if fault in ("valid", "cmd-report"):
        # Exercise both streams near, but below, their independent limits.
        return (prefix + "assert sys.stdin.read() == '', 'stdin was not NUL'\n"
                + f"sys.stderr.write('e' * 60000)\nprint({report!r} + ' ' * 60000)\n")
    marker = directory / "descendant-ready"
    leaf = ("import os,pathlib,time; "
            f"pathlib.Path({str(marker)!r}).write_text(str(os.getpid())); time.sleep(90)")
    options = ", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL" if fault == "closed" else ""
    spawn = f"subprocess.Popen([sys.executable, '-I', '-c', {leaf!r}]{options})\n"
    if fault == "grandchild":
        middle = "import subprocess,sys; " + spawn
        spawn = f"subprocess.Popen([sys.executable, '-I', '-c', {middle!r}])\n"
    return (prefix + spawn + f"marker=pathlib.Path({str(marker)!r})\n"
            "deadline=time.monotonic()+5\n"
            "while not marker.exists() and time.monotonic()<deadline: time.sleep(.01)\n"
            "assert marker.exists(), 'descendant did not start'\n"
            f"print({report!r}, flush=True)\n"
            + ("raise SystemExit(23)\n" if fault == "nonzero-descendant" else ""))


@pytest.mark.parametrize("generated", [False, True], ids=["checkout", "generated"])
@pytest.mark.parametrize("fault", ["valid", "held-stdout", "closed", "grandchild",
                                  "nonzero-descendant", "stdout", "stderr", "malformed",
                                  "multi", "array", "cmd-report", "cmd-held-stdout", "cmd-closed",
                                  "cmd-grandchild", "cmd-nonzero-descendant",
                                  "boundary-stdout-65536", "boundary-stdout-65537",
                                  "boundary-stderr-65536", "boundary-stderr-65537"])
def test_windows_candidate_lifetime(tmp_path, upgrade_runtime, probe_shell, generated, fault):
    old = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_OLD)
    new = _upgrade_release(tmp_path, upgrade_runtime, _UPGRADE_NEW,
                           fault=fault, fixture_directory=tmp_path)
    root = _upgrade_legacy(tmp_path, old)
    before = {name: (root / "bin" / name).read_bytes() for name in ("acq-python.ps1", "acq-python.cmd")}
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
    args = ("-Channel", "python", "-Version", _UPGRADE_NEW, "-InstallDir", str(root),
            "-Source", str(new), "-Sha256", hashlib.sha256((new / "SHA256SUMS").read_bytes()).hexdigest(),
            "-Yes", "-NoPrereqCheck")
    result, elapsed = _bounded_probe_entry(
        tmp_path, probe_shell, _installer_diagnostic_script(args, installer))
    assert elapsed < 50, result.stderr.decode(errors="replace")
    if fault == "valid" or fault.endswith("-65536"):
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        assert (root / "bin/acq-python.ps1").read_bytes() != before["acq-python.ps1"]
    else:
        assert result.returncode != 0, result.stdout
        assert {name: (root / "bin" / name).read_bytes() for name in before} == before
        if fault.startswith("cmd-") and fault != "cmd-report":
            assert (tmp_path / "ps1-succeeded").read_text() == "PS1"
            fault = fault.removeprefix("cmd-")
        if fault in ("held-stdout", "closed", "grandchild"):
            assert (tmp_path / "descendant-ready").is_file()
            assert b"candidate launcher timed out" in result.stderr
            assert elapsed >= 30
        elif fault in ("stdout", "stderr"):
            assert f"{fault} exceeded 64 KiB".encode() in result.stderr
        elif fault.startswith("boundary-"):
            assert f"{fault.split('-')[1]} exceeded 64 KiB".encode() in result.stderr
        elif fault == "nonzero-descendant":
            assert (tmp_path / "descendant-ready").is_file()
            assert b"candidate launcher failed" in result.stderr
        elif fault == "malformed":
            assert b"candidate launcher returned malformed JSON" in result.stderr
        else:
            assert b"candidate launcher must return one report object" in result.stderr
        # Unconfirmed cleanup is never silently reported as an ordinary failure.
        assert b"cleanup unconfirmed" not in result.stderr, result.stderr


def test_windows_probe_setup_failure_restores_environment(tmp_path, probe_shell):
    installer = str(ROOT / "install.ps1").replace("'", "''")
    provenance = tmp_path / "provenance.json"
    provenance.write_text(json.dumps({"acq": {
        "acq_version": _UPGRADE_NEW, "source_revision": "3" * 40}}))
    quoted = str(provenance).replace("'", "''")
    code = f"""
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('{installer}',[ref]$tokens,[ref]$errors)
if ($errors.Count) {{ throw 'installer parse failed' }}
foreach ($node in $ast.EndBlock.Statements) {{
 if ($node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ne 'Invoke-StableBashInstall') {{
  . ([scriptblock]::Create($node.Extent.Text))
 }}
}}
$Version='{_UPGRADE_NEW}'
$names=@('ACQ_RUNTIME','ACQ_VERSION','ACQ_SOURCE_REVISION','PYTHONHOME','PYTHONPATH','PYTHONDONTWRITEBYTECODE')
foreach ($name in $names) {{ [Environment]::SetEnvironmentVariable($name,'fixture-original','Process') }}
function Initialize-PreviewProbe {{ throw 'injected setup failure' }}
try {{ Test-PreviewCandidateLauncher '{str(tmp_path).replace("'", "''")}' '{quoted}'; throw 'missing failure' }}
catch {{ if ($_.Exception.Message -ne 'injected setup failure') {{ throw }} }}
foreach ($name in $names) {{
 if ([Environment]::GetEnvironmentVariable($name,'Process') -cne 'fixture-original') {{ throw 'environment not restored' }}
}}
"""
    result, _ = _bounded_probe_entry(tmp_path, probe_shell, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def _replace_probe_once(source, before, after):
    assert source.count(before) == 1, f"probe fixture seam changed: {before}"
    return source.replace(before, after, 1)


def _instrumented_probe_source(installer, fault):
    """Transform ONLY a temporary test assembly, never the shipped installer.

    Native failures call Win32 with an intentionally invalid argument; the
    missing-job-close negative control additionally omits that disposal call.
    No replacement of Prepare/Run/Cleanup or fake native success is involved.
    Timing wrappers leave the real 30s/5s budgets and polling loops unchanged.
    Allocation wrappers track actual AllocHGlobal/FreeHGlobal calls, not GC.
    """
    source = installer.read_text().split("function Initialize-PreviewProbe {", 1)[1]
    source = source.split("@'\n", 1)[1].split("\n'@", 1)[0]
    source = _replace_probe_once(source, "namespace AcqPreview {", "namespace AcqProbeFixture {")
    mutations = {
        "attribute-init": (
            'InitializeProcThreadAttributeList(attributes, 2, 0, ref size)',
            'InitializeProcThreadAttributeList(attributes, 2, 1, ref size)'),
        "job-attribute": (
            'UpdateProcThreadAttribute(attributes, 0, new IntPtr(0x2000D)',
            'UpdateProcThreadAttribute(attributes, 0xFFFFFFFF, new IntPtr(0x2000D)'),
        "handle-attribute": (
            'UpdateProcThreadAttribute(attributes, 0, new IntPtr(0x20002)',
            'UpdateProcThreadAttribute(attributes, 0xFFFFFFFF, new IntPtr(0x20002)'),
        "pipe-setup": (
            'SetHandleInformation(output.Handle, 1, 0)',
            'SetHandleInformation(IntPtr.Zero, 1, 0)'),
        "resume": ('ResumeThread(process.Thread)', 'ResumeThread(IntPtr.Zero)'),
        "cleanup-unconfirmed": ('TerminateJobObject(job, 1);', 'TerminateJobObject(IntPtr.Zero, 1);'),
    }
    native_fault = "cleanup-unconfirmed" if fault == "missing-job-close" else fault
    if native_fault in mutations:
        source = _replace_probe_once(source, *mutations[native_fault])
    if fault == "missing-job-close":
        # Deliberate negative control: only a temporary test assembly leaks this
        # raw handle. The independent outer job must reap the retained child.
        source = _replace_probe_once(source, "Close(ref job);", "// fixture mutation: omit job close")
    assert source.count("Marshal.AllocHGlobal(") == 3
    assert source.count("Marshal.FreeHGlobal(") == 3
    source = source.replace("Marshal.AllocHGlobal(", "FixtureAlloc(")
    source = source.replace("Marshal.FreeHGlobal(", "FixtureFree(")
    source = _replace_probe_once(source, "attributesReady = true;", "attributesReady = true; FixtureLists++;")
    source = _replace_probe_once(source,
        "if (attributesReady) DeleteProcThreadAttributeList(attributes);",
        "if (attributesReady) { DeleteProcThreadAttributeList(attributes); FixtureLists--; }")
    source = _replace_probe_once(source, "Check(CreateProcessW(program,", "FixtureCreates++;\n            Check(CreateProcessW(program,")
    source = _replace_probe_once(source, "string Observe(Stopwatch clock) {", "string ObserveCore(Stopwatch clock) {")
    source = _replace_probe_once(source, "bool Cleanup() {", "bool CleanupCore() {")
    source = _replace_probe_once(source, "public sealed class CandidateProbe : IDisposable {", """
    public sealed class CandidateProbe : IDisposable {
        public static int FixtureAllocations, FixtureLists, FixtureCreates;
        public static long FixtureObserveMs, FixtureCleanupMs;
        static IntPtr FixtureAlloc(int size) { return FixtureAlloc(new IntPtr(size)); }
        static IntPtr FixtureAlloc(IntPtr size) {
            IntPtr value = Marshal.AllocHGlobal(size); FixtureAllocations++; return value;
        }
        static void FixtureFree(IntPtr value) { Marshal.FreeHGlobal(value); FixtureAllocations--; }
        string Observe(Stopwatch clock) {
            Stopwatch measured = Stopwatch.StartNew();
            try { return ObserveCore(clock); }
            finally { FixtureObserveMs = measured.ElapsedMilliseconds; }
        }
        bool Cleanup() {
            Stopwatch measured = Stopwatch.StartNew();
            try { return CleanupCore(); }
            finally { FixtureCleanupMs = measured.ElapsedMilliseconds; }
        }
""")
    return source


def _probe_assembly_prelude(tmp_path, fault, installer=None):
    assembly = tmp_path / "fixture-probe.cs"
    assembly.write_text(_instrumented_probe_source(installer or ROOT / "install.ps1", fault))
    quoted = str(assembly).replace("'", "''")
    return f"""
Add-Type -TypeDefinition ([IO.File]::ReadAllText('{quoted}'))
function Assert-ProbeStorageReleased {{
 if ([AcqProbeFixture.CandidateProbe]::FixtureAllocations -ne 0 -or
     [AcqProbeFixture.CandidateProbe]::FixtureLists -ne 0) {{ throw 'native attribute storage leaked' }}
}}
function Get-FixtureHandles {{
 $process=[Diagnostics.Process]::GetCurrentProcess()
 try {{ $process.Refresh(); return $process.HandleCount }} finally {{ $process.Dispose() }}
}}
"""


@pytest.mark.parametrize("fault,category,creates", [
    ("pipe-setup", "private stdout reader", 0),
    ("attribute-init", "attribute list", 0),
    ("job-attribute", "job-list attribute", 0),
    ("handle-attribute", "handle-list attribute", 0),
    ("creation", "contained process creation", 1),
    ("resume", "resume thread", 1),
])
def test_windows_probe_native_setup_failures_release_partial_resources(
        tmp_path, probe_shell, fault, category, creates):
    marker = tmp_path / "candidate-executed"
    program = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
    if fault == "creation":
        program = tmp_path / "nonexistent-program.exe"
    # The resume failure has a real atomically contained, suspended process.
    # Every other failure is before successful creation. None may touch marker.
    arguments = f'/d /s /c "echo executed>"{marker}""'
    prelude = _probe_assembly_prelude(tmp_path, fault)
    code = prelude + f"""
$program='{str(program).replace("'", "''")}'
$arguments='{arguments.replace("'", "''")}'
$directory='{str(tmp_path).replace("'", "''")}'
function Invoke-ExpectedFailure {{
 try {{
  [void][AcqProbeFixture.CandidateProbe]::Run($program,$arguments,$directory)
  throw 'expected native failure missing'
 }} catch {{
  $cause=$_.Exception.GetBaseException()
  if ($cause -isnot [ComponentModel.Win32Exception] -or $cause.NativeErrorCode -eq 0 -or
      $cause.Message -notlike '*candidate probe {category}*') {{ throw }}
 }}
 Assert-ProbeStorageReleased
}}
1..4 | ForEach-Object {{ Invoke-ExpectedFailure }}
[GC]::Collect(); [GC]::WaitForPendingFinalizers()
$before=Get-FixtureHandles
1..20 | ForEach-Object {{ Invoke-ExpectedFailure }}
[GC]::Collect(); [GC]::WaitForPendingFinalizers()
$after=Get-FixtureHandles
if ($after -gt $before+2) {{ throw "native setup leaked handles: $before -> $after" }}
if ([AcqProbeFixture.CandidateProbe]::FixtureCreates -ne {24 * creates}) {{ throw 'unexpected creation path' }}
if ([IO.File]::Exists('{str(marker).replace("'", "''")}')) {{ throw 'candidate executed before setup finished' }}
"""
    result, _ = _bounded_probe_entry(tmp_path, probe_shell, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert not marker.exists()


def test_windows_probe_repeated_success_and_failure_do_not_leak_handles(tmp_path, probe_shell):
    prelude = _probe_assembly_prelude(tmp_path, "none")
    code = prelude + f"""
$program=Join-Path $env:SystemRoot 'System32\\cmd.exe'
$directory='{str(tmp_path).replace("'", "''")}'
function Invoke-ProbePair {{
 $output=[AcqProbeFixture.CandidateProbe]::Run($program,'/d /c echo fixture-success',$directory)
 if ($output.Trim() -cne 'fixture-success') {{ throw 'success output changed' }}
 try {{
  [void][AcqProbeFixture.CandidateProbe]::Run($program,'/d /c exit 23',$directory)
  throw 'nonzero exit accepted'
 }} catch {{ if ($_.Exception.GetBaseException().Message -cne 'candidate launcher failed') {{ throw }} }}
 Assert-ProbeStorageReleased
}}
1..4 | ForEach-Object {{ Invoke-ProbePair }}
[GC]::Collect(); [GC]::WaitForPendingFinalizers()
$before=Get-FixtureHandles
1..20 | ForEach-Object {{ Invoke-ProbePair }}
[GC]::Collect(); [GC]::WaitForPendingFinalizers()
$after=Get-FixtureHandles
if ($after -gt $before+2) {{ throw "probe leaked handles: $before -> $after" }}
if ([AcqProbeFixture.CandidateProbe]::FixtureCreates -ne 48) {{ throw 'probe did not repeat' }}
"""
    result, _ = _bounded_probe_entry(tmp_path, probe_shell, code)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


@pytest.mark.parametrize("fault", ["timeout", "cleanup-unconfirmed", "missing-job-close"])
def test_windows_probe_phase_deadlines_and_unconfirmed_cleanup(tmp_path, probe_shell, fault):
    candidate_script = tmp_path / "native-candidate.py"
    marker = tmp_path / "native-candidate-started"
    if fault == "timeout":
        body = f"import pathlib,time\npathlib.Path({str(marker)!r}).touch()\ntime.sleep(90)\n"
    else:
        # The direct child fails but a closed-stdio descendant stays alive. The
        # test-only invalid TerminateJobObject handle forces real cleanup to run
        # out its budget; production Dispose must still kill on job close.
        leaf = f"import pathlib,time; pathlib.Path({str(marker)!r}).touch(); time.sleep(90)"
        body = ("import pathlib,subprocess,sys,time\n"
                f"subprocess.Popen([sys.executable,'-I','-c',{leaf!r}], stdin=subprocess.DEVNULL, "
                "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                "deadline=time.monotonic()+5\n"
                f"while not pathlib.Path({str(marker)!r}).exists() and time.monotonic()<deadline: time.sleep(.01)\n"
                "raise SystemExit(23)\n")
    candidate_script.write_text(body)
    prelude = _probe_assembly_prelude(tmp_path, fault)
    category = "candidate launcher timed out" if fault == "timeout" else "candidate launcher cleanup unconfirmed; activation refused"
    code = prelude + f"""
$program='{str(Path(sys.executable).resolve()).replace("'", "''")}'
$arguments='-I "{str(candidate_script).replace("'", "''")}"'
$directory='{str(tmp_path).replace("'", "''")}'
try {{
 [void][AcqProbeFixture.CandidateProbe]::Run($program,$arguments,$directory)
 throw 'expected bounded failure missing'
}} catch {{ if ($_.Exception.GetBaseException().Message -cne '{category}') {{ throw }} }}
Assert-ProbeStorageReleased
@{{observe_ms=[AcqProbeFixture.CandidateProbe]::FixtureObserveMs;
   cleanup_ms=[AcqProbeFixture.CandidateProbe]::FixtureCleanupMs}} | ConvertTo-Json -Compress
"""
    if fault == "missing-job-close":
        # Require the precise live-descendant rejection, not a compiler failure,
        # setup failure, missing handshake, or watchdog expiration. The harness
        # finally block still terminates and confirms the independent outer job.
        with pytest.raises(_LiveProbeDescendants, match="live descendants before supervisor exit"):
            _bounded_probe_entry(tmp_path, probe_shell, code, verify_before_exit=True)
        assert marker.exists()
        assert (tmp_path / "probe-returned").exists()
        assert not (tmp_path / "release-supervisor").exists()
        return
    result, _ = _bounded_probe_entry(tmp_path, probe_shell, code, verify_before_exit=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert marker.exists(), "failure occurred before the native fixture executed"
    timing = json.loads(result.stdout)
    # Small scheduler allowance, not the installer's overall 50s watchdog.
    if fault == "timeout":
        assert 29500 <= timing["observe_ms"] < 32000, timing
        assert 0 <= timing["cleanup_ms"] < 6000, timing
    else:
        assert 0 <= timing["observe_ms"] < 10000, timing
        assert 5000 <= timing["cleanup_ms"] < 6000, timing
