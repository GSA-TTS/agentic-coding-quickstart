"""Windows PowerShell child isolation, independently of native filesystem tests."""

from test_preview_windows import _ps, _windows_powershell_environment


def test_windows_powershell_child_discards_parent_module_search_path(monkeypatch):
    monkeypatch.setenv("PSModulePath", "parent-powershell-seven-modules")
    monkeypatch.setenv("ACQ_ENV_SENTINEL", "preserve")
    child = _windows_powershell_environment()
    assert "PSModulePath" not in child
    assert child["ACQ_ENV_SENTINEL"] == "preserve"
    assert _windows_powershell_environment() is not child


def test_native_harness_loads_child_builtin_modules_before_installer(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    monkeypatch.setenv("SystemRoot", str(tmp_path / "windows"))
    monkeypatch.setenv("PSModulePath", "parent-powershell-seven-modules")
    observed = {}

    def capture(command, **options):
        observed.update(options)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", capture)
    _ps(tmp_path, "throw 'not executed by this capture test'")
    script = (tmp_path / "case.ps1").read_text()
    assert "PSModulePath" not in observed["env"]
    utility = "Modules\\Microsoft.PowerShell.Utility\\Microsoft.PowerShell.Utility.psd1"
    archive = "Modules\\Microsoft.PowerShell.Archive\\Microsoft.PowerShell.Archive.psd1"
    assert utility in script and archive in script
    assert script.index("Import-Module") < script.index("$ast=")
    assert "-ErrorAction Stop" in script
