#!/usr/bin/env bats

# Offline admission and selector contract; not native-host qualification.
load './helper.bash'

setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

_pinned_install_script() {
  local name
  for name in install_msb_pinned verify_active_msb_pinned msb_version_of; do
    sed -n "/^$name() {/,/^}/p" "$REPO_ROOT/install.sh"
  done
  cat <<'SH'
MSB_PINNED_VERSION=0.8.4 MSB_BREW_FORMULA=GSA-TTS/tap/microsandbox-acq
DRY_RUN=0
info() { printf '%s\n' "$*"; }
warn() { printf '%s\n' "$*"; }
run() { "$@"; }
install_msb_pinned_tarball() { echo bundle-installed; }
SH
}

@test "installer pin: successful Homebrew install of an older admitted version fails visibly" {
  printf '#!/bin/sh\nprintf "msb 0.7.7\\n"\n' > "$STUBDIR/msb"
  printf '#!/bin/sh\nexit 0\n' > "$STUBDIR/brew"
  chmod +x "$STUBDIR/msb" "$STUBDIR/brew"
  run bash -c "$(_pinned_install_script)"$'\ninstall_msb_pinned'
  assert_failure
  assert_output --partial 'requires exact msb 0.8.4'
  refute_output --partial 'bundle-installed'
}

@test "installer pin: Homebrew no-op with an existing older keg cannot report success" {
  printf '#!/bin/sh\nprintf "msb 0.7.3\\n"\n' > "$STUBDIR/msb"
  printf '#!/bin/sh\necho already-installed\nexit 0\n' > "$STUBDIR/brew"
  chmod +x "$STUBDIR/msb" "$STUBDIR/brew"
  run bash -c "$(_pinned_install_script)"$'\ninstall_msb_pinned'
  assert_failure
  assert_output --partial 'already-installed'
  assert_output --partial 'requires exact msb 0.8.4'
}

@test "installer pin: Homebrew exact target succeeds" {
  printf '#!/bin/sh\nprintf "msb 0.8.4\\n"\n' > "$STUBDIR/msb"
  printf '#!/bin/sh\nexit 0\n' > "$STUBDIR/brew"
  chmod +x "$STUBDIR/msb" "$STUBDIR/brew"
  run bash -c "$(_pinned_install_script)"$'\ninstall_msb_pinned'
  assert_success
  refute_output --partial 'bundle-installed'
}

_preview_pinned_install_script() {
  sed -n '/^install_pinned_msb() (/,/^)/p' "$REPO_ROOT/install.sh"
  printf 'warn() { printf "%%s\\n" "$*"; }\n'
}

@test "preview installer pin: successful Homebrew install leaving 0.7.7 fails" {
  printf '#!/bin/sh\nprintf "msb 0.7.7\\n"\n' > "$STUBDIR/msb"
  printf '#!/bin/sh\nexit 0\n' > "$STUBDIR/brew"
  chmod +x "$STUBDIR/msb" "$STUBDIR/brew"
  run bash -c "$(_preview_pinned_install_script)"$'\ninstall_pinned_msb'
  assert_failure 1
  assert_output --partial 'requires exact msb 0.8.4; active version is 0.7.7'
}

@test "preview installer pin: Homebrew exact 0.8.4 target succeeds" {
  printf '#!/bin/sh\nprintf "msb 0.8.4\\n"\n' > "$STUBDIR/msb"
  printf '#!/bin/sh\nexit 0\n' > "$STUBDIR/brew"
  chmod +x "$STUBDIR/msb" "$STUBDIR/brew"
  run bash -c "$(_preview_pinned_install_script)"$'\ninstall_pinned_msb'
  assert_success
}

# Exercise the stable installer's replacement seam without downloading binaries.
_replacement_script() {
  local name
  for name in confirm msb_version_of msb_version_blocked version_ge msb_catalog_ahead \
    confirm_msb_backup update_msb_to_fixed replace_active_msb; do
    sed -n "/^$name() {/,/^}/p" "$REPO_ROOT/install.sh"
  done
  cat <<'SH'
MSB_PINNED_VERSION=0.8.4 MSB_FIXED_VERSION=0.7.3
MSB_BLOCKED_VERSION_MIN=0.7.0 MSB_BLOCKED_VERSION_MAX=0.7.2
ASSUME_YES=0 NON_INTERACTIVE=1 DRY_RUN=0
info() { printf '%s\n' "$*"; }
warn() { printf '%s\n' "$*"; }
step() { printf '%s\n' "$*"; }
msb_stale_downgrade_journal() { echo journal-probe; }
clear_stale_downgrade_journal() { echo journal-cleared; }
remove_upstream_brew_msb() { echo binary-removed; }
install_msb_pinned() { echo binary-installed; }
recover_migrated_catalog() { echo catalog-rolled-back; }
SH
}

@test "installer replacement: successful blocked listing cannot bypass backup refusal" {
  local script; script=$(_replacement_script)
  printf 'existing-sandbox\n' > "$STUBDIR/.msb_sandbox_list"
  run msb list
  assert_success
  run bash -c "$script"'
    msb_stale_downgrade_journal() { :; }
    replace_active_msb msb 0.7.2'
  assert_failure 1
  assert_output --partial 'consistent MSB_HOME backup'
  refute_output --partial 'binary-installed'
  refute_output --partial 'binary-removed'
}

_assert_blocked_forward_without_catalog() {
  local script; script=$(_replacement_script)
  cat > "$STUBDIR/msb" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$STUBDIR/blocked-calls"
case "$1" in
  --version) echo 'msb 0.7.2' ;;
  list) cat "$STUBDIR/catalog-result" ;;
  *) exit 1 ;;
esac
SH
  chmod +x "$STUBDIR/msb"
  printf '%s\n' "$1" > "$STUBDIR/catalog-result"
  run bash -c "$script"'
    confirm() { return 0; }
    msb_stale_downgrade_journal() { :; }
    update_msb_to_fixed() { echo exact-forward; }
    active_version=$(msb_version_of msb)
    replace_active_msb msb "$active_version"'
  assert_success
  assert_output --partial 'exact-forward'
  refute_output --partial 'catalog-rolled-back'
  [ "$(cat "$STUBDIR/blocked-calls")" = '--version' ]
}

@test "installer replacement: blocked fresh catalog goes forward without catalog calls" {
  _assert_blocked_forward_without_catalog 'existing-sandbox'
}

@test "installer replacement: blocked migrated catalog goes forward without catalog calls" {
  _assert_blocked_forward_without_catalog 'schema is newer'
}

@test "installer replacement: rollback fallback acknowledges backup exactly once" {
  local script; script=$(_replacement_script)
  run bash -c "$script"'
    confirm() {
      printf "confirmation: %s\n" "$1"
      case "$1" in *"Backup complete?"*) return 0 ;; *) return 1 ;; esac
    }
    msb_catalog_ahead() { return 0; }
    replace_active_msb msb 0.7.2'
  assert_success
  assert_output --partial 'catalog-rolled-back'
  assert_output --partial 'binary-installed'
  [ "$(printf '%s\n' "$output" | grep -c 'confirmation: .*Backup complete?')" -eq 1 ]
}

@test "installer replacement: backup refusal precedes every recovery side effect" {
  local script; script=$(_replacement_script)
  run bash -c "$script"'
    confirm() { echo "confirmation: $1"; return 1; }
    replace_active_msb msb 0.7.2'
  assert_failure 1
  assert_output --partial 'Leaving the existing msb and catalog untouched'
  refute_output --partial 'journal-probe'
  refute_output --partial 'journal-cleared'
  refute_output --partial 'catalog-rolled-back'
  refute_output --partial 'binary-removed'
  refute_output --partial 'binary-installed'
}

@test "installer replacement: explicit yes accepts backup even non-interactively" {
  local script; script=$(_replacement_script)
  run bash -c "$script"'
    ASSUME_YES=1
    msb_stale_downgrade_journal() { :; }
    replace_active_msb msb 0.6.8'
  assert_success
  assert_output --partial 'consistent MSB_HOME backup'
  assert_output --partial 'binary-installed'
}

@test "installer replacement: dry-run forward asks backup once and never installs" {
  local script; script=$(_replacement_script)
  run bash -c "$script"'
    DRY_RUN=1
    confirm() { echo "confirmation: $1"; return 0; }
    msb_catalog_ahead() { return 0; }
    replace_active_msb msb 0.7.2'
  assert_success
  assert_output --partial '[dry-run] install exact msb 0.8.4'
  refute_output --partial 'binary-installed'
  refute_output --partial 'catalog-rolled-back'
  [ "$(printf '%s\n' "$output" | grep -c 'confirmation: .*Backup complete?')" -eq 1 ]
}

@test "installer replacement: dry-run still refuses backup without explicit yes" {
  local script; script=$(_replacement_script)
  run bash -c "$script"'
    DRY_RUN=1
    replace_active_msb msb 0.7.2'
  assert_failure 1
  refute_output --partial 'journal-probe'
  refute_output --partial 'binary-installed'
}

@test "installer replacement: fresh install never asks for existing-home backup" {
  local block
  block=$(sed -n '/^if \[ "$INSTALL_MSB" -eq 1 \]; then$/,/^# Done$/p' "$REPO_ROOT/install.sh")
  run bash -c "$(_replacement_script)"'
    INSTALL_MSB=1 ASSUME_YES=1
    command() { case "$*" in "-v msb") return 1 ;; *) builtin command "$@" ;; esac; }
    msb_report_candidates() { :; }
    verify_active_msb_supported() { echo verified; }
    '"$block"
  assert_success
  assert_output --partial 'binary-installed'
  refute_output --partial 'Backup complete?'
  refute_output --partial 'consistent MSB_HOME backup'
}

@test "msb exact pin: untested catalog callers only probe version" {
  for version in 0.7.8 0.7.11 0.8.0 0.8.3 0.8.5 0.9.0 1.0.0; do
    run env STUB_MSB_VERSION="$version" bash -c '. "$1/acq.backends/msb-version-policy.sh"; acq_msb_check_catalog_version msb' _ "$REPO_ROOT"
    assert_failure
    assert_output --partial 'Untested MSB'
    assert_output --partial 'catalog was not opened'
    assert_output --partial 'matching binary'
    assert_output --partial 'ADR-0079'
    refute_output --partial 'self downgrade'
  done
}

@test "msb exact pin: legacy admission and exact candidate only" {
  for version in 0.6.9 0.6.18 0.7.3 0.7.7 0.8.4; do
    run env STUB_MSB_VERSION="$version" bash -c '. "$1/acq.backends/msb-version-policy.sh"; acq_msb_check_catalog_version msb' _ "$REPO_ROOT"
    assert_success
  done
}

@test "msb exact pin: ordinary Bash adapter refuses before ls or doctor" {
  run env STUB_MSB_VERSION=0.8.5 bash "$REPO_ROOT/acq" --backend msb ls
  assert_failure
  assert_output --partial 'Untested MSB'
  refute_output --partial 'known-defective'
}

_installer_selector_body() {
  # Select the enclosing stable subshell first, not both identically named functions.
  awk -v channel="$1" '
    /^stable_bash_install\(\) \(/ { stable = 1 }
    stable && /^\)$/ { stable = 0; preview = 1; next }
    (channel == "stable" && stable) || (channel == "preview" && preview) { print }
  ' "$REPO_ROOT/install.sh" | sed -n \
    -e '/^msb_version_supported() {/,/^}/p' \
    -e '/^msb_version_final() {/,/^}/p' \
    -e '/^msb_version_blocked() {/,/^}/p' \
    -e '/^version_ge() {/,/^}/p'
}

_assert_installer_selector() {
  local body; body=$(_installer_selector_body "$1")
  [ -n "$body" ]
  [ "$(printf '%s\n' "$body" | grep -c '^msb_version_supported() {')" -eq 1 ]
  for version in 0.7.7 0.8.4; do
    run bash -c 'MSB_MIN_VERSION=0.6.9 MSB_BLOCKED_VERSION_MIN=0.7.0 MSB_BLOCKED_VERSION_MAX=0.7.2 MSB_PINNED_VERSION=0.8.4; eval "$1"; msb_version_supported "$2"' _ "$body" "$version"
    assert_success
  done
  for version in 0.7.2 0.7.8 0.8.3 0.8.5 1.0.0 0.8.4-rc1; do
    run bash -c 'MSB_MIN_VERSION=0.6.9 MSB_BLOCKED_VERSION_MIN=0.7.0 MSB_BLOCKED_VERSION_MAX=0.7.2 MSB_PINNED_VERSION=0.8.4; eval "$1"; msb_version_supported "$2"' _ "$body" "$version"
    assert_failure
  done
}

@test "msb exact pin: stable POSIX installer selector matches catalog policy" {
  _assert_installer_selector stable
}

@test "msb exact pin: preview POSIX installer selector matches catalog policy" {
  _assert_installer_selector preview
}

@test "msb exact pin: direct Bash catalog call is refused" {
  run env STUB_MSB_VERSION=0.8.5 bash -c '. "$1/acq.backends/msb.sh"; _acq_msb_cli list -q' _ "$REPO_ROOT"
  assert_failure
  assert_output --partial 'Untested MSB'
}

@test "msb exact pin: verifier refuses newer replacement before downloads" {
  run env STUB_MSB_VERSION=0.8.5 bash "$REPO_ROOT/scripts/verify-msb-pin" --install
  assert_failure 2
  assert_output --partial 'Untested MSB'
  refute_output --partial 'preconditions'
}

@test "msb exact pin: raw copy and sandbox doctor refuse before catalog calls" {
  for route in 'acq_backend_cp /host app:/guest' 'acq_backend_doctor_sandbox app'; do
    run env STUB_MSB_VERSION=0.8.5 bash -c '. "$1/acq.backends/msb.sh"; eval "$2"' _ "$REPO_ROOT" "$route"
    assert_failure
    assert_output --partial 'Untested MSB'
  done
}

@test "msb exact pin: stable PowerShell policy executes in stable scope" {
  command -v pwsh >/dev/null 2>&1 || skip 'PowerShell unavailable; stable scope execution unverified'
  run env ACQ_TEST_INSTALLER_PATH="$REPO_ROOT/install.ps1" pwsh -NoProfile -Command '
    $text = Get-Content -Raw -LiteralPath $env:ACQ_TEST_INSTALLER_PATH
    $stable = $text.Substring(0, $text.IndexOf("if (`$Channel -cne"))
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($stable, [ref]$null, [ref]$null)
    $functions = $ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]}, $true)
    foreach ($f in $functions) { Invoke-Expression $f.Extent.Text }
    $MsbMinVersion="0.6.9"; $MsbBlockedVersionMin="0.7.0"; $MsbBlockedVersionMax="0.7.2"; $MsbPinnedVersion="0.8.4"
    if (-not (Test-MsbVersion "0.8.4") -or (Test-MsbVersion "0.8.5")) { exit 1 }'
  assert_success
}

@test "installer pin: successful WinGet install must supply exactly the pinned version" {
  command -v pwsh >/dev/null 2>&1 || skip 'PowerShell unavailable; WinGet post-install execution unverified'
  run env ACQ_TEST_INSTALLER_PATH="$REPO_ROOT/install.ps1" pwsh -NoProfile -Command '
    $text = Get-Content -Raw -LiteralPath $env:ACQ_TEST_INSTALLER_PATH
    $stable = $text.Substring(0, $text.IndexOf("if (`$Channel -cne"))
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($stable, [ref]$null, [ref]$null)
    foreach ($f in $ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]}, $true)) {
      Invoke-Expression $f.Extent.Text
    }
    $MsbMinVersion="0.6.9"; $MsbBlockedVersionMin="0.7.0"; $MsbBlockedVersionMax="0.7.2"; $MsbPinnedVersion="0.8.4"
    $MsbPackageId="fixture.msb"; $DryRun=$false; $NoMsb=$false
    function Get-Command { if ($script:installed) { [pscustomobject]@{ Source="fixture-msb" } } }
    function Get-MsbVersion { $script:found }
    function Confirm-Action { return $true }
    function Install-WinGetPackage { $script:installed=$true; $script:installs++ }
    foreach ($version in "0.7.7", "0.8.4") {
      $script:found=$version; $script:installed=$false; $script:installs=0
      $failure=$null
      try { Ensure-Msb } catch { $failure=$_.Exception.Message }
      if ($script:installs -ne 1) { throw "WinGet installation was not attempted exactly once" }
      if ($version -eq "0.7.7") {
        if (-not $failure -or $failure -notlike "*active msb is 0.7.7*requires exact msb 0.8.4*") {
          throw "WinGet supplied 0.7.7 but exact-version failure was missing: $failure"
        }
        Write-Output $failure
      } elseif ($failure) { throw $failure }
    }
    # Admission of an existing older binary remains intentional and never installs.
    $script:found="0.7.7"; $script:installed=$true; $script:installs=0
    Ensure-Msb
    if ($script:installs -ne 0) { throw "Existing admitted msb triggered installation" }
    exit 0'
  assert_success
  assert_output --partial 'active msb is 0.7.7'
  assert_output --partial 'requires exact msb 0.8.4'
}

@test "msb exact pin: verifier admits blocked forward without invoking its catalog" {
  # Stub download failure deliberately ends the live verifier at its first fetch.
  mkdir -p "$STUBDIR/no-fetch"
  printf '#!/bin/sh\nexit 91\n' > "$STUBDIR/no-fetch/curl"
  chmod +x "$STUBDIR/no-fetch/curl"
  run env PATH="$STUBDIR/no-fetch:$PATH" STUB_MSB_VERSION=0.7.2 bash "$REPO_ROOT/scripts/verify-msb-pin" --install
  assert_output --partial 'Known-defective migration release: exact forward installation'
  assert_output --partial 'preconditions'
  refute_output --partial 'Unsupported MSB'
}
