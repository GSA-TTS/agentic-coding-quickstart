#!/usr/bin/env bats
# Current source-review regression contracts.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "source review: real Git provider names never enter stdout or stderr with controls" {
  local fixture="$STUBDIR/provider-git" name
  mkdir -p "$fixture/good"
  touch "$fixture/good/provider-input.json"
  for name in $'provider\033]0;REMOTE_TITLE\007' $'tab\tname' $'line\nname'; do
    mkdir -p "$fixture/$name"
    touch "$fixture/$name/provider-input.json"
  done
  git -C "$fixture" init -q
  git -C "$fixture" add .
  git -C "$fixture" -c user.name=fixture -c user.email=fixture@example.test \
    -c commit.gpgsign=false commit -qm fixture
  git clone -q "$fixture" "$STUBDIR/provider-clone"
  _kit_discovery_run() { printf '%s\n' "$STUBDIR/provider-clone"; }
  acq_kit_source_provider_kits github.com/acme/kits \
    1111111111111111111111111111111111111111 . \
    > "$STUBDIR/providers.out" 2> "$STUBDIR/providers.err"
  run cat "$STUBDIR/providers.out"
  assert_output $'good\tgithub.com/acme/kits\t1111111111111111111111111111111111111111\t.'
  run cat "$STUBDIR/providers.err"
  assert_output ''
}

@test "source review: original snapshot selectors are validated as data" {
  local prefix='source/github.com/acme/kits/demo' pin=1111111111111111111111111111111111111111
  run _acq_source_record_ref "$prefix|\$(id)|.|$pin"
  assert_failure
  run _acq_source_record_ref "$prefix|~main|.|$pin"
  assert_success
}

@test "source review: failed cleanup cannot trigger inherited ERR traps after a successful mutation" {
  run bash -c '
    ACQ_SOURCE_ONLY=1 ACQ_SCRIPT_DIR="$1" . "$1/acq"
    _acq_config_lock_acquire() { return 0; }
    _acq_config_lock_release() { return 9; }
    body() { return 0; }
    trap "exit 1" ERR
    set -E
    _acq_source_registry_mutate body
  ' _ "$REPO_ROOT"
  assert_success
}
