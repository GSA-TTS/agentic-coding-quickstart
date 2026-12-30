# install.ps1 - user-scoped installer for the acq v1 Python replacement (ADR-0060).
#
# Downloads the checksum-verified Windows release archive (acq-windows-x64.zip —
# the enumerated offline asset set: readable source + bundled Python.org embedded
# runtime + exact-hash wheelhouse + launcher scripts + SHA256SUMS + provenance),
# extracts it under LOCALAPPDATA, and offers to put it on the user PATH.
#
# Guarantees (ADR-0060, ADR-0056):
#   * dry-run       -DryRun            prints actions, makes no writes, no network
#   * consent       PATH edits are consent-gated (default NO; -Yes skips)
#   * checksum      the zip is verified against SHA256SUMS; mismatch fails closed
#   * user-scope    installs only under LOCALAPPDATA; never elevates
#   * update        re-running against a pinned, checksum-verified release is the
#                   only update path — there is no `acq update` command
#
# Windows x64 only (ADR-0060 platform matrix). Windows ARM64 is out of scope.

[CmdletBinding()]
param(
    [string]$Version = "4.3.0", # x-release-please-version
    [string]$InstallDir = "",
    [string]$Source = "",
    [string]$Channel = $(if ($null -ne $env:ACQ_INSTALL_CHANNEL) { $env:ACQ_INSTALL_CHANNEL } else { 'bash' }),
    [string]$PackageUrl = "",
    [string]$MsbPackageId = $env:ACQ_MSB_WINGET_ID,
    [switch]$NoMsb,
    [switch]$NoPath,
    [switch]$RemovePreview,
    [string]$Sha256 = "",
    [switch]$NoAttestation,
    [switch]$NoPrereqCheck,
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$Help
)


function Invoke-StableBashInstall {
# install.ps1 - Windows preview installer for acq.
#
# This installer keeps Windows support deliberately scoped: it installs the acq
# release zip and uses Git Bash to run the existing Bash implementation. It does
# not elevate PowerShell, enable Windows features, or reboot the machine.

[CmdletBinding()]
param(
    [string]$Version = "4.3.0", # x-release-please-version
    [string]$InstallDir = "",
    [string]$PackageUrl = "",
    [string]$Sha256 = "",
    [string]$MsbPackageId = $env:ACQ_MSB_WINGET_ID,
    [switch]$NoMsb,
    [switch]$NoPath,
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$Help
)

$ErrorActionPreference = "Stop"
$ReleaseBaseUrl = "https://github.com/GSA-TTS/agentic-coding-quickstart/releases/download/v$Version"
$PackageName = "acq-windows-x64.zip"

# msb version policy. Keep in lockstep with install.sh and acq.backends/msb.sh:
# a drift here means Windows accepts an msb the rest of acq refuses.
#
# 0.7.0 through 0.7.2 migrate 0.6.x sandbox state one-way, into a form the 0.6.x
# line cannot read. 0.7.3 carries the upstream compatibility fix; acq installs a
# newer fixed release by default. See ADR-0032.
$MsbMinVersion = "0.6.9"
$MsbPinnedVersion = "0.8.4"
$MsbRollbackVersion = "0.6.18"
$MsbBlockedVersionMin = "0.7.0"
$MsbBlockedVersionMax = "0.7.2"
$MsbFixedVersion = "0.7.3"

$MsbReleaseBaseUrl = "https://github.com/superradcompany/microsandbox/releases/download"

function Get-DefaultInstallDir {
    if ($env:LOCALAPPDATA) {
        return (Join-Path $env:LOCALAPPDATA "Programs\acq")
    }

    if ($Help -or $DryRun) {
        return (Join-Path ([System.IO.Path]::GetTempPath()) "acq-preview-install")
    }

    throw "LOCALAPPDATA is not set. install.ps1 must run on Windows unless -DryRun is used."
}

function Show-Usage {
    @"
install.ps1 - install acq for Windows preview hosts

Usage:
  irm https://github.com/GSA-TTS/agentic-coding-quickstart/releases/download/v$Version/install.ps1 | iex
  .\install.ps1 [-Version <version>] [-InstallDir <path>] [-NoMsb] [-DryRun] [-Yes]

Options:
  -Version <version>      Release version to install. Default: $Version
  -InstallDir <path>      User-writable install location. Default: $InstallDir
  -PackageUrl <url>       Override the acq zip URL. Requires -Sha256 for verification.
  -Sha256 <hash>          Expected SHA-256 for -PackageUrl.
  -MsbPackageId <id>      Optional WinGet package ID for msb when available.
  -NoMsb                 Do not install the msb runtime.
  -NoPath                Do not offer to add acq to the user PATH.
  -DryRun                Print actions without making changes.
  -Yes                   Assume yes for consent prompts.
  -Help                  Show this help.

The installer does not elevate, enable Windows features, or reboot. Windows
Hypervisor Platform must already be enabled.

msb versions: acq accepts $MsbMinVersion up to (not including) $MsbBlockedVersionMin, and
$MsbFixedVersion or newer. msb $MsbBlockedVersionMin-$MsbBlockedVersionMax migrate 0.6.x sandbox state one-way and are
refused. When msb is missing, this installs the pinned $MsbPinnedVersion from its
checksum-verified release bundle rather than the upstream one-line installer,
which always resolves to the newest release.
"@
}

function Write-Step {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "==> $Message"
}

function Write-Warn {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Warning $Message
}

function Confirm-Action {
    param([Parameter(Mandatory = $true)][string]$Prompt)

    if ($Yes) {
        return $true
    }

    $answer = Read-Host "$Prompt [y/N]"
    return $answer -match '^(y|yes)$'
}

function Invoke-InstallCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Description,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    if ($DryRun) {
        Write-Host "  [dry-run] $Description"
        return
    }

    & $Command
}

function Assert-WindowsHost {
    if ($DryRun) {
        Write-Host "  [dry-run] check host is Windows"
        return
    }

    if ([System.Environment]::OSVersion.Platform -ne [System.PlatformID]::Win32NT) {
        throw "install.ps1 is only supported on Windows preview hosts."
    }
}

function Test-WhpEnabled {
    # The WHP optional-feature flag is not a reliable readiness signal: it is not
    # readable without elevation, and on hosts where the Windows hypervisor is
    # already running (WSL2 / VirtualMachine Platform, VBS, or a virtualized guest)
    # the WHP user-mode API works even when the feature still reports Disabled.
    # Probe the API the way msb does - WHvCreatePartition needs no elevation and
    # reflects whether WHP is actually usable. Returns $true / $false when a
    # verdict is possible, and $null when the state stays undetermined.
    try {
        if (-not ("Whp.Capability" -as [type])) {
            Add-Type -Namespace Whp -Name Capability -MemberDefinition @'
[DllImport("WinHvPlatform.dll")]
public static extern int WHvCreatePartition(out System.IntPtr Partition, uint Access);
[DllImport("WinHvPlatform.dll")]
public static extern int WHvDeletePartition(System.IntPtr Partition);
'@
        }
        $partition = [System.IntPtr]::Zero
        if ([Whp.Capability]::WHvCreatePartition([ref]$partition, 0) -eq 0) {
            [void][Whp.Capability]::WHvDeletePartition($partition)
            return $true
        }
        return $false
    }
    catch {
        # The API probe could not load; fall back to the feature state where the
        # optional-feature check is readable at all (an elevated shell).
    }

    try {
        $dism = Get-Command dism.exe -ErrorAction SilentlyContinue
        if ($null -ne $dism) {
            $output = & $dism.Source /online /Get-FeatureInfo /FeatureName:HypervisorPlatform 2>&1
            if ($LASTEXITCODE -eq 0) {
                $text = $output -join "`n"
                if ($text -match 'State\s*:\s*Enabled') { return $true }
                if ($text -match 'State\s*:\s*Disabled') { return $false }
            }
        }

        $featureCmd = Get-Command Get-WindowsOptionalFeature -ErrorAction SilentlyContinue
        if ($null -ne $featureCmd) {
            $feature = Get-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -ErrorAction Stop
            return $feature.State -eq "Enabled"
        }
    }
    catch {
        # Not elevated, so the feature state is unreadable; leave WHP undetermined.
    }

    return $null
}

function Assert-WhpEnabled {
    if ($DryRun) {
        Write-Host "  [dry-run] check Windows Hypervisor Platform is enabled"
        return
    }

    $result = Test-WhpEnabled
    if ($null -eq $result) {
        Write-Warn "Could not verify Windows Hypervisor Platform directly. 'msb doctor' will confirm host readiness before the first sandbox starts."
        return
    }

    if (-not $result) {
        throw "Windows Hypervisor Platform is not enabled. Enable it through your device or enterprise administrator, reboot if required, then re-run this installer."
    }
}

function Test-IsWslShim {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not $env:SystemRoot) {
        return $false
    }

    $full = [System.IO.Path]::GetFullPath($Path)
    foreach ($name in @("System32\bash.exe", "SysWOW64\bash.exe")) {
        if ($full -eq [System.IO.Path]::GetFullPath((Join-Path $env:SystemRoot $name))) {
            return $true
        }
    }

    return $false
}

function Find-GitBash {
    # Prefer Git for Windows' known install locations. A PATH lookup for bash.exe
    # often resolves to C:\Windows\System32\bash.exe - the WSL interop shim, not
    # Git Bash - so only fall back to PATH once those locations are exhausted, and
    # never accept the shim (it would run acq inside a WSL distro, where the
    # Windows msb.exe and this checkout's paths do not exist).
    $candidates = @(
        "$env:ProgramFiles\Git\bin\bash.exe",
        "$env:ProgramFiles\Git\usr\bin\bash.exe",
        "${env:ProgramFiles(x86)}\Git\bin\bash.exe",
        "${env:ProgramFiles(x86)}\Git\usr\bin\bash.exe",
        "$env:LocalAppData\Programs\Git\bin\bash.exe",
        "$env:LocalAppData\Programs\Git\usr\bin\bash.exe"
    )

    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }

    $fromPath = Get-Command bash.exe -ErrorAction SilentlyContinue
    if ($null -ne $fromPath -and -not (Test-IsWslShim -Path $fromPath.Source)) {
        return $fromPath.Source
    }

    return $null
}

function Install-WinGetPackage {
    param(
        [Parameter(Mandatory = $true)][string]$Id,
        [Parameter(Mandatory = $true)][string]$Name
    )

    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($null -eq $winget) {
        throw "WinGet is required to install $Name automatically, but winget.exe was not found."
    }

    Invoke-InstallCommand "winget install --id $Id --exact" {
        & $winget.Source install --id $Id --exact --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) {
            throw "WinGet failed to install $Name ($Id)."
        }
    }
}

function Compare-MsbVersion {
    # Returns -1/0/1 comparing two dotted versions by numeric component. Hand-rolled
    # rather than [version] so a build suffix (0.6.18-rc1) cannot throw a parse error
    # mid-install; the numeric prefix of each component is what matters here.
    param(
        [Parameter(Mandatory = $true)][string]$Left,
        [Parameter(Mandatory = $true)][string]$Right
    )

    $l = $Left.Split(".")
    $r = $Right.Split(".")
    for ($i = 0; $i -lt 3; $i++) {
        $lp = 0; $rp = 0
        if ($i -lt $l.Count -and $l[$i] -match '^(\d+)') { $lp = [int]$Matches[1] }
        if ($i -lt $r.Count -and $r[$i] -match '^(\d+)') { $rp = [int]$Matches[1] }
        if ($lp -gt $rp) { return 1 }
        if ($lp -lt $rp) { return -1 }
    }
    return 0
}

function Test-MsbVersionBlocked {
    param([Parameter(Mandatory = $true)][string]$MsbVersion)

    return ((Compare-MsbVersion -Left $MsbVersion -Right $MsbBlockedVersionMin) -ge 0) -and
           ((Compare-MsbVersion -Left $MsbVersion -Right $MsbBlockedVersionMax) -le 0)
}

function Test-MsbVersionFinal {
    param([Parameter(Mandatory = $true)][string]$MsbVersion)

    return -not ($MsbVersion -match '[-+]')
}

function Test-MsbVersion {
    param([string]$Text)
    if ($Text -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') { return $false }
    if ((Compare-MsbVersion -Left $Text -Right $MsbMinVersion) -lt 0) { return $false }
    if (Test-MsbVersionBlocked -MsbVersion $Text) { return $false }
    return ($Text -eq $MsbPinnedVersion -or (Compare-MsbVersion -Left $Text -Right '0.7.7') -le 0)
}

function Get-MsbVersion {
    param([Parameter(Mandatory = $true)][string]$MsbPath)

    try {
        $output = & $MsbPath --version 2>&1
    }
    catch {
        return ""
    }
    if ($LASTEXITCODE -ne 0) {
        return ""
    }

    $match = [regex]::Match(($output -join " "), '\d+\.\d+(\.\d+)?([+-]\S*)?')
    if ($match.Success) {
        return $match.Value
    }
    return ""
}

function Get-MsbInstallRoot {
    # Mirrors msb's own resolution: a non-empty MSB_HOME is used verbatim (no
    # .microsandbox suffix appended), otherwise %USERPROFILE%\.microsandbox.
    if (-not [string]::IsNullOrWhiteSpace($env:MSB_HOME)) {
        return [System.IO.Path]::GetFullPath($env:MSB_HOME)
    }
    if ([string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
        return (Join-Path ([System.IO.Path]::GetTempPath()) ".microsandbox")
    }
    return [System.IO.Path]::GetFullPath((Join-Path $env:USERPROFILE ".microsandbox"))
}

function Get-MsbBundleName {
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ([string]::IsNullOrWhiteSpace($arch)) { $arch = "AMD64" }
    switch -Regex ($arch.ToUpperInvariant()) {
        "^(ARM64|AARCH64)$" { return "microsandbox-windows-aarch64.zip" }
        "^(AMD64|X64|X86_64)$" { return "microsandbox-windows-x86_64.zip" }
        default { return "" }
    }
}

function Install-MsbPinned {
    # Install an exact msb from its release bundle, verified against that release's
    # published checksums.sha256.
    #
    # This deliberately does NOT call upstream's Windows installer. That script
    # resolves the version from releases/latest, and while it does honor an
    # MSB_INSTALL_VERSION override, driving it would mean piping a remote script
    # into Invoke-Expression and trusting it to respect an environment variable we
    # cannot verify from here. The bundle is two files (msb.exe, libkrunfw.dll), so
    # placing them directly is both simpler and checkable.
    param([Parameter(Mandatory = $true)][string]$MsbVersion)

    $bundle = Get-MsbBundleName
    if (-not $bundle) {
        throw "No msb bundle is published for this Windows architecture ($env:PROCESSOR_ARCHITECTURE). Install msb $MsbVersion manually, then re-run this installer."
    }

    $baseUrl = "$MsbReleaseBaseUrl/v$MsbVersion"
    $installRoot = Get-MsbInstallRoot
    $binDir = Join-Path $installRoot "bin"
    $libDir = Join-Path $installRoot "lib"

    Write-Host "  Installing msb $MsbVersion from $baseUrl/$bundle"
    Write-Host "  (verified against that release's checksums.sha256)"

    if ($DryRun) {
        Write-Host "  [dry-run] download $baseUrl/$bundle and checksums.sha256"
        Write-Host "  [dry-run] verify SHA-256, expand, install msb.exe and libkrunfw.dll into $installRoot"
        return
    }

    $tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("acq-msb-" + [guid]::NewGuid().ToString("N"))
    try {
        New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
        $zipPath = Join-Path $tmpRoot $bundle
        $sumsPath = Join-Path $tmpRoot "checksums.sha256"

        Invoke-WebRequest -Uri "$baseUrl/$bundle" -OutFile $zipPath
        Invoke-WebRequest -Uri "$baseUrl/checksums.sha256" -OutFile $sumsPath

        $expected = ""
        foreach ($line in (Get-Content -LiteralPath $sumsPath)) {
            if ($line -match "^([0-9a-fA-F]{64})\s+\*?$([regex]::Escape($bundle))\s*$") {
                $expected = $Matches[1].ToLowerInvariant()
                break
            }
        }
        if (-not $expected) {
            throw "checksums.sha256 for msb $MsbVersion has no entry for $bundle."
        }

        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()
        if ($actual -ne $expected) {
            throw "SHA-256 verification failed for $bundle. Expected $expected, got $actual."
        }
        Write-Host "  verified $bundle SHA-256: $actual"

        $extractDir = Join-Path $tmpRoot "extract"
        Expand-Archive -LiteralPath $zipPath -DestinationPath $extractDir -Force

        $msbSource = Join-Path $extractDir "msb.exe"
        $libSource = Join-Path $extractDir "libkrunfw.dll"
        if (-not (Test-Path -LiteralPath $msbSource -PathType Leaf)) {
            throw "release bundle is missing msb.exe"
        }
        if (-not (Test-Path -LiteralPath $libSource -PathType Leaf)) {
            throw "release bundle is missing libkrunfw.dll"
        }

        New-Item -ItemType Directory -Force -Path $binDir | Out-Null
        New-Item -ItemType Directory -Force -Path $libDir | Out-Null

        # Windows cannot overwrite a running image. Fail with a clear instruction
        # rather than a sharing violation from the middle of a copy.
        foreach ($target in @((Join-Path $binDir "msb.exe"), (Join-Path $binDir "microsandbox.exe"))) {
            if (Test-Path -LiteralPath $target -PathType Leaf) {
                try {
                    $stream = [System.IO.File]::Open($target, "Open", "ReadWrite", "None")
                    $stream.Close()
                }
                catch {
                    throw "$target is in use. Stop running sandboxes ('msb ls', then 'msb stop <name>'), close other msb processes, and re-run this installer."
                }
            }
        }

        Copy-Item -LiteralPath $msbSource -Destination (Join-Path $binDir "msb.exe") -Force
        Copy-Item -LiteralPath $msbSource -Destination (Join-Path $binDir "microsandbox.exe") -Force
        Copy-Item -LiteralPath $libSource -Destination (Join-Path $libDir "libkrunfw.dll") -Force

        Write-Host "  Installed msb $MsbVersion to $(Join-Path $binDir 'msb.exe')"
        Add-UserPath -Directory $binDir
    }
    finally {
        Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Assert-MsbSupported {
    # Existing binaries use catalog admission; installation must yield the exact
    # pin, even when a different historically admitted binary shadows it on PATH.
    param([Parameter(Mandatory = $true)][string]$Context, [switch]$RequirePinned)

    if ($DryRun) { return }

    $msb = Get-Command msb.exe -ErrorAction SilentlyContinue
    if ($null -eq $msb) {
        throw "$Context, but msb.exe was not found on PATH. Open a new PowerShell window and re-run this installer."
    }

    $found = Get-MsbVersion -MsbPath $msb.Source
    if ($RequirePinned -and $found -cne $MsbPinnedVersion) {
        throw "$Context, but the active msb is $found at $($msb.Source); installation requires exact msb $MsbPinnedVersion. Another msb may be earlier on PATH."
    }
    if ((-not $found) -or (-not (Test-MsbVersionFinal -MsbVersion $found))) {
        throw "$Context, but msb.exe at $($msb.Source) did not report a supported final version."
    }
    if ((Compare-MsbVersion -Left $found -Right $MsbMinVersion) -lt 0) {
        throw "$Context, but the active msb is $found at $($msb.Source), older than the required $MsbMinVersion."
    }
    if (Test-MsbVersionBlocked -MsbVersion $found) {
        throw "$Context, but the active msb is $found at $($msb.Source), which acq refuses (msb $MsbBlockedVersionMin-$MsbBlockedVersionMax migrate 0.6.x sandbox state one-way). Another msb may be earlier on PATH."
    }
    if (-not (Test-MsbVersion $found)) {
        throw "Untested msb $found; catalog was not opened. Read-only diagnostic: msb --version. Do not auto-downgrade a migrated home. Restore a consistent pre-upgrade backup with its matching binary, or use the migrating binary for upstream-supported recovery. See ADR-0079."
    }

    Write-Host "  Active msb is $found ($($msb.Source))."
}

function Ensure-GitBash {
    $bash = Find-GitBash
    if ($null -ne $bash) {
        Write-Host "  Git Bash: $bash"
        return
    }

    Write-Step "Git Bash is not installed"
    if ($DryRun) {
        Write-Host "  [dry-run] would prompt to install Git for Windows with WinGet"
        return
    }

    if (-not (Confirm-Action "Install Git for Windows with WinGet now?")) {
        throw "Git Bash is required. Install Git for Windows, then re-run this installer."
    }

    Install-WinGetPackage -Id "Git.Git" -Name "Git for Windows"
    if (-not $DryRun -and $null -eq (Find-GitBash)) {
        throw "Git for Windows installed, but Git Bash was not found on PATH or in standard install locations. Open a new PowerShell window and re-run this installer."
    }
}

function Confirm-MsbBackup {
    param([Parameter(Mandatory = $true)][string]$Found)

    Write-Warn "Stop writers and take a consistent MSB_HOME backup first; native 0.8.4 session qualification is outstanding."
    # Match ordinary Confirm-Action consent, including explicit -Yes and dry runs.
    if (-not (Confirm-Action "Backup complete? Install exact msb $MsbPinnedVersion now?")) {
        throw "Leaving existing msb $Found and catalog untouched. Back up consistently, then install exact $MsbPinnedVersion. See ADR-0079."
    }
}

function Ensure-Msb {
    if ($NoMsb) {
        Write-Warn "Skipping msb install because -NoMsb was set."
        Write-Host "  acq accepts msb $MsbMinVersion up to (not including) $MsbBlockedVersionMin, and $MsbFixedVersion or newer."
        Write-Host "  Note: 'irm https://install.microsandbox.dev/windows | iex' installs whatever"
        Write-Host "  release is newest; set MSB_INSTALL_VERSION=v$MsbPinnedVersion to pin it."
        return
    }

    $msb = Get-Command msb.exe -ErrorAction SilentlyContinue
    if ($null -ne $msb) {
        $found = Get-MsbVersion -MsbPath $msb.Source

        if ((-not $found) -or (-not (Test-MsbVersionFinal -MsbVersion $found))) {
            throw "Unknown or non-final active msb; binary and catalog untouched. Read-only diagnostic: msb --version. Do not downgrade a migrated home. Restore a consistent pre-upgrade backup with its matching binary, or use the migrating binary for upstream-supported recovery. See ADR-0079."
        }

        if ((Compare-MsbVersion -Left $found -Right $MsbMinVersion) -lt 0) {
            Write-Step "The active msb version is too old"
            Write-Warn "Found msb $found at $($msb.Source). acq requires msb $MsbMinVersion or newer."
            if (-not (Confirm-Action "Install msb $MsbPinnedVersion now?")) {
                throw "acq requires msb $MsbMinVersion or newer. Install msb $MsbPinnedVersion, then re-run this installer."
            }
            Confirm-MsbBackup -Found $found
            Install-MsbPinned -MsbVersion $MsbPinnedVersion
            Assert-MsbSupported -Context "msb $MsbPinnedVersion was installed" -RequirePinned
            return
        }

        if (Test-MsbVersionBlocked -MsbVersion $found) {
            # A blocked msb may ALREADY have migrated the local sandbox catalog
            # one-way. Swapping the binary does not undo that, so this installer
            # does not try: the forward move to the fixed release is the one action
            # that is safe regardless of whether the catalog was migrated, since
            # the fixed line reads both old and migrated catalogs.
            Write-Step "The active msb version is blocked"
            Write-Warn "Found msb $found at $($msb.Source)."
            Write-Warn "acq refuses msb $MsbBlockedVersionMin-$MsbBlockedVersionMax because those releases migrate 0.6.x sandbox state one-way, into a form the 0.6.x line cannot read."
            Write-Host "  $MsbFixedVersion fixed the historical defect; the approved target is exact $MsbPinnedVersion."
            Confirm-MsbBackup -Found $found

            Install-MsbPinned -MsbVersion $MsbPinnedVersion
            Assert-MsbSupported -Context "exact msb $MsbPinnedVersion installation completed" -RequirePinned
            return
        }

        Assert-MsbSupported -Context "existing msb was probed without opening the catalog"
        Write-Host "  msb: $($msb.Source) (v$found)"
        return
    }

    Write-Step "msb is not installed"
    if ($DryRun) {
        if ($MsbPackageId) {
            Write-Host "  [dry-run] would prompt to install msb with WinGet package '$MsbPackageId'"
        }
        else {
            Write-Host "  [dry-run] would prompt to install pinned msb $MsbPinnedVersion from its verified release bundle"
        }
        return
    }

    if ($MsbPackageId) {
        if (-not (Confirm-Action "Install msb with WinGet package '$MsbPackageId' now?")) {
            throw "msb is required. Install msb, then re-run this installer."
        }
        Install-WinGetPackage -Id $MsbPackageId -Name "msb"
        # WinGet success does not prove the active binary matches our exact pin.
        Assert-MsbSupported -Context "WinGet installed msb" -RequirePinned
        return
    }

    if (-not (Confirm-Action "Install msb $MsbPinnedVersion now?")) {
        throw "msb is required. Install msb $MsbPinnedVersion, then re-run this installer."
    }

    Install-MsbPinned -MsbVersion $MsbPinnedVersion
    Assert-MsbSupported -Context "msb $MsbPinnedVersion was installed" -RequirePinned
}

function Get-ExpectedPackageHash {
    if ($Sha256) {
        return $Sha256.ToLowerInvariant()
    }

    if ($PackageUrl) {
        throw "-PackageUrl requires -Sha256 so the downloaded zip can be verified."
    }

    $sumsUrl = "$ReleaseBaseUrl/SHA256SUMS"
    $sums = Invoke-RestMethod $sumsUrl
    foreach ($line in ($sums -split "`n")) {
        if ($line -match "^([0-9a-fA-F]{64})\s+\*?$([regex]::Escape($PackageName))$") {
            return $Matches[1].ToLowerInvariant()
        }
    }

    throw "SHA256SUMS did not contain an entry for $PackageName."
}

function Install-AcqZip {
    $url = if ($PackageUrl) { $PackageUrl } else { "$ReleaseBaseUrl/$PackageName" }
    $tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("acq-install-" + [guid]::NewGuid().ToString("N"))
    $zipPath = Join-Path $tmpRoot $PackageName
    $extractDir = Join-Path $tmpRoot "extract"

    try {
        Invoke-InstallCommand "download $url" {
            New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
            Invoke-WebRequest -Uri $url -OutFile $zipPath
        }

        if (-not $DryRun) {
            $expected = Get-ExpectedPackageHash
            $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()
            if ($actual -ne $expected) {
                throw "SHA-256 verification failed for $PackageName. Expected $expected, got $actual."
            }
            Write-Host "  verified $PackageName SHA-256: $actual"
        }

        Invoke-InstallCommand "expand $zipPath to $InstallDir" {
            Expand-Archive -LiteralPath $zipPath -DestinationPath $extractDir -Force
            $sourceDir = $extractDir
            if (-not (Test-Path -LiteralPath (Join-Path $sourceDir "acq") -PathType Leaf)) {
                $children = Get-ChildItem -LiteralPath $extractDir -Directory
                if ($children.Count -eq 1 -and (Test-Path -LiteralPath (Join-Path $children[0].FullName "acq") -PathType Leaf)) {
                    $sourceDir = $children[0].FullName
                }
            }
            if (-not (Test-Path -LiteralPath (Join-Path $sourceDir "acq") -PathType Leaf)) {
                throw "Downloaded package does not contain the acq entry point."
            }

            New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
            foreach ($item in @("acq", "acq.backends", "acq.cmd", "acq.ps1", "install.ps1", "README.md", "LICENSE", "package.json", "scripts")) {
                $src = Join-Path $sourceDir $item
                if (Test-Path -LiteralPath $src) {
                    $dst = Join-Path $InstallDir $item
                    if (Test-Path -LiteralPath $dst) {
                        Remove-Item -LiteralPath $dst -Recurse -Force
                    }
                    Copy-Item -LiteralPath $src -Destination $dst -Recurse
                }
            }
        }
    }
    finally {
        if (-not $DryRun -and (Test-Path -LiteralPath $tmpRoot)) {
            Remove-Item -LiteralPath $tmpRoot -Recurse -Force
        }
    }
}

function Install-ProviderValidatorRuntime {
    # The release ZIP is verified before this runs. The nested runtime still has
    # its own manifest so extraction cannot publish a corrupted embedded Python.
    if ($DryRun) {
        Write-Host "  [dry-run] verify and atomically install the embedded provider validator runtime"
        return
    }

    $runtimeArchive = Join-Path $InstallDir "scripts\provider-input-validator-runtime-windows-x86_64.zip"
    $runtimeManifest = Join-Path $InstallDir "scripts\provider-input-validator-runtime-windows-x86_64.sha256"
    if (-not (Test-Path -LiteralPath $runtimeArchive -PathType Leaf) -or -not (Test-Path -LiteralPath $runtimeManifest -PathType Leaf)) {
        throw "The installed acq release lacks the embedded provider validator runtime. Reinstall an official release."
    }
    $expected = ((Get-Content -LiteralPath $runtimeManifest -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
    if ($expected -notmatch '^[0-9a-f]{64}$') { throw "Invalid embedded provider validator checksum manifest." }
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $runtimeArchive).Hash.ToLowerInvariant()
    if ($actual -ne $expected) { throw "Embedded provider validator SHA-256 verification failed. Expected $expected, got $actual." }

    $dataRoot = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA "acq\provider-input-validator" } else { throw "LOCALAPPDATA is required for the provider validator runtime." }
    $target = Join-Path $dataRoot "provider-input-validator.current"
    $stage = Join-Path $dataRoot (".provider-input-validator.stage-" + [guid]::NewGuid().ToString("N"))
    $backup = Join-Path $dataRoot (".provider-input-validator.previous-" + [guid]::NewGuid().ToString("N"))
    try {
        New-Item -ItemType Directory -Force -Path $dataRoot | Out-Null
        Expand-Archive -LiteralPath $runtimeArchive -DestinationPath $stage -Force
        $python = Join-Path $stage "python.exe"
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Embedded provider validator runtime is missing python.exe." }
        & $python -c "import jsonschema, yaml; assert jsonschema.__version__ == '4.26.0'; assert yaml.__version__ == '6.0.3'"
        if ($LASTEXITCODE -ne 0) { throw "Embedded provider validator dependency verification failed." }
        if (Test-Path -LiteralPath $target) { Move-Item -LiteralPath $target -Destination $backup }
        try {
            Move-Item -LiteralPath $stage -Destination $target
            if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
        }
        catch {
            if (Test-Path -LiteralPath $backup) { Move-Item -LiteralPath $backup -Destination $target }
            throw
        }
    }
    finally {
        if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

function Add-UserPath {
    # Offer to put a directory on the user PATH. Shared by the acq install dir and
    # the msb bin dir. Never changes PATH without asking, and honors -NoPath.
    param([Parameter(Mandatory = $true)][string]$Directory)

    if ($NoPath) {
        Write-Warn "Not changing PATH because -NoPath was set."
        Write-Host "  Add this directory to your user PATH: $Directory"
        return
    }

    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @()
    if ($userPath) {
        $parts = $userPath -split ';' | Where-Object { $_ }
    }

    if ($parts -contains $Directory) {
        Write-Host "  $Directory is already on your user PATH."
        return
    }

    if (-not (Confirm-Action "Add $Directory to your user PATH?")) {
        Write-Warn "Not changing PATH. Add this directory to your user PATH yourself: $Directory"
        return
    }

    Invoke-InstallCommand "add $Directory to the user PATH" {
        $newPath = if ($userPath) { "$userPath;$Directory" } else { $Directory }
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        $env:Path = "$env:Path;$Directory"
    }
}

function Ensure-Path {
    Add-UserPath -Directory $InstallDir
}

if (-not $InstallDir) {
    $InstallDir = Get-DefaultInstallDir
}

if ($Help) {
    Show-Usage
    exit 0
}

Write-Step "Checking Windows preview prerequisites"
Assert-WindowsHost
Assert-WhpEnabled
Ensure-GitBash
Ensure-Msb

Write-Step "Installing acq"
Install-AcqZip
Install-ProviderValidatorRuntime
Ensure-Path

Write-Step "Done"
Write-Host "Try it now: acq version"
Write-Host "Next, start a sandbox: acq run opencode C:\path\to\your\project"

}
$ErrorActionPreference = "Stop"

if ($Channel -cne 'bash' -and $Channel -cne 'python') {
    [Console]::Error.WriteLine("unknown channel '$Channel'"); exit 2
}
if ($Channel -ceq 'bash') {
    $stableParams = @{}
    foreach ($key in $PSBoundParameters.Keys) {
        if ($key -ne 'Channel') { $stableParams[$key] = $PSBoundParameters[$key] }
    }
    Invoke-StableBashInstall @stableParams
    exit $LASTEXITCODE
}
$ReleaseBaseUrl = "https://github.com/GSA-TTS/agentic-coding-quickstart/releases/download/v$Version"
$PackageName = "acq-windows-x64.zip"
$SumsName = "SHA256SUMS"
$ProvenanceName = "provenance.json"
$RuntimeRelative = "py-acq\runtime\python.exe"
$LauncherRelative = "acq-python.cmd"

function Show-Usage {
    @"
install.ps1 - install acq (explicit Python preview)

Downloads and verifies the Windows release archive, installs it under
LOCALAPPDATA in a separate preview root. PATH is not edited. Update by re-running this
installer against a pinned release. A successful update retains the previous root
beside the install directory; inspect and move that backup aside before another update.

Usage:
  irm <release-url>/install.ps1 | iex
  .\install.ps1 [-InstallDir <path>] [-Source <url|dir>] [-Version <ver>]
                [-Channel <name>] [-DryRun] [-Yes] [-Help]

Options:
  -InstallDir <path>   User-writable install location, as an absolute path.
                       Default: %LOCALAPPDATA%\Programs\acq-python-preview
  -Source <url|dir>    Release source. A URL fetches SHA256SUMS, provenance.json
                       and the zip; a local offline asset set is read in place.
  -Version <ver>       Required explicit X.Y.Z-rc.N preview pin.
  -Channel <name>      bash (default stable route) or python (explicit preview).
  -RemovePreview       Remove only exact generated preview shims; preserve the
                       preview tree, receipts, foreign shims, and modifications.
  -Sha256 <digest>     Expected SHA-256 of SHA256SUMS (64 hex characters).
  -NoAttestation       Skip attestation (also ACQ_INSTALL_NO_ATTESTATION=1).
  -NoPrereqCheck       Skip the post-install sandbox prerequisite report.
  -DryRun              Print actions without making changes.
  -Yes                 Assume yes for the PATH prompt (non-interactive/CI).
  -Help                Show this help.

This installer never elevates, enables Windows features, or reboots.
Different versions use <preview-root>.versions/<version>; prior trees are retained.
Rollback requires the recorded prior pin and verified assets, not an unverified receipt.
"@
}

function Write-Step {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "==> $Message"
}

function Write-Warn {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Warning $Message
}

function Confirm-Action {
    param([Parameter(Mandatory = $true)][string]$Prompt)

    if ($Yes) { return $true }
    # A non-interactive run never infers consent (ADR-0056 section 50): fail closed.
    if ([Console]::IsInputRedirected -or -not [Environment]::UserInteractive) { return $false }
    # Under -NonInteractive, Read-Host throws even with a console attached; that
    # is a refusal, not a crash.
    try { $answer = Read-Host "$Prompt [y/N]" }
    catch { return $false }
    return $answer -match '^(y|yes)$'
}

function Invoke-InstallCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Description,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    if ($DryRun) {
        Write-Host "  [dry-run] $Description"
        return
    }
    & $Command
}

function Test-AbsolutePath {
    param([string]$Path)
    # Fully qualified only: drive-rooted (C:\ or C:/) or UNC (\\server\share). A
    # bare name, a drive-relative C:x or a driveless \x resolves against the
    # current directory or drive. A UNC path needs both the server and the
    # share: \\server alone names no directory that can be written to.
    if (-not $Path) { return $false }
    return (($Path -match '^[A-Za-z]:[\\/]') -or ($Path -match '^[\\/]{2}[^\\/]+[\\/][^\\/]'))
}

function Format-Shown {
    param([string]$Value)
    # The value with every character outside printable ASCII replaced by '?', so
    # a value echoed back in a message cannot carry control characters to the
    # terminal (install.sh's `shown` helper).
    return ($Value -replace '[^\x20-\x7E]', '?')
}

function Test-ProcessAlive {
    param([string]$ProcessId)

    # Leftover move-aside dirs and temporary ownership markers are named for the
    # PID of the run that made them. A PID that is still alive may be another
    # install into the same directory, running right now and between moving its
    # files aside and moving the new ones in, so its entries are skipped. A
    # non-numeric suffix is a lookalike, not a leftover. This run's own PID is
    # never treated as alive: a recycled PID would make a leftover look like this
    # run's, and its sweep must not be blocked. PID 1 counts as init rather than
    # an installer, as in install.sh. A reused PID only means the leftover waits
    # for a later run.
    if ($ProcessId -notmatch '\A[0-9]+\z') { return $false }
    # TryParse, not a cast: a suffix too large for Int64 is a leftover name, not
    # a reason to abort the install, and it can never be a live PID.
    $target = 0L
    if (-not [int64]::TryParse($ProcessId, [ref]$target)) { return $false }
    # A value above Int32.MaxValue parses but cannot name a Windows PID, and the
    # Get-Process conversion to Int32 would throw; treat it as not alive.
    if ($target -le 1 -or $target -eq $PID -or $target -gt [int]::MaxValue) { return $false }
    return [bool](Get-Process -Id ([int]$target) -ErrorAction SilentlyContinue)
}

function Get-DefaultInstallDir {
    # LOCALAPPDATA counts only when it is fully qualified, the rule acq applies to
    # XDG_* and HOME (see acq.backends/userdirs.sh): a relative value would
    # resolve against the current directory. Otherwise the profile's Local
    # AppData known folder is used; GetFolderPath asks Windows for it rather than
    # reading the environment.
    $base = $env:LOCALAPPDATA
    if (-not (Test-AbsolutePath $base)) {
        $base = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
    }
    if (Test-AbsolutePath $base) {
        return (Join-Path $base "Programs\acq-python-preview")
    }
    throw "LOCALAPPDATA is not set to an absolute path. install.ps1 requires a user profile to install under."
}

function Resolve-Source {
    # Empty -> default release URL. A local directory -> the offline asset set.
    if (-not $Source) {
        return @{ Url = "$ReleaseBaseUrl"; IsUrl = $true }
    }
    if ($Source -match '^http://') { throw 'refusing plaintext HTTP preview source; use HTTPS or an offline directory' }
    if ($Source -match '^https://') {
        $uri = [Uri]$Source
        if ($uri.UserInfo -or $uri.Query -or $uri.Fragment) { throw 'preview source must not contain credentials, query or fragment' }
        return @{ Url = $Source; IsUrl = $true }
    }
    if ($Source -match '^[A-Za-z][A-Za-z0-9+.-]*://') { throw 'unsupported preview source protocol' }
    return @{ Url = $Source; IsUrl = $false }
}

function Get-PreviewAsset {
    param([string]$Url, [string]$Destination)
    # HttpClient supports both Windows PowerShell 5.1 and PowerShell 7. Automatic
    # redirects are disabled: every hop is checked before a request is sent.
    Add-Type -AssemblyName System.Net.Http
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $handler = New-Object Net.Http.HttpClientHandler
    $handler.AllowAutoRedirect = $false
    if ($handler.PSObject.Properties['SslProtocols']) { $handler.SslProtocols = [Security.Authentication.SslProtocols]::Tls12 }
    $client = New-Object Net.Http.HttpClient($handler)
    $client.Timeout = [TimeSpan]::FromSeconds(120)
    try {
        $current = [Uri]$Url
        for ($hop = 0; $hop -le 5; $hop++) {
            if ($current.Scheme -cne 'https' -or $current.UserInfo) { throw 'refusing non-HTTPS preview redirect' }
            $response = $client.GetAsync($current).GetAwaiter().GetResult()
            try {
                $status = [int]$response.StatusCode
                if ($status -in @(301, 302, 303, 307, 308)) {
                    if (-not $response.Headers.Location) { throw 'preview redirect has no location' }
                    $current = New-Object Uri($current, $response.Headers.Location)
                    continue
                }
                [void]$response.EnsureSuccessStatusCode()
                [IO.File]::WriteAllBytes($Destination, $response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult())
                return
            }
            finally { $response.Dispose() }
        }
        throw 'too many preview redirects'
    }
    finally { $client.Dispose(); $handler.Dispose() }
}

function Get-ExpectedHash {
    param(
        [Parameter(Mandatory = $true)][string]$SumsPath,
        [ValidateNotNullOrEmpty()][string]$Name = $PackageName
    )

    foreach ($line in (Get-Content -LiteralPath $SumsPath)) {
        if ($line -match "^([0-9a-fA-F]{64})\s+\*?$([regex]::Escape($Name))\s*$") {
            return $Matches[1].ToLowerInvariant()
        }
    }
    throw "SHA256SUMS has no entry for $Name; refusing to install an unverified file."
}

function Test-ReleaseAttestation {
    param([string]$Archive, [hashtable]$Resolved)
    if ($NoAttestation -or $env:ACQ_INSTALL_NO_ATTESTATION -eq '1' -or -not $Resolved.IsUrl) { return }
    if ($Resolved.Url -notmatch '^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/releases/download/[^?#]+$') { return }
    $repo = $Matches[1]
    $gh = Get-Command gh -CommandType Application -ErrorAction SilentlyContinue
    if (-not $gh) {
        Write-Host "  attestation unavailable: gh missing; continuing"
        return
    }
    # gh gained `attestation` in 2.49; an older gh cannot verify, which is the
    # same as having no verifier.
    $help = Start-Process -FilePath $gh.Source -ArgumentList @('attestation', 'verify', '--help') -Wait -PassThru -NoNewWindow -RedirectStandardError "$Archive.gh-help.err" -RedirectStandardOutput "$Archive.gh-help.out"
    if ($help.ExitCode -ne 0) {
        Write-Host "  attestation unavailable: this gh has no 'attestation' command; continuing"
        return
    }
    # Capture native stderr without Windows PowerShell turning it into a
    # terminating error before we can distinguish absence from failed verification.
    $log = "$Archive.attestation.log"
    $process = Start-Process -FilePath $gh.Source -ArgumentList @('attestation', 'verify', ('"' + $Archive + '"'), '--repo', $repo) -Wait -PassThru -NoNewWindow -RedirectStandardError $log -RedirectStandardOutput "$log.out"
    $message = (Get-Content -LiteralPath $log -Raw) + (Get-Content -LiteralPath "$log.out" -Raw)
    # Absence first: some gh releases print "no attestations found" yet exit 0.
    # Success then needs gh's own success line, not just exit status 0.
    if ($message -match 'no attestations found|no attestations associated|HTTP 404: Not Found') {
        Write-Host "  attestation absent for $PackageName; continuing"
    }
    elseif ($process.ExitCode -eq 0 -and $message -cmatch 'Verification succeeded') {
        Write-Host "  verified attestation for $PackageName"
    }
    else { throw "attestation verification failed for ${PackageName}: $message" }
}

function Test-MsbVersion {
    param([string]$Text)
    # Keep the >= 0.6.9 floor and blocked 0.7.0-0.7.2 range in lockstep with
    # install.sh, acq.backends/msb.sh and ADR-0032. Compare components, not suffixes.
    if ($Text -notmatch '(?<![0-9])([0-9]+)\.([0-9]+)\.([0-9]+)(?=\s|$)') { return $false }
    try { $major = [uint64]$Matches[1]; $minor = [uint64]$Matches[2]; $patch = [uint64]$Matches[3] }
    catch { return $false }
    if ($major -eq 0 -and $minor -eq 8 -and $patch -eq 4) { return $true }
    if ($major -gt 0 -or $minor -gt 7 -or ($minor -eq 7 -and $patch -gt 7)) { return $false }
    if ($major -eq 0 -and $minor -eq 7 -and $patch -le 2) { return $false }
    return ($major -gt 0 -or $minor -gt 6 -or ($minor -eq 6 -and $patch -ge 9))
}

function Test-WhpAvailable {
    # The API tests actual host capability; a DISM feature flag can disagree
    # when another Windows virtualization component provides the hypervisor.
    try {
        if (-not ('AcqInstaller.Whp' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
namespace AcqInstaller {
    public static class Whp {
        public const uint WHvCapabilityCodeHypervisorPresent = 0;
        [DllImport("WinHvPlatform.dll", ExactSpelling = true)]
        public static extern int WHvGetCapability(uint code, out uint present,
            uint size, out uint written);
    }
}
'@
        }
        [uint32]$present = 0
        [uint32]$written = 0
        $result = [AcqInstaller.Whp]::WHvGetCapability(
            [AcqInstaller.Whp]::WHvCapabilityCodeHypervisorPresent,
            [ref]$present, 4, [ref]$written)
        return ($result -eq 0 -and $written -ge 4 -and $present -ne 0)
    }
    catch { return $false }
}

function Install-PinnedMsb {
    # Same pin and verified bundle layout as ADR-0032 and install.sh. Never
    # execute the upstream installer; a URL alone does not select a version.
    $base = 'https://github.com/superradcompany/microsandbox/releases/download/v0.8.4'
    $bundle = 'microsandbox-windows-x86_64.zip'
    $root = $env:MSB_HOME
    if (-not $root) { $root = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.microsandbox' }
    if (-not (Test-AbsolutePath $root)) { throw "MSB_HOME must be absolute" }
    $scratch = Join-Path ([IO.Path]::GetTempPath()) ('acq-msb-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Item -ItemType Directory -Path $scratch | Out-Null
        $zip = Join-Path $scratch $bundle
        # Pinned here, not read from the release's checksums.sha256, so a tampered
        # download host cannot supply both a bundle and a matching checksum.
        # Checked against v0.8.4's checksums.sha256 and GitHub's asset digest.
        $expected = '97172418b06260fde15eb3e40fa1de20e89407af9f7d86ee7abc4ed548ecf376'
        Invoke-WebRequest -Uri "$base/$bundle" -OutFile $zip
        if (-not $expected -or (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ine $expected) {
            throw "pinned msb checksum mismatch"
        }
        $extract = Join-Path $scratch 'extract'
        Expand-Archive -LiteralPath $zip -DestinationPath $extract
        Publish-PinnedMsb -Extract $extract -Root $root
    }
    finally { Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue }
}

function Publish-PinnedMsb {
    param([string]$Extract, [string]$Root)
    foreach ($name in @('msb.exe', 'libkrunfw.dll')) {
        if (-not (Test-Path -LiteralPath (Join-Path $Extract $name) -PathType Leaf)) {
            throw "pinned bundle missing $name"
        }
    }
    $bin = Join-Path $Root 'bin'
    $lib = Join-Path $Root 'lib'
    New-Item -ItemType Directory -Force -Path $bin, $lib | Out-Null
    # Windows cannot overwrite a running image; check before starting to copy.
    foreach ($name in @('msb.exe', 'microsandbox.exe')) {
        $target = Join-Path $bin $name
        if (Test-Path -LiteralPath $target) {
            try {
                $stream = [IO.File]::Open($target, 'Open', 'ReadWrite', 'None')
                $stream.Close()
            }
            catch { throw "$target is in use; close msb processes and retry" }
        }
    }
    Copy-Item -LiteralPath (Join-Path $Extract 'msb.exe') -Destination (Join-Path $bin 'msb.exe') -Force
    Copy-Item -LiteralPath (Join-Path $Extract 'msb.exe') -Destination (Join-Path $bin 'microsandbox.exe') -Force
    Copy-Item -LiteralPath (Join-Path $Extract 'libkrunfw.dll') -Destination $lib -Force
    Write-Host "  installed pinned msb 0.8.4 into $Root"
    Add-UserPath -Directory $bin
}

function Show-Prerequisites {
    Write-Step "Next steps: sandbox prerequisites (one backend is sufficient)"
    $msb = Get-Command msb -CommandType Application -ErrorAction SilentlyContinue
    if ($msb) {
        try {
            $text = (& $msb.Source --version 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -ne 0 -or -not $text) { $text = 'unknown' }
        }
        catch { $text = 'unknown' }
        if (Test-MsbVersion $text) { Write-Host "  msb: found ($text; supported)" }
        else {
            Write-Host "  msb: found ($text; out-of-policy or unknown version)"
            Write-Host "    Fix: re-run install.ps1 in an interactive PowerShell to install the pinned msb, or see docs/howto/msb.md"
        }
    }
    else {
        Write-Host "  msb: missing"
        Write-Host "    Fix: answer yes below, or see docs/howto/msb.md"
        # -Yes consents only to PATH changes, never to backend installation.
        if (-not $Yes -and -not [Console]::IsInputRedirected) {
            if (Confirm-Action "Install pinned msb?") { Install-PinnedMsb }
        }
    }
    if (Get-Command sbx -CommandType Application -ErrorAction SilentlyContinue) { Write-Host "  sbx: found" }
    else {
        Write-Host "  sbx: missing"
        Write-Host "    Fix: brew install docker/tap/sbx && sbx login (on a supported Homebrew host; see docs/howto/sbx.md)"
    }
    if (Test-WhpAvailable) { Write-Host "  hardware virtualization: found (Windows Hypervisor Platform)" }
    else {
        Write-Host "  hardware virtualization: missing (Windows Hypervisor Platform unavailable)"
        Write-Host "    Fix: msb doctor --fix"
        Write-Host "    From an elevated shell: Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All"
    }
    if (Get-Command git -CommandType Application -ErrorAction SilentlyContinue) { Write-Host "  git: found" }
    else {
        Write-Host "  git: missing"
        Write-Host "    Fix: winget install --id Git.Git -e"
    }
}

function Install-AcqZip {
    $resolved = Resolve-Source

    Write-Step "Installing acq $Version"
    Write-Host "  package:     $PackageName"
    Write-Host "  channel:     $Channel"
    Write-Host "  source:      $($resolved.Url)"
    Write-Host "  install dir: $InstallDir"

    if ($DryRun) {
        if ($previewVersionSwitch) {
            Write-Host "  [dry-run] verify and retain $InstallDir.versions\$Version; validate real launchers before owned-command activation"
        }
        if ($resolved.IsUrl) {
            Write-Host "  [dry-run] download $($resolved.Url)/$SumsName, $($resolved.Url)/$ProvenanceName and $($resolved.Url)/$PackageName"
        }
        else {
            Write-Host "  [dry-run] read $($resolved.Url)/$SumsName, $($resolved.Url)/$ProvenanceName and $($resolved.Url)/$PackageName from the offline asset set"
        }
        if ($sha256Given) { Write-Host "  [dry-run] verify SHA256SUMS against -Sha256 before reading entries" }
        Write-Host "  [dry-run] verify $PackageName SHA-256 against $SumsName"
        Write-Host "  [dry-run] require the provenance manifest ($ProvenanceName)"
        Write-Host "  [dry-run] expand $PackageName into $InstallDir"
        Write-Host "  [dry-run] verify the enumerated set (launchers, backend tree, runtime, source, wheelhouse) is present"
        Write-Host "  [dry-run] install $ProvenanceName and separate preview ownership receipt"
        Write-Host "  [dry-run] publish only acq-python.cmd and acq-python.ps1 in the preview bin; PATH unchanged"
        return
    }

    $tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("acq-install-" + [guid]::NewGuid().ToString("N"))
    $markerTmp = $null
    try {
        New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
        $zipPath = Join-Path $tmpRoot $PackageName
        $sumsPath = Join-Path $tmpRoot $SumsName
        $provenancePath = Join-Path $tmpRoot $ProvenanceName

        if ($resolved.IsUrl) {
            Get-PreviewAsset "$($resolved.Url)/$SumsName" $sumsPath
            try { Get-PreviewAsset "$($resolved.Url)/$ProvenanceName" $provenancePath }
            catch { throw "could not download $($resolved.Url)/$ProvenanceName" }
            Get-PreviewAsset "$($resolved.Url)/$PackageName" $zipPath
        }
        else {
            if (-not (Test-Path -LiteralPath (Join-Path $resolved.Url $SumsName) -PathType Leaf)) {
                throw "offline asset set at $($resolved.Url) has no $SumsName."
            }
            if (-not (Test-Path -LiteralPath (Join-Path $resolved.Url $ProvenanceName) -PathType Leaf)) {
                throw "offline asset set at $($resolved.Url) has no $ProvenanceName."
            }
            if (-not (Test-Path -LiteralPath (Join-Path $resolved.Url $PackageName) -PathType Leaf)) {
                throw "offline asset set at $($resolved.Url) has no $PackageName."
            }
            Copy-Item -LiteralPath (Join-Path $resolved.Url $SumsName) -Destination $sumsPath
            Copy-Item -LiteralPath (Join-Path $resolved.Url $ProvenanceName) -Destination $provenancePath
            Copy-Item -LiteralPath (Join-Path $resolved.Url $PackageName) -Destination $zipPath
        }

        if ($sha256Given) {
            $sumsActual = (Get-FileHash -Algorithm SHA256 -LiteralPath $sumsPath).Hash
            if ($sumsActual -ine $Sha256) { throw "SHA256SUMS pin mismatch; refusing to install" }
            Write-Host "  verified SHA256SUMS pin"
        }
        $expected = Get-ExpectedHash -SumsPath $sumsPath
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()
        if ($actual -ne $expected) {
            throw "SHA-256 verification failed for $PackageName. Expected $expected, got $actual."
        }
        Write-Host "  verified $PackageName SHA-256: $actual"

        Test-ReleaseAttestation -Archive $zipPath -Resolved $resolved

        # As in install.sh, provenance is a required companion asset, and
        # SHA256SUMS lists it, so it is verified like the archive before anything
        # is extracted: an unchecked provenance record would be a claim, not evidence.
        if (-not (Test-Path -LiteralPath $provenancePath -PathType Leaf)) {
            throw "release is missing the provenance manifest ($ProvenanceName)"
        }
        $provExpected = Get-ExpectedHash -SumsPath $sumsPath -Name $ProvenanceName
        $provActual = (Get-FileHash -Algorithm SHA256 -LiteralPath $provenancePath).Hash.ToLowerInvariant()
        if ($provActual -ne $provExpected) {
            throw "checksum mismatch for $ProvenanceName (expected $provExpected, got $provActual)"
        }

        $extractDir = Join-Path $tmpRoot "extract"
        Expand-Archive -LiteralPath $zipPath -DestinationPath $extractDir -Force

        # The zip may wrap its contents in a single top-level directory.
        $sourceDir = $extractDir
        if (-not (Test-Path -LiteralPath (Join-Path $sourceDir $LauncherRelative))) {
            $children = @(Get-ChildItem -LiteralPath $extractDir -Directory)
            if ($children.Count -eq 1 -and (Test-Path -LiteralPath (Join-Path $children[0].FullName $LauncherRelative))) {
                $sourceDir = $children[0].FullName
            }
        }
        if (-not (Test-Path -LiteralPath (Join-Path $sourceDir $LauncherRelative) -PathType Leaf)) {
            throw "release archive is missing the '$LauncherRelative' launcher."
        }
        if (-not (Test-Path -LiteralPath (Join-Path $sourceDir $RuntimeRelative) -PathType Leaf)) {
            throw "release archive is missing the bundled runtime ($RuntimeRelative)."
        }
        # acq-python.cmd explicitly starts acq.ps1 with Python selected and imports
        # acq_py from py-acq\src; ordinary ACQ_IMPL=bash runs the `acq` dispatcher,
        # which sources acq.backends\common.sh first. Each is a fail-closed
        # gate, as in install.sh, so an incomplete zip never installs a launcher
        # that cannot start.
        foreach ($required in @("acq-python.ps1", "acq.ps1", "acq", "acq.backends\common.sh", "py-acq\src\acq_py\__init__.py")) {
            if (-not (Test-Path -LiteralPath (Join-Path $sourceDir $required) -PathType Leaf)) {
                throw "release archive is missing $required."
            }
        }
        if (-not (Test-Path -LiteralPath (Join-Path $sourceDir "wheelhouse") -PathType Container)) {
            throw "release archive is missing the dependency wheelhouse (wheelhouse/)"
        }

        if ($previewVersionSwitch) {
            Install-PreviewVersion -SourceDirectory $sourceDir -ProvenancePath $provenancePath `
                -ArchiveHash $actual -SumsPath $sumsPath -SourceIdentity $resolved.Url
            return
        }

        # Only the preview bin goes on PATH. The ordinary dispatcher is private,
        # so this directory cannot make an acq.cmd shadow the Bash installation.
        $previewBin = Join-Path $sourceDir 'bin'
        if (Get-Item -LiteralPath $previewBin -Force -ErrorAction SilentlyContinue) { throw 'preview archive must not supply bin; only preview shims may be exposed' }
        New-Item -ItemType Directory -Path $previewBin | Out-Null
        [IO.File]::WriteAllText((Join-Path $previewBin 'acq-python.cmd'), (Get-PreviewCmdText), [Text.Encoding]::ASCII)
        [IO.File]::WriteAllText((Join-Path $previewBin 'acq-python.ps1'), (Get-PreviewPs1Text), [Text.Encoding]::ASCII)
        Copy-Item -LiteralPath $provenancePath -Destination (Join-Path $sourceDir $ProvenanceName)
        $files = @(Get-ChildItem -LiteralPath $sourceDir -Recurse -Force -File)
        foreach ($file in $files) {
            if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'preview archive contains links' }
            $rel = $file.FullName.Substring($sourceDir.Length + 1)
            $target = Join-Path $InstallDir $rel
            Test-PreviewPath $target
            $present = Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
            if ($present) {
                if ($present.PSIsContainer -or ($present.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                    (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -cne (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash) {
                    throw "non-identical existing preview file: $rel"
                }
            }
        }
        $manifest = @($files | ForEach-Object {
            @{ path = $_.FullName.Substring($sourceDir.Length + 1); sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
        })
        $receipt = @{ channel = 'python'; version = $Version; source = $resolved.Url; archive = $PackageName;
            sha256 = $actual; checksums_sha256 = (Get-FileHash -LiteralPath $sumsPath -Algorithm SHA256).Hash;
            provenance_sha256 = $provActual; root = $InstallDir; files = $manifest }
        $parent = Split-Path -Parent $InstallDir
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
        $publish = Join-Path $parent ('.acq-python-preview-stage-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $publish | Out-Null
        $priorRootMoved = $false
        try {
            # A preview root is user-writable. Never recursively preserve it:
            # a scan followed by Copy-Item -Recurse has a junction-swap race.
            # A checked root is renamed as one directory; the retained backup is
            # never recursively removed. This permits exact-content updates
            # without traversing mutable prior content.
            foreach ($item in @(Get-ChildItem -LiteralPath $sourceDir -Force)) {
                Copy-Item -LiteralPath $item.FullName -Destination $publish -Recurse -Force -ErrorAction Stop
            }
            $receipt | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $publish '.acq-python-preview-receipt.json') -Encoding utf8
            Test-PreviewTreeHasNoReparsePoints
            if (Test-Path -LiteralPath $previewBackup) { throw 'preview recovery backup retained; inspect and move it aside before reinstalling' }
            if (Test-Path -LiteralPath $InstallDir) {
                Move-PreviewDirectoryNoClobber $InstallDir $previewBackup
                $priorRootMoved = $true
            }
            try { Move-PreviewDirectoryNoClobber $publish $InstallDir }
            catch {
                $publicationFailure = $_
                if ($priorRootMoved) {
                    try { Move-PreviewDirectoryNoClobber $previewBackup $InstallDir }
                    catch { throw 'preview publication and rollback failed; prior root retained in recovery backup; inspect both directories' }
                }
                throw $publicationFailure
            }
        }
        finally {
            if (Test-Path -LiteralPath $publish) { Remove-Item -LiteralPath $publish -Recurse -Force }
        }
        return

        # Publish without destroying anything this installer did not create:
        # -InstallDir can name any directory. Record the exact top-level names
        # the installer owns in a marker file, overwrite only those names, and
        # refuse any other collision. The marker is written before anything
        # moves, so a failed run leaves a directory the next run can finish.
        # Get-Item (not Test-Path) is used for existence so dangling links and
        # junctions are seen too.
        $ownedMarker = ".acq-v1-install"
        # Stage the companion manifest with the archive entries so it gets the
        # same collision protection and ownership record as every release name.
        Copy-Item -LiteralPath $provenancePath -Destination (Join-Path $sourceDir $ProvenanceName) -Force
        if ($InstallDir.Length -gt 3) { $InstallDir = $InstallDir.TrimEnd('\', '/') }  # keep a drive root like C:\
        $existing = Get-Item -LiteralPath $InstallDir -Force -ErrorAction SilentlyContinue
        if ($existing) {
            if ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "$InstallDir is a symlink or junction; refusing to install through it. Pass -InstallDir with a real directory."
            }
            if (-not $existing.PSIsContainer) {
                throw "$InstallDir exists and is not a directory; move it aside or pass -InstallDir."
            }
        }
        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        $markerPath = Join-Path $InstallDir $ownedMarker
        $owned = @()
        $wasMarked = Test-Path -LiteralPath $markerPath -PathType Leaf
        if ($wasMarked) {
            $owned = @(Get-Content -LiteralPath $markerPath | Select-Object -Skip 1)
        }
        $entries = @(Get-ChildItem -LiteralPath $sourceDir -Force)
        foreach ($entry in $entries) {
            $present = Get-Item -LiteralPath (Join-Path $InstallDir $entry.Name) -Force -ErrorAction SilentlyContinue
            if ($present -and ($owned -notcontains $entry.Name)) {
                throw "$InstallDir already contains '$($entry.Name)', which this installer did not create (not listed in $ownedMarker). Move it aside or pass -InstallDir; nothing was changed."
            }
        }
        # Every release name is now absent or already ours; keep previously owned
        # names too (leftovers from an older release are still ours to replace).
        $names = @($owned) + @($entries | ForEach-Object { $_.Name }) | Select-Object -Unique
        # Write the marker to .acq-v1-install.tmp.<pid> and rename it into place,
        # as install.sh does. A run interrupted inside Set-Content then leaves the
        # previous marker intact instead of a truncated one, which the collision
        # check above would read as "these files are not ours" and refuse the
        # next run's own files. The finally block removes the temporary marker if
        # the rename never happens (ADR-0060).
        #
        # ReplaceFile (File.Replace) and rename (File.Move), not Move-Item -Force:
        # on Windows Move-Item -Force deletes the destination before it moves, so
        # a failed move leaves no marker at all and the next run refuses its own
        # files. Both primitives below fail closed with the old marker in place.
        # File.Replace needs an existing destination, hence the branch for a
        # first install.
        $markerTmp = Join-Path $InstallDir "$ownedMarker.tmp.$PID"
        Set-Content -LiteralPath $markerTmp -Value (@($Version) + $names) -Encoding ascii
        try {
            if (Test-Path -LiteralPath $markerPath -PathType Leaf) {
                [IO.File]::Replace($markerTmp, $markerPath, [NullString]::Value)
            }
            else {
                [IO.File]::Move($markerTmp, $markerPath)
            }
        }
        catch {
            $detail = if ($_.Exception.InnerException) { $_.Exception.InnerException.Message } else { $_.Exception.Message }
            throw "could not write ${markerPath}: $detail"
        }
        $markerTmp = $null
        # Leftover move-aside dirs and temporary markers hold only acq's own
        # files, but only trust that in a directory that was already marked
        # before this run: a first install must not sweep a name it cannot prove
        # is an interrupted run's. The suffix is a process id, so entries of a
        # live process are skipped (Test-ProcessAlive, above), a non-numeric
        # suffix is a lookalike rather than a leftover, and a reparse point is
        # never followed. The sweep is best effort: a leftover this run cannot
        # remove must not stop the install, or every later one.
        if ($wasMarked) {
            foreach ($stale in @(Get-ChildItem -LiteralPath $InstallDir -Force -Directory -Filter ".acq-previous.*")) {
                if ($stale.Name -notmatch '\A\.acq-previous\.([0-9]+)\z') { continue }
                $stalePid = $Matches[1]
                if (Test-ProcessAlive -ProcessId $stalePid) { continue }
                if ($stale.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
                Remove-Item -LiteralPath $stale.FullName -Recurse -Force -ErrorAction SilentlyContinue
            }
            foreach ($stale in @(Get-ChildItem -LiteralPath $InstallDir -Force -File -Filter "$ownedMarker.tmp.*")) {
                if ($stale.Name -notmatch ('\A' + [regex]::Escape($ownedMarker) + '\.tmp\.([0-9]+)\z')) { continue }
                $stalePid = $Matches[1]
                if (Test-ProcessAlive -ProcessId $stalePid) { continue }
                if ($stale.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
                Remove-Item -LiteralPath $stale.FullName -Force -ErrorAction SilentlyContinue
            }
        }
        $previous = Join-Path $InstallDir ".acq-previous.$PID"
        New-Item -ItemType Directory -Path $previous | Out-Null
        foreach ($entry in $entries) {
            $target = Join-Path $InstallDir $entry.Name
            if (Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue) {
                Move-Item -LiteralPath $target -Destination (Join-Path $previous $entry.Name)
            }
            Move-Item -LiteralPath $entry.FullName -Destination $target
        }
        # Only owned entries were moved into $previous, so removing it is safe.
        Remove-Item -LiteralPath $previous -Recurse -Force
    }
    finally {
        if ($markerTmp -and (Test-Path -LiteralPath $markerTmp)) {
            Remove-Item -LiteralPath $markerTmp -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath $tmpRoot) {
            Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

function Add-UserPath {
    param([Parameter(Mandatory = $true)][string]$Directory)

    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @()
    if ($userPath) {
        $parts = $userPath -split ';' | Where-Object { $_ }
    }

    if ($parts -contains $Directory) {
        Write-Host "  $Directory is already on your user PATH."
        return
    }

    if ($DryRun) {
        Write-Host "  [dry-run] add $Directory to your user PATH"
        return
    }

    if (-not (Confirm-Action "Add $Directory to your user PATH?")) {
        Write-Warn "Not changing PATH. Add this directory to your user PATH yourself: $Directory"
        return
    }

    $newPath = if ($userPath) { "$userPath;$Directory" } else { $Directory }
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    $env:Path = "$env:Path;$Directory"
    Write-Host "  Added $Directory to your user PATH."
}

function Test-PreviewPath {
    param([string]$Path)
    if ($Path -match '(^|[\\/])\.{1,2}([\\/]|$)') { throw 'preview path contains dot components' }
    $part = $Path
    while ($part) {
        $item = Get-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "preview path contains a link: $part" }
        $parent = Split-Path -Parent $part
        if ($parent -eq $part) { break }
        $part = $parent
    }
}

function Move-PreviewDirectoryNoClobber {
    param([string]$SourceDirectory, [string]$DestinationDirectory)
    # Move-Item may nest a directory beneath a concurrently created destination.
    # Win32 MoveFileExW with flags=0 never replaces an existing destination and
    # does not copy across volumes. This primitive moves one directory entry;
    # it never traverses or recursively removes preserved user content.
    if (-not (Test-AbsolutePath $SourceDirectory) -or -not (Test-AbsolutePath $DestinationDirectory)) {
        throw 'preview rename requires absolute paths'
    }
    $sourceFull = [IO.Path]::GetFullPath($SourceDirectory).TrimEnd('\', '/')
    $destinationFull = [IO.Path]::GetFullPath($DestinationDirectory).TrimEnd('\', '/')
    if (-not [string]::Equals([IO.Path]::GetDirectoryName($sourceFull), [IO.Path]::GetDirectoryName($destinationFull), [StringComparison]::OrdinalIgnoreCase)) {
        throw 'preview rename requires sibling directories'
    }
    Test-PreviewPath $sourceFull
    Test-PreviewPath ([IO.Path]::GetDirectoryName($destinationFull))
    $sourceItem = Get-Item -LiteralPath $sourceFull -Force -ErrorAction Stop
    if (-not $sourceItem.PSIsContainer) { throw 'preview rename source is not a directory' }
    if (-not ('AcqPreview.NativeRename' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
namespace AcqPreview {
    public static class NativeRename {
        [DllImport("kernel32.dll", EntryPoint = "MoveFileExW", CharSet = CharSet.Unicode,
            ExactSpelling = true, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool Move(string source, string destination, uint flags);
    }
}
'@
    }
    if (-not [AcqPreview.NativeRename]::Move($sourceFull, $destinationFull, 0)) {
        $renameError = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        throw "preview no-clobber rename failed (Win32 error $renameError); source and destination retained"
    }
}

function Get-PreviewCmdText {
    return '@echo off' + "`r`n" + 'setlocal' + "`r`n" + 'set "ACQ_IMPL=python"' + "`r`n" + 'if not defined SystemRoot (' + "`r`n" + '  echo acq-python: SystemRoot is not set; cannot locate Windows PowerShell 1>&2' + "`r`n" + '  exit /b 1' + "`r`n" + ')' + "`r`n" + 'set "NoDefaultCurrentDirectoryInExePath=1"' + "`r`n" + 'set "ACQ_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"' + "`r`n" + 'if not exist "%ACQ_POWERSHELL%" (' + "`r`n" + '  echo acq-python: Windows PowerShell not found at "%ACQ_POWERSHELL%" 1>&2' + "`r`n" + '  exit /b 1' + "`r`n" + ')' + "`r`n" + '"%ACQ_POWERSHELL%" -NoLogo -NoProfile -File "%~dp0..\acq.ps1" %*' + "`r`n" + 'exit /b %errorlevel%' + "`r`n"
}

function Get-PreviewPs1Text {
    return '& (Join-Path $PSScriptRoot "..\acq-python.ps1") @args; exit $LASTEXITCODE'
}

function Get-PreviewDelegateCmdText {
    # Preserve the historical CMD parsing and exit-code behavior; change only
    # the script it starts. The PS1 is now the single activation commit point.
    return (Get-PreviewCmdText).Replace('%~dp0..\acq.ps1', '%~dp0acq-python.ps1')
}

function Get-PreviewVersionPs1Text {
    param([string]$SelectedVersion)
    if ($SelectedVersion -cnotmatch '\A[0-9]+\.[0-9]+\.[0-9]+-rc\.[0-9]+\z') { throw 'invalid preview version' }
    # Standalone cross-root calls need an exact native command line so the
    # release's acq.ps1 recognizes native argv. In-process calls retain that
    # launcher's own PowerShell pipeline and interactive-console behavior.
    return "# acq-preview-version=$SelectedVersion`r`n" + @'
$ErrorActionPreference = 'Stop'
function Quote-PreviewArgument([AllowEmptyString()][string]$Value) {
    $b = New-Object Text.StringBuilder
    [void]$b.Append('"'); $slashes = 0
    foreach ($ch in $Value.ToCharArray()) {
        if ($ch -eq [char]92) { $slashes++; continue }
        if ($ch -eq [char]34) { [void]$b.Append([char]92, 2 * $slashes + 1) }
        elseif ($slashes) { [void]$b.Append([char]92, $slashes) }
        [void]$b.Append($ch); $slashes = 0
    }
    [void]$b.Append([char]92, 2 * $slashes); [void]$b.Append('"')
    return $b.ToString()
}
$forward = @($args)
$native = [Environment]::GetCommandLineArgs()
$standalone = $false
if ($native.Count -ge 5 -and $native[1] -ceq '-NoLogo' -and $native[2] -ceq '-NoProfile' -and
    $native[3] -ceq '-File' -and [IO.Path]::GetFullPath($native[4]) -ieq $PSCommandPath) {
    $standalone = $true
    $forward = @(); for ($i = 5; $i -lt $native.Count; $i++) { $forward += [string]$native[$i] }
}
$version = (Get-Content -LiteralPath $PSCommandPath -TotalCount 1).Substring(22)
if ($version -cnotmatch '\A[0-9]+\.[0-9]+\.[0-9]+-rc\.[0-9]+\z') { throw 'invalid preview target' }
$root = (Split-Path -Parent $PSScriptRoot) + '.versions'
$launcher = Join-Path (Join-Path $root $version) 'acq-python.ps1'
if (-not $standalone) {
    # Do not buffer stdout: a console prompt need not end with a newline. The
    # release launcher owns in-process semantics, including PS5.1 native-argument
    # limitations; the exact native argv route below applies only to -File.
    & $launcher @args
    exit $LASTEXITCODE
}
$start = New-Object Diagnostics.ProcessStartInfo
$start.FileName = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$start.UseShellExecute = $false
$start.WorkingDirectory = (Get-Location -PSProvider FileSystem).ProviderPath
$line = '-NoLogo -NoProfile -File ' + (Quote-PreviewArgument $launcher)
foreach ($value in $forward) { $line += ' ' + (Quote-PreviewArgument $value) }
$start.Arguments = $line
$child = [Diagnostics.Process]::Start($start)
try {
    $child.WaitForExit(); $code = $child.ExitCode
} finally { $child.Dispose() }
exit $code
'@
}

function Get-PreviewOwnedShimText {
    param([string]$Path, [string]$Name)
    $legacy = if ($Name -ceq 'acq-python.cmd') { Get-PreviewCmdText } else { Get-PreviewPs1Text }
    if (Test-PreviewShim $Path $legacy) { return $legacy }
    if ($Name -ceq 'acq-python.cmd') {
        $delegate = Get-PreviewDelegateCmdText
        if (Test-PreviewShim $Path $delegate) { return $delegate }
        return $null
    }
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if (-not $item -or $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $null }
    $text = [IO.File]::ReadAllText($Path)
    if ($text -cmatch '\A# acq-preview-version=([0-9]+\.[0-9]+\.[0-9]+-rc\.[0-9]+)\r\n') {
        $expected = Get-PreviewVersionPs1Text $Matches[1]
        if (Test-PreviewShim $Path $expected) { return $expected }
    }
    return $null
}

function Set-PreviewOwnedShim {
    param([string]$Path, [AllowNull()][object]$Expected, [string]$Replacement)
    Test-PreviewPath $Path
    $temporary = Join-Path (Split-Path -Parent $Path) ('.acq-preview-command-' + [guid]::NewGuid().ToString('N'))
    try {
        $bytes = [Text.Encoding]::ASCII.GetBytes($Replacement)
        $stream = [IO.File]::Open($temporary, 'CreateNew', 'Write', 'None')
        try { $stream.Write($bytes, 0, $bytes.Length); $stream.Flush() } finally { $stream.Dispose() }
        if ($null -eq $Expected) {
            [IO.File]::Move($temporary, $Path) # No overwrite if previously absent.
        }
        else {
            if (-not (Test-PreviewShim $Path $Expected)) { throw 'preview command changed before activation' }
            if ($Expected -ceq $Replacement) { return }
            # File.Replace is a same-volume atomic file replacement, not a
            # delete/write pair. A sharing violation leaves the old file usable.
            [IO.File]::Replace($temporary, $Path, [NullString]::Value)
        }
    }
    finally { if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) } }
}

function Initialize-PreviewProbe {
    # Self-contained on PS5.1 and PS7; see ADR-0053's proposed lifetime contract.
    if ('AcqPreview.CandidateProbe' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
namespace AcqPreview {
    public sealed class CandidateProbe : IDisposable {
        const uint KillOnClose = 0x2000, Suspended = 4, ExtendedStartup = 0x80000;
        const int StreamLimit = 65536, Quantum = 4096;
        IntPtr job, attributes, jobList, handleList, input, outputWrite, errorWrite;
        bool attributesReady;
        ProcessInfo process;
        readonly Pipe output = new Pipe(), error = new Pipe();
        readonly byte[] quantum = new byte[Quantum];
        sealed class Pipe {
            internal IntPtr Handle;
            internal readonly byte[] Bytes = new byte[StreamLimit];
            internal int Count;
            internal bool Eof;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Security { internal int Size; internal IntPtr Descriptor; internal int Inherit; }
        [StructLayout(LayoutKind.Sequential)]
        struct Startup {
            internal int Size;
            internal IntPtr Reserved, Desktop, Title;
            internal uint X, Y, XSize, YSize, XChars, YChars, Fill, Flags;
            internal ushort Show, ReservedSize;
            internal IntPtr ReservedBytes, Input, Output, Error;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct StartupEx { internal Startup Startup; internal IntPtr Attributes; }
        [StructLayout(LayoutKind.Sequential)]
        struct ProcessInfo { internal IntPtr Process, Thread; internal uint Pid, Tid; }
        [StructLayout(LayoutKind.Sequential)]
        struct BasicLimits {
            internal long ProcessTime, JobTime;
            internal uint Flags;
            internal UIntPtr MinWorkingSet, MaxWorkingSet;
            internal uint ActiveLimit;
            internal UIntPtr Affinity;
            internal uint Priority, Scheduling;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct IoCounters { internal ulong A, B, C, D, E, F; }
        [StructLayout(LayoutKind.Sequential)]
        struct ExtendedLimits {
            internal BasicLimits Basic;
            internal IoCounters Io;
            internal UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Accounting {
            internal long User, Kernel, PeriodUser, PeriodKernel;
            internal uint Faults, Total, Active, Terminated;
        }
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr CreateJobObjectW(IntPtr security, string name);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits limits, uint size);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool QueryInformationJobObject(IntPtr job, int kind, out Accounting info, uint size, IntPtr length);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool TerminateJobObject(IntPtr job, uint code);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool CreatePipe(out IntPtr read, out IntPtr write, ref Security security, uint size);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool SetHandleInformation(IntPtr handle, uint mask, uint flags);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr CreateFileW(string name, uint access, uint share, ref Security security,
            uint creation, uint flags, IntPtr template);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, uint flags, ref IntPtr size);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr attribute,
            IntPtr value, IntPtr size, IntPtr previous, IntPtr returned);
        [DllImport("kernel32.dll")]
        static extern void DeleteProcThreadAttributeList(IntPtr list);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool CreateProcessW(string application, StringBuilder command, IntPtr processSecurity,
            IntPtr threadSecurity, bool inherit, uint flags, IntPtr environment, string directory,
            ref StartupEx startup, out ProcessInfo process);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern uint ResumeThread(IntPtr thread);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool GetExitCodeProcess(IntPtr process, out uint code);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool PeekNamedPipe(IntPtr pipe, IntPtr buffer, uint size, IntPtr read,
            out uint available, IntPtr remaining);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern bool ReadFile(IntPtr file, byte[] buffer, uint size, out uint read, IntPtr overlapped);
        [DllImport("kernel32.dll")]
        static extern bool CloseHandle(IntPtr handle);

        static void Check(bool ok, string operation) {
            if (!ok) throw new Win32Exception(Marshal.GetLastWin32Error(), "candidate probe " + operation);
        }
        static void Close(ref IntPtr handle) {
            if (handle != IntPtr.Zero && handle != new IntPtr(-1)) CloseHandle(handle);
            handle = IntPtr.Zero;
        }
        void Prepare() {
            job = CreateJobObjectW(IntPtr.Zero, null); // Unnamed, noninheritable.
            Check(job != IntPtr.Zero, "create job");
            ExtendedLimits limits = new ExtendedLimits();
            limits.Basic.Flags = KillOnClose; // Never allow breakaway or release descendants.
            Check(SetInformationJobObject(job, 9, ref limits, (uint)Marshal.SizeOf(limits)), "limit job");
            Security security = new Security();
            security.Size = Marshal.SizeOf(security); security.Inherit = 1;
            Check(CreatePipe(out output.Handle, out outputWrite, ref security, 0), "stdout pipe");
            Check(SetHandleInformation(output.Handle, 1, 0), "private stdout reader");
            Check(CreatePipe(out error.Handle, out errorWrite, ref security, 0), "stderr pipe");
            Check(SetHandleInformation(error.Handle, 1, 0), "private stderr reader");
            input = CreateFileW("NUL", 0x80000000, 3, ref security, 3, 0, IntPtr.Zero);
            Check(input != new IntPtr(-1), "NUL stdin");
            PrepareAttributes();
        }
        void PrepareAttributes() {
            IntPtr size = IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero, 2, 0, ref size);
            Check(size != IntPtr.Zero, "attribute size");
            attributes = Marshal.AllocHGlobal(size);
            Check(InitializeProcThreadAttributeList(attributes, 2, 0, ref size), "attribute list");
            attributesReady = true;
            jobList = Marshal.AllocHGlobal(IntPtr.Size);
            Marshal.WriteIntPtr(jobList, job);
            // PROC_THREAD_ATTRIBUTE_JOB_LIST: membership is atomic with creation.
            Check(UpdateProcThreadAttribute(attributes, 0, new IntPtr(0x2000D), jobList,
                new IntPtr(IntPtr.Size), IntPtr.Zero, IntPtr.Zero), "job-list attribute");
            handleList = Marshal.AllocHGlobal(3 * IntPtr.Size);
            Marshal.WriteIntPtr(handleList, 0, input);
            Marshal.WriteIntPtr(handleList, IntPtr.Size, outputWrite);
            Marshal.WriteIntPtr(handleList, 2 * IntPtr.Size, errorWrite);
            // PROC_THREAD_ATTRIBUTE_HANDLE_LIST excludes the job and pipe readers.
            Check(UpdateProcThreadAttribute(attributes, 0, new IntPtr(0x20002), handleList,
                new IntPtr(3 * IntPtr.Size), IntPtr.Zero, IntPtr.Zero), "handle-list attribute");
        }
        void Start(string program, string arguments, string directory) {
            StartupEx startup = new StartupEx();
            startup.Startup.Size = Marshal.SizeOf(startup);
            startup.Startup.Flags = 0x100; // STARTF_USESTDHANDLES
            startup.Startup.Input = input; startup.Startup.Output = outputWrite;
            startup.Startup.Error = errorWrite; startup.Attributes = attributes;
            Check(CreateProcessW(program, new StringBuilder("\"" + program + "\" " + arguments),
                IntPtr.Zero, IntPtr.Zero, true, Suspended | ExtendedStartup | 0x08000000,
                IntPtr.Zero, directory, ref startup, out process), "contained process creation");
            Close(ref input); Close(ref outputWrite); Close(ref errorWrite);
            Check(ResumeThread(process.Thread) != UInt32.MaxValue, "resume thread");
        }
        void Poll(Pipe pipe, string name) {
            if (pipe.Eof) return;
            uint available;
            if (!PeekNamedPipe(pipe.Handle, IntPtr.Zero, 0, IntPtr.Zero, out available, IntPtr.Zero)) {
                if (Marshal.GetLastWin32Error() == 109) { pipe.Eof = true; return; }
                Check(false, "peek " + name);
            }
            if (available == 0) return;
            uint read;
            // One reader, never request bytes not already available, one quantum per turn.
            Check(ReadFile(pipe.Handle, quantum, Math.Min(available, (uint)Quantum), out read,
                IntPtr.Zero), "read " + name);
            if (read > StreamLimit - pipe.Count)
                throw new InvalidOperationException("candidate launcher " + name + " exceeded 64 KiB");
            Buffer.BlockCopy(quantum, 0, pipe.Bytes, pipe.Count, (int)read);
            pipe.Count += (int)read;
        }
        bool EmptyJob() {
            Accounting info;
            Check(QueryInformationJobObject(job, 1, out info, (uint)Marshal.SizeOf(typeof(Accounting)),
                IntPtr.Zero), "query job");
            return info.Active == 0;
        }
        string Observe(Stopwatch clock) {
            while (true) {
                if (clock.ElapsedMilliseconds >= 30000)
                    throw new TimeoutException("candidate launcher timed out");
                Poll(output, "stdout"); Poll(error, "stderr");
                uint state = WaitForSingleObject(process.Process, 0);
                Check(state != UInt32.MaxValue, "wait process");
                if (state == 0) {
                    uint code;
                    Check(GetExitCodeProcess(process.Process, out code), "exit code");
                    if (code != 0) throw new InvalidOperationException("candidate launcher failed");
                    if (EmptyJob() && output.Eof && error.Eof) {
                        if (clock.ElapsedMilliseconds >= 30000)
                            throw new TimeoutException("candidate launcher timed out");
                        return new UTF8Encoding(false, true).GetString(output.Bytes, 0, output.Count);
                    }
                }
                Thread.Sleep(10);
            }
        }
        bool Cleanup() {
            if (process.Process == IntPtr.Zero) return true; // Atomic creation never succeeded.
            Stopwatch clock = Stopwatch.StartNew();
            TerminateJobObject(job, 1);
            do {
                Accounting info;
                bool empty = QueryInformationJobObject(job, 1, out info,
                    (uint)Marshal.SizeOf(typeof(Accounting)), IntPtr.Zero) && info.Active == 0;
                if (empty && WaitForSingleObject(process.Process, 0) == 0) return true;
                Thread.Sleep(10);
            } while (clock.ElapsedMilliseconds < 5000);
            return false;
        }
        public static bool SingleObject(string text) {
            // Framing only: ConvertFrom-Json still validates JSON syntax. Some
            // editions accept trailing JSON content, so prove one root ourselves.
            text = text.Trim();
            if (text.Length == 0 || text[0] != '{') return false;
            int depth = 0;
            bool quoted = false, escaped = false;
            for (int i = 0; i < text.Length; i++) {
                char ch = text[i];
                if (quoted) {
                    if (escaped) escaped = false;
                    else if (ch == '\\') escaped = true;
                    else if (ch == '"') quoted = false;
                } else {
                    if (ch == '"') quoted = true;
                    else if (ch == '{' || ch == '[') depth++;
                    else if (ch == '}' || ch == ']') {
                        depth--;
                        if (depth == 0) return i == text.Length - 1 && ch == '}';
                    }
                }
            }
            return false;
        }
        public static string Run(string program, string arguments, string directory) {
            using (CandidateProbe probe = new CandidateProbe()) {
                bool completed = false;
                try {
                    probe.Prepare();
                    Stopwatch clock = Stopwatch.StartNew();
                    probe.Start(program, arguments, directory);
                    string result = probe.Observe(clock);
                    completed = true;
                    return result;
                } finally {
                    if (!completed && !probe.Cleanup())
                        throw new InvalidOperationException("candidate launcher cleanup unconfirmed; activation refused");
                }
            }
        }
        public void Dispose() {
            // Keep kill-on-close enabled until the last job handle is closed.
            Close(ref job);
            Close(ref process.Thread); Close(ref process.Process);
            Close(ref input); Close(ref outputWrite); Close(ref errorWrite);
            Close(ref output.Handle); Close(ref error.Handle);
            if (attributesReady) DeleteProcThreadAttributeList(attributes);
            if (attributes != IntPtr.Zero) Marshal.FreeHGlobal(attributes);
            if (jobList != IntPtr.Zero) Marshal.FreeHGlobal(jobList);
            if (handleList != IntPtr.Zero) Marshal.FreeHGlobal(handleList);
            attributesReady = false;
            attributes = jobList = handleList = IntPtr.Zero;
        }
    }
}
'@
}

function Test-PreviewCandidateLauncher {
    param([string]$Directory, [string]$ProvenancePath)
    $expected = (Get-Content -LiteralPath $ProvenancePath -Raw | ConvertFrom-Json).acq
    if ($expected.acq_version -cne $Version -or $expected.source_revision -cnotmatch '\A[0-9a-f]{40}\z') {
        throw 'invalid candidate provenance identity'
    }
    $saved = @{}
    try {
        foreach ($name in @('ACQ_RUNTIME', 'ACQ_VERSION', 'ACQ_SOURCE_REVISION', 'PYTHONHOME', 'PYTHONPATH', 'PYTHONDONTWRITEBYTECODE')) {
            $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
        $env:PYTHONDONTWRITEBYTECODE = '1'
        Initialize-PreviewProbe
        foreach ($name in @('acq-python.ps1', 'acq-python.cmd')) {
            $launcher = Join-Path $Directory $name
            if ($name.EndsWith('.ps1')) {
                $program = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
                $arguments = '-NoLogo -NoProfile -File "' + $launcher + '" version --json'
            }
            else {
                $program = Join-Path $env:SystemRoot 'System32\cmd.exe'
                $arguments = '/d /s /c ""' + $launcher + '" version --json"'
            }
            if (-not (Test-AbsolutePath $program)) { throw 'candidate probe requires absolute program' }
            $output = [AcqPreview.CandidateProbe]::Run($program, $arguments, $Directory)
            # Require an object, not a JSON array that PowerShell can enumerate.
            if (-not [AcqPreview.CandidateProbe]::SingleObject($output)) { throw 'candidate launcher must return one report object' }
            try { $reports = @($output | ConvertFrom-Json -ErrorAction Stop) }
            catch { throw 'candidate launcher returned malformed JSON' }
            if ($reports.Count -ne 1) { throw 'candidate launcher must return one report object' }
            $report = $reports[0]
            if ($report.command -cne 'version' -or $report.data.impl -cne 'python' -or
                $report.data.acq_version -cne $Version -or $report.data.source_revision -cne $expected.source_revision) {
                throw 'candidate launcher identity mismatch'
            }
        }
    }
    finally {
        foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
    }
}

function Test-PreviewVersionFiles {
    param([string]$SourceDirectory, [string]$Destination)
    Test-PreviewPath $Destination
    $presentRoot = Get-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
    if ($presentRoot -and -not $presentRoot.PSIsContainer) { throw 'version destination is not a directory' }
    foreach ($item in @(Get-ChildItem -LiteralPath $SourceDirectory -Force -Recurse)) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'preview archive contains links' }
        $rel = $item.FullName.Substring($SourceDirectory.Length + 1)
        if ($rel -like '.acq-python-preview-*') { throw 'archive contains reserved preview receipt' }
        $path = Join-Path $Destination $rel
        Test-PreviewPath $path
        $present = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if ($presentRoot -and -not $present) { throw "retained version is missing verified file: $rel" }
        if ($present -and ($present.PSIsContainer -ne $item.PSIsContainer -or
            (-not $item.PSIsContainer -and (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -cne
                (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash))) {
            throw "non-identical existing preview file: $rel"
        }
    }
    if ($presentRoot) {
        foreach ($tree in @('py-acq', 'wheelhouse')) {
            foreach ($item in @(Get-ChildItem -LiteralPath (Join-Path $Destination $tree) -Force -Recurse)) {
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'retained version contains links' }
                $rel = $item.FullName.Substring($Destination.Length + 1)
                if (-not $item.PSIsContainer -and -not (Test-Path -LiteralPath (Join-Path $SourceDirectory $rel) -PathType Leaf)) {
                    throw "unverified retained executable file: $rel"
                }
            }
        }
    }
}

function Install-PreviewVersion {
    param([string]$SourceDirectory, [string]$ProvenancePath, [string]$ArchiveHash,
          [string]$SumsPath, [string]$SourceIdentity)
    $versions = "$InstallDir.versions"
    $destination = Join-Path $versions $Version
    if (Get-Item -LiteralPath (Join-Path $SourceDirectory 'bin') -Force -ErrorAction SilentlyContinue) {
        throw 'preview archive must not supply bin; only preview shims may be exposed'
    }
    Copy-Item -LiteralPath $ProvenancePath -Destination (Join-Path $SourceDirectory 'provenance.json')
    Test-PreviewVersionFiles $SourceDirectory $destination
    # Freeze bytecode before the real launcher's isolated runtime probe too.
    [IO.File]::WriteAllText((Join-Path $SourceDirectory '.acq-python-preview-receipt.json'), '{"channel":"python"}')
    Test-PreviewCandidateLauncher $SourceDirectory $ProvenancePath
    if (-not (Test-Path -LiteralPath $destination)) {
        Test-PreviewPath $versions
        New-Item -ItemType Directory -Path $versions -Force | Out-Null
        $stage = Join-Path $versions ('.acq-python-preview-stage-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage | Out-Null
        try {
            foreach ($item in @(Get-ChildItem -LiteralPath $SourceDirectory -Force)) {
                Copy-Item -LiteralPath $item.FullName -Destination $stage -Recurse -ErrorAction Stop
            }
            $receipt = @{ channel='python'; version=$Version; root=$destination; source=$SourceIdentity;
                archive=$PackageName; sha256=$ArchiveHash;
                checksums_sha256=(Get-FileHash -LiteralPath $SumsPath -Algorithm SHA256).Hash;
                provenance_sha256=(Get-FileHash -LiteralPath $ProvenancePath -Algorithm SHA256).Hash }
            $receipt | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stage '.acq-python-preview-receipt.json') -Encoding utf8
            Move-PreviewDirectoryNoClobber $stage $destination
        }
        finally { if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force } }
    }
    Test-PreviewCandidateLauncher $destination $ProvenancePath
    $bin = Join-Path $InstallDir 'bin'
    New-Item -ItemType Directory -Path $bin -Force | Out-Null
    # Do not expose an unverified legacy route after explicit removal. With no
    # PS1 present, the first new public command selects the validated candidate.
    $ps1 = Join-Path $bin 'acq-python.ps1'; $cmd = Join-Path $bin 'acq-python.cmd'
    if ($null -eq $previewOldPs1) {
        Set-PreviewOwnedShim $ps1 $null (Get-PreviewVersionPs1Text $Version)
        $script:previewOldPs1 = Get-PreviewVersionPs1Text $Version
    }
    Set-PreviewOwnedShim $cmd $previewOldCmd (Get-PreviewDelegateCmdText)
    Set-PreviewOwnedShim $ps1 $previewOldPs1 (Get-PreviewVersionPs1Text $Version)
    Write-Host "Activated Python preview $Version; previous trees retained. Roll back with the recorded pin and verified assets."
}

function Test-PreviewShim {
    param([string]$Path, [string]$Expected)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if (-not $item) { return $false }
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
    try { return ([Convert]::ToBase64String([IO.File]::ReadAllBytes($Path)) -ceq [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($Expected))) }
    catch { return $false }
}

function Remove-PreviewShimByHandle {
    param([string]$Path, [string]$Expected)
    # The same open handle proves bytes, final path, and deletion identity.
    # Denying write/delete sharing prevents replacement while this handle lives.
    if (-not ('AcqPreview.ShimRemoval' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
namespace AcqPreview {
    public static class ShimRemoval {
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern uint GetFinalPathNameByHandleW(SafeFileHandle h,
            StringBuilder path, uint length, uint flags);
        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        static extern bool SetFileInformationByHandle(SafeFileHandle h,
            int kind, ref byte info, uint size);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern SafeFileHandle CreateFileW(string path, uint access,
            uint share, IntPtr security, uint creation, uint flags, IntPtr template);
        public static bool Remove(string path, byte[] expected) {
            using (SafeFileHandle handle = CreateFileW(path, 0x80010000, 1,
                IntPtr.Zero, 3, 0x00200000, IntPtr.Zero)) {
                if (handle.IsInvalid) return false;
                StringBuilder final = new StringBuilder(32768);
                uint n = GetFinalPathNameByHandleW(handle, final, (uint)final.Capacity, 0);
                if (n == 0 || n >= final.Capacity) return false;
                string actualPath = final.ToString();
                string full = System.IO.Path.GetFullPath(path);
                string wanted = full.StartsWith(@"\\")
                    ? @"\\?\UNC\" + full.Substring(2) : @"\\?\" + full;
                if (!String.Equals(actualPath, wanted, StringComparison.OrdinalIgnoreCase)) return false;
                using (FileStream stream = new FileStream(handle, FileAccess.Read)) {
                    if (stream.Length != expected.Length) return false;
                    byte[] actual = new byte[expected.Length];
                    int offset = 0;
                    while (offset < actual.Length) {
                        int count = stream.Read(actual, offset, actual.Length - offset);
                        if (count == 0) return false;
                        offset += count;
                    }
                    for (int i = 0; i < actual.Length; i++)
                        if (actual[i] != expected[i]) return false;
                    byte disposition = 1;
                    if (!SetFileInformationByHandle(handle, 4, ref disposition, 1))
                        throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
                    return true;
                }
            }
        }
    }
}
'@
    }
    return [AcqPreview.ShimRemoval]::Remove($Path, [Text.Encoding]::ASCII.GetBytes($Expected))
}

function Test-PreviewTreeHasNoReparsePoints {
    if (-not (Test-Path -LiteralPath $InstallDir -PathType Container)) { return }
    foreach ($item in @(Get-ChildItem -LiteralPath $InstallDir -Force -Recurse)) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "preview tree contains a link: $($item.FullName)" }
    }
}

function Test-PreviewOwnership {
    $script:previewVersionSwitch = $false
    $script:previewOldCmd = $null
    $script:previewOldPs1 = $null
    if ($DryRun -and [Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
        Write-Host '  [dry-run] native Windows ownership preflight required before download'
        return
    }
    if ($InstallDir.Length -gt 3) { $script:InstallDir = $InstallDir.TrimEnd('\', '/') }
    Test-PreviewPath $InstallDir
    $script:previewBackup = "$InstallDir.acq-python-preview-previous"
    Test-PreviewPath $previewBackup
    if (-not $RemovePreview -and (Test-Path -LiteralPath $previewBackup)) {
        throw 'preview recovery backup retained; inspect and move it aside before reinstalling'
    }
    $script:previewReceiptPath = Join-Path $InstallDir '.acq-python-preview-receipt.json'
    if (-not $RemovePreview -and (Get-Item -LiteralPath $InstallDir -Force -ErrorAction SilentlyContinue)) {
        if (-not (Test-Path -LiteralPath $previewReceiptPath -PathType Leaf)) { throw 'preview root has no matching receipt' }
        Test-PreviewPath $previewReceiptPath
        $receipt = Get-Content -LiteralPath $previewReceiptPath -Raw | ConvertFrom-Json
        if ($receipt.channel -cne 'python' -or $receipt.root -cne $InstallDir) { throw 'preview receipt identity mismatch' }
        Test-PreviewTreeHasNoReparsePoints
        if ($receipt.version -and $receipt.version -cne $Version) { $script:previewVersionSwitch = $true }
    }
    Test-PreviewPath "$InstallDir.versions"
    if (Get-Item -LiteralPath "$InstallDir.versions" -Force -ErrorAction SilentlyContinue) { $script:previewVersionSwitch = $true }
    foreach ($name in @('acq-python.cmd', 'acq-python.ps1')) {
        $rel = "bin\$name"
        $target = Join-Path $InstallDir $rel
        Test-PreviewPath $target
        $expected = Get-PreviewOwnedShimText $target $name
        $item = Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        if (-not $RemovePreview -and $item -and $null -eq $expected) { throw "refusing foreign preview command: $name" }
        if ($name -ceq 'acq-python.cmd') { $script:previewOldCmd = $expected }
        else { $script:previewOldPs1 = $expected }
    }
    $bin = Join-Path $InstallDir 'bin'
    if (-not $RemovePreview -and (Test-Path -LiteralPath $bin)) {
        foreach ($item in @(Get-ChildItem -LiteralPath $bin -Force)) {
            if ($item.Name -cnotin @('acq-python.cmd', 'acq-python.ps1')) { throw 'preview bin contains an unexpected command' }
        }
    }
}

if ($Help) {
    Show-Usage
    exit 0
}

$sha256Given = ($null -ne $PSBoundParameters -and $PSBoundParameters.Keys -contains 'Sha256') -or $Sha256
if ($sha256Given -and $Sha256 -cnotmatch '\A[0-9a-fA-F]{64}\z') {
    [Console]::Error.WriteLine("error: -Sha256 requires exactly 64 hex characters")
    exit 2
}

# The -Channel flag is the update-channel seam (ADR-0065). On this fork the only
# channel is `python` (the default); any other value fails closed.
if ($Channel -cne "python") {
    [Console]::Error.WriteLine("unknown channel '$Channel' (only 'python' is supported on this fork)")
    exit 2
}

if (-not $RemovePreview -and (-not $PSBoundParameters.ContainsKey('Version') -or $Version -cnotmatch '\A[0-9]+\.[0-9]+\.[0-9]+-rc\.[0-9]+\z')) {
    [Console]::Error.WriteLine('Python preview requires an explicit -Version X.Y.Z-rc.N pin')
    exit 2
}

# An -InstallDir that is not fully qualified would resolve against the current
# directory (or, for C:x and \x, the current drive), and the PATH entry added
# for it would be relative too. Refuse it before anything else, -DryRun
# included, as install.sh refuses a relative --install-dir. An empty
# -InstallDir '' is refused the same way rather than read as "use the default",
# as install.sh refuses an empty --install-dir. Run as `irm ... | iex`, the text
# runs in the caller's scope, where $PSBoundParameters can be $null, so it is
# checked first; a non-empty -InstallDir is still validated there.
$installDirGiven = ($null -ne $PSBoundParameters -and $PSBoundParameters.ContainsKey('InstallDir')) -or $InstallDir
if ($installDirGiven -and -not (Test-AbsolutePath $InstallDir)) {
    [Console]::Error.WriteLine("error: -InstallDir must be an absolute path, got '$(Format-Shown $InstallDir)'; pass a fully qualified -InstallDir (for example C:\acq) or omit it to use the default")
    exit 1
}

# -Help and -DryRun are read-only/planning paths and must not require a user
# profile. Resolve the install dir lazily: -DryRun falls back to a placeholder
# when no absolute Local AppData folder exists, and only the real install path
# requires one.
if ($DryRun) {
    if (-not $InstallDir) {
        try { $InstallDir = Get-DefaultInstallDir } catch { $InstallDir = "<LOCALAPPDATA>\Programs\acq-python-preview" }
    }
    Write-Host "  [dry-run] check host is Windows"
}
else {
    if ([System.Environment]::OSVersion.Platform -ne [System.PlatformID]::Win32NT) {
        throw "install.ps1 is only supported on Windows hosts."
    }
    if (-not $InstallDir) {
        $InstallDir = Get-DefaultInstallDir
    }
}

if (-not $DryRun -and -not $RemovePreview) {
    # Cold Windows PowerShell entry must not depend on profile imports or the
    # caller's module search path. Load this running edition's built-in hashing,
    # JSON and archive commands before ownership checks or asset verification.
    # Keep imports in script scope for all installer helpers; no path fallback.
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1') -Scope Local -ErrorAction Stop
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Archive\Microsoft.PowerShell.Archive.psd1') -Scope Local -ErrorAction Stop
}

Write-Step "Installing acq"
Test-PreviewOwnership
if ($RemovePreview) {
    foreach ($name in @('acq-python.cmd', 'acq-python.ps1')) {
        $target = Join-Path $InstallDir "bin\$name"
        $expected = Get-PreviewOwnedShimText $target $name
        if (-not $DryRun -and $null -ne $expected -and (Remove-PreviewShimByHandle $target $expected)) { Write-Host "Removed exact preview command: $name" }
        elseif (Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue) { Write-Warn "preserving foreign preview command: $name" }
    }
    Write-Host 'Preview backout complete; unknown files, receipts and PATH preserved.'
    exit 0
}
$null = Resolve-Source
Install-AcqZip
Write-Host "Preview PATH directory: $InstallDir\bin (PATH was not changed)"

if (-not $DryRun -and -not $NoPrereqCheck) { Write-Host 'Existing sandbox backends were not changed.' }

Write-Step "Done"
Write-Host "Try it now: acq-python version"
