#!/usr/bin/env bats
# shellcheck disable=SC2034,SC2154
load uninstall-fixture

preview_fixture() {
  root="$HOME/.local/share/acq-python-preview"
  mkdir -p "$root/py-acq/runtime/bin"
  printf 'owned\n' > "$root/acq-python"
  printf 'runtime\n' > "$root/py-acq/runtime/bin/python3"
  printf 'unowned\n' > "$root/py-acq/keep"
  ln -s python3 "$root/py-acq/runtime/bin/python"
  ln -s "$root/acq-python" "$HOME/.local/bin/acq-python"
  printf 'channel=python\nroot=%s\ncommand=%s\n' "$root" "$HOME/.local/bin/acq-python" > "$root/.acq-python-preview-receipt"
  {
    printf '%s acq-python\n' "$(uninstall_preview_hash "$root/acq-python")"
    printf '%s py-acq/runtime/bin/python3\n' "$(uninstall_preview_hash "$root/py-acq/runtime/bin/python3")"
    printf '%s\n' '- @link:py-acq/runtime/bin/python@python3'
  } > "$root/.acq-python-preview-files"
}

@test "preview inventory removes matching files and aliases without sweeping nested user files" {
  preview_fixture
  run uninstall_main --dry-run
  [ "$status" = 0 ]
  [ -f "$root/acq-python" ]
  run uninstall_main --yes
  [ "$status" = 0 ]
  [ ! -e "$root/acq-python" ]
  [ ! -L "$root/py-acq/runtime/bin/python" ]
  [ -f "$root/py-acq/keep" ]
  [ -f "$root/.acq-python-preview-files" ]
  [ ! -s "$root/.acq-python-preview-files" ]
  run uninstall_main --yes
  [ "$status" = 0 ]
  [ -f "$root/py-acq/keep" ]
}

@test "preview interrupted claim update cannot reclaim recreated user name" {
  preview_fixture
  original_drop="$(declare -f uninstall_preview_manifest_drop)"
  uninstall_preview_manifest_drop() { return 1; }
  run uninstall_main --yes
  [ "$status" = 1 ]
  [ -f "$root/.acq-uninstall-pending/acq-python" ]
  printf 'recreated\n' > "$root/acq-python"
  eval "$original_drop"
  run uninstall_main --yes
  [ "$status" = 0 ]
  grep -Fx recreated "$root/acq-python"
  [ -f "$root/py-acq/keep" ]
}

@test "preview modified files and changed alias targets are preserved" {
  preview_fixture
  printf 'modified\n' > "$root/py-acq/runtime/bin/python3"
  rm "$root/py-acq/runtime/bin/python"
  ln -s "$HOME" "$root/py-acq/runtime/bin/python"
  run uninstall_main --yes
  [ "$status" = 1 ]
  run uninstall_main --yes
  [ "$status" = 1 ]
  run uninstall_main --yes
  [ "$status" = 0 ]
  grep -Fx modified "$root/py-acq/runtime/bin/python3"
  [ "$(readlink "$root/py-acq/runtime/bin/python")" = "$HOME" ]
}

@test "preview replacement at rename is restored instead of deleting the replacement" {
  preview_fixture
  mv() {
    if [ "${2:-}" = "$root/acq-python" ]; then
      printf 'replacement\n' > "$root/acq-python"
    fi
    command mv "$@"
  }
  run uninstall_main --yes
  [ "$status" = 1 ]
  grep -Fx replacement "$root/acq-python"
  [[ "$output" == *'Preview file changed'* ]]
  run uninstall_main --yes
  [ "$status" = 0 ]
  grep -Fx replacement "$root/acq-python"
}

@test "preview interrupted rename is verified and completed on retry" {
  preview_fixture
  mv() {
    command mv "$@" || return 1
    [ "${2:-}" != "$root/acq-python" ]
  }
  run uninstall_main --yes
  [ "$status" = 1 ]
  [ -f "$root/.acq-uninstall-pending/acq-python" ]
  unset -f mv
  run uninstall_main --yes
  [ "$status" = 0 ]
  [ ! -e "$root/acq-python" ]
  [ ! -e "$root/.acq-uninstall-pending" ]
}

@test "state preflight includes hidden records without leaking dotglob" {
  mkdir -p "$HOME/.local/state/acq/kit-consent/.scope"
  printf '{"schema":999}\n' > "$HOME/.local/state/acq/kit-consent/.scope/.record.json"
  shopt -u dotglob
  run uninstall_main --yes
  [ "$status" = 1 ]
  [ -f "$HOME/.local/state/acq/kit-consent/.scope/.record.json" ]
  ! shopt -q dotglob
}

@test "recovery previews mixed legacy sandbox state without migration" {
  mkdir -p "$HOME/.local/state/acq/msb"
  printf '{}\n' > "$HOME/.local/state/acq/msb/legacy.json"
  printf '{"schema":1}\n' > "$HOME/.local/state/acq/msb/current.json"
  printf '{"schema":1,"generation":0}\n' > "$HOME/.local/state/acq/generation"
  run uninstall_main --dry-run
  [ "$status" = 0 ]
  grep -Fx '{}' "$HOME/.local/state/acq/msb/legacy.json"
  run uninstall_main --yes
  [ "$status" = 0 ]
  [ ! -e "$HOME/.local/state/acq" ]
}
