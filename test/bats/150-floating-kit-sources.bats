#!/usr/bin/env bats
# Explicit source consent, remote picker identity and sandbox commit stability.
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

@test "remote picker: source-qualified mixins and missing saved selections" {
  export ACQ_KIT_SOURCES='github.com/acme/kits@abcdefabcdefabcdefabcdefabcdefabcdefabcd'
  mkdir -p "$STUBDIR/catalog/tool" "$STUBDIR/catalog/provider"
  touch "$STUBDIR/catalog/tool/spec.yaml" "$STUBDIR/catalog/provider/spec.yaml"
  touch "$STUBDIR/catalog/provider/provider-input.json"
  _acq_source_catalog_root() { printf '%s\n' "$STUBDIR/catalog"; }
  _acq_extra_kit_catalog
  run printf '%s\n' "${ACQ_PICKER_KIT_NAMES[@]}"
  assert_line 'source/github.com/acme/kits/tool'
  refute_output --partial 'source/github.com/acme/kits/provider'
  _acq_config_write_field extra_kits source/github.com/acme/kits/tool
  export ACQ_KIT_SOURCES=none
  _acq_extra_kit_catalog
  run printf '%s\n' "${ACQ_PICKER_KIT_DESCS[@]}"
  assert_output --partial 'Unavailable remote kit'
  run _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  assert_failure
}

_floating_selection() {
  export ACQ_KIT_SOURCES='github.com/acme/kits@~main|.'
  _acq_source_commit() { printf '%040d\n' 1; }
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  acq_cli_kits_write sbx sample
}

@test "floating sources: resume retains commit without source trust or resolution" {
  _floating_selection
  export ACQ_KIT_SOURCES=none
  _acq_source_commit() { return 99; }
  ACQ_EXTRA_KITS=''
  acq_cli_kits_load sbx sample
  assert_equal "$ACQ_EXTRA_KITS" 'git+https://github.com/acme/kits.git#ref=0000000000000000000000000000000000000001&dir=tool'
  run _acq_source_update_prepare sbx sample
  assert_failure
}

@test "floating sources: update warns on changed hash and failed apply preserves record" {
  _floating_selection
  local before
  before=$(cat "$(_acq_cli_kits_file sbx sample)")
  _acq_source_commit() { printf '%040d\n' 2; }
  _acq_source_update_prepare sbx sample 2> "$STUBDIR/warnings"
  run cat "$STUBDIR/warnings"
  assert_output --partial 'changed'
  assert_output --partial '0000000000000000000000000000000000000001'
  assert_output --partial '0000000000000000000000000000000000000002'
  acq_backend_apply_kit() { return 1; }
  run _acq_source_update_apply sbx sample
  assert_failure
  assert_equal "$(cat "$(_acq_cli_kits_file sbx sample)")" "$before"
  acq_backend_apply_kit() { return 0; }
  _acq_source_update_apply sbx sample
  acq_cli_kits_load sbx sample
  assert_equal "$ACQ_EXTRA_KITS" 'git+https://github.com/acme/kits.git#ref=0000000000000000000000000000000000000002&dir=tool'
}

@test "floating sources: unchanged update warns about floating use but not hash drift" {
  _floating_selection
  run _acq_source_update_prepare sbx sample
  assert_success
  assert_output --partial 'warning: unpinned kit source'
  refute_output --partial 'changed'
}

# Only the fixture repository transport is replaced. Fetch, checkout, commit
# resolution and payload materialization all run real Git against local objects.
_git_source_fixture() {
  export SOURCE_FIXTURE="$STUBDIR/source-repo"
  mkdir -p "$SOURCE_FIXTURE/tool" "$STUBDIR/source-transport"
  "$ACQ_TEST_REAL_GIT" init -q "$SOURCE_FIXTURE"
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" checkout -qb feature/team
  printf 'schemaVersion: "hybrid/v1"\nkind: mixin\nname: tool\n' > "$SOURCE_FIXTURE/tool/spec.yaml"
  _git_source_advance first
  cat > "$STUBDIR/source-transport/git" <<'GIT'
#!/usr/bin/env bash
args=("$@")
while [ "$#" -gt 0 ]; do
  case "$1" in
    (-c) shift 2 ;;
    (-C) cd "$2" || exit 1; shift 2 ;;
    (*) break ;;
  esac
done
if [ "$*" = 'remote add origin https://github.com/acme/kits.git' ]; then
  exec "$ACQ_TEST_REAL_GIT" remote add origin "$SOURCE_FIXTURE"
fi
remote=$("$ACQ_TEST_REAL_GIT" config --get remote.origin.url)
if [ "${1:-}" = fetch ] && [ "$remote" = "$SOURCE_FIXTURE" ]; then
  GIT_ALLOW_PROTOCOL=file exec "$ACQ_TEST_REAL_GIT" "${args[@]}"
fi
exec "$STUBDIR/transport/git" "${args[@]}"
GIT
  chmod +x "$STUBDIR/source-transport/git"
  export PATH="$STUBDIR/source-transport:$PATH"
  export ACQ_KIT_SOURCES='github.com/acme/kits@~feature/team|.'
}

_git_source_advance() {
  printf '%s\n' "$1" > "$SOURCE_FIXTURE/tool/revision"
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" add .
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" -c user.name=fixture -c user.email=fixture@example.test \
    -c commit.gpgsign=false commit -qm "$1"
  SOURCE_COMMIT=$("$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" rev-parse HEAD)
}

@test "kit list: registered remote kits and providers are available without selection" {
  _git_source_fixture
  mkdir -p "$SOURCE_FIXTURE/team-provider" "$SOURCE_FIXTURE/not-a-kit"
  printf 'schemaVersion: "hybrid/v1"\nkind: mixin\nname: team-provider\n' > "$SOURCE_FIXTURE/team-provider/spec.yaml"
  printf '{}\n' > "$SOURCE_FIXTURE/team-provider/provider-input.json"
  _git_source_advance catalog
  unset ACQ_KIT_SOURCES
  run "$ACQ" kit source add github.com/acme/kits --ref "$SOURCE_COMMIT"
  assert_success
  local spelling
  for spelling in list ls; do
    run "$ACQ" kit "$spelling"
    assert_success
    assert_output --partial 'Available remote kits: github.com/acme/kits'
    assert_output --partial 'source/github.com/acme/kits/tool'
    assert_output --partial 'source/github.com/acme/kits/team-provider (provider)'
    refute_output --partial 'not-a-kit'
  done
  [ -z "$(_acq_config_read_field extra_kits)" ]
}

@test "kit list: unavailable remote source is distinct from an empty collection" {
  export ACQ_KIT_SOURCES='github.com/acme/kits@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa|.'
  _acq_source_catalog_root() { printf '%s\n' "$STUBDIR/empty-catalog"; }
  mkdir -p "$STUBDIR/empty-catalog"
  run acq_remote_kits_list
  assert_success
  assert_output --partial '(no kits discovered)'
  _acq_source_catalog_root() { return 1; }
  run acq_remote_kits_list
  assert_success
  assert_output --partial '(unavailable: source discovery failed)'
  refute_output --partial '(no kits discovered)'
}

@test "source registration: omitted ref pins current HEAD and remains fixed after branch movement" {
  _git_source_fixture
  unset ACQ_KIT_SOURCES
  local original="$SOURCE_COMMIT"
  run "$ACQ" kit-source add github.com/acme/kits
  assert_success
  run acq_kit_sources_entries
  assert_line "github.com/acme/kits|$original|."
  _git_source_advance second
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  assert_equal "$ACQ_EXTRA_KITS" "git+https://github.com/acme/kits.git#ref=$original&dir=tool"
  export ACQ_KIT_SOURCES='github.com/acme/kits'
  run _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  assert_failure
  unset ACQ_KIT_SOURCES
  _acq_source_commit() { return 1; }
  local before
  before=$(_acq_config_read_field kit_sources)
  run acq_kit_source_set github.com/acme/kits
  assert_failure
  assert_equal "$(_acq_config_read_field kit_sources)" "$before"
  run acq_kit_source_set "$ACQ_KIT_SOURCE_DEFAULT_REPO"
  assert_success
  run acq_provider_kit_ref
  assert_output "$USAI_KIT"
}

@test "floating sources: hexadecimal branches require consent and snapshots use full verified hashes" {
  _git_source_fixture
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" checkout -qb deadbeef
  unset ACQ_KIT_SOURCES
  run "$ACQ" kit-source add github.com/acme/kits --ref deadbeef --dir .
  assert_failure
  export ACQ_KIT_SOURCES='github.com/acme/kits@deadbeef|.'
  run _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  assert_failure
  run _acq_source_record_ref 'source/github.com/acme/kits/tool|deadbeef|.|deadbeef'
  assert_failure
  export ACQ_KIT_SOURCES='github.com/acme/kits@~deadbeef|.'
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  acq_cli_kits_write sbx hexbox
  local old="$SOURCE_COMMIT" upper
  _git_source_advance second
  acq_cli_kits_load sbx hexbox
  assert_equal "$ACQ_EXTRA_KITS" "git+https://github.com/acme/kits.git#ref=$old&dir=tool"
  run _acq_source_update_prepare sbx hexbox
  assert_success
  assert_output --partial "$old -> $SOURCE_COMMIT"
  upper=$(printf '%s' "$SOURCE_COMMIT" | tr '[:lower:]' '[:upper:]')
  export ACQ_KIT_SOURCES="github.com/acme/kits@$upper|."
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  assert_equal "$ACQ_EXTRA_KITS" "git+https://github.com/acme/kits.git#ref=$SOURCE_COMMIT&dir=tool"
  # Even a full-length hex branch is not a verified commit pin.
  local false_pin=1111111111111111111111111111111111111111
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" branch "$false_pin"
  run _acq_source_commit github.com/acme/kits "$false_pin"
  assert_failure
  assert_output --partial 'failed to fetch remote kit'
}

@test "floating sources: real Git discovery configure and create picker share temporary trust" {
  _git_source_fixture
  run _acq_source_commit github.com/acme/kits HEAD
  assert_success
  assert_output "$SOURCE_COMMIT"
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" -c user.name=fixture -c user.email=fixture@example.test \
    -c tag.gpgsign=false tag release-test
  run _acq_source_commit github.com/acme/kits release-test
  assert_success
  assert_output "$SOURCE_COMMIT"
  run env ACQ_BACKEND=sbx ACQ_PROMPT_TEST_INPUT='DOWN DOWN DOWN SPACE ENTER n ENTER' "$ACQ" configure
  assert_success
  assert_equal "$(_acq_config_read_field extra_kits)" source/github.com/acme/kits/tool
  assert_equal "$(_acq_config_read_field kit_sources)" ''
  _acq_apply_configured_extra_kits
  assert_equal "$ACQ_EXTRA_KITS" "git+https://github.com/acme/kits.git#ref=$SOURCE_COMMIT&dir=tool"
  ACQ_PROMPT_TEST_INPUT='DOWN DOWN DOWN SPACE ENTER' create_time_kit_picker
  assert_equal "$ACQ_EXTRA_KITS" ''
  assert_equal "${#ACQ_SOURCE_KITS[@]}" 0
}

@test "floating sources: real branch movement updates through CLI despite current builtin bundle" {
  _git_source_fixture
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  acq_cli_kits_write sbx movingbox
  acq_provenance_write sbx movingbox
  printf 'movingbox\n' > "$STUBDIR/.sandbox_list"
  local old="$SOURCE_COMMIT"
  _git_source_advance second
  run env ACQ_BACKEND=sbx "$ACQ" kit update movingbox --yes
  assert_success
  assert_output --partial "$old -> $SOURCE_COMMIT"
  assert_output --partial 'warning: unpinned kit source'
  acq_cli_kits_load sbx movingbox
  assert_equal "$ACQ_EXTRA_KITS" "git+https://github.com/acme/kits.git#ref=$SOURCE_COMMIT&dir=tool"
  run env ACQ_BACKEND=sbx "$ACQ" kit update movingbox --yes
  assert_success
  refute_output --partial 'changed:'
}

@test "floating sources: real branch update without yes refuses before apply or record change" {
  _git_source_fixture
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  acq_cli_kits_write sbx movingbox
  acq_provenance_write sbx movingbox
  printf 'movingbox\n' > "$STUBDIR/.sandbox_list"
  local before
  before=$(cat "$(_acq_cli_kits_file sbx movingbox)")
  _git_source_advance second
  run env ACQ_BACKEND=sbx "$ACQ" kit update movingbox
  assert_failure
  assert_output --partial 'changed:'
  assert_output --partial 'without --yes'
  assert_equal "$(cat "$(_acq_cli_kits_file sbx movingbox)")" "$before"
  refute_regex "$(cat "$CALLS")" 'sbx kit add'
}

@test "floating sources: provider snapshot reload and failed update retain original provider" {
  _acq_source_provider_update_check() { return 0; }
  export ACQ_KIT_SOURCES='github.com/acme/kits@~main|.'
  _acq_config_write_field provider_kit github.com/acme/kits/provider
  _acq_source_commit() { printf '%040d\n' 1; }
  _acq_source_freeze_provider
  acq_cli_kits_write msb providerbox
  acq_provenance_write msb providerbox
  local old="$ACQ_PROVIDER_KITS"
  _acq_source_commit() { printf '%040d\n' 2; }
  _acq_source_update_prepare msb providerbox
  acq_backend_apply_kit() { return 1; }
  run _acq_source_update_apply msb providerbox
  assert_failure
  acq_provider_selection_load msb providerbox
  assert_equal "$ACQ_PROVIDER_KITS" "$old"
  _acq_source_update_prepare msb providerbox
  acq_backend_apply_kit() { return 0; }
  _acq_source_update_apply msb providerbox
  export ACQ_KIT_SOURCES=none
  acq_provider_selection_load msb providerbox
  assert_equal "$ACQ_PROVIDER_KITS" 'git+https://github.com/acme/kits.git#ref=0000000000000000000000000000000000000002&dir=provider'
}

@test "floating sources: provider update requires unchanged validated mounted inputs" {
  ACQ_SOURCE_KITS=('provider/github.com/acme/kits/provider|~main|.|0000000000000000000000000000000000000002')
  _ACQ_SOURCE_UPDATES=('git+https://github.com/acme/kits.git#ref=0000000000000000000000000000000000000002&dir=provider')
  mkdir -p "$STUBDIR/current/models" "$STUBDIR/candidate/models"
  printf 'old\n' > "$STUBDIR/current/models/facts"
  printf 'new\n' > "$STUBDIR/candidate/models/facts"
  _acq_provider_input_current_generation() { printf '%s\n' "$STUBDIR/current"; }
  acq_provider_input_prepare() { printf '%s\n' "$STUBDIR/candidate"; }
  acq_provider_input_discard() { :; }
  run _acq_source_provider_update_check msb example
  assert_failure
  assert_output --partial 'recreate the sandbox'
  cp "$STUBDIR/current/models/facts" "$STUBDIR/candidate/models/facts"
  run _acq_source_provider_update_check msb example
  assert_success
  acq_provider_input_prepare() { return 1; }
  run _acq_source_provider_update_check msb example
  assert_failure
}

@test "floating sources: both backend creation records survive resume and explicit update" {
  _git_source_fixture
  _acq_config_write_field extra_kits source/github.com/acme/kits/tool
  mkdir -p "$STUBDIR/project"
  local backend old resume
  old="$SOURCE_COMMIT"
  for backend in sbx msb; do
    run env ACQ_BACKEND="$backend" ACQ_NO_PROMPT=1 "$ACQ" create shell --name sourcebox "$STUBDIR/project"
    assert_success
    run cat "$(_acq_cli_kits_file "$backend" sourcebox)"
    assert_line "source=source/github.com/acme/kits/tool|~feature/team|.|$old"
  done
  printf 'sourcebox\n' > "$STUBDIR/.sandbox_list"
  printf 'sourcebox\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'sourcebox\n' > "$STUBDIR/.msb_running_list"
  _git_source_advance second
  for backend in sbx msb; do
    resume=start
    [ "$backend" != sbx ] || resume=run
    run env ACQ_BACKEND="$backend" ACQ_KIT_SOURCES=none ACQ_NO_PROMPT=1 "$ACQ" "$resume" sourcebox
    assert_success
    run cat "$(_acq_cli_kits_file "$backend" sourcebox)"
    assert_line "source=source/github.com/acme/kits/tool|~feature/team|.|$old"
    run env ACQ_BACKEND="$backend" "$ACQ" kit update sourcebox --yes
    assert_success
    assert_output --partial "$old -> $SOURCE_COMMIT"
    run cat "$(_acq_cli_kits_file "$backend" sourcebox)"
    assert_line "source=source/github.com/acme/kits/tool|~feature/team|.|$SOURCE_COMMIT"
  done
}

@test "floating sources: updates retain recorded selector and directory but require current consent" {
  _git_source_fixture
  _acq_set_extra_kit_selection source/github.com/acme/kits/tool
  acq_cli_kits_write sbx selectorbox
  _git_source_advance second
  local expected="$SOURCE_COMMIT"
  "$ACQ_TEST_REAL_GIT" -C "$SOURCE_FIXTURE" checkout -qb development
  _git_source_advance other
  export ACQ_KIT_SOURCES='github.com/acme/kits@~development|other-kits'
  _acq_source_update_prepare sbx selectorbox 2> "$STUBDIR/selector-warning"
  assert_equal "${ACQ_SOURCE_KITS[0]}" "source/github.com/acme/kits/tool|~feature/team|.|$expected"
  assert_equal "$ACQ_EXTRA_KITS" "git+https://github.com/acme/kits.git#ref=$expected&dir=tool"
  run cat "$STUBDIR/selector-warning"
  assert_output --partial 'feature/team'
  assert_output --partial 'dir=.'
  export ACQ_KIT_SOURCES="github.com/acme/kits@$SOURCE_COMMIT|."
  run _acq_source_update_prepare sbx selectorbox
  assert_failure
  assert_output --partial 'floating consent'
  export ACQ_KIT_SOURCES=none
  run _acq_source_update_prepare sbx selectorbox
  assert_failure
  assert_output --partial 'not trusted'
}

@test "floating sources: snapshot write failure aborts fresh run on both backends before attach" {
  _git_source_fixture
  _acq_config_write_field extra_kits source/github.com/acme/kits/tool
  mkdir -p "$STUBDIR/project"
  local backend file
  # Fail only publication of the kit snapshot; other provisioning writes work.
  mkdir -p "$STUBDIR/fail-publication"
  cat > "$STUBDIR/fail-publication/mv" <<'MV'
#!/usr/bin/env bash
for arg in "$@"; do
  case "$arg" in *.kits) printf 'snapshot publication injected failure\n' >> "$CALLS"; exit 1 ;; esac
done
exec /bin/mv "$@"
MV
  chmod +x "$STUBDIR/fail-publication/mv"
  for backend in sbx msb; do
    : > "$CALLS"
    run env PATH="$STUBDIR/fail-publication:$PATH" ACQ_BACKEND="$backend" ACQ_NO_PROMPT=1 \
      "$ACQ" run shell --name snapshotbox "$STUBDIR/project"
    assert_failure
    assert_output --partial "creation of 'snapshotbox' did not complete"
    assert_output --partial 'snapshot'
    assert_output --partial 'recreate'
    run cat "$CALLS"
    assert_output --partial "$backend create"
    assert_output --partial 'snapshot publication injected failure'
    refute_output --partial 'sbx run'
    refute_output --partial 'msb exec -it'
    refute_output --partial "$backend rm"
    file=$(_acq_cli_kits_file "$backend" snapshotbox)
    refute [ -e "$file" ]
  done
}
