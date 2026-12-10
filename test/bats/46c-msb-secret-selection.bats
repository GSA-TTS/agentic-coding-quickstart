#!/usr/bin/env bats
load helper
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

selection_restart_probe() {
  local kind="$1" role="${2:-kit}"
  mkdir -p "$STUBDIR/selection-kit/files"
  printf 'name: selection\nfiles:\n  - path: /tmp/restored-config\n    source: files/config\nenvironment: []\ncommands: []\n' > "$STUBDIR/selection-kit/spec.yaml"
  printf 'restored extra configuration\n' > "$STUBDIR/selection-kit/files/config"
  run bash -c '
    ACQ_SOURCE_ONLY=1 . "$1/acq"
    . "$1/acq.backends/msb.sh"
    export ACQ_STATE_DIR="$2/state"
    record=$(_acq_cli_kits_file msb box)
    mkdir -p "$(dirname "$record")"
    case "$3" in
      directory) mkdir "$record" ;;
      dangling) ln -s absent "$record" ;;
      missing) : ;;
      empty) : > "$record"; ACQ_LOCAL_KITS=("$2/selection-kit") ;;
      relative) printf "%s=private-relative-selection\n" "$4" > "$record" ;;
      remote) printf "%s=git+https://example.invalid/kit.git?private-selection\n" "$4" > "$record" ;;
      *) printf "%s=%s/selection-kit\n" "$4" "$2" > "$record" ;;
    esac
    if [ "$3" = unreadable ]; then chmod 000 "$record"; fi
    if [ "$3" = parent ]; then chmod 000 "$(dirname "$record")"; fi
    if [ "$3" = readerror ]; then
      cat() { if [ "${2:-}" = "$record" ]; then command cat "$@"; return 7; else command cat "$@"; fi; }
    fi
    acq_secret_set_interactive() { return 0; }
    acq_secret_resolve() { printf fixture; }
    _acq_msb_service_binding() { printf "TEST_KEY\tapi.invalid\n"; }
    _acq_msb_bind_secrets_into() { return 0; }
    acq_backend_exists() { return 0; }
    _acq_msb_refeed_eligible() { return 0; }
    _acq_msb_refeed_one() { return 0; }
    _acq_msb_wait_for_exec_ready() { return 0; }
    _acq_msb_start_ssh_agent_bridge() { return 0; }
    _acq_msb_is_running() { return 0; }
    _acq_msb_ensure_ssh_agent_forward() { :; }
    _acq_msb_ensure_agent_user() { return 0; }
    acq_backend_recorded_agent() { echo shell; }
    _acq_selected_support_kit_refs() { return 0; }
    _acq_msb_copy_file_verified() { cat "$2" >&3; }
    acq_spin_start() { :; }; acq_spin_stop() { :; }
    acq_provenance_write() { :; }
    rc=0
    acq_backend_secret_set box custom --restart 3>&1 || rc=$?
    if [ "$3" = parent ]; then chmod 700 "$(dirname "$record")"; fi
    exit "$rc"
  ' _ "$REPO_ROOT" "$STUBDIR" "$kind" "$role"
}

assert_selection_failure() {
  assert_failure 1
  assert_output --partial 'modification succeeded, but startup restoration failed'
  refute_output --partial 'Applied to'
  refute_output --partial 'restored extra configuration'
  refute_output --partial 'private-selection'
  refute_output --partial 'private-relative-selection'
}

@test "MSB secret restart restores a valid recorded CLI and extra kit configuration" {
  local role
  for role in kit extra; do
    selection_restart_probe valid "$role"
    assert_success
    assert_output --partial 'restored extra configuration'
    assert_output --partial 'Applied to 1 sandbox(es)'
  done
}

@test "MSB secret restart restores a persisted local kit through selection and apply" {
  selection_restart_probe valid local
  assert_success
  assert_output --partial 'restored extra configuration'
  assert_output --partial 'Applied to 1 sandbox(es)'
}

@test "MSB secret restart clears ambient local kits for an empty record" {
  selection_restart_probe empty
  assert_success
  assert_output --partial 'Applied to 1 sandbox(es)'
  refute_output --partial 'restored extra configuration'
}

@test "strict selection commits local kits atomically and clears them for an empty record" {
  run bash -c '
    . "$1/acq.backends/common.sh"
    export ACQ_STATE_DIR="$2/state"
    record=$(_acq_cli_kits_file msb box)
    mkdir -p "$(dirname "$record")"
    ACQ_LOCAL_KITS=(ambient)
    printf "local=%s/selection-kit\nlocal=relative-ref\n" "$2" > "$record"
    if _acq_cli_kits_load_strict msb box; then exit 8; fi
    [ "${ACQ_LOCAL_KITS[0]}" = ambient ] || exit 9
    : > "$record"
    _acq_cli_kits_load_strict msb box || exit 10
    [ "${#ACQ_LOCAL_KITS[@]}" = 0 ]
  ' _ "$REPO_ROOT" "$STUBDIR"
  assert_success
}

@test "MSB secret restart fails on an unreadable selection record" {
  [ "$(id -u)" -ne 0 ] || skip "root bypasses unreadable record permissions"
  selection_restart_probe unreadable
  assert_selection_failure
}

@test "MSB secret restart fails on a directory selection record" {
  selection_restart_probe directory
  assert_selection_failure
}

@test "MSB secret restart fails on an inaccessible selection record parent" {
  [ "$(id -u)" -ne 0 ] || skip "root bypasses unreadable directory permissions"
  selection_restart_probe parent
  assert_selection_failure
}

@test "MSB secret restart fails on a dangling selection record" {
  selection_restart_probe dangling
  assert_selection_failure
}

@test "MSB secret restart fails when a record read emits data then fails" {
  selection_restart_probe readerror
  assert_selection_failure
}

@test "MSB secret restart fails on rejected recorded relative refs" {
  local role
  for role in kit extra local; do
    selection_restart_probe relative "$role"
    assert_selection_failure
  done
}

@test "MSB secret restart fails on rejected recorded remote refs" {
  local role
  for role in kit extra local; do
    selection_restart_probe remote "$role"
    assert_selection_failure
  done
}

@test "MSB secret restart accepts a genuinely missing selection record" {
  selection_restart_probe missing
  assert_success
}

@test "non-strict selection loading still skips rejected refs with its warnings" {
  run bash -c '
    . "$1/acq.backends/common.sh"
    export ACQ_STATE_DIR="$2/state"
    record=$(_acq_cli_kits_file msb box)
    mkdir -p "$(dirname "$record")"
    printf "kit=relative-kit\nextra=git+https://example.invalid/kit.git?query\n" > "$record"
    acq_cli_kits_load msb box || exit 1
    [ "${#ACQ_CLI_KITS[@]}" = 0 ] && [ -z "$ACQ_EXTRA_KITS" ]
  ' _ "$REPO_ROOT" "$STUBDIR"
  assert_success
  assert_output --partial 'ignoring recorded relative kit path'
  assert_output --partial 'ignoring a recorded remote kit ref'
}
