#!/usr/bin/env bats
#
# 168-full-command-name.bats — `agentic-coding-quickstart` is the full name of `acq`.
#
# shellcheck shell=bats

setup() {
  acq_setup_stubs
  FULL="$STUBDIR/named/agentic-coding-quickstart"
  mkdir -p "$STUBDIR/named"
  ln -s "$REPO_ROOT/acq" "$FULL"
}
teardown() { acq_teardown_stubs; }

load 'helper'

@test "full name: runs the same commands as acq" {
  run env ACQ_BACKEND=sbx "$ACQ" ls
  local want_status=$status want; want=$(cat "$CALLS")
  : > "$CALLS"
  run env ACQ_BACKEND=sbx "$FULL" ls
  assert_equal "$status" "$want_status"
  assert_equal "$(cat "$CALLS")" "$want"
}

@test "full name: reports acq's own file, and help shows both names" {
  run env ACQ_BACKEND=sbx "$FULL" version
  assert_success
  assert_line --partial "script:      $REPO_ROOT/acq"
  run env ACQ_BACKEND=sbx "$ACQ" help
  assert_success
  assert_line --partial '  agentic-coding-quickstart [--backend sbx|msb]'
  assert_line --partial '  acq [--backend sbx|msb]'
}

@test "full name: a command that re-runs acq for the other backend works" {
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY ph-existing ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$FULL" usai-rotate-api-key
  assert_success
  assert_regex "$(cat "$CALLS")" 'sbx secret set-custom .*--placeholder ph-existing'
}

# link_full_name runs alone here: a real install needs a published release.
# shellcheck disable=SC2034 # read by the functions under test
_load_link() {
  DRY_RUN=0 BIN_DIR="$STUBDIR/bin-dir"
  mkdir -p "$BIN_DIR"
  eval "$(sed -n '/^CMD=acq$/,/^}$/p' "$REPO_ROOT/install.sh" | sed 's/^  run ln/  ln/')"
  ok() { echo "$*"; }
  warn() { echo "$*"; }
}

@test "full name: the installer links it and can run again" {
  _load_link
  link_full_name "$REPO_ROOT/acq"
  link_full_name "$REPO_ROOT/acq"
  assert_equal "$(readlink "$BIN_DIR/agentic-coding-quickstart")" "$REPO_ROOT/acq"
  assert_equal "$CMD" agentic-coding-quickstart
}

@test "full name: the installer leaves another program's file alone" {
  _load_link
  echo other > "$BIN_DIR/agentic-coding-quickstart"
  link_full_name "$REPO_ROOT/acq" > "$STUBDIR/out"
  assert_equal "$(cat "$BIN_DIR/agentic-coding-quickstart")" other
  assert_equal "$CMD" acq
  run cat "$STUBDIR/out"
  assert_output --partial 'belongs to something else'
}

@test "full name: the installer does not link a release that predates it" {
  _load_link
  echo '#!/bin/bash' > "$STUBDIR/old-acq"
  link_full_name "$STUBDIR/old-acq"
  [ ! -e "$BIN_DIR/agentic-coding-quickstart" ]
  assert_equal "$CMD" acq
}

# shellcheck disable=SC2034 # read by uninstall_links
@test "full name: uninstall removes our link and no one else's" {
  # shellcheck source=/dev/null
  . "$REPO_ROOT/acq.backends/uninstall-files.sh"
  uninstall_bin="$STUBDIR/ubin" uninstall_install="$STUBDIR/inst"
  uninstall_msb_home="$STUBDIR/msb"
  mkdir -p "$uninstall_bin"
  local link="$uninstall_bin/agentic-coding-quickstart"
  ln -s "$uninstall_install/acq" "$link"
  uninstall_links check
  [ -L "$link" ]
  uninstall_links
  [ ! -L "$link" ]
  ln -s /elsewhere "$link"
  uninstall_links
  [ -L "$link" ]
}
