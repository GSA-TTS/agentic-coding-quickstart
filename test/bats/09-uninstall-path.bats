#!/usr/bin/env bats

setup() {
  REPO_ROOT="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"
  FIXTURE="$(mktemp -d "$BATS_TEST_TMPDIR/uninstall-path.XXXXXX")"
  FIXTURE="$(cd -P "$FIXTURE" && pwd -P)"
  export HOME="$FIXTURE/home" CALLS="$FIXTURE/calls" MARKER="$FIXTURE/marker"
  mkdir -p "$HOME" "$FIXTURE/absolute" "$FIXTURE/launch/bin" "$FIXTURE/launch/~/x"
  unset XDG_DATA_HOME XDG_STATE_HOME XDG_CONFIG_HOME XDG_CACHE_HOME
  unset ACQ_STATE_DIR ACQ_INSTALL_CLONE_DIR ACQ_INSTALL_BIN_DIR MSB_HOME
  export PATH=/usr/bin:/bin
  /bin/bash "$REPO_ROOT/scripts/build-uninstaller" "$FIXTURE/uninstall.command"
  # Inventory runs only explicit offline tools, never system package managers.
  for tool in uname id basename grep head msb brew npm; do
    cat > "$FIXTURE/absolute/$tool" <<'STUB'
#!/bin/bash
printf '%s %s\n' "${0##*/}" "$*" >> "$CALLS"
case "${0##*/}" in
  uname) printf 'Linux\n' ;;
  id) printf '1000\n' ;;
  basename) printf '%s\n' "${1##*/}" ;;
  grep) /usr/bin/grep "$@" ;;
  head) /usr/bin/head "$@" ;;
  msb) case "$*" in --version) printf 'msb 0.7.7\n' ;; 'ls -q') printf 'fixture\n' ;; 'ls -q --running') ;; *) exit 99 ;; esac ;;
  brew) [ "$*" = 'list --formula' ] || exit 99 ;;
  npm) [ "$*" = 'root -g' ] && printf '%s\n' "$HOME/npm" ;;
esac
STUB
    chmod +x "$FIXTURE/absolute/$tool"
  done
  # Include all external names in the engine/policy, plus builder/interpreter
  # names. kill is normally a builtin; it must not select a planted executable.
  for tool in uname id basename dirname find chmod rm git readlink security secret-tool awk mktemp cmp cat grep head msb sbx brew npm ps kill env bash; do
    for directory in "$FIXTURE/launch" "$FIXTURE/launch/bin" "$FIXTURE/launch/~/x"; do
      printf '#!/bin/bash\nprintf "selected planted command\\n" >> "$MARKER"\nexit 99\n' > "$directory/$tool"
      chmod +x "$directory/$tool"
    done
  done
  cd "$FIXTURE/launch" || return 1
}

assert_preview() {
  [ "$status" = 0 ]
  [[ "$output" == *'Dry run. Nothing removed.'* ]]
  [[ "$output" == *$'Sandboxes found:\nfixture'* ]]
  [ ! -e "$MARKER" ]
  /usr/bin/grep -Fx 'uname -s' "$CALLS"
  /usr/bin/grep -Fx 'msb ls -q' "$CALLS"
  /usr/bin/grep -Fx 'brew list --formula' "$CALLS"
  /usr/bin/grep -Fx 'npm root -g' "$CALLS"
}

@test "standalone dry run uses only absolute PATH entries" {
  # Literal unexpanded tilde entries are deliberately relative.
  # shellcheck disable=SC2088
  for prefix in '.' '' './bin' bin '~/x' '$HOME/bin'; do
    : > "$CALLS"
    run /usr/bin/env PATH="$prefix:$FIXTURE/absolute:" /bin/bash "$FIXTURE/uninstall.command" --dry-run </dev/null
    assert_preview
  done
}

@test "standalone help refuses relative-only PATH before dispatch" {
  # shellcheck disable=SC2088
  for path in '.' '' './bin' bin '~/x' '$HOME/bin' '.::./bin:bin:~/x'; do
    run /usr/bin/env PATH="$path" /bin/bash "$FIXTURE/uninstall.command" --help </dev/null
    [ "$status" = 1 ]
    [[ "$output" == *'PATH has no absolute directory'* ]]
    [ ! -e "$MARKER" ]
    [ ! -e "$CALLS" ]
  done
}

@test "standalone dry run and invalid option refuse relative-only PATH" {
  for option in --dry-run --invalid; do
    run /usr/bin/env PATH='.::./bin:bin:~/x' /bin/bash "$FIXTURE/uninstall.command" "$option" </dev/null
    [ "$status" = 1 ]
    [[ "$output" == *'PATH has no absolute directory'* ]]
    [ ! -e "$MARKER" ]
    [ ! -e "$CALLS" ]
  done
}

@test "standalone help with mixed PATH runs no external commands" {
  run /usr/bin/env PATH=".::./bin:bin:~/x:$FIXTURE/absolute:" /bin/bash "$FIXTURE/uninstall.command" --help </dev/null
  [ "$status" = 0 ]
  [[ "$output" == *'Usage: acq uninstall'* ]]
  [ ! -e "$MARKER" ]
  [ ! -e "$CALLS" ]
}

@test "standalone absolute PATH preserves clean preview behavior" {
  run /usr/bin/env PATH="$FIXTURE/absolute" /bin/bash "$FIXTURE/uninstall.command" --dry-run </dev/null
  assert_preview
}

@test "shared uninstall guard matches acq and is idempotent" {
  # acq cannot source another module before resolving its own directory. Compare
  # the bootstrap guard with the shared engine on independently specified cases.
  sed -n '/^_acq_path_absolute_only() {/,/^}/p' "$REPO_ROOT/acq" > "$FIXTURE/acq-guard"
  . "$FIXTURE/acq-guard"
  . "$REPO_ROOT/acq.backends/uninstall.sh"
  for candidate in '.::./bin:bin:~/x:$HOME/bin:/first:/second:' '/first:/second' $'/with space :/with\nnewline' ''; do
    PATH="$candidate"
    if _acq_path_absolute_only; then acq_rc=0; else acq_rc=$?; fi
    expected="$PATH"
    PATH="$candidate"
    if _uninstall_path_absolute_only; then uninstall_rc=0; else uninstall_rc=$?; fi
    [ "$uninstall_rc" = "$acq_rc" ]
    [ "$PATH" = "$expected" ]
    if [ "$uninstall_rc" = 0 ]; then
      _uninstall_path_absolute_only
      [ "$PATH" = "$expected" ]
    fi
  done
  PATH=/usr/bin:/bin
}

@test "standalone direct startup ignores shell startup files and exported functions" {
  printf 'printf "startup file ran\\n" >> "$MARKER"\n' > "$FIXTURE/startup"
  uname() { printf 'exported function ran\n' >> "$MARKER"; return 99; }
  export -f uname
  run /usr/bin/env PATH="$FIXTURE/absolute" BASH_ENV="$FIXTURE/startup" ENV="$FIXTURE/startup" "$FIXTURE/uninstall.command" --dry-run </dev/null
  assert_preview
}

@test "standalone explicit privileged Bash startup ignores shell startup files" {
  printf 'printf "startup file ran\\n" >> "$MARKER"\n' > "$FIXTURE/startup"
  run /usr/bin/env PATH="$FIXTURE/absolute" BASH_ENV="$FIXTURE/startup" ENV="$FIXTURE/startup" /bin/bash -p "$FIXTURE/uninstall.command" --help </dev/null
  [ "$status" = 0 ]
  [ ! -e "$MARKER" ]
  [ ! -e "$CALLS" ]
}

@test "shared engine clears a previously hashed relative executable" {
  run /bin/bash -c '
    . "$1/acq.backends/uninstall-files.sh"
    . "$1/acq.backends/msb-version-policy.sh"
    . "$1/acq.backends/uninstall-installation.sh"
    . "$1/acq.backends/uninstall-preview.sh"
    . "$1/acq.backends/uninstall.sh"
    PATH=".:$2/absolute"
    hash -p ./uname uname
    uninstall_main --dry-run
  ' bash "$REPO_ROOT" "$FIXTURE" </dev/null
  assert_preview
}

@test "builder uses absolute utilities even with a relative-only PATH" {
  run /usr/bin/env PATH='.::./bin:bin:~/x' /bin/bash -p "$REPO_ROOT/scripts/build-uninstaller" "$FIXTURE/rebuilt.command"
  [ "$status" = 0 ]
  [ -x "$FIXTURE/rebuilt.command" ]
  [ ! -e "$MARKER" ]
  /usr/bin/cmp "$FIXTURE/uninstall.command" "$FIXTURE/rebuilt.command"
}
