#!/usr/bin/env bats
load helper
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "MSB shared binder rejects reserved stored mappings before resolving values" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_debug() { :; }
    _acq_provider_fact_safe_host() { return 0; }
    acq_secret_resolve() { echo VALUE_READ >&3; printf fixture; }
    flags=(); names=()
    for n in PATH BASH_ENV LD_PRELOAD ACQ_STATE_DIR; do
      if _acq_msb_bind_one flags names custom box "$n" api.invalid 3>&1; then exit 1; fi
    done
    [ "${#flags[@]}" = 0 ] && [ "${#names[@]}" = 0 ]
  ' _ "$REPO_ROOT"
  assert_success
  refute_output --partial VALUE_READ
}

@test "MSB restart refuses an invalid other credential and does not modify" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_provider_selection_load() { return 0; }
    acq_debug() { :; }
    acq_secret_resolve() { printf fixture; }
    _acq_msb_service_binding() {
      case "$1" in github) printf "GITHUB_TOKEN\tapi.github.com\n";;
        custom) printf "BASH_ENV\tapi.invalid\n";;
        *) printf "TEST_KEY\tapi.invalid\n";; esac
    }
    _acq_msb_secret_meta_services() { echo custom; }
    _acq_provider_fact_safe_host() { return 0; }
    _acq_msb_cli() { echo MODIFIED >&3; }
    _acq_msb_secret_restore_startup() { return 0; }
    _ACQ_MSB_SECRET_RESTART=1
    if _acq_msb_secret_apply_one usai box 3>&1; then exit 1; fi
    [ "${TEST_KEY+x}" != x ]
  ' _ "$REPO_ROOT"
  assert_success
  refute_output --partial MODIFIED
}

@test "MSB provider env fallback refuses a reserved mapping even without a stored value" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_debug() { :; }
    acq_secret_resolve() { return 1; }
    _acq_msb_service_binding() { if [ "$1" = github ]; then printf "GITHUB_TOKEN\tapi.github.com\n"; else printf "BASH_ENV\tapi.invalid\n"; fi; }
    acq_provider_binding_host_env() { :; }
    acq_provider_delivery_ids() { echo custom; }
    _acq_provider_env_value() { echo ENV_READ >&3; printf fixture; }
    _acq_provider_fact_safe_host() { return 0; }
    flags=(); names=()
    if _acq_msb_bind_secrets_into flags names box 3>&1; then exit 1; fi
  ' _ "$REPO_ROOT"
  assert_success
  refute_output --partial ENV_READ
}

@test "MSB invalid metadata shadows valid global metadata instead of falling back" {
  run bash -c '
    export ACQ_SECRET_STORE_DIR="$2"
    . "$1/acq.backends/secret-store.sh"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_secret_meta_store custom "" api.invalid TEST_KEY
    printf "broken\n" > "$ACQ_SECRET_META_DIR/acq.box.custom"
    if _acq_msb_service_binding custom box; then exit 1; fi
  ' _ "$REPO_ROOT" "$STUBDIR/secrets"
  assert_success
  assert_output ""
}

@test "MSB unreadable metadata is failure while truly absent custom metadata skips" {
  run bash -c '
    export ACQ_SECRET_STORE_DIR="$2"
    . "$1/acq.backends/secret-store.sh"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    mkdir -p "$ACQ_SECRET_META_DIR/acq.box.custom"
    if _acq_msb_secret_apply_one custom box; then exit 1; else [ "$?" = 1 ] || exit 1; fi
    if _acq_msb_secret_apply_one absent box; then exit 1; else [ "$?" = 2 ] || exit 1; fi
  ' _ "$REPO_ROOT" "$STUBDIR/secrets"
  assert_success
}

@test "MSB provider resolution failure is not a successful unmapped skip" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_provider_binding_host_env() { return 7; }
    acq_provider_delivery_ids() { echo custom; }
    if _acq_msb_secret_apply_one custom box; then exit 1; else [ "$?" = 1 ]; fi
  ' _ "$REPO_ROOT"
  assert_success
}

@test "MSB set and propagation count failed target resolution as partial failure" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_debug() { :; }
    acq_secret_set_interactive() { return 0; }
    acq_secret_resolve() { printf fixture; }
    acq_provider_binding_host_env() { return 7; }
    acq_provider_delivery_ids() { echo custom; }
    _acq_msb_cli() { printf "box\n"; }
    if acq_backend_secret_set -g custom; then exit 1; fi
    if acq_backend_secret_propagate -g custom; then exit 1; fi
  ' _ "$REPO_ROOT"
  assert_success
  assert_output --partial "failed to apply"
  refute_output --partial "no endpoint"
}

@test "MSB secret restoration fails on extra-kit fetch or startup failure" {
  local mode
  for mode in fetch startup; do
    run bash -c '
      . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
      acq_debug() { :; }
      _acq_msb_wait_for_exec_ready() { return 0; }
      _acq_msb_start_ssh_agent_bridge() { return 0; }
      acq_cli_kits_load() { return 0; }
      _acq_msb_is_running() { return 0; }
      _acq_msb_ensure_ssh_agent_forward() { :; }
      _acq_msb_ensure_agent_user() { return 0; }
      acq_backend_recorded_agent() { echo opencode; }
      _acq_msb_select_kits() { KITS=(builtin extra); ACQ_BUILTIN_KIT_COUNT=1; }
      _acq_msb_fetch_kit() { if [ "$1" = extra ] && [ "$mode" = fetch ]; then return 1; fi; printf "%s" "$1"; }
      _acq_msb_merge_kit_env_into() { :; }
      _acq_msb_reset_kit_env() { :; }
      _acq_msb_apply_kit_dir() { [ "$2" != extra ] || [ "$mode" != startup ]; }
      acq_spin_start() { :; }; acq_spin_stop() { :; }
      acq_provenance_write() { :; }
      mode="$2"
      if _acq_msb_secret_restore_startup box; then exit 1; fi
    ' _ "$REPO_ROOT" "$mode"
    assert_success
    assert_output --partial 'modification succeeded, but startup restoration failed'
    refute_output --partial 'extra'
  done
}

restoration_payload_probe() {
  local kind="$1" strict="$2"
  local kitdir="$STUBDIR/payload-$kind-$strict"
  mkdir -p "$kitdir/files"
  printf 'name: payload\nfiles:\n  - path: /tmp/restored-config\n    source: files/config\nenvironment: []\ncommands: []\n' > "$kitdir/spec.yaml"
  case "$kind" in
    valid) printf 'restored configuration\n' > "$kitdir/files/config" ;;
    directory) mkdir "$kitdir/files/config" ;;
    dangling) ln -s absent "$kitdir/files/config" ;;
  esac
  run bash -c '
    . "$1/acq.backends/common.sh"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_debug() { :; }
    _acq_msb_wait_for_exec_ready() { return 0; }
    _acq_msb_start_ssh_agent_bridge() { return 0; }
    acq_cli_kits_load() { return 0; }
    _acq_msb_is_running() { return 0; }
    _acq_msb_ensure_ssh_agent_forward() { :; }
    _acq_msb_ensure_agent_user() { return 0; }
    acq_backend_recorded_agent() { echo opencode; }
    _acq_msb_select_kits() { KITS=("$fixture_dir"); ACQ_BUILTIN_KIT_COUNT=0; }
    _acq_msb_copy_file_verified() { cat "$2" >&3; }
    acq_spin_start() { :; }; acq_spin_stop() { :; }
    acq_provenance_write() { :; }
    fixture_dir="$2"; export ACQ_STATE_DIR="$2/state"
    if [ "$3" = 1 ]; then
      _acq_msb_secret_restore_startup box 3>&1
    else
      acq_backend_ensure_kits_applied box 3>&1
    fi
  ' _ "$REPO_ROOT" "$kitdir" "$strict"
}

@test "MSB secret restoration rejects unusable declared kit sources but best-effort heal skips them" {
  local kind
  for kind in missing directory dangling; do
    restoration_payload_probe "$kind" 1
    assert_failure 1
    assert_output --partial 'modification succeeded, but startup restoration failed'
    refute_output --partial 'restored configuration'
    restoration_payload_probe "$kind" 0
    assert_success
  done
}

@test "MSB secret restoration copies a valid declared kit source" {
  restoration_payload_probe valid 1
  assert_success
  assert_output 'restored configuration'
}

@test "MSB strict restoration retains an early startup command failure" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    _acq_msb_collect_kit_env_into() { :; }
    _acq_msb_own_guard_tokens_into() { :; }
    kit_spec_commands() { printf "__CMD__\tstartup\tagent\tfalse\n__END__\n__CMD__\tstartup\tagent\tfalse\n__END__\n"; }
    _ACQ_MSB_RO_REWRITE_FROM=()
    count=0
    _acq_msb_exec_command() { count=$((count + 1)); [ "$count" = 2 ]; }
    _ACQ_MSB_STRICT_SECRET_RESTORE=1
    if _acq_msb_run_commands box spec; then exit 1; fi
  ' _ "$REPO_ROOT"
  assert_success
}

@test "MSB no-store default provider fallback validates before reading environment" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    unset -f acq_secret_resolve
    acq_provider_selection_active() { return 0; }
    acq_provider_default_id() { echo custom; }
    acq_provider_credential_key_env() { echo BASH_ENV; }
    acq_provider_credential_hosts() { echo api.invalid; }
    _acq_provider_env_value() { echo ENV_READ >&3; printf fixture; }
    flags=(); names=()
    if _acq_msb_bind_secrets_into flags names box 3>&1; then exit 1; fi
  ' _ "$REPO_ROOT"
  assert_success
  refute_output --partial ENV_READ
}

@test "MSB actual foreground and background startup executors propagate strict failures" {
  local background
  for background in false true; do
    run bash -c '
      . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
      acq_debug() { :; }
      _acq_msb_cli() { return 7; }
      _acq_msb_exec_foreground() { return 7; }
      u=(); e=()
      _ACQ_MSB_STRICT_SECRET_RESTORE=1
      if _acq_msb_exec_run box startup agent "$2" u e -- harmless; then exit 1; fi
      _ACQ_MSB_STRICT_SECRET_RESTORE=0
      _acq_msb_exec_run box startup agent "$2" u e -- harmless
    ' _ "$REPO_ROOT" "$background"
    assert_success
  done
}

@test "MSB strict kit restoration fails closed on environment merge or marker reset failure" {
  local mode
  for mode in merge reset; do
    run bash -c '
      . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
      _acq_msb_fetch_kit() { printf kitdir; }
      _acq_msb_merge_kit_env_into() { [ "$mode" != merge ]; }
      _acq_msb_reset_kit_env() { [ "$mode" != reset ]; }
      _acq_msb_apply_kit_dir() { echo APPLIED; }
      mode="$2"; _ACQ_MSB_STRICT_SECRET_RESTORE=1
      if _acq_msb_heal_kit_set box 1 builtin; then exit 1; fi
    ' _ "$REPO_ROOT" "$mode"
    assert_success
    refute_output --partial APPLIED
  done
}

@test "MSB valid scoped and absent-scoped global bindings preserve endpoint precedence" {
  run bash -c '
    export ACQ_SECRET_STORE_DIR="$2"
    . "$1/acq.backends/secret-store.sh"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_secret_meta_store custom "" global.invalid GLOBAL_KEY
    acq_secret_meta_store custom box scoped.invalid SCOPED_KEY
    [ "$(_acq_msb_service_binding custom box)" = "$(printf "SCOPED_KEY\tscoped.invalid")" ] || exit 1
    [ "$(_acq_msb_service_binding custom other)" = "$(printf "GLOBAL_KEY\tglobal.invalid")" ]
  ' _ "$REPO_ROOT" "$STUBDIR/secrets"
  assert_success
}

@test "MSB start cleans already exported credentials after a later invalid binding" {
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_provider_selection_load() { return 0; }
    acq_debug() { :; }
    acq_secret_resolve() { printf fixture; }
    _acq_msb_service_binding() { if [ "$1" = github ]; then printf "GITHUB_TOKEN\tapi.github.com\n"; else printf "BASH_ENV\tapi.invalid\n"; fi; }
    acq_secret_meta_list() { echo custom; }
    _acq_msb_cli() { echo STARTED; }
    unset GITHUB_TOKEN
    if acq_backend_start box; then exit 1; fi
    [ "${GITHUB_TOKEN+x}" != x ]
  ' _ "$REPO_ROOT"
  assert_success
  refute_output --partial STARTED
}

@test "MSB actual restart binder rejects directory and dangling sidecars in relevant scopes" {
  local scope kind
  for scope in box global; do
    for kind in directory dangling; do
      run bash -c '
        export ACQ_SECRET_STORE_DIR="$2"
        . "$1/acq.backends/secret-store.sh"
        . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
        acq_provider_selection_load() { return 0; }
        acq_debug() { :; }
        acq_secret_resolve() { printf fixture; }
        mkdir -p "$ACQ_SECRET_META_DIR"
        if [ "$3" = global ]; then f="$ACQ_SECRET_META_DIR/acq.custom"; else f="$ACQ_SECRET_META_DIR/acq.box.custom"; fi
        if [ "$4" = directory ]; then mkdir "$f"; else ln -s "$ACQ_SECRET_META_DIR/absent" "$f"; fi
        _acq_msb_cli() { echo MODIFIED >&3; }
        _acq_msb_secret_restore_startup() { return 0; }
        _ACQ_MSB_SECRET_RESTART=1
        if _acq_msb_secret_apply_one github box 3>&1; then exit 1; fi
      ' _ "$REPO_ROOT" "$STUBDIR/$scope-$kind" "$scope" "$kind"
      assert_success
      refute_output --partial MODIFIED
    done
  done
}

@test "MSB metadata discovery ignores invalid sidecars belonging only to another scope" {
  run bash -c '
    export ACQ_SECRET_STORE_DIR="$2"
    . "$1/acq.backends/secret-store.sh"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    mkdir -p "$ACQ_SECRET_META_DIR/acq.other.custom"
    acq_secret_resolve() { return 1; }
    acq_provider_delivery_ids() { return 0; }
    flags=(); names=()
    _acq_msb_bind_secrets_into flags names box
  ' _ "$REPO_ROOT" "$STUBDIR/secrets"
  assert_success
}

@test "MSB strict real kit parsers reject unreadable spec in env commands files and heal" {
  [ "$(id -u)" -ne 0 ] || skip "root bypasses unreadable spec permissions"
  mkdir -p "$STUBDIR/real-kit"
  printf 'name: unreadable\nenvironment: []\ncommands: []\nfiles: []\n' > "$STUBDIR/real-kit/spec.yaml"
  chmod 000 "$STUBDIR/real-kit/spec.yaml"
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_debug() { :; }
    _ACQ_MSB_STRICT_SECRET_RESTORE=1
    for parser in kit_spec_env kit_spec_files kit_spec_commands; do
      if "$parser" "$2/spec.yaml"; then echo PARSER_ACCEPTED; else [ "$?" = 2 ] || exit 1; fi
    done
    entries=()
    if _acq_msb_collect_kit_env_into entries "$2/spec.yaml"; then echo ENV_ACCEPTED; fi
    if _acq_msb_run_commands box "$2/spec.yaml"; then echo COMMANDS_ACCEPTED; fi
    if _acq_msb_apply_kit_dir box "$2"; then echo FILES_ACCEPTED; fi
    _acq_msb_fetch_kit() { printf "%s" "$fixture_dir"; }
    _acq_msb_reset_kit_env() { echo RESET; }
    fixture_dir="$2"
    if _acq_msb_heal_kit_set box 1 builtin; then echo HEAL_ACCEPTED; fi
    echo checked
  ' _ "$REPO_ROOT" "$STUBDIR/real-kit"
  chmod 600 "$STUBDIR/real-kit/spec.yaml"
  assert_success
  refute_output --partial ENV_ACCEPTED
  refute_output --partial COMMANDS_ACCEPTED
  refute_output --partial FILES_ACCEPTED
  refute_output --partial HEAL_ACCEPTED
  refute_output --partial RESET
  refute_output --partial PARSER_ACCEPTED
}

@test "MSB strict file and command consumers retain real parser errors independently" {
  [ "$(id -u)" -ne 0 ] || skip "root bypasses unreadable spec permissions"
  mkdir -p "$STUBDIR/real-kit"
  printf 'name: unreadable\n' > "$STUBDIR/real-kit/spec.yaml"
  chmod 000 "$STUBDIR/real-kit/spec.yaml"
  run bash -c '
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    acq_debug() { :; }
    _ACQ_MSB_STRICT_SECRET_RESTORE=1
    # Isolate each real parser consumer from earlier environment parsing.
    _acq_msb_collect_kit_env_into() { return 0; }
    if _acq_msb_run_commands box "$2/spec.yaml"; then echo COMMANDS_ACCEPTED; fi
    _ACQ_MSB_STRICT_SECRET_RESTORE=0
    _acq_msb_run_commands box "$2/spec.yaml" || exit 1
    # Only the file-parser probe bypasses later command parsing, so that parser
    # cannot mask a lost file-parser status on the same unreadable spec.
    _acq_msb_run_commands() { return 0; }
    _ACQ_MSB_STRICT_SECRET_RESTORE=1
    if _acq_msb_apply_kit_dir box "$2"; then echo FILES_ACCEPTED; else [ "$?" = 1 ] || exit 1; fi
    _ACQ_MSB_STRICT_SECRET_RESTORE=0
    _acq_msb_apply_kit_dir box "$2" || exit 1
    echo checked
  ' _ "$REPO_ROOT" "$STUBDIR/real-kit"
  chmod 600 "$STUBDIR/real-kit/spec.yaml"
  assert_success
  refute_output --partial COMMANDS_ACCEPTED
  refute_output --partial FILES_ACCEPTED
}
