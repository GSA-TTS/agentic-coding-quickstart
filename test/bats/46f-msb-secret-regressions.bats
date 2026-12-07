#!/usr/bin/env bats
load helper
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "MSB global rotation keeps an unchanged scoped endpoint binding" {
  mkdir -p "$STUBDIR/secrets/meta"
  printf 'global.invalid\tTEST_KEY\n' > "$STUBDIR/secrets/meta/acq.custom"
  printf 'scoped.invalid\tTEST_KEY\n' > "$STUBDIR/secrets/meta/acq.box.custom"
  printf 'box\n' > "$STUBDIR/.msb_sandbox_list"
  mv "$STUBDIR/msb" "$STUBDIR/msb-original"
  cat > "$STUBDIR/msb" <<'STUB'
#!/usr/bin/env bash
if [ "$1" = modify ]; then
  case " $* " in
    *' --secret-rm '*) touch "$STUBDIR/binding-removed" ;;
    *' --secret '*) [ ! -f "$STUBDIR/binding-removed" ] || exit 1 ;;
  esac
fi
exec "$STUBDIR/msb-original" "$@"
STUB
  chmod 755 "$STUBDIR/msb"
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set -g custom' _ "$ACQ"
  assert_success
  assert [ ! -e "$STUBDIR/binding-removed" ]
  assert_regex "$(cat "$CALLS")" 'msb modify box --secret TEST_KEY@scoped.invalid'
  refute_output --partial synthetic-key
}

@test "MSB troubleshooting has one numbered entry and no duplicate guidance" {
  run python3 -c '
import re,sys
text=open(sys.argv[1]).read()
for title in ("Read-only host-config probe misclassifies a denied write", "Rootless nested Podman lacks cgroup delegation", "Provider-input validator dependencies are missing"):
    assert len(re.findall(r"^## (?:[0-9]+\. )?"+re.escape(title)+r"$",text,re.M)) == 1, title
assert re.search(r"^## 101\. MSB still fails authentication after saving a new USAi key$",text,re.M)
' "$REPO_ROOT/docs/KNOWN_FAILURE_MODES.md"
  assert_success
}

@test "MSB create and start identify an invalid unrelated endpoint service" {
  run bash -c '
    export ACQ_SECRET_STORE_DIR="$2"
    . "$1/acq.backends/common.sh"; . "$1/acq.backends/secret-store.sh"; . "$1/acq.backends/msb.sh"
    mkdir -p "$ACQ_SECRET_META_DIR"
    printf "api.invalid\tmy_key\n" > "$ACQ_SECRET_META_DIR/acq.unrelated"
    flags=(); names=()
    _acq_msb_bind_secrets_into flags names box
  ' _ "$REPO_ROOT" "$STUBDIR/secrets"
  assert_failure
  assert_output --partial "service 'unrelated'"
  assert_output --partial '--host/--env'
  refute_output --partial my_key
}

@test "MSB metadata write rejects lowercase and reserved env accepted nowhere at apply" {
  local name
  for name in my_key PATH BASH_ENV ACQ_STATE_DIR; do
    run bash -c '
      export ACQ_SECRET_STORE_DIR="$2"
      . "$1/acq.backends/common.sh"; . "$1/acq.backends/secret-store.sh"; . "$1/acq.backends/msb.sh"
      acq_secret_meta_store custom "" api.invalid "$3"
    ' _ "$REPO_ROOT" "$STUBDIR/secrets" "$name"
    assert_failure
    assert [ ! -e "$STUBDIR/secrets/meta/acq.custom" ]
  done
}

@test "MSB create and start binder rejects wildcard and malformed hosts before reading values" {
  local host
  for host in '*' '*.example.com' '*.com' 'a..b' 'a_b'; do
    run bash -c '
      . "$1/acq.backends/common.sh"; . "$1/acq.backends/msb.sh"
      acq_secret_resolve() { echo VALUE_READ >&2; printf fixture; }
      flags=(); names=()
      _acq_msb_bind_one flags names custom box CUSTOM_KEY "$2"
    ' _ "$REPO_ROOT" "$host"
    assert_failure
    refute_output --partial VALUE_READ
  done
}

@test "MSB create and start binder preserves host port accepted by main" {
  run bash -c '
    . "$1/acq.backends/common.sh"; . "$1/acq.backends/msb.sh"
    acq_secret_resolve() { printf fixture; }
    flags=(); names=()
    _acq_msb_bind_one flags names custom box CUSTOM_KEY api.invalid:443
    printf "%s\n" "${flags[@]}"
  ' _ "$REPO_ROOT"
  assert_success
  assert_output --partial CUSTOM_KEY@api.invalid:443
}

@test "MSB removal deletes a credential with corrupt metadata and warns" {
  mkdir -p "$STUBDIR/secrets/meta"
  printf 'synthetic-key' > "$STUBDIR/secrets/acq.custom"
  printf 'private-malformed-record\n' > "$STUBDIR/secrets/meta/acq.custom"
  run bash -c 'ACQ_BACKEND=msb "$1" secret rm -g custom' _ "$ACQ"
  assert_success
  assert [ ! -e "$STUBDIR/secrets/acq.custom" ]
  assert_output --partial 'live binding could not be identified'
  assert_output --partial '--secret-rm'
  refute_output --partial private-malformed-record
}

@test "MSB listing corrupt metadata reports unresolved binding without silent abort" {
  mkdir -p "$STUBDIR/secrets/meta"
  printf 'synthetic-key' > "$STUBDIR/secrets/acq.custom"
  printf 'private-malformed-record\n' > "$STUBDIR/secrets/meta/acq.custom"
  run bash -c 'ACQ_BACKEND=msb "$1" secret ls' _ "$ACQ"
  assert_success
  assert_output --partial '(unresolved)'
  assert_output --partial 'custom'
  refute_output --partial private-malformed-record
}

@test "MSB keeping a scoped value with corrupt metadata warns without unbinding" {
  run bash -c '
    set -euo pipefail
    . "$1/acq.backends/msb.sh"
    _acq_msb_service_binding() { return 1; }
    _acq_msb_cli() { echo MODIFIED; }
    _acq_msb_secret_keep_own custom box GLOBAL_KEY
  ' _ "$REPO_ROOT"
  assert_success
  assert_output --partial 'live binding could not be identified'
  refute_output --partial MODIFIED
}

@test "MSB scoped set before create stores successfully" {
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set newbox github' _ "$ACQ"
  assert_success
  assert [ -s "$STUBDIR/secrets/acq.newbox.github" ]
  assert_output --partial 'secret stored only'
  refute_regex "$(cat "$CALLS")" 'msb modify'
}

@test "MSB scoped set inspection failure is not confirmed absence" {
  run bash -c '
    . "$1/acq.backends/common.sh"; . "$1/acq.backends/msb.sh"
    _acq_msb_cli() { return 7; }
    _acq_msb_secret_refeed github newbox GITHUB_TOKEN github.com
  ' _ "$REPO_ROOT"
  assert_failure
  assert_output --partial 'cannot inspect'
}

@test "MSB metadata port mapping persists for create and start" {
  run bash -c '
    export ACQ_SECRET_STORE_DIR="$2"
    . "$1/acq.backends/common.sh"; . "$1/acq.backends/secret-store.sh"; . "$1/acq.backends/msb.sh"
    acq_secret_meta_store custom "" api.invalid:443 CUSTOM_KEY
    _acq_msb_service_binding custom box
  ' _ "$REPO_ROOT" "$STUBDIR/secrets"
  assert_success
  assert_output --partial api.invalid:443
}

@test "MSB binding diagnostics sanitize service names and never print metadata" {
  run bash -c '
    . "$1/acq.backends/msb.sh"
    service=$(printf "bad\nname")
    _acq_msb_binding_error "$service"
    _acq_msb_unresolved_binding_warning "$service" box
  ' _ "$REPO_ROOT"
  assert_success
  assert_output --partial bad_name
}

@test "MSB create and start name failed GitHub and provider resolution" {
  local service
  for service in github custom-provider; do
    run bash -c '
      . "$1/acq.backends/common.sh"; . "$1/acq.backends/msb.sh"
      acq_secret_resolve() { return 1; }
      _acq_msb_service_binding() {
        if [ "$1" = "$failed_service" ]; then return 1; fi
        printf "GITHUB_TOKEN\tgithub.com\n"
      }
      acq_provider_binding_host_env() { return 1; }
      acq_provider_delivery_ids() { echo custom-provider; }
      failed_service=$2; flags=(); names=()
      _acq_msb_bind_secrets_into flags names box
    ' _ "$REPO_ROOT" "$service"
    assert_failure
    assert_output --partial "service '$service'"
    assert_output --partial '--host/--env'
  done
}
