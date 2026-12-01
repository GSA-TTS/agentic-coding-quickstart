#!/usr/bin/env bats
# Real terminal regression for catalogs taller than the viewport.
# shellcheck shell=bats
load 'helper'

@test "picker: small terminal scrolls with cursor and saves offscreen selections" {
  run python3 "$REPO_ROOT/test/bats/picker-viewport.py" "$REPO_ROOT" "$BATS_TEST_TMPDIR"
  assert_success
  assert_output --partial 'PASS: viewport navigation and saved selection'
}
