#!/usr/bin/env bats
# Discovery budgets cover process descendants and private fetch staging.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

_descendant_dead() {
  local pid state
  pid=$(cat "$STUBDIR/child.pid")
  if ! kill -0 "$pid" 2>/dev/null; then return 0; fi
  state=$(ps -o stat= -p "$pid") || return 0
  case "$state" in Z*) return 0 ;; *) return 1 ;; esac
}

_spawn_stubborn_child() {
  command bash -c 'trap "" TERM; printf "%s\n" "$$" > "$STUBDIR/child.pid"; exec sleep 30' &
  while [ ! -f "$STUBDIR/child.pid" ]; do command sleep 0.01; done
}

@test "discovery lifetime: timeout kills TERM-ignoring descendants and closes captured output" {
  stalled() { _spawn_stubborn_child; wait; }
  ACQ_DISCOVERY_TIMEOUT=1 run _kit_discovery_run "$STUBDIR" stalled
  assert_failure
  assert_output --partial 'time budget'
  _descendant_dead
}

@test "discovery lifetime: successful leader cannot leave a background child" {
  run _kit_discovery_run "$STUBDIR" _spawn_stubborn_child
  assert_success
  _descendant_dead
}

@test "discovery lifetime: stalled size traversal cannot defeat the deadline" {
  du() { command sleep 30; printf '0\troot\n'; }
  ACQ_DISCOVERY_TIMEOUT=1 run _kit_discovery_run "$STUBDIR" true
  assert_failure
  assert_output --partial 'time budget'
}

@test "discovery staging: downloads and publication share operation-owned storage" {
  kit_translate_fetch() {
    case "$_ACQ_KIT_FETCH_ROOT" in "$_ACQ_DISCOVERY_STAGE_ROOT"/*) ;; *) return 1 ;; esac
    assert_equal "$(_kit_tmp_dir)" "$_ACQ_DISCOVERY_STAGE_ROOT"
    printf '%s\n' "$_ACQ_DISCOVERY_STAGE_ROOT" > "$STUBDIR/stage-path"
    mkdir -p "$_ACQ_KIT_FETCH_ROOT/download"
  }
  run _kit_discovery_run "$STUBDIR/cache/kit" kit_translate_fetch ignored "$STUBDIR/cache/kit"
  assert_success
  refute [ -e "$(cat "$STUBDIR/stage-path")" ]
}

@test "discovery boundary: sandbox skill fetch uses the same bounded worker" {
  local pin=1111111111111111111111111111111111111111
  # shellcheck disable=SC2034 # consumed by acq_cli_kits_write
  ACQ_CLI_KITS=("git+https://github.com/acme/kits.git#ref=$pin&dir=tool")
  acq_cli_kits_write sbx skillsbox
  printf 'skillsbox\n' > "$STUBDIR/.sandbox_list"
  # shellcheck disable=SC2034 # consumed by sandbox skill inspection
  ACQ_RESOLVED_BACKEND=sbx
  kit_translate_fetch() { command sleep 30; }
  ACQ_DISCOVERY_TIMEOUT=1 run acq_kit_skills list skillsbox
  assert_failure
  assert_output --partial 'time budget'
}

@test "discovery recovery: failed publication and rollback retain old payload after wrapper exits" {
  mkdir -p "$STUBDIR/destination"
  printf 'original\n' > "$STUBDIR/destination/marker"
  publish_failure() {
    local publish="$_ACQ_DISCOVERY_STAGE_ROOT/.acq-kit-publish.fixture"
    mkdir -p "$publish/payload"
    printf '%s\n' "$publish/backup" > "$STUBDIR/backup-path"
    mv() {
      case "$*" in *'/payload '*|*'/backup '*) return 1 ;; esac
      command mv "$@"
    }
    _kit_fetch_publish "$publish" "$STUBDIR/destination"
  }
  run _kit_discovery_run "$STUBDIR/destination" publish_failure
  assert_failure
  assert_output --partial 'previous payload retained'
  assert_equal "$(cat "$(cat "$STUBDIR/backup-path")/marker")" original
}

@test "discovery recovery: interrupted publication retains old payload after timeout" {
  mkdir -p "$STUBDIR/destination"
  printf 'original\n' > "$STUBDIR/destination/marker"
  interrupted_publish() {
    local publish="$_ACQ_DISCOVERY_STAGE_ROOT/.acq-kit-publish.fixture"
    mkdir -p "$publish/payload"
    printf '%s\n' "$publish/backup" > "$STUBDIR/backup-path"
    command mv "$STUBDIR/destination" "$publish/backup"
    command sleep 30
  }
  ACQ_DISCOVERY_TIMEOUT=1 run _kit_discovery_run "$STUBDIR/destination" interrupted_publish
  assert_failure
  assert_output --partial 'previous payload retained'
  assert_equal "$(cat "$(cat "$STUBDIR/backup-path")/marker")" original
}

@test "discovery reuse: failed copy never publishes a partial verified source" {
  mkdir -p "$STUBDIR/source-key/.git/objects" "$STUBDIR/reuse"
  touch "$STUBDIR/source-key/.git/acq-verified"
  printf 'complete\n' > "$STUBDIR/source-key/.git/objects/marker"
  cp() {
    mkdir -p "$3/.git"
    touch "$3/.git/acq-verified"
    return 1
  }
  run _kit_discovery_reuse_publish "$STUBDIR/source-key" "$STUBDIR/reuse"
  assert_failure
  refute [ -e "$STUBDIR/reuse/source-key" ]
  unset -f cp
  run _kit_discovery_reuse_publish "$STUBDIR/source-key" "$STUBDIR/reuse"
  assert_success
  assert_equal "$(cat "$STUBDIR/reuse/source-key/.git/objects/marker")" complete
}
