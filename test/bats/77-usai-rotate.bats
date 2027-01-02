#!/usr/bin/env bats
#
# 77-usai-rotate.bats — bats port of scripts/test-acq.d/77-usai-rotate.sh
# (ADR-0012 / ADR-0025)
#
# acq usai-rotate-api-key must dispatch through the resolved backend's
# acq_backend_rotate_key — NOT a hardcoded sbx script. On sbx it preserves the
# placeholder via `sbx secret set-custom`; on msb it issues NO sbx command.
#
# shellcheck shell=bats

setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

load 'helper'

msb_rotation_failure_probe() {
  printf 'box\n' > "$STUBDIR/.msb_sandbox_list"
  run bash -c '
    set -euo pipefail
    ACQ_SOURCE_ONLY=1 . "$1/acq"
    . "$1/acq.backends/msb.sh"
    ACQ_RESOLVED_BACKEND=msb
    unset USAI_API_KEY GITHUB_TOKEN GH_TOKEN ACQ_SECRET_TEST_VALUE
    printf "synthetic-old\n" | acq_secret_store acq.usai
    case "$2" in
      application) export STUB_MSB_MODIFY_FAIL=box; expected=synthetic-new ;;
      storage) _acq_secret_stage_atomic() { return 1; }; expected=synthetic-old ;;
    esac
    rc=0
    printf "synthetic-new\n" | acq_backend_rotate_key || rc=$?
    [ "$(acq_secret_get acq.usai)" = "$expected" ]
    echo "stored value matches expected"
    exit "$rc"
  ' _ "$REPO_ROOT" "$1"
  assert_failure 1
  assert_line 'stored value matches expected'
  assert_line 'acq(msb): USAi key rotation did not complete; see the storage/application diagnostic above.'
  refute_output --partial 'failed to store the new USAi key'
  refute_output --partial 'Key stored. It will be validated'
  refute_output --partial synthetic-old
  refute_output --partial synthetic-new
}

@test "rotate(msb): rejected application preserves the new key and reports incomplete rotation" {
  msb_rotation_failure_probe application
  assert_output --partial 'usai secret stored (acq.usai)'
  assert_output --partial "secret stored, but failed to apply 'usai' to 'box'"
  assert_regex "$(cat "$CALLS")" 'msb modify box --secret USAI_API_KEY@api\.gsa\.usai\.gov'
}

@test "rotate(msb): failed storage preserves the old key and reports incomplete rotation" {
  msb_rotation_failure_probe storage
  assert_output --partial "secret store: file write failed for 'acq.usai'"
  refute_output --partial 'usai secret stored'
  refute_output --partial 'failed to apply'
  refute_regex "$(cat "$CALLS")" 'msb modify'
}

@test "rotate(sbx): dispatches to sbx secret set-custom + validates in a throwaway sandbox" {
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY placeholder-token ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_BACKEND=sbx "$ACQ" usai-rotate-api-key
  local log
  log=$(cat "$CALLS")
  assert_regex "$log" 'sbx secret set-custom --host api\.gsa\.usai\.gov --env USAI_API_KEY'
  assert_regex "$log" 'sbx create --name acq-keycheck-'
}

@test "rotate(sbx): provider facts key env drives placeholder update" {
  load_acq
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov KIT_API_KEY ph-kit ****\n' > "$STUBDIR/sbx_ls"
  export SBX_LS_FIXTURE="$STUBDIR/sbx_ls"
  export USAI_PROVIDER_KEY_ENV=KIT_API_KEY
  export ACQ_PROPAGATING_SECRET=1
  run acq_backend_rotate_key

  local log
  log=$(cat "$CALLS")
  assert_success
  assert_regex "$log" 'sbx secret set-custom --host api\.gsa\.usai\.gov --env KIT_API_KEY --placeholder ph-kit'
}

@test "rotate(msb): stores the key and re-feeds via msb modify" {
  printf 'runningbox\n' > "$STUBDIR/.msb_sandbox_list"
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key
  local log
  log=$(cat "$CALLS")
  refute_regex "$log" 'sbx secret set-custom'
  assert_regex "$log" 'msb modify'
  assert [ -f "$STUBDIR/secrets/acq.usai" ]
}

@test "rotate(msb): also propagates to existing sbx sandboxes" {
  printf 'runningbox\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY ph-existing ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key
  local log
  log=$(cat "$CALLS")
  assert_success
  assert_regex "$log" 'msb modify runningbox --secret USAI_API_KEY@api\.gsa\.usai\.gov'
  assert_regex "$log" 'sbx secret set-custom --host api\.gsa\.usai\.gov --env USAI_API_KEY --placeholder ph-existing'
  assert_output --partial "propagating 'usai' to existing sbx sandbox"
}

@test "rotate(sbx): propagation guard does not replay stale store value to msb" {
  load_acq
  mkdir -p "$STUBDIR/secrets"
  printf 'OLD-STALE-KEY\n' > "$STUBDIR/secrets/acq.usai"
  printf 'runningbox\n' > "$STUBDIR/.msb_sandbox_list"
  # shellcheck disable=SC2034  # read by acq_propagate_usai_rotation
  ACQ_RESOLVED_BACKEND=sbx
  run acq_propagate_usai_rotation
  local log
  log=$(cat "$CALLS")
  assert_success
  assert_output --partial "not propagating sbx USAi rotation to msb"
  refute_regex "$log" 'msb modify runningbox --secret USAI_API_KEY@api\.gsa\.usai\.gov'
}

@test "rotate: both adapters define the acq_backend_rotate_key contract" {
  load_acq
  run command -v acq_backend_rotate_key
  assert_success
  run bash -c '. "'"${REPO_ROOT}"'/acq.backends/msb.sh"; command -v acq_backend_rotate_key'
  assert_success
}

@test "rotate: scripts/rotate-apikey is a thin shim with no direct sbx call" {
  run grep -qE '(^|[^[:alnum:]_])sbx[[:space:]]+secret' "$REPO_ROOT/scripts/rotate-apikey"
  assert_failure
}

@test "rotate(sbx): duplicate global USAi entries are refused, not consolidated" {
  printf 'CUSTOM SECRETS\nSCOPE TARGETS ENV PLACEHOLDER SECRET\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupa ****\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupb ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_BACKEND=sbx "$ACQ" usai-rotate-api-key
  assert_failure
  assert_output --partial 'sbx holds 2 custom secrets for USAI_API_KEY on api.gsa.usai.gov in the global scope'
  assert_output --partial 'sbx secret rm --placeholder sbx-cs-dupa -f'
  assert_output --partial 'sbx secret rm --placeholder sbx-cs-dupb -f'
  assert_output --partial 'a running sandbox may hold one of these placeholders'
  assert_output --partial 'then re-run: acq usai-rotate-api-key'
  refute_output --partial 'consolidating'
  refute_regex "$(cat "$CALLS")" 'sbx secret (rm|set-custom)|sbx create'
}

@test "rotate(sbx): a same-env entry on another host or in a sandbox is not a duplicate" {
  load_acq
  printf 'CUSTOM SECRETS\n(global) usai.alt.example.gov USAI_API_KEY ph-alt ****\nsomebox api.gsa.usai.gov USAI_API_KEY ph-box ****\n(global) api.gsa.usai.gov USAI_API_KEY ph-main ****\n' > "$STUBDIR/sbx_ls"
  export SBX_LS_FIXTURE="$STUBDIR/sbx_ls"
  export ACQ_PROPAGATING_SECRET=1
  run acq_backend_rotate_key
  assert_success
  assert_regex "$(cat "$CALLS")" 'sbx secret set-custom --host api\.gsa\.usai\.gov --env USAI_API_KEY --placeholder ph-main'
  refute_regex "$(cat "$CALLS")" 'sbx secret rm'
}

@test "rotate(msb): propagation to sbx refuses duplicate global USAi entries" {
  printf 'runningbox\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupa ****\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupb ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key
  assert_failure
  assert_output --partial 'sbx secret rm --placeholder sbx-cs-dupa -f'
  assert_output --partial 'sbx secret rm --placeholder sbx-cs-dupb -f'
  refute_regex "$(cat "$CALLS")" 'sbx secret (rm|set-custom)'
}

@test "rotate(msb): an installed but signed-out sbx is named and skipped" {
  printf 'runningbox\n' > "$STUBDIR/.msb_sandbox_list"
  run env STUB_SBX_LS_FAIL=1 ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key
  assert_success
  assert_output --partial 'acq: skipping sbx: its sandboxes could not be listed'
  refute_output --partial "propagating 'usai' to existing sbx"
  assert [ -f "$STUBDIR/secrets/acq.usai" ]
  local log
  log=$(cat "$CALLS")
  assert_regex "$log" 'msb modify runningbox --secret USAI_API_KEY@api\.gsa\.usai\.gov'
  refute_regex "$log" 'sbx secret'
}

@test "rotate(sbx): a signed-out active sbx is refused before anything is stored" {
  run env STUB_SBX_LS_FAIL=1 ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=sbx "$ACQ" usai-rotate-api-key
  assert_failure
  assert_output --partial 'could not list the sbx sandboxes this command would update'
  assert_output --partial 'Nothing was changed'
  assert [ ! -e "$STUBDIR/secrets/acq.usai" ]
  refute_regex "$(cat "$CALLS")" 'sbx secret|msb modify'
}

@test "secret set -g(msb): a signed-out sbx does not block the msb update" {
  printf 'runningbox\n' > "$STUBDIR/.msb_sandbox_list"
  run env STUB_SBX_LS_FAIL=1 ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" secret set -g usai
  assert_success
  assert_output --partial 'acq: skipping sbx'
  assert_regex "$(cat "$CALLS")" 'msb modify runningbox --secret USAI_API_KEY'
}
