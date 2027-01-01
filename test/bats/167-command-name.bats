#!/usr/bin/env bats
#
# 167-command-name.bats — the `usai` command (USAi Code) and its original name,
# `acq`, are one program (ADR-0084): only the wording of its own help differs.
#
# shellcheck shell=bats

setup() {
  acq_setup_stubs
  NAMED="$STUBDIR/named/usai"
  mkdir -p "$STUBDIR/named"
  ln -s "$REPO_ROOT/acq" "$NAMED"
}
teardown() { acq_teardown_stubs; }

load 'helper'

@test "command name: usai help names usai and keeps real paths and variables" {
  run env ACQ_BACKEND=sbx "$NAMED" help
  assert_success
  assert_line --index 0 --partial 'USAi Code — '
  assert_output --partial 'usai [--backend sbx|msb] <subcommand>'
  assert_output --partial 'docs/howto/acq.md'
  assert_output --partial 'ACQ_IMAGE'
  refute_output --regexp '(^|[ `(])acq( |`|$)'
}

@test "command name: usai per-verb help names usai" {
  run "$NAMED" secret --help
  assert_output --partial 'usai secret set'
  refute_output --partial 'acq secret'
  run "$NAMED" run --help
  assert_output --partial 'usai run AGENT PATH'
}

@test "command name: acq help is unchanged, whatever ACQ_PROG holds" {
  run env -u ACQ_PROG ACQ_BACKEND=sbx "$ACQ" help
  assert_success
  assert_line --index 0 'acq — agentic coding quickstart wrapper'
  refute_output --partial 'usai [--backend'
  local plain="$output"
  run env ACQ_PROG='s/x/y/;e id' ACQ_BACKEND=sbx "$ACQ" help
  assert_success
  assert_equal "$output" "$plain"
}

@test "command name: usai reports acq's own file, which exists" {
  run env ACQ_BACKEND=sbx "$NAMED" version
  assert_success
  assert_line --index 0 'usai'
  assert_output --partial "$REPO_ROOT/acq"
}

@test "command name: usai passes its name to the Python implementation" {
  command -v python3.12 >/dev/null || python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' ||
    skip 'needs Python 3.12'
  run env ACQ_IMPL=python "$NAMED" --help
  assert_success
  assert_output --partial 'usage: usai '
  run env -u ACQ_PROG ACQ_IMPL=python "$ACQ" --help
  assert_output --partial 'usage: acq '
}

# link_usai runs alone here: a real install needs a published release.
# shellcheck disable=SC2034 # read by the functions under test
_load_link() {
  DRY_RUN=0 BIN_DIR="$STUBDIR/bin-dir"
  mkdir -p "$BIN_DIR"
  run_() { "$@"; }
  ok() { echo "$*"; }
  warn() { echo "$*"; }
  eval "$(sed -n '/^CMD=acq$/,/^}$/p' "$REPO_ROOT/install.sh" | sed 's/^  run ln/  run_ ln/')"
}

@test "command name: the installer links usai and can run again" {
  _load_link
  link_usai "$REPO_ROOT/acq"
  link_usai "$REPO_ROOT/acq"
  assert_equal "$(readlink "$BIN_DIR/usai")" "$REPO_ROOT/acq"
  assert_equal "$CMD" 'usai'
}

@test "command name: the installer leaves another program's usai alone" {
  _load_link
  echo other > "$BIN_DIR/usai"
  link_usai "$REPO_ROOT/acq" > "$STUBDIR/out"
  assert_equal "$(cat "$BIN_DIR/usai")" other
  assert_equal "$CMD" acq
  run cat "$STUBDIR/out"
  assert_output --partial 'belongs to something else'
}

@test "command name: the installer does not link usai to a release without it" {
  _load_link
  echo '#!/bin/bash' > "$STUBDIR/old-acq"
  link_usai "$STUBDIR/old-acq"
  [ ! -e "$BIN_DIR/usai" ]
  assert_equal "$CMD" acq
}

# shellcheck disable=SC2034 # read by uninstall_links
@test "command name: uninstall removes our usai link and no one else's" {
  # shellcheck source=/dev/null
  . "$REPO_ROOT/acq.backends/uninstall-files.sh"
  uninstall_bin="$STUBDIR/ubin" uninstall_install="$STUBDIR/inst"
  uninstall_msb_home="$STUBDIR/msb"
  mkdir -p "$uninstall_bin"
  ln -s "$uninstall_install/acq" "$uninstall_bin/usai"
  uninstall_links check
  [ -L "$uninstall_bin/usai" ]
  uninstall_links
  [ ! -L "$uninstall_bin/usai" ]
  ln -s /elsewhere "$uninstall_bin/usai"
  uninstall_links
  [ -L "$uninstall_bin/usai" ]
}
