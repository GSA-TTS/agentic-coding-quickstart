#!/usr/bin/env bats
# Current source-review regression contracts.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "source review: concurrent mutation during remote resolution is retained" {
  mkdir -p "$STUBDIR/during-resolution"
  _acq_source_registration_ref() {
    # A second writer completes while the first is resolving. Publication must
    # subsequently read that writer's registry rather than an earlier snapshot.
    acq_kit_source_set "$STUBDIR/during-resolution" >/dev/null || return 1
    printf '%s\n' 1111111111111111111111111111111111111111
  }
  acq_kit_source_set github.com/acme/new
  run _acq_source_registry_locals
  assert_success
  assert_output "$STUBDIR/during-resolution"
  run acq_kit_sources_entries
  assert_success
  assert_line 'github.com/acme/new|1111111111111111111111111111111111111111|.'
}

@test "source review: source count is bounded before fetching" {
  local entries='' i
  for i in {1..65}; do entries="${entries}github.com/acme/kit$i|pin|.
"; done
  run _kit_inspection_sources_ok "$entries"
  assert_failure
  assert_output --partial '64-source limit'
}

@test "source review: payload accounting accumulates in the inspection caller" {
  local _ACQ_INSPECTION_KIB=0
  du() { printf '70000\tfixture\n'; }
  _kit_inspection_payload first
  run _kit_inspection_payload second
  assert_failure
  assert_output --partial 'aggregate 128 MiB'
}

@test "source review: kit listing stops when combined collection payload exceeds budget" {
  acq_kit_sources_entries() {
    printf '%s\n' 'github.com/acme/first|1111111111111111111111111111111111111111|.' \
      'github.com/acme/second|1111111111111111111111111111111111111111|.'
  }
  _acq_source_catalog_root() { printf '%s\n' "$STUBDIR"; }
  du() { printf '70000\tfixture\n'; }
  run acq_remote_kits_list
  assert_failure
  assert_output --partial 'sources exceed the aggregate 128 MiB'
}

@test "source review: discovery uses remaining whole-inspection deadline" {
  unset -f sleep
  export ACQ_DISCOVERY_TIMEOUT=10
  local _ACQ_INSPECTION_DEADLINE=$((SECONDS+1)) started=$SECONDS
  run _kit_discovery_run "$STUBDIR/budget" bash -c 'sleep 10'
  assert_failure
  [ "$((SECONDS-started))" -le 3 ]
  _ACQ_INSPECTION_DEADLINE=$((SECONDS-1))
  run _kit_discovery_run "$STUBDIR/budget" printf forbidden
  assert_failure
  refute_output --partial forbidden
}

@test "source review: oversized local skill input rejected before hashing" {
  mkdir -p "$STUBDIR/skill"
  truncate -s 134217729 "$STUBDIR/skill/SKILL.md"
  run _acq_skills_scan "$STUBDIR/skill" resources
  assert_failure
  assert_output --partial 'aggregate 128 MiB'
}

@test "source review: discovery timeout rejects arithmetic operands" {
  ACQ_DISCOVERY_TIMEOUT='1+2' run _kit_inspection_deadline
  assert_failure
  ACQ_DISCOVERY_TIMEOUT=08 run _kit_inspection_deadline
  assert_failure
}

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
