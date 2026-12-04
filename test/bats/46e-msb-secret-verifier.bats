#!/usr/bin/env bats
load helper
setup() {
  acq_setup_stubs
  # shellcheck source=scripts/verify-msb-secret-update
  source "$REPO_ROOT/scripts/verify-msb-secret-update"
  ROOT="$STUBDIR/probe"; mkdir -p "$ROOT/out"
  SB=probebox; MSBHOME="$ROOT/msb"
  SCOPED_FILE="$ROOT/scoped"; GLOBAL_FILE="$ROOT/global"
  SCOPED_META="$ROOT/scoped-meta"; GLOBAL_META="$ROOT/global-meta"
  BINDING_AUDIT="$ROOT/audit"
  printf 'scoped-fixture' > "$SCOPED_FILE"
  printf 'global-fixture' > "$GLOBAL_FILE"
  printf 'modify\n' > "$BINDING_AUDIT"
  printf 'requires a named sandbox\n' > "$ROOT/out/last"
  V4=rejected-fixture; RC=1
  guest_bound() { printf 'bound\n'; }
  printf 'probebox\n' > "$STUBDIR/.msb_sandbox_list"
  SCOPED_BEFORE=$(file_state "$SCOPED_FILE")
  BINDING_BEFORE=$(file_state "$BINDING_AUDIT")
  STORAGE_BEFORE=$(storage_state)
  # Inputs consumed by the sourced live assertion functions.
  export MSBHOME GLOBAL_META SCOPED_BEFORE BINDING_BEFORE STORAGE_BEFORE RC VALIDATOR_PY
}
teardown() { acq_teardown_stubs; }

@test "MSB verifier assertions accept unchanged scoped value and rejected restart state" {
  run preserved_scoped_value
  assert_success
  assert_output ''
  run rejected_restart_unchanged
  assert_success
  assert_output ''
}

@test "MSB verifier negative control rejects scoped value replaced by global value" {
  cp "$GLOBAL_FILE" "$SCOPED_FILE"
  run preserved_scoped_value
  assert_failure
  assert_output ''
}

@test "MSB verifier negative control rejects MSB rebind with scoped store intact" {
  printf 'modify\n' >> "$BINDING_AUDIT"
  run preserved_scoped_value
  assert_failure
  assert_output ''
}

@test "MSB verifier negative control rejects storage write despite refusal and surviving sandbox" {
  printf '%s' "$V4" > "$GLOBAL_FILE"
  run rejected_restart_unchanged
  assert_failure
  assert_output ''
}

@test "MSB verifier detects writes to absent global entry, scoped metadata, and binding audit" {
  rm "$GLOBAL_FILE"
  STORAGE_BEFORE=$(storage_state)
  printf '%s' "$V4" > "$GLOBAL_FILE"
  run rejected_restart_unchanged
  assert_failure
  rm "$GLOBAL_FILE"
  printf 'new-metadata\n' > "$SCOPED_META"
  run rejected_restart_unchanged
  assert_failure
  rm "$SCOPED_META"
  printf 'modify\n' >> "$BINDING_AUDIT"
  run rejected_restart_unchanged
  assert_failure
}

@test "MSB verifier rejects leaked attempted value, successful restart, missing VM, and missing scoped entry" {
  printf '%s\n' "$V4" >> "$ROOT/out/last"
  run rejected_restart_unchanged
  assert_failure
  printf 'requires a named sandbox\n' > "$ROOT/out/last"
  RC=0
  run rejected_restart_unchanged
  assert_failure
  RC=1
  : > "$STUBDIR/.msb_sandbox_list"
  run rejected_restart_unchanged
  assert_failure
  rm "$SCOPED_FILE"
  run preserved_scoped_value
  assert_failure
}

@test "MSB verifier binding audit wrapper observes real stub modify without logging values" {
  make_binding_audit_wrapper
  # Exercise the actual Bash adapter lookup, not a direct wrapper invocation.
  VALIDATOR_PY=""
  run run_acq secret set "$SB" custom --host probe.invalid --env PROBE_KEY <<<'scoped-fixture'
  assert_success
  assert_equal "$(cat "$BINDING_AUDIT")" modify
  refute_output --partial "$V4"
}
