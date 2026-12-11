#!/usr/bin/env bats
#
# 20-backend-resolution.bats — bats pilot port of scripts/test-acq.d/20-backend-resolution.sh
#
# Pilot for ADR-0025. This is a CLI-/resolution-heavy part: it exercises acq's
# backend-resolution order (flag > env > XDG config > auto-detect) and PATH
# self-repair. Each @test runs in its own subshell (real isolation) with a fresh
# stub sandbox from setup(), and uses bats-assert for diagnostics.
#
# WHY THIS IS A BETTER SHAPE than the legacy part:
#   - The legacy tests wrap each case in `( … ) 2>/dev/null; pass "…"`, so the
#     outer `pass` fires UNCONDITIONALLY — an inner assertion failure could not
#     actually fail the suite (12 such cases in the original file). Here a failed
#     assert_* fails the @test, so the checks are real.
#   - No shared PASS/FAIL counter; bats tallies. No manual cleanup_stubs to forget.
#
# shellcheck shell=bats

setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

load 'helper'

# Resolve the backend in-process and echo the result, so a `run` can assert on
# it. acq is sourced with ACQ_SOURCE_ONLY=1 (definitions only, no dispatch); the
# chosen adapter is sourced explicitly, mirroring load_acq's contract.
_resolve() { # ADAPTER EXPLICIT  -> prints "<resolved>|<stderr-note>"
  local adapter="$1" explicit="${2:-}"
  # shellcheck source=acq
  ACQ_SOURCE_ONLY=1 . "$ACQ"
  # shellcheck source=/dev/null
  . "${REPO_ROOT}/acq.backends/${adapter}.sh"
  set +e
  acq_resolve_backend "$explicit" 2>"$STUBDIR/note"
  printf '%s' "$ACQ_RESOLVED_BACKEND"
}

@test "backend: --backend flag takes highest priority" {
  unset ACQ_BACKEND
  run _resolve sbx sbx
  assert_success
  assert_output 'sbx'
}

@test "backend: ACQ_BACKEND env var is honored" {
  export ACQ_BACKEND=sbx
  run _resolve sbx ''
  assert_success
  assert_output 'sbx'
}

@test "backend: XDG config file is honored" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/config"
  mkdir -p "$XDG_CONFIG_HOME/acq"
  printf 'backend: sbx\n' > "$XDG_CONFIG_HOME/acq/config.yaml"
  run _resolve sbx ''
  assert_success
  assert_output 'sbx'
}

@test "backend: auto-detect sbx-only resolves sbx and nudges toward msb" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  export ACQ_TEST_INSTALLED_BACKENDS="sbx"
  run _resolve sbx ''
  assert_success
  assert_output 'sbx'
  # The stderr notice was captured to $STUBDIR/note by _resolve.
  run cat "$STUBDIR/note"
  assert_output --partial 'msb is now the default'
}

@test "backend: auto-detect msb-only resolves msb and is silent" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  export ACQ_TEST_INSTALLED_BACKENDS="msb"
  run _resolve msb ''
  assert_success
  assert_output 'msb'
  run cat "$STUBDIR/note"
  refute_output --partial 'acq: using'
}

@test "backend: OpenShell registration is explicit-only and never auto-detected" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  export ACQ_TEST_INSTALLED_BACKENDS="openshell"
  run _resolve sbx ''
  assert_failure

  # _resolve captures resolver stderr in $STUBDIR/note while asserting the
  # in-process exit status. The CLI invocation below checks the user-facing error.
  run cat "$STUBDIR/note"
  assert_output --partial 'no backend detected'

  run env ACQ_BACKEND=openshell "$ACQ" ls
  assert_failure
  assert_output --partial "no backend adapter found for 'openshell'"
}

@test "backend: both installed, no sbx sandboxes -> msb + notice" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  export ACQ_TEST_INSTALLED_BACKENDS="msb sbx"
  rm -f "$STUBDIR/.sandbox_list"
  run _resolve msb ''
  assert_success
  assert_output 'msb'
  run cat "$STUBDIR/note"
  assert_output --partial 'using msb, the default backend'
}

@test "backend: both installed, existing sbx sandboxes -> keep sbx + notice" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  export ACQ_TEST_INSTALLED_BACKENDS="msb sbx"
  printf 'my-existing-box\n' > "$STUBDIR/.sandbox_list"
  export PATH="$STUBDIR:$PATH"
  run _resolve sbx ''
  assert_success
  assert_output 'sbx'
  run cat "$STUBDIR/note"
  assert_output --partial 'existing sbx sandboxes'
  assert_output --partial 'msb is now the default'
}

@test "backend: explicit ACQ_BACKEND is silent (no auto-detect nudge)" {
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  export ACQ_TEST_INSTALLED_BACKENDS="msb sbx"
  printf 'my-existing-box\n' > "$STUBDIR/.sandbox_list"
  export ACQ_BACKEND=msb
  run _resolve msb ''
  assert_success
  assert_output 'msb'
  run cat "$STUBDIR/note"
  refute_output --partial 'acq: using'
}

# PATH self-repair: a backend installed ONLY in ~/.local/bin (off PATH) is
# recovered by _ensure_local_bin_on_path — added to PATH for the run with a
# one-time durable-fix hint. Regression guard for "installed but not on PATH".
@test "self-repair: backend in ~/.local/bin is detected + hinted" {
  unset ACQ_BACKEND ACQ_TEST_INSTALLED_BACKENDS
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  local fake_home="$STUBDIR/home"
  mkdir -p "$fake_home/.local/bin"
  mv "$STUBDIR/msb" "$fake_home/.local/bin/msb"
  local coreutils_path
  coreutils_path="$(_acq_coreutils_path)"
  export HOME="$fake_home"
  export PATH="$coreutils_path"
  # Premise: with PATH narrowed to coreutils, the backend MUST be absent —
  # otherwise the self-repair path never exercises and the test is vacuous.
  run command -v msb
  assert_failure
  # shellcheck source=acq
  ACQ_SOURCE_ONLY=1 . "$ACQ"
  # shellcheck source=acq.backends/msb.sh
  . "${REPO_ROOT}/acq.backends/msb.sh"
  _ACQ_LOCAL_BIN_ANNOUNCED=""
  set +e
  _backend_installed msb 2>"$STUBDIR/rep_note"
  assert_equal "$?" "0"
  # ~/.local/bin was prepended to PATH for this run.
  assert_equal "${PATH##*"$fake_home/.local/bin"*}" ""
  run cat "$STUBDIR/rep_note"
  assert_output --partial 'export PATH='
}

# Self-repair must NOT prepend ~/.local/bin when the backend is already on PATH
# — a user-writable copy must never shadow a system binary acq later execs.
@test "self-repair: does not shadow a system backend already on PATH" {
  export XDG_CONFIG_HOME="$STUBDIR/noconfig"
  local fake_home="$STUBDIR/home4"
  mkdir -p "$fake_home/.local/bin"
  printf '#!/bin/sh\necho DECOY\n' > "$fake_home/.local/bin/msb"
  chmod +x "$fake_home/.local/bin/msb"
  export HOME="$fake_home"
  local coreutils_path
  coreutils_path="$(_acq_coreutils_path)"
  export PATH="$STUBDIR:$coreutils_path"
  export ACQ_BACKEND=msb
  # shellcheck source=acq
  ACQ_SOURCE_ONLY=1 . "$ACQ"
  # shellcheck source=acq.backends/msb.sh
  . "${REPO_ROOT}/acq.backends/msb.sh"
  set +e
  acq_resolve_backend "" >/dev/null 2>&1
  case ":$PATH:" in
    *":$fake_home/.local/bin:"*) resolved_shadow=yes ;;
    *) resolved_shadow=no ;;
  esac
  assert_equal "$resolved_shadow" "no"
  assert_equal "$(command -v msb)" "$STUBDIR/msb"
}

# The backend name selects a file under acq.backends/ that acq SOURCES, so a
# name from --backend, ACQ_BACKEND or config.yaml must be one of the shipped
# adapters before any file is read. A traversal-shaped name would otherwise
# source an arbitrary .sh file from elsewhere on disk.
_evil_backend() { # -> prints a name that resolves to $STUBDIR/evil.sh
  cat >"$STUBDIR/evil.sh" <<EVIL
: >"$STUBDIR/evil-sourced"
EVIL
  printf '%s%s/evil' "$(printf '../%.0s' 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30)" "${STUBDIR#/}"
}

@test "backend: an unknown --backend name is refused before any adapter is sourced" {
  local evil; evil=$(_evil_backend)
  [ -f "${REPO_ROOT}/acq.backends/${evil}.sh" ]   # the traversal really resolves
  run "$ACQ" --backend "$evil" ls
  assert_failure
  assert_output --partial 'unknown backend'
  assert_output --partial 'expected sbx or msb'
  [ ! -e "$STUBDIR/evil-sourced" ]
}

@test "backend: an unknown ACQ_BACKEND value is refused before any adapter is sourced" {
  local evil; evil=$(_evil_backend)
  run env ACQ_BACKEND="$evil" "$ACQ" ls
  assert_failure
  assert_output --partial 'unknown backend'
  assert_output --partial 'ACQ_BACKEND'
  [ ! -e "$STUBDIR/evil-sourced" ]
}

@test "backend: an unknown backend in config.yaml is refused before any adapter is sourced" {
  local evil; evil=$(_evil_backend)
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/config"
  mkdir -p "$XDG_CONFIG_HOME/acq"
  printf 'backend: %s\n' "$evil" > "$XDG_CONFIG_HOME/acq/config.yaml"
  run "$ACQ" ls
  assert_failure
  assert_output --partial 'unknown backend'
  assert_output --partial 'config.yaml'
  [ ! -e "$STUBDIR/evil-sourced" ]
}

@test "backend: _load_backend_adapter itself refuses a name outside sbx|msb" {
  local evil; evil=$(_evil_backend)
  run bash -c '
    ACQ_SOURCE_ONLY=1 . "'"$ACQ"'" >/dev/null 2>&1
    _load_backend_adapter "$1"
  ' _ "$evil"
  assert_failure
  assert_output --partial 'unknown backend'
  [ ! -e "$STUBDIR/evil-sourced" ]
}

@test "backend set: an unknown backend name is refused and nothing is persisted" {
  export XDG_CONFIG_HOME="$STUBDIR/setcfg"
  run "$ACQ" backend set ../x
  assert_failure
  assert_output --partial 'unknown backend'
  [ ! -e "$XDG_CONFIG_HOME/acq/config.yaml" ]
}

# The best-effort verbs resolve the backend with its diagnostics silenced, so
# that "nothing installed" can be reported as unknown. An unknown backend pinned
# in config.yaml still ends help and version, and must say why instead of a bare
# exit 1.
@test "best-effort verbs: an unknown backend in config.yaml is reported, not swallowed" {
  local verb
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/config"
  mkdir -p "$XDG_CONFIG_HOME/acq"
  printf 'backend: bogus\n' > "$XDG_CONFIG_HOME/acq/config.yaml"
  for verb in --help version; do
    run "$ACQ" "$verb" </dev/null
    assert_failure
    assert_output --partial "unknown backend 'bogus'"
    assert_output --partial 'config.yaml'
  done
}

# doctor and configure complete instead, as Python's do: doctor reports a failed
# config-backend check and configure shows the problem, both exiting 0 with
# config.yaml left as it was.
@test "doctor and configure: an unknown backend in config.yaml is reported and they complete" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/config"
  mkdir -p "$XDG_CONFIG_HOME/acq"
  printf 'backend: bogus\n' > "$XDG_CONFIG_HOME/acq/config.yaml"

  run "$ACQ" doctor </dev/null
  assert_success
  assert_output --partial "[fail] config-backend: config.yaml sets an unknown backend: 'bogus'"
  assert_output --partial "acq backend set msb"

  run "$ACQ" configure </dev/null
  assert_success
  assert_output --partial "unknown backend 'bogus'"
  assert_output --partial 'configuration unchanged'
  grep -Fxq 'backend: bogus' "$XDG_CONFIG_HOME/acq/config.yaml"

  # Inspecting a sandbox needs its backend, so `doctor NAME` still refuses.
  run "$ACQ" doctor some-sandbox </dev/null
  assert_failure
  assert_output --partial "unknown backend 'bogus'"

  # An explicit --backend or ACQ_BACKEND value is still refused up front.
  run "$ACQ" --backend bogus doctor </dev/null
  assert_failure
  assert_output --partial "unknown backend 'bogus'"
  run env ACQ_BACKEND=bogus "$ACQ" configure </dev/null
  assert_failure
  assert_output --partial "unknown backend 'bogus'"
}

# With --backend or ACQ_BACKEND set, resolution never reads config.yaml, but the
# broken pin still breaks every invocation without the override, so doctor
# reports it as Python's does (its check always reads config.yaml). It still
# exits 0 and does not offer to overwrite the pin.
@test "doctor: an unknown backend in config.yaml is reported under a valid override" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/config"
  mkdir -p "$XDG_CONFIG_HOME/acq"
  printf 'backend: bogus\n' > "$XDG_CONFIG_HOME/acq/config.yaml"

  run "$ACQ" --backend msb doctor </dev/null
  assert_success
  assert_output --partial "[fail] config-backend: config.yaml sets an unknown backend: 'bogus'"
  assert_output --partial "acq backend set msb"
  refute_output --partial 'as the default backend to'
  grep -Fxq 'backend: bogus' "$XDG_CONFIG_HOME/acq/config.yaml"

  run env ACQ_BACKEND=sbx "$ACQ" doctor </dev/null
  assert_success
  assert_output --partial "[fail] config-backend: config.yaml sets an unknown backend: 'bogus'"
  refute_output --partial 'as the default backend to'

  # A valid pin under an override is not a failure.
  printf 'backend: sbx\n' > "$XDG_CONFIG_HOME/acq/config.yaml"
  run "$ACQ" --backend msb doctor </dev/null
  assert_success
  refute_output --partial '[fail] config-backend'
}

@test "best-effort verbs: no backend installed stays silent and succeeds" {
  unset ACQ_BACKEND
  export XDG_CONFIG_HOME="$STUBDIR/empty-config"
  run bash -c '
    ACQ_SOURCE_ONLY=1 . "$1" >/dev/null 2>&1
    _auto_detect_backend() { return 1; }
    acq_resolve_backend_best_effort ""
    echo "resolved=[${ACQ_RESOLVED_BACKEND:-}]"
  ' _ "$ACQ"
  assert_success
  assert_output 'resolved=[]'
}
