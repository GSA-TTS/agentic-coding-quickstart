#!/usr/bin/env bats
load helper
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

provider_eligibility_probe() {
  run bash -c '
    set -euo pipefail
    ACQ_SOURCE_ONLY=1 . "$1/acq"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    ACQ_RESOLVED_BACKEND=msb
    record=$(_acq_provenance_file msb box); mkdir -p "${record%/*}"
    write_selection() {
      case "$1" in
        invalid) printf "schema=1\nprovider_selection=private-invalid-selection\n" > "$record" ;;
        unreadable) mkdir "$record" ;;
        default) printf "schema=1\nprovider_selection=default\n" > "$record" ;;
        excluded) printf "schema=1\nprovider_selection=explicit\nprovider_kits=\n" > "$record" ;;
      esac
    }
    printf "box\n" > "$STUBDIR/.msb_sandbox_list"
    unset USAI_API_KEY GITHUB_TOKEN GH_TOKEN
    _acq_msb_secret_restore_startup() { return 0; }
    key=acq.usai; [ "$2" != restart ] || key=acq.box.usai
    printf "synthetic-old\n" | acq_secret_store "$key"
    if [ "$2" = global-application ]; then
      write_selection default
      acq_secret_set_interactive() {
        printf "synthetic-new\n" | acq_secret_store acq.usai
        # Change the saved selection after the real global snapshot, before apply.
        if [ "$kind" = unreadable ]; then
          mv "$record" "$record.previous"
        fi
        write_selection "$kind"
      }
    else
      write_selection "$3"
    fi
    kind=$3; rc=0
    case "$2" in
      restart) printf "synthetic-new\n" | acq_backend_secret_set box usai --restart || rc=$? ;;
      global|global-application) printf "synthetic-new\n" | acq_backend_secret_set -g usai || rc=$? ;;
      propagate) acq_backend_secret_propagate usai || rc=$? ;;
    esac
    stored=$(acq_secret_get "$key")
    if [ "$stored" = synthetic-old ]; then echo "stored state retained"; fi
    if [ "$stored" = synthetic-new ]; then echo "stored state updated"; fi
    count=$(grep -c "^msb modify " "$CALLS" || true)
    printf "modify count %s\n" "$count"
    exit "$rc"
  ' _ "$REPO_ROOT" "$1" "$2"
  refute_output --partial synthetic-old
  refute_output --partial synthetic-new
  refute_output --partial private-invalid-selection
}

assert_provider_selection_error() {
  assert_failure 1
  assert_output --partial "cannot evaluate provider selection for service 'usai' on sandbox 'box'"
  assert_line 'modify count 0'
  refute_output --partial 'Applied to'
}

@test "MSB restart fails on invalid provider selection and retains the newly stored value" {
  provider_eligibility_probe restart invalid
  assert_provider_selection_error
  assert_line 'stored state updated'
  assert_output --partial 'secret stored, but provider selection could not be evaluated'
}

@test "MSB restart fails on unreadable provider selection and retains the newly stored value" {
  provider_eligibility_probe restart unreadable
  assert_provider_selection_error
  assert_line 'stored state updated'
  assert_output --partial 'secret stored, but provider selection could not be evaluated'
}

@test "MSB global snapshot fails on invalid provider selection before storing a new value" {
  provider_eligibility_probe global invalid
  assert_provider_selection_error
  assert_line 'stored state retained'
  assert_output --partial 'no credential was stored'
}

@test "MSB global snapshot fails on unreadable provider selection before storing a new value" {
  provider_eligibility_probe global unreadable
  assert_provider_selection_error
  assert_line 'stored state retained'
  assert_output --partial 'no credential was stored'
}

@test "MSB global application fails on invalid provider selection after storage" {
  provider_eligibility_probe global-application invalid
  assert_provider_selection_error
  assert_line 'stored state updated'
  assert_output --partial 'secret stored, but provider selection could not be evaluated'
}

@test "MSB global application fails on unreadable provider selection after storage" {
  provider_eligibility_probe global-application unreadable
  assert_provider_selection_error
  assert_line 'stored state updated'
  assert_output --partial 'secret stored, but provider selection could not be evaluated'
}

@test "MSB propagation fails on invalid provider selection and retains the stored value" {
  provider_eligibility_probe propagate invalid
  assert_provider_selection_error
  assert_line 'stored state retained'
  assert_output --partial 'cannot propagate; stored credentials are unchanged'
}

@test "MSB propagation fails on unreadable provider selection and retains the stored value" {
  provider_eligibility_probe propagate unreadable
  assert_provider_selection_error
  assert_line 'stored state retained'
  assert_output --partial 'cannot propagate; stored credentials are unchanged'
}

@test "MSB restart default provider selection makes exactly one modify call" {
  provider_eligibility_probe restart default
  assert_success; assert_line 'modify count 1'; assert_line 'stored state updated'
}

@test "MSB restart explicit-empty provider selection intentionally skips modification" {
  provider_eligibility_probe restart excluded
  assert_success; assert_line 'modify count 0'; assert_line 'stored state updated'
}

@test "MSB global default provider selection makes exactly one modify call" {
  provider_eligibility_probe global default
  assert_success; assert_line 'modify count 1'; assert_line 'stored state updated'
}

@test "MSB global explicit-empty provider selection intentionally skips modification" {
  provider_eligibility_probe global excluded
  assert_success; assert_line 'modify count 0'; assert_line 'stored state updated'
}

@test "MSB propagation default provider selection makes exactly one modify call" {
  provider_eligibility_probe propagate default
  assert_success; assert_line 'modify count 1'; assert_line 'stored state retained'
}

@test "MSB propagation explicit-empty provider selection intentionally skips modification" {
  provider_eligibility_probe propagate excluded
  assert_success; assert_line 'modify count 0'; assert_line 'stored state retained'
}

@test "MSB provider eligibility distinguishes a failed record read and sanitizes target context" {
  run bash -c '
    set -euo pipefail
    ACQ_SOURCE_ONLY=1 . "$1/acq"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    record=$(_acq_provenance_file msb box); mkdir -p "${record%/*}"
    printf "provider_selection=default\n" > "$record"
    cat() { command cat "$@"; return 7; }
    rc=0; _acq_msb_refeed_eligible usai box box || rc=$?
    [ "$rc" = 2 ]
    _acq_msb_provider_selection_error "$(printf "bad\nservice")" "$(printf "bad\ntarget")"
  ' _ "$REPO_ROOT"
  assert_success
  assert_output --partial "service 'usai' on sandbox 'box'"
  assert_output --partial "service 'bad_service' on sandbox 'bad_target'"
  refute_output --partial provider_selection=default
}
