#!/usr/bin/env bats
load helper
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

restart_selection_probe() {
  local mode="$1"
  run bash -c '
      set -euo pipefail
      ACQ_SOURCE_ONLY=1 . "$1/acq"
      . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
      ACQ_RESOLVED_BACKEND=msb
      record=$(_acq_provenance_file msb box)
      mkdir -p "$(dirname "$record")"
      printf "schema=1\n" > "$record"
      case "$2" in
        default) printf "provider_selection=default\n" >> "$record" ;;
        explicit) printf "provider_selection=explicit\nprovider_kits=%s\n" "$USAI_KIT" >> "$record" ;;
      esac
      acq_secret_meta_store usai box api.gsa.usai.gov USAI_API_KEY
      printf "synthetic-provider\n" | acq_secret_store acq.box.usai
      printf "synthetic-github\n" | acq_secret_store acq.box.github
      unset USAI_API_KEY GITHUB_TOKEN GH_TOKEN
      ACQ_PROVIDER_KITS=""; ACQ_PROVIDER_KITS_FROM_ENV=1; ACQ_PROVIDER_KITS_FROM_CLI=""
      _acq_msb_cli() {
        if [ "$1" = list ]; then printf "box\n"; return 0; fi
        if [ "${USAI_API_KEY:-}" = synthetic-provider ]; then
          printf "delivery count 1\n" >&3
        else
          printf "delivery count 0\n" >&3
          return 1
        fi
      }
      _acq_msb_secret_restore_startup() { echo restored >&3; }
      _ACQ_MSB_SECRET_RESTART=1
      _acq_msb_secret_refeed github box 3>&1
      [ "${USAI_API_KEY+x}${GITHUB_TOKEN+x}" = "" ]
      [ "$ACQ_PROVIDER_KITS_FROM_ENV" = 1 ]
  ' _ "$REPO_ROOT" "$mode"
  assert_success
  assert_line 'delivery count 1'
  assert_line restored
  assert_line '1'
  refute_output --partial synthetic-provider
  refute_output --partial synthetic-github
}

@test "MSB restart loads recorded default provider despite explicitly empty ambient selection" {
  restart_selection_probe default
}

@test "MSB restart loads recorded explicit provider despite explicitly empty ambient selection" {
  restart_selection_probe explicit
}

@test "MSB legacy facts-free restart loads default provider despite explicitly empty ambient selection" {
  restart_selection_probe legacy
}
registry_selection_probe() {
  run bash -c '
    set -euo pipefail
    export ACQ_PROVIDER_KITS=""
    ACQ_SOURCE_ONLY=1 . "$1/acq"
    . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
    ACQ_RESOLVED_BACKEND=msb
    record=$(_acq_provenance_file msb box); mkdir -p "${record%/*}"
    printf "schema=1\nprovider_selection=default\n" > "$record"
    printf "schema=1\nprovider_selection=explicit\nprovider_kits=\n" > "$(_acq_provenance_file msb excluded)"
    unset USAI_API_KEY GITHUB_TOKEN GH_TOKEN
    _acq_msb_cli() { case "$1" in
      list) printf "box\nexcluded\n" ;;
      modify) printf "backend %s\n" "$*" >&3 ;;
      *) return 1 ;;
    esac; }
    _acq_msb_secret_restore_startup() { printf "restored %s\n" "$1" >&3; }
    case "$2" in
      restart) printf "synthetic-key\n" | acq_backend_secret_set box usai --restart 3>&1 ;;
      remove) printf "synthetic-key\n" | acq_secret_store acq.box.usai
        acq_backend_secret_rm box usai 3>&1
        [ ! -e "$ACQ_SECRET_STORE_DIR/acq.box.usai" ] ;;
      rotate) printf "synthetic-key\n" | acq_backend_secret_set -g usai 3>&1 ;;
      propagate) printf "synthetic-key\n" | acq_secret_store acq.usai
        acq_backend_secret_propagate usai 3>&1 ;;
      list) printf "synthetic-key\n" | acq_secret_store acq.box.usai
        acq_backend_secret_ls box ;;
    esac
    [ ! -e "$ACQ_SECRET_META_DIR/acq.box.usai" ] && [ ! -e "$ACQ_SECRET_META_DIR/acq.usai" ]
  ' _ "$REPO_ROOT" "$1"
  assert_success
  refute_output --partial synthetic-key
  refute_output --partial 'backend modify excluded'
}
@test "MSB USAi restart uses registry endpoint with empty ambient selection and no sidecar" {
  registry_selection_probe restart
  assert_line 'backend modify box --secret USAI_API_KEY@api.gsa.usai.gov --restart'
  assert_line 'restored box'
}
@test "MSB USAi removal unbinds registry endpoint with empty ambient selection and no sidecar" {
  registry_selection_probe remove; assert_line 'backend modify box --secret-rm USAI_API_KEY'
}
@test "MSB global USAi rotation uses recorded selection with no endpoint sidecar" {
  registry_selection_probe rotate; assert_line 'backend modify box --secret USAI_API_KEY@api.gsa.usai.gov'
}
@test "MSB USAi propagation uses recorded selection with no endpoint sidecar" {
  registry_selection_probe propagate; assert_line 'backend modify box --secret USAI_API_KEY@api.gsa.usai.gov'
}
@test "MSB USAi listing resolves registry endpoint despite empty ambient selection" {
  registry_selection_probe list
  assert_output --partial 'USAI_API_KEY@api.gsa.usai.gov'; refute_output --partial '(unmapped)'
}
@test "MSB binder ignores ambiguous dotted legacy sidecars for exact and unrelated prefixes" {
  local sandbox
  for sandbox in foo foobar unrelated; do
    run bash -c '
      set -euo pipefail
      export ACQ_SECRET_STORE_DIR="$2"
      . "$1/acq.backends/common.sh"; . "$1/acq.backends/secret-store.sh"
      . "${MSB_REVIEW_SOURCE:-$1/acq.backends/msb.sh}"
      mkdir -p "$ACQ_SECRET_META_DIR"
      printf "api.invalid\tCUSTOM_KEY\n" > "$ACQ_SECRET_META_DIR/acq.foo.bar.custom"
      unset GITHUB_TOKEN GH_TOKEN
      acq_provider_delivery_ids() { return 0; }; acq_secret_resolve() { return 1; }
      flags=(); names=()
      _acq_msb_bind_secrets_into flags names "$3"
      [ "${#flags[@]}" = 0 ]
    ' _ "$REPO_ROOT" "$STUBDIR/secrets" "$sandbox"
    assert_success; assert_output ''
  done
}
@test "MSB binder validates effective metadata rather than shadowed global metadata" {
  mkdir -p "$STUBDIR/secrets/meta"
  printf 'malformed\n' > "$STUBDIR/secrets/meta/acq.custom"
  printf 'scoped.invalid\tSCOPED_KEY\n' \
    > "$STUBDIR/secrets/meta/acq.box.custom"

  local sandbox
  for sandbox in box otherbox; do
    run bash -c '
      set -euo pipefail
      export ACQ_SECRET_STORE_DIR="$2"
      . "$1/acq.backends/common.sh"
      . "$1/acq.backends/secret-store.sh"
      . "$1/acq.backends/msb.sh"

      unset GITHUB_TOKEN GH_TOKEN
      acq_provider_delivery_ids() { return 0; }
      acq_secret_resolve() {
        [ "$1" = custom ] || return 1
        printf synthetic-key
      }

      flags=(); names=()
      _acq_msb_bind_secrets_into flags names "$3"
      printf "%s\n" "${flags[@]}"
    ' _ "$REPO_ROOT" "$STUBDIR/secrets" "$sandbox"

    if [ "$sandbox" = box ]; then
      assert_success
      assert_output "$(printf '%s\n' --secret SCOPED_KEY@scoped.invalid)"
    else
      assert_failure
      assert_output --partial "service 'custom'"
    fi
    refute_output --partial synthetic-key
  done
}

@test "MSB discovery rejects effective invalid records but accepts scoped overrides" {
  local kind
  for kind in malformed directory dangling reserved; do
    run bash -c '
      set -euo pipefail
      export ACQ_SECRET_STORE_DIR="$2"
      . "$1/acq.backends/secret-store.sh"
      . "$1/acq.backends/msb.sh"
      mkdir -p "$ACQ_SECRET_META_DIR"
      file="$ACQ_SECRET_META_DIR/acq.custom"
      case "$3" in
        malformed) printf "malformed\n" > "$file" ;;
        directory) mkdir "$file" ;;
        dangling) ln -s absent "$file" ;;
        reserved) printf "global.invalid\tBASH_ENV\n" > "$file" ;;
      esac
      acq_secret_meta_store custom box scoped.invalid SCOPED_KEY
      if _acq_msb_secret_meta_services otherbox; then exit 1; fi
      _acq_msb_secret_meta_services box
    ' _ "$REPO_ROOT" "$STUBDIR/$kind" "$kind"
    assert_success
    assert_output --partial "service 'custom'"
    assert_line custom
    refute_output --partial BASH_ENV
  done
}

@test "MSB scoped list rotation and removal ignore shadowed malformed global metadata" {
  mkdir -p "$STUBDIR/secrets/meta"
  printf 'malformed\n' > "$STUBDIR/secrets/meta/acq.custom"
  printf 'scoped.invalid\tSCOPED_KEY\n' > "$STUBDIR/secrets/meta/acq.box.custom"
  printf 'synthetic-key' > "$STUBDIR/secrets/acq.box.custom"
  printf 'box\n' > "$STUBDIR/.msb_sandbox_list"
  run bash -c 'ACQ_BACKEND=msb "$1" secret ls box' _ "$ACQ"
  assert_success
  assert_output --partial 'SCOPED_KEY@scoped.invalid'
  refute_output --partial '(unresolved)'
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set box custom' _ "$ACQ"
  assert_success
  assert_regex "$(cat "$CALLS")" 'msb modify box --secret SCOPED_KEY@scoped.invalid'
  refute_output --partial synthetic-key
  run bash -c 'ACQ_BACKEND=msb "$1" secret rm box custom' _ "$ACQ"
  assert_success
  assert_regex "$(cat "$CALLS")" 'msb modify box --secret-rm SCOPED_KEY'
  refute_output --partial 'live binding could not be identified'
  refute_output --partial synthetic-key
}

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
    _acq_msb_secret_refeed github newbox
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
