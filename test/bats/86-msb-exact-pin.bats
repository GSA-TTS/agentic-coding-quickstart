#!/usr/bin/env bats

# Offline admission and selector contract; not native-host qualification.
load './helper.bash'

setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "msb exact pin: untested catalog callers only probe version" {
  for version in 0.7.8 0.7.11 0.8.0 0.8.3 0.8.5 0.9.0 1.0.0; do
    run env STUB_MSB_VERSION="$version" bash -c '. "$1/acq.backends/msb-version-policy.sh"; acq_msb_check_catalog_version msb' _ "$REPO_ROOT"
    assert_failure
    assert_output --partial 'Untested MSB'
    assert_output --partial 'catalog was not opened'
    assert_output --partial 'matching binary'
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

@test "msb exact pin: POSIX installer selector matches catalog policy" {
  for version in 0.7.7 0.8.4; do
    run bash -c 'eval "$(sed -n "/^msb_version_supported() {/,/^}/p" "$1/install.sh")"; msb_version_supported "$2"' _ "$REPO_ROOT" "$version"
    assert_success
  done
  for version in 0.7.2 0.7.8 0.8.3 0.8.5 1.0.0 0.8.4-rc1; do
    run bash -c 'eval "$(sed -n "/^msb_version_supported() {/,/^}/p" "$1/install.sh")"; msb_version_supported "$2"' _ "$REPO_ROOT" "$version"
    assert_failure
  done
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
