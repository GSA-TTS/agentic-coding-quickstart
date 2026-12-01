#!/usr/bin/env bats
#
# 95-kit-ref-persistence.bats — bats port of
# scripts/test-acq.d/95-kit-ref-persistence.sh (ADR-0025)
#
# CLI/extra kit-reference persistence (restart durability): a sandbox created
# with `--kit <ref>` (ACQ_CLI_KITS) or ACQ_EXTRA_KITS must persist those refs at
# provision and reload them on start/restart so a resume heal re-runs their
# startup services. These call the helpers in-process; per-@test subshell
# isolation keeps ACQ_PROVENANCE_DIR (set by make_stubs) private per test.
#
# shellcheck shell=bats

setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

load 'helper'

@test "cli-kits: round-trip write then reload into an empty in-memory set" {
  load_acq
  ACQ_CLI_KITS=("/kits/paseo" "git+https://example.com/x.git#dir=k")
  ACQ_EXTRA_KITS=""
  acq_cli_kits_write msb clibox
  ACQ_CLI_KITS=()
  acq_cli_kits_load msb clibox
  assert_equal "${#ACQ_CLI_KITS[@]}" "2"
  assert_equal "${ACQ_CLI_KITS[0]}" "/kits/paseo"
  assert_equal "${ACQ_CLI_KITS[1]}" "git+https://example.com/x.git#dir=k"
}

@test "cli-kits: an empty record is authoritative and clears stale refs" {
  load_acq
  ACQ_CLI_KITS=(); ACQ_EXTRA_KITS=""
  acq_cli_kits_write msb emptybox
  ACQ_CLI_KITS=("/stale/leftover")
  acq_cli_kits_load msb emptybox
  assert_equal "${#ACQ_CLI_KITS[@]}" "0"
}

@test "cli-kits: empty record warns once without exposing or enrolling live extras" {
  load_acq
  ACQ_CLI_KITS=(); ACQ_EXTRA_KITS=""
  acq_cli_kits_write msb emptybox
  local before; before=$(cat "$(_acq_cli_kits_file msb emptybox)")
  ACQ_EXTRA_KITS="/private/SENTINEL /private/SENTINEL"
  acq_cli_kits_load msb emptybox 2> "$STUBDIR/warning"
  assert_equal "$ACQ_EXTRA_KITS" ""
  run cat "$STUBDIR/warning"
  assert_output --partial 'ACQ_EXTRA_KITS adds 1 unrecorded kit reference'
  assert_output --partial 'one-time'
  assert_output --partial 'future restart'
  assert_output --partial 'recreate'
  refute_output --partial SENTINEL
  assert_equal "$(cat "$(_acq_cli_kits_file msb emptybox)")" "$before"
}

@test "cli-kits: no record at all is a no-op (in-memory set untouched)" {
  load_acq
  ACQ_CLI_KITS=("/still/here")
  acq_cli_kits_load msb legacybox
  assert_equal "${#ACQ_CLI_KITS[@]}" "1"
  assert_equal "${ACQ_CLI_KITS[0]}" "/still/here"
}

@test "cli-kits: drift compares both recorded roles and explicit kit stays untouched" {
  load_acq
  ACQ_CLI_KITS=("/recorded/cli"); ACQ_EXTRA_KITS="/recorded/extra"
  acq_cli_kits_write sbx rolesbox
  ACQ_EXTRA_KITS="/recorded/cli /recorded/extra /recorded/cli"
  run _acq_warn_live_extra_kits sbx rolesbox
  assert_success
  refute_output --partial 'ACQ_EXTRA_KITS adds'
  ACQ_CLI_KITS=("/explicit/kit")
  ACQ_EXTRA_KITS="/private/SENTINEL /private/SENTINEL"
  run _acq_warn_live_extra_kits sbx rolesbox
  assert_output --partial 'ACQ_EXTRA_KITS adds 1'
  refute_output --partial SENTINEL
  assert_equal "${ACQ_CLI_KITS[0]}" "/explicit/kit"
  run _acq_warn_live_extra_kits sbx absentbox
  assert_success
  refute_output --partial 'ACQ_EXTRA_KITS adds'
}

@test "cli-kits: ACQ_EXTRA_KITS is persisted and reloaded" {
  load_acq
  ACQ_CLI_KITS=(); ACQ_EXTRA_KITS="/kits/a /kits/b"
  acq_cli_kits_write msb extrabox
  ACQ_EXTRA_KITS=""; ACQ_CLI_KITS=()
  acq_cli_kits_load msb extrabox
  assert_regex "$ACQ_EXTRA_KITS" '/kits/a'
  assert_regex "$ACQ_EXTRA_KITS" '/kits/b'
}

@test "cli-kits: configured oci-engine catalog kit survives fresh-shell start" {
  export XDG_CONFIG_HOME="$STUBDIR/xdg-oci-start"
  mkdir -p "$XDG_CONFIG_HOME/acq"
  printf 'extra_kits: oci-engine\n' > "$XDG_CONFIG_HOME/acq/config.yaml"
  local okit="$STUBDIR/okit"
  mkdir -p "$okit/files"
  cat > "$okit/spec.yaml" <<'SPEC'
schemaVersion: "hybrid/v1"
kind: mixin
name: oci-engine
files:
  - path: /home/agent/oci-engine-marker
    mode: "0644"
    source: files/marker
SPEC
  printf 'OCI_ENGINE_MARKER\n' > "$okit/files/marker"
  printf 'ocistartbox\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'ocistartbox\n' > "$STUBDIR/.msb_running_list"
  load_acq
  ACQ_EXTRA_KITS=""
  # shellcheck disable=SC2034  # read by sourced _acq_apply_configured_extra_kits
  ACQ_EXTRA_KITS_FROM_ENV=""
  _acq_apply_configured_extra_kits
  _build_kit_list shell
  acq_cli_kits_write msb ocistartbox
  ACQ_EXTRA_KITS=""; ACQ_CLI_KITS=()
  : > "$CALLS"
  run env ACQ_MSB_KIT_LOCAL_DIR="$okit" ACQ_BACKEND=msb XDG_CONFIG_HOME="$XDG_CONFIG_HOME" "$ACQ" start ocistartbox
  assert_success
  assert_output --partial "started 'ocistartbox'"
  local log; log=$(cat "$CALLS")
  assert_regex "$log" 'ocistartbox:/home/agent/oci-engine-marker'
  run cat "$(_acq_cli_kits_file msb ocistartbox)"
  assert_output --partial 'dir=integrations/isolation/acq-kits/oci-engine'
  assert_output --partial 'ref=941a286f912b99475429c3c00db49a99af5b241e'
}

@test "cli-kits: backend keying — an sbx read does not see an msb record" {
  load_acq
  ACQ_CLI_KITS=("/kits/msbonly"); ACQ_EXTRA_KITS=""
  acq_cli_kits_write msb dupname
  ACQ_CLI_KITS=("SENTINEL")
  acq_cli_kits_load sbx dupname
  assert_equal "${ACQ_CLI_KITS[0]}" "SENTINEL"
}

# End-to-end: provision with --kit persists the ref; a later resume
# with an EMPTY in-memory set reloads it and the heal re-applies the kit's file.
@test "cli-kits: provision persists --kit and resume heal re-applies it" {
  load_acq
  local clikit="$STUBDIR/clidurable-kit"
  mkdir -p "$clikit/files"
  cat > "$clikit/spec.yaml" <<'SPEC'
schemaVersion: "hybrid/v1"
kind: mixin
name: clidurable-kit
displayName: CLI Durable Kit
description: a CLI-supplied kit with a staged file
files:
  - path: /home/agent/clidurable-marker
    mode: "0644"
    source: files/marker
SPEC
  printf 'CLIDURABLE_MARKER\n' > "$clikit/files/marker"

  # Provision with the kit in ACQ_CLI_KITS (as the run/create arm sets it).
  ( acq_untrace_subshell
    export ACQ_SECRET_STORE_DIR="$STUBDIR/clidur-secrets"
    export ACQ_MSB_STARTUP_STAGE_DIR="$STUBDIR/clidur-stage"
    . "${REPO_ROOT}/acq.backends/secret-store.sh"
    . "${REPO_ROOT}/acq.backends/msb.sh"
    acq_test_stub_provider_input_boundary
    ACQ_CLI_KITS=("$clikit")
    _acq_msb_fetch_kit() { printf '%s\n' "$clikit"; }
    acq_backend_provision clidurable shell /tmp )
  printf 'clidurable\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'clidurable\n' > "$STUBDIR/.msb_running_list"

  local recf
  recf=$(find "$ACQ_PROVENANCE_DIR" -name '*.kits' 2>/dev/null | head -n1)
  run cat "$recf"
  assert_output --partial "$clikit"

  # Fresh resume shell: empty in-memory set, reload, then heal re-applies the file.
  : > "$CALLS"
  ( acq_untrace_subshell
    export ACQ_SECRET_STORE_DIR="$STUBDIR/clidur-secrets"
    export ACQ_MSB_STARTUP_STAGE_DIR="$STUBDIR/clidur-stage"
    . "${REPO_ROOT}/acq.backends/secret-store.sh"
    . "${REPO_ROOT}/acq.backends/msb.sh"
    ACQ_CLI_KITS=()
    _build_kit_list
    _acq_msb_fetch_kit() { printf '%s\n' "$clikit"; }
    acq_cli_kits_load msb clidurable
    acq_backend_ensure_kits_applied clidurable >/dev/null 2>&1
    printf 'first-kit=%s\n' "${KITS[0]}" >> "$CALLS" )
  run cat "$CALLS"
  assert_output --partial 'clidurable:/home/agent/clidurable-marker'
  assert_output --partial 'first-kit=git+https://github.com/GSA-TTS/agentic-coding-patterns.git#ref='
  assert_output --partial 'acq-kits/zscaler-ca-certificate'
  refute_output --partial 'acq-kits/opencode'
}
