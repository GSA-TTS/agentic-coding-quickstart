@echo off
setlocal
set "ACQ_IMPL=python"
if not defined SystemRoot (
  echo acq-python: SystemRoot is not set; cannot locate Windows PowerShell 1>&2
  exit /b 1
)
set "NoDefaultCurrentDirectoryInExePath=1"
set "ACQ_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%ACQ_POWERSHELL%" (
  echo acq-python: Windows PowerShell not found at "%ACQ_POWERSHELL%" 1>&2
  exit /b 1
)
"%ACQ_POWERSHELL%" -NoLogo -NoProfile -File "%~dp0acq.ps1" %*
exit /b %errorlevel%
