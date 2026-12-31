#!/usr/bin/env bats

# Tests for the acq v1 Windows installer (install.ps1) — ADR-0060. Windows x64
# only: a checksum-verified acq-windows-x64.zip installed under LOCALAPPDATA, with
# consent-gated user PATH and no elevation. The functional install path needs a
# Windows host; these tests assert the source invariants and exercise -Help and
# -DryRun under pwsh when available.

load './helper.bash'

setup() {
  acq_setup_stubs
  export ACQ_INSTALL_CHANNEL=python
}

teardown() {
  # A test may mark the ownership marker read-only to force a failed rename;
  # clear that so the stub tree can be removed.
  if [ -n "${READONLY_MARKER:-}" ] && [ -e "$READONLY_MARKER" ]; then
    chmod u+w "$READONLY_MARKER" 2>/dev/null || true
  fi
  acq_teardown_stubs
}

@test "windows installer: embedded stable version matches POSIX stable version" {

  sh_version=$(sed -n 's/^DEFAULT_RELEASE_VERSION="\([^"]*\)".*/\1/p' "$REPO_ROOT/install.sh")
  ps_version=$(sed -n 's/^    \[string\]\$Version = "\([^"]*\)".*/\1/p' "$REPO_ROOT/install.ps1" | head -n 1)
  assert_equal "$ps_version" "$sh_version"
}

@test "windows installer: verifies the zip against SHA256SUMS before writing" {
  installer=$(cat "$REPO_ROOT/install.ps1")

  assert_regex "$installer" 'function Get-ExpectedHash'
  assert_regex "$installer" 'Get-FileHash -Algorithm SHA256'
  assert_regex "$installer" 'SHA-256 verification failed'
  assert_regex "$installer" 'SHA256SUMS has no entry'
}

@test "windows installer: PATH is consent-gated and never inferred non-interactively" {
  installer=$(cat "$REPO_ROOT/install.ps1")

  assert_regex "$installer" 'function Confirm-Action'
  assert_regex "$installer" '\[Console\]::IsInputRedirected'
  assert_regex "$installer" 'SetEnvironmentVariable\("Path"'
}

@test "windows installer: never elevates" {
  local code
  code=$(sed '/^[[:space:]]*Write-Host /d' "$REPO_ROOT/install.ps1")
  refute_regex "$code" 'Enable-WindowsOptionalFeature|Start-Process.*-Verb RunAs|Restart-Computer'
  # A printed command is allowed; an executable one must still trip the guard.
  assert_regex "$code"$'\nEnable-WindowsOptionalFeature -Online' 'Enable-WindowsOptionalFeature'
}

@test "windows installer: never pipes a remote script to iex" {
  # The usage here-string documents the `irm … | iex` bootstrap; that prose must
  # not read as the installer itself piping a remote script to iex. Strip the
  # here-string body, comments, and Write-* helpers, then assert on what runs.
  code=$(awk '
    /@"/   { inheredoc = 1 }
    /^"@/  { inheredoc = 0; next }
    inheredoc { next }
    /^[[:space:]]*#/ { next }
    /Write-(Host|Warn|Warning)/ { next }
    { print }
  ' "$REPO_ROOT/install.ps1")

  refute_regex "$code" '(irm|Invoke-RestMethod|Invoke-WebRequest)[^|]*\|[[:space:]]*(iex|Invoke-Expression)'
  refute_regex "$code" 'install\.microsandbox\.dev'
}

@test "windows installer: installs a checksum-verified zip under LOCALAPPDATA" {
  installer=$(cat "$REPO_ROOT/install.ps1")

  assert_regex "$installer" 'acq-windows-x64\.zip'
  assert_regex "$installer" 'LOCALAPPDATA.*Programs\\acq'
  assert_regex "$installer" 'Expand-Archive'
  assert_regex "$installer" 'py-acq\\runtime\\python\.exe'
}

# acq.cmd starts acq.ps1, whose default (Python) branch needs py-acq\src; its
# ACQ_IMPL=bash branch runs the Bash `acq`, which sources acq.backends\common.sh
# before anything else. A zip missing any of them must fail closed, as in
# install.sh.
@test "windows installer: gates the launchers, the backend tree and the source" {
  installer=$(cat "$REPO_ROOT/install.ps1")

  assert_regex "$installer" '"acq\.ps1", "acq", "acq\.backends\\common\.sh", "py-acq\\src\\acq_py\\__init__\.py"'
  assert_regex "$installer" 'throw "release archive is missing \$required\."'
}

@test "windows preview: provenance hashes precede extraction" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" 'Get-PreviewAsset.*ProvenanceName'
  assert_regex "$src" 'Get-ExpectedHash -SumsPath \$sumsPath -Name \$ProvenanceName'
  assert_regex "$src" 'checksum mismatch for \$ProvenanceName'
  local hash_line extract_line
  hash_line=$(printf '%s\n' "$src" | grep -nF 'throw "checksum mismatch for $ProvenanceName' | cut -d: -f1)
  extract_line=$(printf '%s\n' "$src" | grep -nF 'Expand-Archive -LiteralPath $zipPath' | head -n 1 | cut -d: -f1)
  [ "$hash_line" -lt "$extract_line" ]
}

@test "windows preview: wheelhouse gates atomic publication" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" 'missing the dependency wheelhouse'
  assert_regex "$src" 'Move-PreviewDirectoryNoClobber \$publish \$InstallDir'
  [ "$(printf '%s\n' "$src" | grep -n 'missing the dependency wheelhouse' | cut -d: -f1)" -lt "$(printf '%s\n' "$src" | grep -n 'Move-PreviewDirectoryNoClobber $publish' | cut -d: -f1)" ]
}

@test "windows preview: incoming files must match existing preview content" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" 'sha256 = \$actual'
  assert_regex "$src" 'provenance_sha256 = \$provActual'
  assert_regex "$src" 'files = \$manifest'
  assert_regex "$src" 'non-identical existing preview file'
  assert_regex "$src" 'ConvertTo-Json -Depth 5'
}

@test "windows preview: dry run describes isolated command and receipt" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" 'require the provenance manifest'
  assert_regex "$src" 'launchers, backend tree, runtime, source, wheelhouse'
  assert_regex "$src" 'separate preview ownership receipt'
  assert_regex "$src" 'only acq-python.cmd and acq-python.ps1'
}

@test "windows PowerShell: installer -Help and -DryRun execute when pwsh is available" {
  command -v pwsh >/dev/null 2>&1 || skip "pwsh not available"

  run pwsh -NoLogo -NoProfile -File "$REPO_ROOT/install.ps1" -Channel python -Version 5.0.0-rc.1 -Help
  assert_success
  assert_output --partial 'install.ps1 - install acq'

  run pwsh -NoLogo -NoProfile -File "$REPO_ROOT/install.ps1" -Channel python -Version 5.0.0-rc.1 -DryRun
  assert_success
  assert_output --partial '[dry-run]'
  assert_output --partial '/provenance.json'
  assert_output --partial 'require the provenance manifest (provenance.json)'
  assert_output --partial 'launchers, backend tree, runtime, source, wheelhouse'
  assert_output --partial 'install provenance.json and'
  assert_output --partial 'separate preview ownership receipt'

  run pwsh -NoLogo -NoProfile -File "$REPO_ROOT/install.ps1" -Channel python -Version 5.0.0-rc.1 -DryRun -Source 'offline-assets'
  assert_success
  assert_output --partial '[dry-run] read offline-assets/SHA256SUMS, offline-assets/provenance.json and offline-assets/acq-windows-x64.zip from the offline asset set'
  refute_output --partial '[dry-run] download'
}

@test "windows PowerShell: installer parses when pwsh is available" {
  command -v pwsh >/dev/null 2>&1 || skip "pwsh not available"

  if command -v cygpath >/dev/null 2>&1; then
    repo_root_win=$(cygpath -w "$REPO_ROOT")
  else
    repo_root_win="$REPO_ROOT"
  fi

  run pwsh -NoLogo -NoProfile -Command '
    $tokens = $null
    $errors = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile(
      (Join-Path "'"$repo_root_win"'" "install.ps1"),
      [ref]$tokens,
      [ref]$errors
    )
    if ($errors.Count) {
      $errors | ForEach-Object { $_.ToString() }
      exit 1
    }
  '
  assert_success
}

@test "windows stable installer: every existing replacement shares backup acknowledgement" {
  local body helper
  body=$(sed -n '/^function Ensure-Msb {/,/^}/p' "$REPO_ROOT/install.ps1")
  helper=$(sed -n '/^function Confirm-MsbBackup {/,/^}/p' "$REPO_ROOT/install.ps1")
  [ "$(printf '%s\n' "$body" | grep -c 'Confirm-MsbBackup -Found')" -eq 2 ]
  [ "$(printf '%s\n' "$helper" | grep -c 'Backup complete?')" -eq 1 ]
  # Both existing-install branches acknowledge immediately before replacement.
  [ "$(printf '%s\n' "$body" | sed '/^[[:space:]]*$/d' | grep -A1 'Confirm-MsbBackup -Found' | grep -c 'Install-MsbPinned')" -eq 2 ]
  ! printf '%s\n' "$body" | sed -n '/Write-Step "msb is not installed"/,$p' | grep -q 'Confirm-MsbBackup'
}

@test "windows stable installer: backup refusal throws before replacement" {
  command -v pwsh >/dev/null 2>&1 || skip 'PowerShell unavailable; backup refusal execution unverified'
  run env ACQ_TEST_INSTALLER_PATH="$REPO_ROOT/install.ps1" pwsh -NoProfile -Command '
    $text = Get-Content -Raw -LiteralPath $env:ACQ_TEST_INSTALLER_PATH
    $stable = $text.Substring(0, $text.IndexOf("if (`$Channel -cne"))
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($stable, [ref]$null, [ref]$null)
    foreach ($f in $ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]}, $true)) {
      Invoke-Expression $f.Extent.Text
    }
    $MsbMinVersion="0.6.9"; $MsbBlockedVersionMin="0.7.0"; $MsbBlockedVersionMax="0.7.2"; $MsbPinnedVersion="0.8.4"
    $script:calls=0; $script:installs=0
    function Get-Command { [pscustomobject]@{ Source="fixture-msb" } }
    function Get-MsbVersion { $script:found }
    function Confirm-Action { param($Prompt) if ($Prompt -like "Backup complete?*") { $script:calls++; return $false }; return $true }
    function Install-MsbPinned { $script:installs++ }
    foreach ($version in "0.6.8", "0.7.2") {
      $script:found=$version; $script:calls=0
      try { Ensure-Msb; exit 1 } catch {
        if ($_.Exception.Message -notlike "*catalog untouched*" -or $script:calls -ne 1 -or $script:installs -ne 0) { exit 1 }
      }
    }
    # Expected caught exceptions leave $? false under -Command.
    exit 0'
  assert_success
}

@test "windows PowerShell: acq.ps1 parses when pwsh is available" {
  command -v pwsh >/dev/null 2>&1 || skip "pwsh not available"

  if command -v cygpath >/dev/null 2>&1; then
    repo_root_win=$(cygpath -w "$REPO_ROOT")
  else
    repo_root_win="$REPO_ROOT"
  fi

  run pwsh -NoLogo -NoProfile -Command '
    $tokens = $null
    $errors = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile(
      (Join-Path "'"$repo_root_win"'" "acq.ps1"),
      [ref]$tokens,
      [ref]$errors
    )
    if ($errors.Count) {
      $errors | ForEach-Object { $_.ToString() }
      exit 1
    }
  '
  assert_success
}

# The Bash acq rejects any ACQ_IMPL but the exact strings bash and python, so
# the launcher must not let PowerShell's case-insensitive -ne/-eq accept
# PYTHON or Bash. The check runs before anything Windows-specific, so pwsh on
# any host exercises it.
@test "windows launcher: ACQ_IMPL is compared case-sensitively" {
  launcher=$(cat "$REPO_ROOT/acq.ps1")
  refute_regex "$launcher" '\$acqImpl -(ne|eq|ieq|ine) '
  assert_regex "$launcher" '\$acqImpl -cne "bash"'
  assert_regex "$launcher" '\$acqImpl -cne "python"'

  command -v pwsh >/dev/null 2>&1 || return 0
  local impl
  for impl in PYTHON Python BASH Bash; do
    run env ACQ_IMPL="$impl" pwsh -NoLogo -NoProfile -File "$REPO_ROOT/acq.ps1" version
    assert_failure 2
    assert_output --partial "unsupported ACQ_IMPL '$impl'"
  done
}

# On Windows an unset ACQ_IMPL selects the Python implementation (ADR-0066),
# never the Bash one. The selection and the interpreter checks that come before
# any Windows-only step run under pwsh on any host: a relative ACQ_RUNTIME is
# refused, and with no managed runtime and no drive-rooted PATH entry the
# launcher fails closed with the remedies instead of starting Bash.
@test "windows launcher: ordinary command defaults to Bash while preview is explicit" {

  local src; src=$(cat "$REPO_ROOT/acq.ps1")
  assert_regex "$src" '\$acqImpl = "bash"'
  grep -q 'set "ACQ_IMPL=python"' "$REPO_ROOT/acq-python.cmd"
  grep -q "\$env:ACQ_IMPL = 'python'" "$REPO_ROOT/acq-python.ps1"
}

@test "windows launcher: acq.ps1 run in a session puts its environment changes back" {
  launcher=$(cat "$REPO_ROOT/acq.ps1")
  assert_regex "$launcher" "foreach \\(\\\$name in @\\('NoDefaultCurrentDirectoryInExePath', 'PYTHONPATH', 'PYTHONDONTWRITEBYTECODE', 'ACQ_PROVIDER_INPUT_DATA_DIR'\\)\\)"

  command -v pwsh >/dev/null 2>&1 || return 0
  # pwsh needs a Windows path under Git Bash; an MSYS /d/... path is not a script it can find.
  local launcher_path="$REPO_ROOT/acq.ps1"
  if command -v cygpath >/dev/null 2>&1; then
    launcher_path=$(cygpath -w "$launcher_path")
  fi
  run env ACQ_IMPL=bogus pwsh -NoLogo -NoProfile -NonInteractive -Command "
    \$env:NoDefaultCurrentDirectoryInExePath = 'kept'
    \$env:PYTHONPATH = 'kept-too'
    & '$launcher_path' version
    Write-Output (\"AFTER code=\$LASTEXITCODE nodefault=\$env:NoDefaultCurrentDirectoryInExePath pythonpath=\$env:PYTHONPATH\")
  "
  assert_output --partial "unsupported ACQ_IMPL 'bogus'"
  assert_output --partial "AFTER code=2 nodefault=kept pythonpath=kept-too"
}

# acq.ps1 reads its arguments from its own command line only when it sees the
# exact shape acq.cmd starts it with; the two files must agree on that shape.
@test "windows launcher: acq.cmd starts acq.ps1 in the shape acq.ps1 recognises" {
  cmd=$(cat "$REPO_ROOT/acq.cmd")
  launcher=$(cat "$REPO_ROOT/acq.ps1")
  assert_regex "$cmd" '"%ACQ_POWERSHELL%" -NoLogo -NoProfile -File "%ACQ_PS1%" %\*'
  assert_regex "$launcher" "\\\$argv\\[1\\] -cne '-NoLogo' -or \\\$argv\\[2\\] -cne '-NoProfile' -or \\\$argv\\[3\\] -cne '-File'"
}

# Windows PowerShell 5.1's call operator drops an empty argument and leaves an
# embedded double quote unescaped, so the Bash branch (which still uses it)
# must refuse such an argument with exit 2 rather than run a changed command.
@test "windows launcher: the Bash branch refuses arguments legacy passing would change" {
  launcher=$(cat "$REPO_ROOT/acq.ps1")
  assert_regex "$launcher" 'function Test-AcqLegacyNativeArguments'
  assert_regex "$launcher" '\$version\.Major -lt 7 -or \(\$version\.Major -eq 7 -and \$version\.Minor -lt 3\)'
  assert_regex "$launcher" "\\\$text\\.Length -eq 0 -or \\\$text\\.Contains\\('\"'\\)"
  assert_regex "$launcher" 'Set ACQ_IMPL=python, which forwards arguments unchanged'
  # The refusal runs before the call operator starts bash.exe.
  check_line=$(grep -n 'if (Test-AcqLegacyNativeArguments) {' "$REPO_ROOT/acq.ps1" | head -n 1 | cut -d: -f1)
  bash_line=$(grep -n '^& \$bash --noprofile --norc' "$REPO_ROOT/acq.ps1" | head -n 1 | cut -d: -f1)
  [ -n "$check_line" ] && [ -n "$bash_line" ] && [ "$check_line" -lt "$bash_line" ]
}

@test "windows preview: default root validates LOCALAPPDATA independently of stable route" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  grep -q 'if (-not (Test-AbsolutePath $base))' "$REPO_ROOT/install.ps1"
  grep -q 'Programs\\acq-python-preview' "$REPO_ROOT/install.ps1"
  assert_regex "$src" 'Test-PreviewPath \$InstallDir'
}

@test "windows preview: absolute path gate precedes ownership and download" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" 'installDirGiven.*ContainsKey'
  assert_regex "$src" 'must be an absolute path'
  grep -q '^Test-PreviewOwnership' <<< "$src"
}

@test "windows PowerShell: a relative -InstallDir is refused when pwsh is available" {
  command -v pwsh >/dev/null 2>&1 || skip "pwsh not available"
  mkdir -p "$STUBDIR/work"
  cd "$STUBDIR/work" || return 1

  local rel installer="$REPO_ROOT/install.ps1"
  # MSYS2_ARG_CONV_EXCL below stops Git Bash rewriting every argument, the
  # script path included, so pass pwsh the script's Windows path explicitly.
  if command -v cygpath >/dev/null 2>&1; then
    installer=$(cygpath -w "$installer")
  fi
  # An empty value and a UNC server with no share are refused like a relative one.
  # MSYS2_ARG_CONV_EXCL keeps Git Bash from rewriting the //server argument.
  for rel in rel-inst 'C:rel-inst' '\rel-inst' '' '\\server' '\\server\' '//server'; do
    MSYS2_ARG_CONV_EXCL='*' run pwsh -NoLogo -NoProfile -File "$installer" -Channel python -Version 5.0.0-rc.1 -DryRun -InstallDir "$rel"
    assert_failure 1
    assert_output --partial "-InstallDir must be an absolute path, got '$rel'"
    refute_output --partial '[dry-run]'
  done
  # The refused value is echoed with control characters replaced.
  run pwsh -NoLogo -NoProfile -File "$installer" -Channel python -Version 5.0.0-rc.1 -DryRun -InstallDir $'rel\033]0;t\007x'
  assert_failure 1
  assert_output --partial "got 'rel?]0;t?x'"
  refute_output --partial $'\033'
  # A fully qualified -InstallDir is accepted.
  run pwsh -NoLogo -NoProfile -File "$installer" -Channel python -Version 5.0.0-rc.1 -DryRun -InstallDir 'C:\acq-test'
  assert_success
  assert_output --partial 'install dir: C:\acq-test'
  MSYS2_ARG_CONV_EXCL='*' run pwsh -NoLogo -NoProfile -File "$installer" -Channel python -Version 5.0.0-rc.1 -DryRun -InstallDir '\\server\share\acq'
  assert_success
  assert_output --partial 'install dir: \\server\share\acq'
  run ls -A "$STUBDIR/work"
  assert_output ''
}

@test "windows PowerShell: a relative LOCALAPPDATA never names the install dir" {
  command -v pwsh >/dev/null 2>&1 || skip "pwsh not available"
  mkdir -p "$STUBDIR/work"
  cd "$STUBDIR/work" || return 1

  run env LOCALAPPDATA=rel-local pwsh -NoLogo -NoProfile -File "$REPO_ROOT/install.ps1" -Channel python -Version 5.0.0-rc.1 -DryRun
  assert_success
  assert_output --partial '[dry-run]'
  refute_output --partial 'rel-local'
}

@test "windows installer: SHA256SUMS pin is strict and checked before reading entries" {
  local installer pin_line read_line
  installer=$(cat "$REPO_ROOT/install.ps1")
  assert_regex "$installer" '\[string\]\$Sha256'
  grep -qF "\\A[0-9a-fA-F]{64}\\z" "$REPO_ROOT/install.ps1"
  assert_regex "$installer" '\$sumsActual -ine \$Sha256'
  pin_line=$(grep -n 'if (\$sumsActual -ine' "$REPO_ROOT/install.ps1" | cut -d: -f1)
  read_line=$(grep -n '\$expected = Get-ExpectedHash' "$REPO_ROOT/install.ps1" | cut -d: -f1)
  [ "$pin_line" -lt "$read_line" ]
  command -v pwsh >/dev/null 2>&1 || return 0
  run pwsh -NoProfile -File "$REPO_ROOT/install.ps1" -Channel python -Version 5.0.0-rc.1 -Sha256 invalid -DryRun
  assert_failure 2
}

@test "windows installer: attestation uses PATH gh and fails closed except absence" {
  local installer
  installer=$(cat "$REPO_ROOT/install.ps1")
  assert_regex "$installer" 'Get-Command gh -CommandType Application'
  assert_regex "$installer" "'attestation', 'verify'"
  assert_regex "$installer" 'verified attestation'
  assert_regex "$installer" 'attestation absent'
  assert_regex "$installer" '\$failure = "attestation verification failed'
  assert_regex "$installer" 'catch \{ throw \$failure \}'
  # A missing subcommand is "no verifier"; present tooling must support the
  # structured-result contract, not an English success message (ADR-0060).
  assert_regex "$installer" "'attestation', 'verify', '--help'"
  refute_regex "$installer" "-cmatch 'Verification succeeded'"
  assert_regex "$installer" 'acq-attestation-verified'
  assert_regex "$installer" '2\.100\.0'
  assert_regex "$installer" '\-\-format'
  assert_regex "$installer" '\-\-jq'
  assert_regex "$installer" 'ACQ_INSTALL_NO_ATTESTATION'
  assert_regex "$installer" '\$NoAttestation.*-not \$Resolved.IsUrl'
}

@test "windows preview: does not run stable prerequisite installation" {

  local src; src=$(sed -n '/^Write-Step "Installing acq"/,$p' "$REPO_ROOT/install.ps1" | tail -n 32)
  refute_regex "$src" '^Ensure-Msb|^Show-Prerequisites|^Install-PinnedMsb'
  assert_regex "$src" 'Existing sandbox backends were not changed'
}

@test "windows preview: whole tree and receipt publish together by rename" {

  local src; src=$(sed -n '/^function Resolve-Source/,$p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" 'Set-Content -LiteralPath \(Join-Path \$publish'
  assert_regex "$src" 'Move-PreviewDirectoryNoClobber \$publish \$InstallDir'
  assert_regex "$src" 'Move-PreviewDirectoryNoClobber \$previewBackup \$InstallDir'
}

# Static call-chain guards complement native ownership/removal regressions in
# py-acq/tests/test_preview_windows.py; they do not prove Windows filesystem behavior.
@test "windows preview: ownership resolves exact shim text and refuses foreign commands" {
  local src
  src=$(sed -n '/^function Test-PreviewOwnership {/,/^}/p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" '\$expected = Get-PreviewOwnedShimText \$target \$name'
  assert_regex "$src" 'if \(-not \$RemovePreview -and \$item -and \$null -eq \$expected\) \{ throw "refusing foreign preview command'
  refute_regex "$src" 'Remove-Item|File\]::Delete|Filter "\.acq-previous|Filter "\$ownedMarker'
}

@test "windows preview: legacy shim ownership requires exact generated bytes" {
  local src
  src=$(sed -n '/^function Get-PreviewOwnedShimText {/,/^}/p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" '\$legacy = if .*Get-PreviewCmdText.*else.*Get-PreviewPs1Text'
  assert_regex "$src" 'if \(Test-PreviewShim \$Path \$legacy\) \{ return \$legacy \}'
  assert_regex "$src" 'return \$null'
}

@test "windows preview: delegate shim ownership requires exact generated bytes" {
  local src
  src=$(sed -n '/^function Get-PreviewOwnedShimText {/,/^}/p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" '\$delegate = Get-PreviewDelegateCmdText'
  assert_regex "$src" 'if \(Test-PreviewShim \$Path \$delegate\) \{ return \$delegate \}'
  assert_regex "$src" 'return \$null'
}

@test "windows preview: version marker alone cannot prove shim ownership" {
  local src
  src=$(sed -n '/^function Get-PreviewOwnedShimText {/,/^}/p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" '\$item\.PSIsContainer.*ReparsePoint.*return \$null'
  assert_regex "$src" '\$expected = Get-PreviewVersionPs1Text \$Matches\[1\]'
  assert_regex "$src" 'if \(Test-PreviewShim \$Path \$expected\) \{ return \$expected \}'
  assert_regex "$src" 'return \$null'
}

@test "windows preview: shim comparison rejects links and compares exact bytes" {
  local src
  src=$(sed -n '/^function Test-PreviewShim {/,/^}/p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" '\$item\.PSIsContainer.*ReparsePoint.*return \$false'
  assert_regex "$src" 'ReadAllBytes\(\$Path\).* -ceq .*ASCII.GetBytes\(\$Expected\)'
  assert_regex "$src" 'catch \{ return \$false \}'
}

@test "windows preview: removal requires recognized shim text and handle-bound deletion" {
  local src
  src=$(sed -n '/^if (\$RemovePreview) {/,/^}/p' "$REPO_ROOT/install.ps1")
  assert_regex "$src" '\$expected = Get-PreviewOwnedShimText \$target \$name'
  assert_regex "$src" '-not \$DryRun -and \$null -ne \$expected -and \(Remove-PreviewShimByHandle \$target \$expected\)'
  assert_regex "$src" 'elseif .*Get-Item.*Write-Warn "preserving foreign preview command'
  refute_regex "$src" 'Remove-Item|File\]::Delete'
}

@test "windows preview: removal preserves unknown files receipts and recovery leftovers" {
  local src
  src=$(sed -n '/^function Test-PreviewOwnership/,$p' "$REPO_ROOT/install.ps1")
  refute_regex "$src" 'Filter "\.acq-previous|Filter "\$ownedMarker|Remove-Item|File\]::Delete'
  assert_regex "$src" 'throw .preview recovery backup retained; inspect and move it aside before reinstalling'
  assert_regex "$src" 'preserving foreign preview command'
  assert_regex "$src" 'unknown files, receipts and PATH preserved'
}
