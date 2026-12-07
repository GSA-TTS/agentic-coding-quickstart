#!/usr/bin/env bats
# Unified source management, preserving local configuration and sandbox records.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "local sources: relative spaced paths register idempotently alongside default and remote sources" {
  mkdir -p "$STUBDIR/collections with spaces%20/team/demo"
  touch "$STUBDIR/collections with spaces%20/team/demo/spec.yaml"
  cd "$STUBDIR"
  run "$ACQ" kit-source add './collections with spaces%20/team/'
  assert_success
  local root="$STUBDIR/collections with spaces%20/team"
  assert_equal "$(_acq_source_registry_locals)" "$root"
  run "$ACQ" kit-source add "$root"
  assert_success
  assert_equal "$(_acq_source_registry_locals)" "$root"
  run "$ACQ" kit-source add github.com/acme/kits --ref 1111111111111111111111111111111111111111
  assert_success
  run "$ACQ" kit-source ls
  assert_success
  assert_output --partial 'built-in local'
  assert_output --partial "$root"
  assert_output --partial 'github.com/acme/kits'
  acq_backend_kit_source_revoked() { return 0; }
  acq_kit_source_rm github.com/acme/kits
  assert_equal "$(_acq_source_registry_locals)" "$root"
  acq_kit_source_set github.com/acme/kits --ref 1111111111111111111111111111111111111111
  _acq_set_extra_kit_selection local/team/demo
  acq_cli_kits_write msb localbox
  local before
  before=$(cat "$(_acq_cli_kits_file msb localbox)")
  run "$ACQ" kit-source rm "$root"
  assert_success
  assert_equal "$(_acq_source_registry_locals)" ''
  assert [ -f "$root/demo/spec.yaml" ]
  assert_equal "$(cat "$(_acq_cli_kits_file msb localbox)")" "$before"
  run acq_kit_sources_entries
  assert_output --partial 'github.com/acme/kits'
}

@test "local sources: protect default reject conflicts and flags and remove missing registrations" {
  local default="$XDG_CONFIG_HOME/acq/kits"
  run "$ACQ" kit-source add "$default"
  assert_success
  run "$ACQ" kit-source rm "$default"
  assert_failure
  assert_output --partial 'cannot be removed'
  mkdir -p "$STUBDIR/a/team" "$STUBDIR/b/team" "$STUBDIR/other/kits"
  run "$ACQ" kit-source add "$STUBDIR/a/team"
  assert_success
  local root
  for root in "$STUBDIR/b/team" "$STUBDIR/other/kits"; do
    run "$ACQ" kit-source add "$root"
    assert_failure
    assert_output --partial 'duplicate local kit collection name'
  done
  run "$ACQ" kit-source add "$STUBDIR/a/team" --allow-unpinned
  assert_failure
  assert_output --partial 'remote options'
  mv "$STUBDIR/a/team" "$STUBDIR/a/renamed"
  run "$ACQ" kit-source rm "$STUBDIR/a/team"
  assert_success
  assert_equal "$(_acq_source_registry_locals)" ''
  assert [ -d "$STUBDIR/a/renamed" ]
}
