#!/usr/bin/env bats
# Regression contracts for source registration and read-only inspection.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "source feedback: percent paths rejected on add but saved entries remain removable" {
  local root="$STUBDIR/collections%20/team" before
  mkdir -p "$root"
  before=$(_acq_source_registry_raw)
  run acq_kit_source_set "$root"
  assert_failure
  assert_output --partial 'percent escapes'
  assert_equal "$(_acq_source_registry_raw)" "$before"
  _acq_source_registry_save "$(_acq_source_local_encode "$root")"
  run acq_kit_source_rm "$root"
  assert_success
  assert_equal "$(_acq_source_registry_locals)" ''
}

@test "source feedback: control-bearing operands and registry overrides are rejected" {
  local control before
  before=$(_acq_source_registry_raw)
  for control in $'\n' $'\r' $'\t' $'\033'; do
    run acq_kit_source_set "github.com/acme/kits${control}scope_github_token: yes" --ref 1111111111111111111111111111111111111111
    assert_failure
    [ "$control" = $'\n' ] || refute_output --partial "$control"
    assert_equal "$(_acq_source_registry_raw)" "$before"
    run env ACQ_KIT_SOURCES="github.com/acme/kits${control}github.com/acme/other" "$ACQ" kit source ls
    assert_failure
  done
}

@test "source feedback: legacy records retain historical directory and new registrations use root" {
  local pin=1111111111111111111111111111111111111111
  _acq_source_registry_save "github.com/acme/kits@$pin"
  run acq_kit_sources_entries
  assert_success
  assert_output "github.com/acme/kits|$pin|$ACQ_KIT_SOURCE_DEFAULT_DIR"
  acq_kit_source_set github.com/acme/new --ref "$pin"
  run acq_kit_sources_entries
  assert_success
  assert_line "github.com/acme/new|$pin|."
}

@test "source feedback: concurrent additions preserve every source" {
  unset -f sleep
  export ACQ_MIGRATION_LOCK_TIMEOUT=30
  local i pid pids=()
  for i in 1 2 3 4 5 6 7 8; do
    mkdir -p "$STUBDIR/collection$i"
    (
      local writer_status=0
      acq_kit_source_set "$STUBDIR/collection$i" || writer_status=$?
      printf '%s\n' "$writer_status" > "$STUBDIR/writer$i.status"
      # Keep operation and shell-exit evidence distinct; inherited test traps
      # can affect the latter after the registry operation has returned.
      trap -p EXIT ERR DEBUG > "$STUBDIR/writer$i.traps"
      exit "$writer_status"
    ) > "$STUBDIR/writer$i.log" 2>&1 &
    pids+=("$!")
  done
  local failed=0
  for pid in "${pids[@]}"; do
    local wait_status=0
    wait "$pid" || wait_status=$?
    printf 'wait %s: %s\n' "$pid" "$wait_status" >&3
    [ "$wait_status" -eq 0 ] || failed=1
  done
  if [ "$failed" -ne 0 ]; then
    for i in 1 2 3 4 5 6 7 8; do
      printf 'writer %s operation status: ' "$i" >&3
      cat "$STUBDIR/writer$i.status" >&3
      printf 'writer %s exit/tracing traps:\n' "$i" >&3
      cat "$STUBDIR/writer$i.traps" >&3
    done
    printf 'final registered collections:\n' >&3
    _acq_source_registry_locals >&3
  fi
  [ "$failed" -eq 0 ] || { tail -n 20 "$STUBDIR"/writer*.log; return 1; }
  for i in 1 2 3 4 5 6 7 8; do
    run _acq_source_registry_locals
    assert_success
    assert_line "$STUBDIR/collection$i"
  done
}

@test "source transaction: body status is preserved independently of cleanup status" {
  _acq_config_lock_acquire() { return 0; }
  _acq_config_lock_release() { printf 'released\n'; return 9; }
  transaction_body() { return "$1"; }
  run _acq_source_registry_mutate transaction_body 0
  assert_success
  assert_output released
  run _acq_source_registry_mutate transaction_body 7
  assert_equal "$status" 7
  assert_output released
}

@test "source transaction: abnormal exit releases the lock and preserves status" {
  _acq_config_lock_acquire() { return 0; }
  _acq_config_lock_release() { printf 'released\n'; return 0; }
  transaction_body() { exit 7; }
  run _acq_source_registry_mutate transaction_body
  assert_equal "$status" 7
  assert_output released
}

@test "source feedback: independent CLI writers preserve every source" {
  local i pid pids=() failed=0
  for i in 1 2 3 4; do
    mkdir -p "$STUBDIR/cli-collection$i"
    env ACQ_MIGRATION_LOCK_TIMEOUT=30 "$ACQ" kit source add "$STUBDIR/cli-collection$i" \
      > "$STUBDIR/cli-writer$i.log" 2>&1 &
    pids+=("$!")
  done
  for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
  if [ "$failed" -ne 0 ]; then cat "$STUBDIR"/cli-writer*.log; return 1; fi
  for i in 1 2 3 4; do
    run _acq_source_registry_locals
    assert_success
    assert_line "$STUBDIR/cli-collection$i"
  done
}

@test "source feedback: remote kit root symlink cannot expose outside skills" {
  mkdir -p "$STUBDIR/remote" "$STUBDIR/outside/skill"
  touch "$STUBDIR/outside/spec.yaml"
  printf 'OUTSIDE_MARKER\n' > "$STUBDIR/outside/skill/SKILL.md"
  ln -s "$STUBDIR/outside" "$STUBDIR/remote/escape"
  export ACQ_KIT_SOURCES='github.com/acme/kits@1111111111111111111111111111111111111111|.'
  _acq_source_catalog_root() { printf '%s\n' "$STUBDIR/remote"; }
  run acq_remote_kits_list
  assert_success
  refute_output --partial '/escape'
  run acq_kit_skills show escape/skill
  assert_failure
  refute_output --partial OUTSIDE_MARKER
}

@test "source feedback: rejected manifest diagnostics contain no terminal escapes" {
  printf 'files:\n  - path: /bad\033]0;title\007\n    source: skill/SKILL.md\n' > "$STUBDIR/spec.yaml"
  run kit_spec_files "$STUBDIR/spec.yaml"
  assert_success
  assert_output --partial 'unsafe path'
  refute_output --partial $'\033'
  refute_output --partial $'\007'
}

@test "source feedback: discovery terminates a stalled worker" {
  stalled() { command sleep 30; }
  # Exercise the actual bounded runner without transport stubs.
  ACQ_DISCOVERY_TIMEOUT=1 run _kit_discovery_run "$STUBDIR" stalled
  assert_failure
  assert_output --partial 'budget'
}

@test "source feedback: successful discovery still rejects an oversized cache" {
  du() { printf '131073\t%s\n' "$STUBDIR"; }
  run _kit_discovery_run "$STUBDIR" true
  assert_failure
  assert_output --partial 'cache budget'
}

@test "source feedback: skill scans refuse excessive file counts" {
  find() {
    local i
    for ((i=0; i<4097; i++)); do printf '%s\0' "$STUBDIR/file$i"; done
  }
  run _acq_skills_scan "$STUBDIR" resources
  assert_failure
  assert_output --partial '4096-file limit'
}

@test "source feedback: pinned provider snapshot survives registration changes" {
  local pin=1111111111111111111111111111111111111111
  acq_kit_source_set github.com/acme/kits --ref "$pin"
  _acq_config_write_field provider_kit github.com/acme/kits/provider
  _acq_source_freeze_provider
  acq_cli_kits_write msb providerbox
  acq_kit_source_set github.com/acme/kits --allow-unpinned --ref main
  acq_provider_selection_load msb providerbox
  assert_equal "$ACQ_PROVIDER_KITS" "git+https://github.com/acme/kits.git#ref=$pin&dir=provider"
}

@test "source feedback: provider candidate validation receives new kit list and rejects changed inputs" {
  local pin=2222222222222222222222222222222222222222
  # shellcheck disable=SC2034 # consumed by _acq_source_provider_update_check
  ACQ_SOURCE_KITS=("provider/github.com/acme/kits/provider|~main|.|$pin")
  ACQ_PROVIDER_KITS="git+https://github.com/acme/kits.git#ref=$pin&dir=provider"
  # shellcheck disable=SC2034 # consumed by _build_kit_list
  ACQ_PROVIDER_KITS_FROM_CLI=1
  _ACQ_SOURCE_UPDATES=("$ACQ_PROVIDER_KITS")
  KITS=('old-provider')
  mkdir -p "$STUBDIR/current/models" "$STUBDIR/candidate/models"
  printf old > "$STUBDIR/current/models/facts"
  printf new > "$STUBDIR/candidate/models/facts"
  _acq_provider_input_current_generation() { printf '%s\n' "$STUBDIR/current"; }
  acq_provider_input_prepare() {
    printf '%s\n' "${KITS[@]}" > "$STUBDIR/validated-kits"
    printf '%s\n' "$STUBDIR/candidate"
  }
  acq_provider_input_discard() { :; }
  run _acq_source_provider_update_check msb providerbox
  assert_failure
  assert_output --partial 'recreate the sandbox'
  run cat "$STUBDIR/validated-kits"
  assert_line "$ACQ_PROVIDER_KITS"
  refute_output --partial old-provider
  acq_provider_input_prepare() { return 1; }
  run _acq_source_provider_update_check msb providerbox
  assert_failure
}

@test "source feedback: concurrent add and remove preserve independent registrations" {
  unset -f sleep
  export ACQ_MIGRATION_LOCK_TIMEOUT=30
  mkdir -p "$STUBDIR/remove-me" "$STUBDIR/add-me"
  acq_kit_source_set "$STUBDIR/remove-me"
  (
    local rc=0
    acq_kit_source_rm "$STUBDIR/remove-me" || rc=$?
    printf '%s\n' "$rc" > "$STUBDIR/removal.status"
    trap -p EXIT ERR DEBUG > "$STUBDIR/removal.traps"
    exit "$rc"
  ) > "$STUBDIR/removal.log" 2>&1 &
  local removal=$!
  (
    local rc=0
    acq_kit_source_set "$STUBDIR/add-me" || rc=$?
    printf '%s\n' "$rc" > "$STUBDIR/addition.status"
    trap -p EXIT ERR DEBUG > "$STUBDIR/addition.traps"
    exit "$rc"
  ) > "$STUBDIR/addition.log" 2>&1 &
  local addition=$!
  local removal_status=0 addition_status=0
  wait "$removal" || removal_status=$?
  wait "$addition" || addition_status=$?
  if [ "$removal_status" -ne 0 ] || [ "$addition_status" -ne 0 ]; then
    printf 'removal wait=%s addition wait=%s\n' "$removal_status" "$addition_status"
    cat "$STUBDIR/removal.status" "$STUBDIR/addition.status" \
      "$STUBDIR/removal.traps" "$STUBDIR/addition.traps" \
      "$STUBDIR/removal.log" "$STUBDIR/addition.log"
    _acq_source_registry_locals
    return 1
  fi
  run _acq_source_registry_locals
  assert_success
  assert_output "$STUBDIR/add-me"
}

@test "source feedback: remote HEAD resolution runs outside the config lock" {
  _acq_source_registration_ref() {
    [ -z "${_ACQ_SOURCE_REGISTRY_LOCKED:-}" ] || return 1
    [ ! -d "$(_acq_config_file).lock" ] || return 1
    printf '%s\n' 1111111111111111111111111111111111111111
  }
  run acq_kit_source_set github.com/acme/new
  assert_success
  run acq_kit_sources_entries
  assert_success
  assert_line 'github.com/acme/new|1111111111111111111111111111111111111111|.'
}

@test "source feedback: provider names reject terminal and record control bytes" {
  local fixture_root="$STUBDIR/provider-source" name
  mkdir -p "$fixture_root/good"
  touch "$fixture_root/good/provider-input.json"
  for name in $'provider\033]0;REMOTE_TITLE\007' $'tab\tname' $'line\nname'; do
    mkdir -p "$fixture_root/$name"
    touch "$fixture_root/$name/provider-input.json"
  done
  _kit_discovery_run() { printf '%s\n' "$fixture_root"; }
  run acq_kit_source_provider_kits github.com/acme/kits 1111111111111111111111111111111111111111 .
  assert_success
  assert_output $'good\tgithub.com/acme/kits\t1111111111111111111111111111111111111111\t.'
}

@test "source feedback: configure and doctor diagnose obsolete local directories without deleting them" {
  _acq_config_write_field local_kit_dirs "$STUBDIR/old"
  run _acq_configure_show_current
  assert_success
  assert_output --partial 'local_kit_dirs is obsolete'
  run acq_print_doctor
  assert_success
  assert_output --partial 'acq kit source add PATH'
  assert_equal "$(_acq_config_read_field local_kit_dirs)" "$STUBDIR/old"
}
