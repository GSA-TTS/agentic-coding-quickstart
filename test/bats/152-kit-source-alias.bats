#!/usr/bin/env bats
# Canonical CLI and removable alias share registry handlers.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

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
