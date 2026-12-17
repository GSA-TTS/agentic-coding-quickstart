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

# --- a rotated key does not reach a connection a process already holds ---
# msb swaps the value in for NEW connections only; an agent that is already open
# keeps its pooled connection (and the old key) until the sandbox restarts. The
# restart is the full `acq restart` so a kit daemon is never left dead.

msb_rotate_two_running() {
  printf 'boxa\nboxb\nidle\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'boxa\nboxb\n' > "$STUBDIR/.msb_running_list"
}

@test "rotate(msb): without a terminal nothing restarts and the restart commands are printed" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" usai-rotate-api-key
  assert_success
  assert_output --partial 'live for new connections in: boxa boxb'
  assert_output --partial 'keep the previous key'
  assert_output --partial 'acq restart boxa'
  assert_output --partial 'acq restart boxb'
  refute_output --partial 'validated against the running sandbox'
  refute_regex "$(cat "$CALLS")" 'msb (stop|start) '
}

@test "rotate(msb): the restart commands name only running sandboxes the rotation re-fed" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" usai-rotate-api-key
  assert_success
  refute_output --partial 'acq restart idle'
}

@test "rotate(msb): answering yes runs a full restart (stop, start, kit heal) of each running re-fed sandbox" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=y "$ACQ" usai-rotate-api-key
  assert_success
  assert_output --partial "restarted 'boxa' and re-applied kit startup."
  assert_output --partial "restarted 'boxb' and re-applied kit startup."
  # The heal's own progress line: `acq restart` printing "re-applied" alone is not proof it ran.
  assert_output --partial 'Refreshing configuration kits'
  local log
  log=$(cat "$CALLS")
  # In order, per sandbox: modify (the re-feed) < stop < start < the heal's exec of that sandbox.
  local a_stop a_start a_exec b_stop b_start
  a_stop=$(grep -n '^msb stop boxa$' <<<"$log" | head -1 | cut -d: -f1)
  a_start=$(grep -n '^msb start boxa$' <<<"$log" | head -1 | cut -d: -f1)
  a_exec=$(grep -n '^msb exec boxa ' <<<"$log" | tail -1 | cut -d: -f1)
  b_stop=$(grep -n '^msb stop boxb$' <<<"$log" | head -1 | cut -d: -f1)
  b_start=$(grep -n '^msb start boxb$' <<<"$log" | head -1 | cut -d: -f1)
  [ -n "$a_stop" ] && [ -n "$a_start" ] && [ -n "$a_exec" ] && [ -n "$b_stop" ] && [ -n "$b_start" ]
  [ "$a_stop" -lt "$a_start" ] && [ "$a_start" -lt "$a_exec" ] && [ "$b_stop" -lt "$b_start" ]
  assert_regex "$log" 'msb modify boxa --secret USAI_API_KEY@api\.gsa\.usai\.gov'
  refute_regex "$log" 'msb (stop|start) idle'
}

@test "rotate(msb): a bare ENTER at the prompt restarts (default yes)" {
  msb_rotate_two_running
  # A script of one non-y/n token takes the default, as a bare ENTER does.
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=enter "$ACQ" usai-rotate-api-key
  assert_success
  assert_regex "$(cat "$CALLS")" 'msb stop boxa'
  assert_regex "$(cat "$CALLS")" 'msb start boxb'
}

@test "rotate(msb): answering no leaves sandboxes running and prints the commands" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=n "$ACQ" usai-rotate-api-key
  assert_success
  assert_output --partial 'acq restart boxa'
  refute_regex "$(cat "$CALLS")" 'msb (stop|start) '
}

@test "rotate(msb): --restart restarts without asking, even with prompts off" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" usai-rotate-api-key --restart
  assert_success
  refute_output --partial 'now?'
  assert_regex "$(cat "$CALLS")" 'msb stop boxa'
  assert_regex "$(cat "$CALLS")" 'msb start boxb'
}

@test "rotate(msb): a failed restart exits non-zero but the key stays stored and rotation still propagates" {
  msb_rotate_two_running
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY ph-existing ****\n' > "$STUBDIR/sbx_ls"
  run env STUB_MSB_START_FAIL=boxa SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key --restart
  assert_failure
  assert_output --partial "could not restart 'boxa'"
  assert_regex "$(cat "$CALLS")" 'sbx secret set-custom --host api\.gsa\.usai\.gov --env USAI_API_KEY --placeholder ph-existing'
  assert [ -f "$STUBDIR/secrets/acq.usai" ]
}

@test "rotate(msb): nothing is offered when no running sandbox was re-fed" {
  printf 'idle\n' > "$STUBDIR/.msb_sandbox_list"
  : > "$STUBDIR/.msb_running_list"
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=y "$ACQ" usai-rotate-api-key
  assert_success
  refute_output --partial 'live for new connections'
  refute_output --partial 'now?'
}

@test "rotate(msb): the rotation never prints or passes the key while restarting" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="synthetic-restart-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=y "$ACQ" usai-rotate-api-key
  assert_success
  refute_output --partial 'synthetic-restart-key'
  refute_regex "$(cat "$CALLS")" 'synthetic-restart-key'
}

@test "rotate(sbx): --restart is refused, since sbx has no restart verb" {
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY placeholder-token ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_BACKEND=sbx "$ACQ" usai-rotate-api-key --restart
  assert_failure 2
  assert_output --partial 'only available on the msb backend'
  refute_regex "$(cat "$CALLS")" 'sbx secret set-custom'
}

@test "rotate(msb): an unknown option is refused before anything is stored" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key --bogus
  assert_failure 2
  assert_output --partial "unsupported option '--bogus'"
  refute_regex "$(cat "$CALLS")" 'msb modify'
  assert [ ! -f "$STUBDIR/secrets/acq.usai" ]
}

@test "secret set(msb): the applied notice says an open connection keeps the previous value" {
  printf 'boxa\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'boxa\n' > "$STUBDIR/.msb_running_list"
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" secret set -g usai
  assert_success
  assert_output --partial 'Applied to 1 sandbox(es); no recreate needed.'
  assert_output --partial 'keep the previous value until'
  assert_output --partial "acq restart NAME"
}

@test "rotate(msb): a partial re-feed still names the sandboxes that took the key, without prompting or restarting" {
  msb_rotate_two_running
  run env STUB_MSB_MODIFY_FAIL=boxb ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=y "$ACQ" usai-rotate-api-key
  assert_failure
  assert_output --partial 'live for new connections in: boxa'
  assert_output --partial 'acq restart boxa'
  refute_output --partial 'now?'
  refute_regex "$(cat "$CALLS")" 'msb (stop|start) '
  assert [ -f "$STUBDIR/secrets/acq.usai" ]
}

@test "rotate(msb): a failed propagation to sbx names the re-fed sandboxes but never restarts or prompts them" {
  msb_rotate_two_running
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupa ****\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupb ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key --restart
  assert_failure
  assert_output --partial 'live for new connections in: boxa boxb'
  assert_output --partial 'acq restart boxa'
  assert_output --partial 'acq restart boxb'
  refute_output --partial 'now?'
  refute_output --partial 'restarting '
  refute_regex "$(cat "$CALLS")" 'msb (stop|start) '
  assert [ -f "$STUBDIR/secrets/acq.usai" ]
}

@test "rotate(msb): a failed propagation to sbx never prompts for a restart at a terminal" {
  msb_rotate_two_running
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupa ****\n(global) api.gsa.usai.gov USAI_API_KEY sbx-cs-dupb ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=y "$ACQ" usai-rotate-api-key
  assert_failure
  assert_output --partial 'acq restart boxa'
  refute_output --partial 'now?'
  refute_regex "$(cat "$CALLS")" 'msb (stop|start) '
}

@test "rotate(msb): the restart happens only after the key has been propagated to sbx" {
  msb_rotate_two_running
  printf 'legacy-sbx\n' > "$STUBDIR/.sandbox_list"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY ph-existing ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key --restart
  assert_success
  local log sbx_line stop_line
  log=$(cat "$CALLS")
  sbx_line=$(grep -n '^sbx secret set-custom' <<<"$log" | head -1 | cut -d: -f1)
  stop_line=$(grep -n '^msb stop boxa$' <<<"$log" | head -1 | cut -d: -f1)
  [ -n "$sbx_line" ] && [ -n "$stop_line" ]
  [ "$sbx_line" -lt "$stop_line" ]
}

@test "rotate(msb): a re-fed sandbox that has stopped since is not offered a restart" {
  printf 'boxa\nboxb\n' > "$STUBDIR/.msb_sandbox_list"
  printf 'boxa\n' > "$STUBDIR/.msb_running_list"
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_NO_PROMPT=1 "$ACQ" usai-rotate-api-key
  assert_success
  assert_output --partial 'acq restart boxa'
  refute_output --partial 'acq restart boxb'
}

@test "rotate(msb): if msb cannot list running sandboxes the re-fed ones are still named" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_NO_PROMPT=1 STUB_MSB_LIST_FAIL_RUNNING=1 "$ACQ" usai-rotate-api-key
  assert_success
  assert_output --partial 'could not list which sandboxes are running'
  assert_output --partial 'acq restart boxa'
}

@test "rotate(msb): the printed restart command quotes any name that is not plainly safe" {
  run bash -c '
    ACQ_SOURCE_ONLY=1 . "$1/acq"
    . "$1/acq.backends/msb.sh"
    for n in plain box-1 "a b" "x;y" "\$(id)" -dash; do
      printf "%s => %s\n" "$n" "$(_acq_msb_restart_cmd_name "$n")"
    done
  ' _ "$REPO_ROOT"
  assert_success
  assert_line 'plain => plain'
  assert_line 'box-1 => box-1'
  assert_line "a b => 'a b'"
  assert_line "x;y => 'x;y'"
  assert_line "\$(id) => '\$(id)'"
  assert_line "-dash => '-dash'"
}

@test "rotate(msb): an option-shaped sandbox name is never passed to the restart as an argument" {
  printf -- '-dash\n' > "$STUBDIR/.msb_sandbox_list"
  printf -- '-dash\n' > "$STUBDIR/.msb_running_list"
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb ACQ_PROMPT_TEST_INPUT=y "$ACQ" usai-rotate-api-key
  assert_failure
  assert_output --partial "not restarting '-dash' automatically"
  refute_regex "$(cat "$CALLS")" 'msb (stop|start) '
}

@test "rotate: an unknown option is a usage error (exit 2) on either backend" {
  msb_rotate_two_running
  run env ACQ_SECRET_TEST_VALUE="new-usai-key" ACQ_BACKEND=msb "$ACQ" usai-rotate-api-key --bogus
  assert_failure 2
  assert_output --partial "unsupported option '--bogus'"
  printf 'CUSTOM SECRETS\n(global) api.gsa.usai.gov USAI_API_KEY placeholder-token ****\n' > "$STUBDIR/sbx_ls"
  run env SBX_LS_FIXTURE="$STUBDIR/sbx_ls" ACQ_BACKEND=sbx "$ACQ" usai-rotate-api-key --bogus
  assert_failure 2
  refute_regex "$(cat "$CALLS")" 'sbx secret set-custom'
}
