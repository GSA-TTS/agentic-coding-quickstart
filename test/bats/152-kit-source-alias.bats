#!/usr/bin/env bats
# Canonical CLI and removable alias share registry handlers.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "kit source: list and ls share output and reject extra arguments" {
  run "$ACQ" kit source ls
  assert_success
  local expected="$output"
  run "$ACQ" kit source list
  assert_success
  assert_output "$expected"
  run "$ACQ" kit source list unexpected
  assert_failure 2
  run "$ACQ" kit source ls --unknown
  assert_failure 2
}

@test "kit source: deprecated spelling warns once on stderr including help and errors" {
  bats_require_minimum_version 1.5.0
  local args warning="acq: warning: 'kit-source' is deprecated; use 'acq kit source' instead."
  for args in 'kit-source ls' 'kit-source --help' 'help kit-source' 'kit-source invalid'; do
    # shellcheck disable=SC2086 # intentional command-word split
    run --separate-stderr "$ACQ" $args
    if [ "$args" = 'kit-source invalid' ]; then assert_failure; else assert_success; fi
    [[ "$stderr" == *"$warning"* ]]
    [ "$(printf '%s\n' "$stderr" | grep -Fc "$warning")" -eq 1 ]
    refute_output --partial "$warning"
  done
  run --separate-stderr "$ACQ" kit source ls
  assert_success
  [[ "$stderr" != *"$warning"* ]]
}

@test "kit source: canonical and legacy spellings share state and help" {
  mkdir -p "$STUBDIR/team/demo"
  touch "$STUBDIR/team/demo/spec.yaml"
  run "$ACQ" --backend msb kit source add "$STUBDIR/team"
  assert_success
  run "$ACQ" kit-source ls
  assert_success
  assert_output --partial "$STUBDIR/team"
  run "$ACQ" kit source rm "$STUBDIR/team"
  assert_success
  local spelling
  for spelling in 'kit source' kit-source; do
    # shellcheck disable=SC2086 # intentional command-word split
    run "$ACQ" $spelling --help
    assert_success
    assert_output --partial 'acq kit source add'
    refute_output --partial 'msb kit'
  done
  run "$ACQ" help kit source
  assert_success
  assert_output --partial 'acq kit source add'
  run "$ACQ" kit source
  assert_failure 2
}
