#!/usr/bin/env bats
# Read-only inspection of bundled skill files, never installation instructions.
# shellcheck shell=bats
load 'helper'
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "kit skills: pinned fragment parameters work in either order with nested directories" {
  _skill_fixture
  local pin=1111111111111111111111111111111111111111 ref
  printf 'skillsbox\n' > "$STUBDIR/.sandbox_list"
  # shellcheck disable=SC2034 # consumed by sandbox skill inspection
  ACQ_RESOLVED_BACKEND=sbx
  kit_translate_fetch() { printf '%s\n' "$STUBDIR/team/engineering-skills"; }
  for ref in "git+https://github.com/acme/kits.git#dir=tools/engineering-skills&ref=$pin" \
      "git+https://github.com/acme/kits.git#ref=$pin&dir=tools/engineering-skills"; do
    ACQ_CLI_KITS=("$ref")
    acq_cli_kits_write sbx skillsbox
    run acq_kit_skills show engineering-skills/grill-me --sandbox skillsbox
    assert_success
    assert_output --partial "Source/ref: $ref"
    assert_output --partial 'description: Ask probing questions'
  done
  # shellcheck disable=SC2034 # consumed by acq_cli_kits_write
  ACQ_CLI_KITS=('git+https://github.com/acme/kits.git#dir=tools/engineering-skills&ref=main')
  acq_cli_kits_write sbx skillsbox
  run acq_kit_skills list skillsbox
  assert_failure
  assert_output --partial 'not pinned'
}

_skill_fixture() {
  mkdir -p "$STUBDIR/team/engineering-skills/files/skills/grill-me"
  cat > "$STUBDIR/team/engineering-skills/spec.yaml" <<'SPEC'
schemaVersion: "hybrid/v1"
kind: mixin
name: engineering-skills
files:
  - path: /home/agent/.agents/skills/grill-me/SKILL.md
    source: files/skills/grill-me/SKILL.md
SPEC
  printf '%s\n' '---' 'name: grill-me' 'description: Ask probing questions' '---' \
    'Review the proposal.' > "$STUBDIR/team/engineering-skills/files/skills/grill-me/SKILL.md"
  printf 'supporting resource\n' > "$STUBDIR/team/engineering-skills/files/skills/grill-me/example.md"
  _acq_source_registry_save none
  acq_kit_source_set "$STUBDIR/team"
}

@test "kit skills: list and show bundled metadata resources and declared destination" {
  _skill_fixture
  run "$ACQ" kit skills list
  assert_success
  assert_output --partial 'local/team/engineering-skills/grill-me'
  local inventory="$output"
  run "$ACQ" kit skills ls
  assert_success
  assert_output "$inventory"
  run "$ACQ" kit skills show engineering-skills/grill-me
  assert_success
  assert_output --partial 'description: Ask probing questions'
  assert_output --partial '/home/agent/.agents/skills/grill-me/SKILL.md'
  assert_output --partial 'example.md'
  assert_output --partial 'Harness discovery: unknown'
  assert_output --partial 'Source SHA-256'
  run "$ACQ" kit skills show engineering-skills/grill-me --hashes
  assert_success
  local digest
  digest=$(_acq_skills_sha256 "$STUBDIR/team/engineering-skills/files/skills/grill-me/SKILL.md")
  assert_output --partial "$digest  files/skills/grill-me/SKILL.md"
  mkdir -p "$STUBDIR/team/loose/grill-me"
  printf 'Plain instructions without metadata.\n' > "$STUBDIR/team/loose/grill-me/SKILL.md"
  run "$ACQ" kit skills show loose/grill-me
  assert_success
  assert_output --partial 'inferred from files; no kit manifest'
  assert_output --partial 'Plain instructions without metadata.'
  refute_regex "$(cat "$CALLS")" '(sbx|msb) (create|exec|run)'
  run "$ACQ" kit skills show engineering-skills/missing
  assert_failure
}

@test "kit skills: sandbox reads recorded refs and duplicate short identities are refused" {
  _skill_fixture
  _acq_set_extra_kit_selection local/team/engineering-skills
  acq_cli_kits_write sbx skillsbox
  printf 'skillsbox\n' > "$STUBDIR/.sandbox_list"
  acq_kit_source_rm "$STUBDIR/team"
  run env ACQ_BACKEND=sbx "$ACQ" kit skills show engineering-skills/grill-me --sandbox skillsbox
  assert_success
  assert_output --partial 'Sandbox: skillsbox'
  assert_output --partial 'file presence unverified'
  refute_regex "$(cat "$CALLS")" 'sbx (run|exec|create)'
  acq_kit_source_set "$STUBDIR/team"
  mkdir -p "$STUBDIR/personal"
  cp -R "$STUBDIR/team/engineering-skills" "$STUBDIR/personal/"
  acq_kit_source_set "$STUBDIR/personal"
  run "$ACQ" kit skills show engineering-skills/grill-me
  assert_failure
  assert_output --partial 'matched 2 entries'
  run "$ACQ" kit skills show local/team/engineering-skills/grill-me
  assert_success
  _acq_set_extra_kit_selection 'local/team/engineering-skills local/personal/engineering-skills'
  acq_cli_kits_write sbx skillsbox
  run env ACQ_BACKEND=sbx "$ACQ" kit skills list skillsbox
  assert_success
  local ids id
  ids=$(printf '%s\n' "$output" | sed -n 's/^  \(local-path\/.*\)$/\1/p')
  assert_equal "$(printf '%s\n' "$ids" | sort -u | wc -l | tr -d ' ')" 2
  while IFS= read -r id; do
    run env ACQ_BACKEND=sbx "$ACQ" kit skills show "$id" --sandbox skillsbox
    assert_success
    assert_output --partial 'Sandbox: skillsbox'
  done <<EOF
$ids
EOF
}

@test "kit skills: failed and partial scans fail instead of reporting an empty inventory" {
  _skill_fixture
  ACQ_SKILL_ROWS=()
  run _acq_skills_collect_root missing "$STUBDIR/missing" "$STUBDIR/missing"
  assert_failure
  assert_output --partial 'scan incomplete'
  local root="$STUBDIR/team/engineering-skills"
  # Model an I/O error after find has already emitted a valid result.
  find() { printf '%s\0' "$root/files/skills/grill-me/SKILL.md"; return 1; }
  if _acq_skills_collect_root example "$root" "$root"; then
    fail 'partial scan unexpectedly succeeded'
  fi
  assert_equal "${#ACQ_SKILL_ROWS[@]}" 0
  run _acq_skills_hashes "$root" files/skills/grill-me/SKILL.md
  assert_failure
  assert_output --partial 'scan incomplete'
}
