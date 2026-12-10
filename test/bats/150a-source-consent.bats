#!/usr/bin/env bats
# Explicit registration and invocation-only floating consent.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "floating sources: failed auto-pin saves nothing and explicit floating consent survives reload" {
  run "$ACQ" kit-source add github.com/acme/kits
  assert_failure
  assert_output --partial 'source registration was not saved'
  run "$ACQ" kit-source add github.com/acme/kits --allow-unpinned --dir .
  assert_success
  run acq_kit_sources_entries
  assert_success
  assert_line 'github.com/acme/kits|~HEAD|.'
  run "$ACQ" kit-source ls
  assert_success
  assert_output --partial '<unpinned:HEAD>'
}

@test "floating sources: named branches require consent including slash names" {
  run "$ACQ" kit-source add github.com/acme/kits --ref feature/team
  assert_failure
  run "$ACQ" kit-source add github.com/acme/kits --ref feature/team --allow-unpinned
  assert_success
  run acq_kit_sources_entries
  assert_output --partial '|~feature/team|'
}

@test "floating sources: temporary consent is explicit and warnings repeat" {
  export ACQ_KIT_SOURCES='github.com/acme/kits'
  run acq_provider_kit_ref github.com/acme/kits/provider
  assert_failure
  export ACQ_KIT_SOURCES='github.com/acme/kits@~main'
  local i
  for i in 1 2; do
    [ "$i" -gt 0 ]
    run acq_provider_kit_ref github.com/acme/kits/provider
    assert_success
    assert_output --partial 'warning: unpinned kit source'
    assert_output --partial '#ref=main&dir='
  done
  refute [ -e "$XDG_CONFIG_HOME/acq/config.yaml" ]
}

@test "floating sources: consent cannot float the shipped control plane" {
  run "$ACQ" kit-source add "$ACQ_KIT_SOURCE_DEFAULT_REPO" --allow-unpinned
  assert_failure
  export ACQ_KIT_SOURCES='github.com/gsa-tts/Agentic-Coding-Patterns@~main'
  run acq_provider_kit_ref
  assert_success
  assert_output "$USAI_KIT"
}
