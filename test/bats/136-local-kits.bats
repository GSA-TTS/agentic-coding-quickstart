#!/usr/bin/env bats
# Local collection discovery, selection and sandbox persistence (ADR-0049).
# shellcheck shell=bats

load 'helper'

setup() {
  acq_setup_stubs
  # Discovery returns physical paths; normalize macOS's /var symlink.
  STUBDIR="$(cd "$STUBDIR" && pwd -P)"
}
teardown() { acq_teardown_stubs; }

_local_fixture() {
  local root="$STUBDIR/kit collections" collection
  for collection in personal org team; do
    mkdir -p "$root/$collection/aliases"
    printf 'schemaVersion: "hybrid/v1"\nname: aliases\n' > "$root/$collection/aliases/spec.yaml"
    acq_kit_source_set "$root/$collection"
  done
}

@test "local kits: discover multiple collections without collisions or executing content" {
  _local_fixture
  mkdir -p "$STUBDIR/kit collections/personal/not-a-kit"
  mkdir -p "$STUBDIR/kit collections/personal/bad name"
  touch "$STUBDIR/kit collections/personal/bad name/spec.yaml"
  printf '$(touch "%s/executed")\n' "$STUBDIR" >> "$STUBDIR/kit collections/personal/aliases/spec.yaml"
  _acq_extra_kit_catalog
  run printf '%s\n' "${ACQ_PICKER_KIT_NAMES[@]}"
  assert_line 'local/personal/aliases'
  assert_line 'local/org/aliases'
  assert_line 'local/team/aliases'
  refute_output --partial 'not-a-kit'
  refute_output --partial 'bad name'
  refute [ -e "$STUBDIR/executed" ]
}

@test "local kits: default XDG directory and symlinked kit are discovered" {
  mkdir -p "$XDG_CONFIG_HOME/acq/kits" "$STUBDIR/source"
  touch "$STUBDIR/source/spec.yaml"
  ln -s "$STUBDIR/source" "$XDG_CONFIG_HOME/acq/kits/linked"
  _acq_extra_kit_catalog
  run printf '%s\n' "${ACQ_PICKER_KIT_NAMES[@]}"
  assert_line 'local/kits/linked'
  run _acq_local_kit_ref local/kits/linked
  assert_success
  assert_output "$STUBDIR/source"
}

@test "local kits: default and configured collections are additive with duplicate paths ignored" {
  _local_fixture
  local default="$XDG_CONFIG_HOME/acq/kits"
  mkdir -p "$default/default-tool"
  touch "$default/default-tool/spec.yaml"
  _acq_config_write_field extra_kits 'local/kits/default-tool local/team/aliases'
  acq_kit_source_set "$default/"
  acq_kit_source_set "$default"
  _acq_extra_kit_catalog
  run printf '%s\n' "${ACQ_PICKER_KIT_NAMES[@]}"
  assert_line 'local/kits/default-tool'
  assert_line 'local/team/aliases'
  assert_equal "$(printf '%s\n' "${ACQ_PICKER_KIT_NAMES[@]}" | grep -Fxc local/kits/default-tool)" 1
  mkdir -p "$default/new-tool"
  touch "$default/new-tool/spec.yaml"
  _acq_extra_kit_catalog
  run printf '%s\n' "${ACQ_PICKER_KIT_NAMES[@]}"
  assert_line 'local/kits/new-tool'
  assert_line 'local/personal/aliases'
  assert_line 'local/org/aliases'
  assert_line 'local/team/aliases'
  _acq_apply_configured_extra_kits
  assert_equal "${#ACQ_LOCAL_KITS[@]}" 2
  assert_equal "$(_acq_config_read_field extra_kits)" 'local/kits/default-tool local/team/aliases'
  _acq_source_registry_save "$(_acq_source_local_encode "$STUBDIR/another/kits")"
  run _acq_extra_kit_catalog
  assert_failure
  assert_output --partial "duplicate local kit collection name 'kits'"
}

@test "local kits: configure enables prechecks and disables individual collections" {
  _local_fixture
  run env ACQ_BACKEND=sbx ACQ_PROMPT_TEST_INPUT='DOWN DOWN DOWN SPACE DOWN SPACE ENTER n ENTER' "$ACQ" configure
  assert_success
  assert_output --partial 'local/personal/aliases'
  assert_equal "$(_acq_config_read_field extra_kits)" 'local/personal/aliases local/org/aliases'
  run env ACQ_BACKEND=sbx ACQ_PROMPT_TEST_INPUT='ENTER n ENTER' "$ACQ" configure
  assert_success
  assert_equal "$(_acq_config_read_field extra_kits)" 'local/personal/aliases local/org/aliases'
  run env ACQ_BACKEND=sbx ACQ_PROMPT_TEST_INPUT='DOWN DOWN DOWN SPACE ENTER n ENTER' "$ACQ" configure
  assert_success
  assert_equal "$(_acq_config_read_field extra_kits)" 'local/org/aliases'
  assert_equal "$(_acq_source_registry_locals)" "$(printf '%s\n' "$STUBDIR/kit collections/personal" "$STUBDIR/kit collections/org" "$STUBDIR/kit collections/team")"
}

@test "local kits: paths with spaces reach kit list and survive sandbox reload" {
  _local_fixture
  _acq_config_write_field extra_kits 'openchamber local/personal/aliases local/team/aliases'
  _acq_apply_configured_extra_kits
  _build_kit_list
  run printf '<%s>\n' "${KITS[@]}"
  assert_line "<$STUBDIR/kit collections/personal/aliases>"
  assert_line "<$STUBDIR/kit collections/team/aliases>"
  assert_output --partial 'dir=integrations/isolation/acq-kits/openchamber'
  ACQ_CLI_KITS=("$STUBDIR/one-off kit")
  acq_cli_kits_write sbx example
  ACQ_LOCAL_KITS=()
  ACQ_CLI_KITS=()
  ACQ_EXTRA_KITS=''
  # Resume uses recorded absolute paths, independent of changed global directories.
  _acq_source_registry_save local:/now/elsewhere
  acq_cli_kits_load sbx example
  _build_kit_list
  run printf '<%s>\n' "${KITS[@]}"
  assert_line "<$STUBDIR/kit collections/personal/aliases>"
  assert_line "<$STUBDIR/kit collections/team/aliases>"
  assert_line "<$STUBDIR/one-off kit>"
  assert_equal "${#ACQ_LOCAL_KITS[@]}" 2
  assert_equal "${#ACQ_CLI_KITS[@]}" 1
}

@test "local kits: create picker can override saved defaults without changing config" {
  _local_fixture
  _acq_config_write_field extra_kits 'local/personal/aliases'
  run bash -c '
    ACQ_SOURCE_ONLY=1 . "$1"
    _acq_apply_configured_extra_kits || exit
    ACQ_PROMPT_TEST_INPUT="DOWN DOWN DOWN SPACE DOWN SPACE ENTER" create_time_kit_picker || exit
    printf "count=%s\npath=%s\n" "${#ACQ_LOCAL_KITS[@]}" "${ACQ_LOCAL_KITS[0]}"
  ' _ "$ACQ"
  assert_success
  assert_line 'count=1'
  assert_line "path=$STUBDIR/kit collections/org/aliases"
  assert_equal "$(_acq_config_read_field extra_kits)" 'local/personal/aliases'
}

@test "local kits: env extras override local defaults and skip create picker" {
  _acq_source_registry_save local:relative/invalid
  _acq_config_write_field extra_kits 'local/personal/missing'
  ACQ_EXTRA_KITS=./env-kit
  # shellcheck disable=SC2034  # consumed by sourced selection helpers
  ACQ_EXTRA_KITS_FROM_ENV=1
  _acq_apply_configured_extra_kits
  ACQ_PROMPT_TEST_INPUT='SPACE ENTER' create_time_kit_picker
  assert_equal "$ACQ_EXTRA_KITS" ./env-kit
  assert_equal "${#ACQ_LOCAL_KITS[@]}" 0
}

@test "local kits: missing selected kits fail atomically and remain removable" {
  _local_fixture
  _acq_config_write_field extra_kits 'local/personal/missing'
  run _acq_apply_configured_extra_kits
  assert_failure
  assert_output --partial "selected local kit 'local/personal/missing' is unavailable"
  ACQ_EXTRA_KITS=existing
  if _acq_set_extra_kit_selection 'openchamber local/personal/missing'; then
    fail 'missing kit unexpectedly resolved'
  fi
  assert_equal "$ACQ_EXTRA_KITS" existing
  run env ACQ_BACKEND=sbx ACQ_PROMPT_TEST_INPUT='UP SPACE ENTER n ENTER' "$ACQ" configure
  assert_success
  assert_output --partial 'local/personal/missing'
  assert_equal "$(_acq_config_read_field extra_kits)" ''
}

@test "local kits: noninteractive and cancelled configure preserve exact config" {
  _local_fixture
  _acq_config_write_field extra_kits 'local/personal/aliases'
  local before
  before=$(cat "$XDG_CONFIG_HOME/acq/config.yaml")
  run env ACQ_BACKEND=sbx ACQ_NO_PROMPT=1 "$ACQ" configure
  assert_success
  assert_equal "$(cat "$XDG_CONFIG_HOME/acq/config.yaml")" "$before"
  run env ACQ_BACKEND=sbx ACQ_PROMPT_TEST_INPUT=QUIT "$ACQ" configure
  assert_success
  assert_equal "$(cat "$XDG_CONFIG_HOME/acq/config.yaml")" "$before"
}

@test "local kits: reject ambiguous collections relative roots empty entries and traversal" {
  local dirs
  for dirs in 'local:/a/kits local:/b/kits' 'local:relative/kits' 'local:/a/kits:' 'local:/a/kits%ZZ'; do
    _acq_source_registry_save "$dirs"
    run _acq_extra_kit_catalog
    assert_failure
  done
  _acq_source_registry_save none
  _local_fixture
  run _acq_local_kit_ref 'local/personal/../aliases'
  assert_failure
  run _acq_local_kit_ref 'local/personal/*'
  assert_failure
}

@test "local kits: empty and absent directories offer only community kits" {
  _acq_source_registry_save "local:$STUBDIR/absent"
  _acq_extra_kit_catalog
  assert_equal "${#ACQ_PICKER_KIT_NAMES[@]}" "${#ACQ_OPTIN_KIT_NAMES[@]}"
  mkdir -p "$STUBDIR/absent"
  _acq_extra_kit_catalog
  assert_equal "${#ACQ_PICKER_KIT_NAMES[@]}" "${#ACQ_OPTIN_KIT_NAMES[@]}"
}

@test "local kits: MSB create applies selected files and fresh-shell start restores them" {
  _local_fixture
  local kit="$STUBDIR/kit collections/personal/aliases"
  mkdir -p "$kit/files"
  cat > "$kit/spec.yaml" <<'SPEC'
schemaVersion: "hybrid/v1"
kind: mixin
name: aliases
files:
  - path: /home/agent/local-kit-marker
    mode: "0644"
    source: files/marker
SPEC
  printf 'PERSONAL_KIT_MARKER\n' > "$kit/files/marker"
  local default="$XDG_CONFIG_HOME/acq/kits/default-tool"
  mkdir -p "$default/files"
  sed 's/local-kit-marker/default-kit-marker/g' "$kit/spec.yaml" > "$default/spec.yaml"
  printf 'DEFAULT_KIT_MARKER\n' > "$default/files/marker"
  _acq_config_write_field extra_kits 'local/personal/aliases local/kits/default-tool'
  mkdir -p "$STUBDIR/project"
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" create shell --name localbox "$STUBDIR/project"
  assert_success
  run cat "$CALLS"
  assert_output --partial 'localbox:/home/agent/local-kit-marker'
  assert_output --partial 'localbox:/home/agent/default-kit-marker'
  run cat "$(_acq_cli_kits_file msb localbox)"
  assert_line "local=$kit"
  assert_line "local=$default"
  printf 'localbox\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'localbox\n' > "$STUBDIR/.msb_running_list"
  _acq_source_registry_save local:/other/collection
  _acq_config_write_field extra_kits ''
  run env ACQ_BACKEND=msb "$ACQ" stop localbox
  assert_success
  : > "$CALLS"
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" start localbox
  assert_success
  run cat "$CALLS"
  assert_output --partial 'localbox:/home/agent/local-kit-marker'
  assert_output --partial 'localbox:/home/agent/default-kit-marker'
  : > "$CALLS"
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" restart localbox
  assert_success
  run cat "$CALLS"
  assert_output --partial 'localbox:/home/agent/local-kit-marker'
  assert_output --partial 'localbox:/home/agent/default-kit-marker'
}

@test "local kits: invalid selection blocks MSB create before provisioning" {
  _local_fixture
  _acq_config_write_field extra_kits 'local/personal/missing'
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" create shell --name missingbox "$STUBDIR"
  assert_failure
  assert_output --partial 'is unavailable'
  run cat "$CALLS"
  refute_output --partial 'msb create'
}

@test "local kits: create picker cancellation and noninteractive mode keep defaults" {
  _local_fixture
  _acq_config_write_field extra_kits local/team/aliases
  run bash -c '
    ACQ_SOURCE_ONLY=1 . "$1"
    _acq_apply_configured_extra_kits || exit
    ACQ_PROMPT_TEST_INPUT=QUIT create_time_kit_picker || exit
    printf "cancelled=%s\n" "${ACQ_LOCAL_KITS[0]}"
    _ACQ_CREATE_PICKER_DONE=""
    ACQ_NO_PROMPT=1 create_time_kit_picker || exit
    printf "noninteractive=%s\n" "${ACQ_LOCAL_KITS[0]}"
  ' _ "$ACQ"
  assert_success
  assert_line "cancelled=$STUBDIR/kit collections/team/aliases"
  assert_line "noninteractive=$STUBDIR/kit collections/team/aliases"
}

@test "local kits: MSB OpenCode resume preserves agent kit and local kit semantics" {
  _local_fixture
  local kit="$STUBDIR/kit collections/personal/aliases"
  local agentkit="$STUBDIR/agent-kit"
  mkdir -p "$kit/files" "$agentkit/files"
  cp "$ACQ_TEST_AGENT_KIT/spec.yaml" "$agentkit/spec.yaml"
  cat >> "$agentkit/spec.yaml" <<'SPEC'
files:
  - path: /home/agent/agent-kit-marker
    mode: "0644"
    source: files/marker
SPEC
  cat >> "$kit/spec.yaml" <<'SPEC'
files:
  - path: /home/agent/local-kit-marker
    mode: "0644"
    source: files/marker
SPEC
  printf 'AGENT\n' > "$agentkit/files/marker"
  printf 'LOCAL\n' > "$kit/files/marker"
  _acq_config_write_field extra_kits local/personal/aliases
  export ACQ_TEST_AGENT_KIT="$agentkit"
  mkdir -p "$STUBDIR/project"
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" create opencode --name agentbox "$STUBDIR/project"
  assert_success
  run cat "$CALLS"
  assert_output --partial 'agentbox:/home/agent/agent-kit-marker'
  assert_output --partial 'agentbox:/home/agent/local-kit-marker'
  printf 'agentbox\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'agentbox\n' > "$STUBDIR/.msb_running_list"
  : > "$CALLS"
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" start agentbox
  assert_success
  run cat "$CALLS"
  assert_output --partial 'agentbox:/home/agent/agent-kit-marker'
  assert_output --partial 'agentbox:/home/agent/local-kit-marker'
  : > "$CALLS"
  run env ACQ_BACKEND=msb ACQ_NO_PROMPT=1 ACQ_FORCE_KIT_REAPPLY=1 "$ACQ" start agentbox
  assert_success
  run cat "$CALLS"
  assert_output --partial 'agentbox:/home/agent/agent-kit-marker'
  assert_output --partial 'agentbox:/home/agent/local-kit-marker'
}

@test "local kits: reject symlink targets with embedded or trailing control characters" {
  local suffix target root="$STUBDIR/personal" i=0
  mkdir -p "$root"
  acq_kit_source_set "$root"
  for suffix in $'embedded\nnewline' $'trailing\n' $'embedded\ttab'; do
    i=$((i + 1))
    target="$STUBDIR/$suffix"
    mkdir -p "$target"
    touch "$target/spec.yaml"
    ln -s "$target" "$root/kit-$i"
    run _acq_local_kit_ref "local/personal/kit-$i"
    assert_failure
    assert_output --partial 'resolved local kit path contains control characters'
  done
}

@test "local kits: reloaded mixins preserve agent selection and explicit CLI overrides" {
  _local_fixture
  _acq_config_write_field extra_kits local/personal/aliases
  _acq_apply_configured_extra_kits
  acq_cli_kits_write msb refreshbox
  acq_cli_kits_load msb refreshbox
  _build_kit_list opencode
  assert_equal "$ACQ_BUILTIN_KIT_COUNT" 5
  assert_equal "${#ACQ_CLI_KITS[@]}" 0
  assert_equal "${#ACQ_LOCAL_KITS[@]}" 1
  # Explicit CLI overrides retain their existing meaning, including legacy records.
  ACQ_CLI_KITS=("$STUBDIR/explicit-agent-kit")
  acq_cli_kits_write msb refreshbox
  acq_cli_kits_load msb refreshbox
  _build_kit_list opencode
  assert_equal "$ACQ_BUILTIN_KIT_COUNT" 4
  assert_equal "${ACQ_CLI_KITS[0]}" "$STUBDIR/explicit-agent-kit"
  assert_equal "${#ACQ_LOCAL_KITS[@]}" 1
}
