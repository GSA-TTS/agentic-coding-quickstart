#!/usr/bin/env bash
#
# test-acq-lib.sh — shared stub library for the acq bats test suite.
#
# This file is SOURCED (never executed directly) by test/bats/helper.bash, which
# every test/bats/*.bats file loads. It provides:
#   - the stub scaffolding (make_stubs/cleanup_stubs) for sbx/msb/ssh/ssh-keygen,
#     driven through $CALLS
#   - load_acq (source acq + the sbx adapter with the ACQ_SOURCE_ONLY guard)
#   - REPO_ROOT / ACQ, the offline kit-dir, retry-backoff neutralization, and the
#     shared MSB_GITHUB_SECRET_BINDING constant the .bats files assert against
#
# It began as the shared harness for the bespoke scripts/test-acq runner (and its
# scripts/test-acq.d/NN-*.sh parts). That runner was retired once the suite was
# migrated to bats-core (ADR-0025); this library survives because it is the
# valuable, framework-agnostic STUB layer, now consumed by the bats helper. bats
# provides the assertions (bats-assert) and the pass/fail tally, so the old
# hand-rolled pass/fail/assert_* and PASS/FAIL counters are gone.

set -uo pipefail

# Detach stdin from any terminal for the whole suite. acq's interactive prompts
# (key-gate rotate, github-scope advisory, stale-bundle refresh, doctor
# default-write) gate on `[ -t 0 ]` and READ stdin when it is a TTY. A @test that
# reaches a prompt path incidentally would otherwise BLOCK when run from an
# interactive terminal (CI pipes stdin, so it never hung there). Reopening stdin
# from /dev/null once, here, makes every prompt take its non-interactive branch
# regardless of how the suite was launched. @tests that feed input still pipe it
# explicitly (that overrides this). bats runs each @test in its own process, so
# this redirect is inherited by every test that sources the helper.
exec </dev/null

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ACQ="$REPO_ROOT/acq"

seed_sbx_usai_proxy_fixture() {
  cat > "$STUBDIR/sbx_ls" <<'LS'
SCOPE      TYPE      NAME     SECRET

CUSTOM SECRETS
SCOPE      TARGETS            ENV            PLACEHOLDER               SECRET
(global)   api.gsa.usai.gov   USAI_API_KEY   sbx-cs-0lrfssn3YnvE8P2j   api-ke***tJ63
LS
  export SBX_LS_FIXTURE="$STUBDIR/sbx_ls"
}

# Neutralize retry backoff.
sleep() { :; }

# The full msb --secret binding for GitHub, asserted by parts that check the
# provision/live-rotate command shape (read across files after this lib is
# sourced, so shellcheck cannot see the use here).
# shellcheck disable=SC2034
MSB_GITHUB_SECRET_BINDING="GITHUB_TOKEN@github.com,api.github.com,codeload.github.com"

# Force the sbx adapter to pass kit refs through unchanged (no git fetch /
# translation) so the harness stays fully offline. The neutral→sbx-v2
# translation itself is exercised separately (see the kit-translate section).
export ACQ_SBX_KIT_PASSTHROUGH=1

# Adapter-only subprocess tests intentionally avoid loading common.sh. Provide
# their projection boundary explicitly so they exercise the adapter behavior
# without fetching a release or invoking a host Python runtime.
acq_test_stub_provider_input_boundary() {
  # Keep adapter-only in-process shells on the production root shape. In
  # particular, names must never become raw path components before cleanup.
  acq_provider_input_root() {
    local backend="${1:-}" name="${2:-}" safe_backend safe_name name_sum
    [ -n "$backend" ] && [ -n "$name" ] || return 1
    safe_backend=$(printf '%s' "$backend" | tr -c 'A-Za-z0-9._-' '_')
    safe_name=$(printf '%s' "$name" | tr -c 'A-Za-z0-9._-' '_')
    name_sum=$(printf '%s' "$name" | cksum 2>/dev/null | cut -d' ' -f1 2>/dev/null || echo 0)
    printf '%s/provider-input/%s/%s.%s\n' "$ACQ_PROVENANCE_DIR" "$safe_backend" "$safe_name" "$name_sum"
  }
  acq_provider_input_prepare() {
    local root generation
    root=$(acq_provider_input_root "$1" "$2") || return 1
    mkdir -p "$root/generations" || return 1
    generation=$(mktemp -d "$root/generations/generation.test.XXXXXXXX") || return 1
    mkdir -p "$generation/models/providers" || return 1
    printf '%s\n' "$generation"
  }
  acq_provider_input_project() { acq_provider_input_prepare "$@" >/dev/null; }
  acq_provider_input_discard() { rm -rf -- "$3"; }
  acq_provider_input_remove() {
    local backend="$1" name="$2" root parent expected_parent
    root=$(acq_provider_input_root "$backend" "$name") || return 1
    expected_parent="$ACQ_PROVENANCE_DIR/provider-input/$(printf '%s' "$backend" | tr -c 'A-Za-z0-9._-' '_')"
    parent=${root%/*}
    [ "$parent" = "$expected_parent" ] || return 1
    case "$root" in "$expected_parent"/*.*) ;; *) return 1 ;; esac
    [ ! -L "$root" ] || return 1
    [ -d "$parent" ] && [ ! -L "$parent" ] || return 1
    rm -rf -- "$root"
  }
  acq_provider_input_lock_acquire() {
    local root lock parent
    root=$(acq_provider_input_root "$1" "$2") || return 1
    parent=${root%/*}
    mkdir -p "$parent" || return 1
    lock="${root}.lock"
    # As the real lock: the exclusive owner-file create decides, not mkdir.
    mkdir "$lock" 2>/dev/null || return 1
    ( set -C; printf '%s\n' "$$" > "$lock/owner" ) 2>/dev/null || return 1
    printf '%s\n' "$lock"
  }
  acq_provider_input_lock_release() {
    case "${1:-}" in "$ACQ_PROVENANCE_DIR"/provider-input/*/*.lock) rm -f -- "$1/owner"; rmdir "$1" 2>/dev/null || true ;; *) return 1 ;; esac
  }
  acq_provider_input_msb_mount() {
    local generation="$2" host_generation
    if command -v host_path >/dev/null 2>&1; then
      host_generation=$(host_path "$generation") || return 1
    else
      host_generation="$generation"
    fi
    printf '%s:%s/%s:ro\n' "$host_generation" "${ACQ_PROVIDER_INPUT_GUEST_DIR:-/var/lib/acq/provider-input}" "${generation##*/}"
  }
  acq_provider_input_guest_root() {
    local backend="$1" generation="$3"
    case "$backend" in
      sbx) printf '%s\n' "$generation" ;;
      msb) printf '%s/%s\n' "${ACQ_PROVIDER_INPUT_GUEST_DIR:-/var/lib/acq/provider-input}" "${generation##*/}" ;;
      *) return 1 ;;
    esac
  }
  acq_provider_input_sbx_mount() { printf '%s:ro\n' "$2"; }
  # Guardian stubs: adapter-only tests do not exercise the guardian mechanism
  # (no real subshell lifetime tracking needed); use $$ as a live PID placeholder
  # so the lock_acquire signature change does not break callers in this context.
  _acq_provider_input_guardian_start() { _ACQ_PROVIDER_INPUT_GUARDIAN_PID=$$; export _ACQ_PROVIDER_INPUT_GUARDIAN_PID; }
  _acq_provider_input_guardian_stop() { _ACQ_PROVIDER_INPUT_GUARDIAN_PID=''; }
  _acq_provider_input_guardian_signal_children() { return 0; }
}
export -f acq_test_stub_provider_input_boundary

# msb equivalent: resolve every REMOTE kit ref to a local empty spec dir instead
# of a real git fetch. This keeps the suite network-free for the msb
# heal/provision paths (acq_backend_provision / acq_backend_ensure_kits_applied),
# including when acq is invoked as a CHILD process, where a test cannot shadow
# _acq_msb_fetch_kit. Local kit paths still pass through unchanged, so tests that
# supply an explicit local kit dir (e.g. mid-life apply) are unaffected;
# in-process tests that override _acq_msb_fetch_kit still win for the refs they
# pass. On a CI host with git + network this prevents a real fetch that would
# otherwise hang.
#
# Publish each complete spec once, never by replacement: replacing even a complete
# file races GNU cp's source-identity checks in the offline transport fixture
# (#721). Every test now owns its fixture directory, so only the test itself
# republishes; the helper keeps a repeated call a no-op rather than a rewrite.
_acq_test_publish_spec() {
  local target="$1" contents="$2" temporary
  # ln treats directory operands (including symlinks) as destination directories.
  # Cooperative fixture writers only create regular files; reject other shapes.
  [ ! -L "$target" ] && { [ ! -e "$target" ] || [ -f "$target" ]; } || return 1
  temporary=$(mktemp "${target}.XXXXXXXX") || return 1
  if ! printf '%s' "$contents" > "$temporary"; then
    rm -f -- "$temporary"; return 1
  fi
  # link() publishes complete bytes without replacing an existing winner.
  if ! ln "$temporary" "$target" 2>/dev/null; then
    if [ -L "$target" ] || [ ! -f "$target" ] || ! cmp -s "$temporary" "$target"; then
      rm -f -- "$temporary"; return 1
    fi
  fi
  rm -f -- "$temporary"
}

# Create offline fixtures with make_stubs, under the private STUBDIR. A shared
# run-scoped spec, even when published by rename, can make GNU cp refuse it
# as replaced while being copied by another test's checkout-index stub.
# _acq_test_tmp_base — where scratch directories go: TMPDIR only when it is
# absolute, else /tmp, as acq_tmp_dir in acq.backends/userdirs.sh does. A
# relative TMPDIR would put them under the current directory, and every stub
# path on PATH would stop resolving after a cd.
_acq_test_tmp_base() {
  case "${TMPDIR:-}" in
    /*) printf '%s\n' "$TMPDIR" ;;
    *) printf '/tmp\n' ;;
  esac
}

_acq_test_offline_kits() {
  _ACQ_MSB_OFFLINE_KIT_DIR="$STUBDIR/acq-offline-kit"
  mkdir -p "$_ACQ_MSB_OFFLINE_KIT_DIR" || return 1
  _acq_test_publish_spec "$_ACQ_MSB_OFFLINE_KIT_DIR/spec.yaml" $'schemaVersion: "hybrid/v1"\nkind: mixin\nname: x\ndisplayName: X\ndescription: x\n' || return 1
  _ACQ_AGENT_OFFLINE_KIT_DIR="$STUBDIR/acq-opencode-kit"
  mkdir -p "$_ACQ_AGENT_OFFLINE_KIT_DIR" || return 1
  _acq_test_publish_spec "$_ACQ_AGENT_OFFLINE_KIT_DIR/spec.yaml" $'schemaVersion: "hybrid/v1"\nkind: mixin\nname: opencode\ndisplayName: OpenCode\ndescription: offline agent kit\nagent:\n  name: opencode\n  entrypoint: opencode\n' || return 1
  export ACQ_MSB_KIT_LOCAL_DIR="$_ACQ_MSB_OFFLINE_KIT_DIR"
  export ACQ_TEST_AGENT_KIT="$_ACQ_AGENT_OFFLINE_KIT_DIR"
}


# ---------------------------------------------------------------------------
# Stub scaffolding
# ---------------------------------------------------------------------------
# Each test runs in its own temp dir with a stub `sbx` on PATH.
# The stub logs every call to $CALLS. Each stub builds its whole argv line in
# one string and appends it with a SINGLE `printf … >>"$CALLS"` write: the
# ADR-0015 port path backgrounds `msb ssh serve` and `ssh -L` concurrently, and
# a multi-`printf` sequence into the same append fd can interleave into a
# corrupted line under that concurrency (a source of the concurrency flake this avoids).

make_stubs() {
  STUBDIR=$(mktemp -d "$(_acq_test_tmp_base)/acq-test.XXXXXX")
  _acq_test_offline_kits || return 1
  CALLS="$STUBDIR/calls.log"
  : >"$CALLS"
  # Preserve the base PATH (with coreutils etc.) but prepend the stub dir.
  _STUB_BASE_PATH="${PATH}"

  # Keep real Git for local fixture repositories, but model the pinned kit
  # transport offline. Projection fetches kits directly (not through the MSB
  # adapter), so ACQ_MSB_KIT_LOCAL_DIR alone does not cover CLI creation tests.
  # Tests of fetch failures replace this executable or set GIT_ALLOW_PROTOCOL.
  export ACQ_TEST_REAL_GIT
  ACQ_TEST_REAL_GIT=$(command -v git)
  mkdir -p "$STUBDIR/transport"
  cat >"$STUBDIR/transport/git" <<'GITSTUB'
#!/usr/bin/env bash
original=("$@")
while [ "$#" -gt 0 ]; do
  case "$1" in
    -c) shift 2 ;;
    -C) cd "$2" || exit 1; shift 2 ;;
    *) break ;;
  esac
done
case "${1:-}" in
  rev-parse)
    if [ "$*" = 'rev-parse HEAD' ] && [ -f .git/acq-offline-fetch ]; then
      printf '%s\n' "$ACQ_TEST_PATTERNS_REF"
      exit 0
    fi
    ;;
  cat-file)
    if [ -f .git/acq-offline-fetch ]; then
      printf 'tree\n'
      exit 0
    fi
    ;;
  read-tree)
    if [ -f .git/acq-offline-fetch ]; then
      exit 0
    fi
    ;;
  checkout-index)
    if [ -f .git/acq-offline-fetch ]; then
      path=${3#--prefix=}
      cp "$ACQ_MSB_KIT_LOCAL_DIR/spec.yaml" "$path/spec.yaml" || exit 1
      exit 0
    fi
    ;;
  fetch)
    # Model git's transport check: an https URL is fetched only when
    # GIT_ALLOW_PROTOCOL is unset or lists https (acq's anonymous attempt
    # narrows it, e.g. to a name no transport has).
    case ":${GIT_ALLOW_PROTOCOL-https}:" in
      *:https:*) _https_allowed=1 ;;
      *) _https_allowed=0 ;;
    esac
    if [ "$_https_allowed" = 1 ] \
        && [ "$*" = "fetch --depth 1 origin -- $ACQ_TEST_PATTERNS_REF" ] \
        && [ "$("$ACQ_TEST_REAL_GIT" config --get remote.origin.url)" = https://github.com/GSA-TTS/agentic-coding-patterns.git ]; then
      IFS= read -r path < .git/info/sparse-checkout || exit 1
      path=${path%/\*}
      case "$path" in
        *..*|*[!A-Za-z0-9._/-]*) exit 1 ;;
        integrations/isolation/acq-kits/*) ;;
        *) exit 1 ;;
      esac
      mkdir -p "$path" || exit 1
      cp "$ACQ_MSB_KIT_LOCAL_DIR/spec.yaml" "$path/spec.yaml" || exit 1
      : > .git/acq-offline-fetch
      exit 0
    fi
    ;;
  checkout)
    if [ "$*" = 'checkout -q FETCH_HEAD' ] && [ -f .git/acq-offline-fetch ]; then
      exit 0
    fi
    ;;
esac
# A missing fixture must fail locally rather than silently contact a network.
GIT_ALLOW_PROTOCOL="${GIT_ALLOW_PROTOCOL:-file}" exec "$ACQ_TEST_REAL_GIT" "${original[@]}"
GITSTUB
  chmod +x "$STUBDIR/transport/git"

  # Executable-dispatch tests exercise routing rather than the released Python
  # validator. Keep them deterministic with an explicit test-only interpreter;
  # test 147 unsets this and supplies its own validator runtime.
  cat >"$STUBDIR/provider-python" <<'PYTHON'
#!/bin/sh
[ "${1:-}" = -I ] && shift  # acq runs python -I (no cwd/env on sys.path)
case "${1:-}" in
  -c) printf '3.14\n'; exit 0 ;;
  */validate_provider_input_contract.py) exit 0 ;;
  *) exec /usr/bin/python3 "$@" ;;
esac
PYTHON
  chmod +x "$STUBDIR/provider-python"
  export ACQ_PROVIDER_INPUT_PYTHON="$STUBDIR/provider-python"

  cat >"$STUBDIR/sbx" <<'STUB'
#!/usr/bin/env bash
# Build the whole call line in one string and append with a SINGLE write, so
# concurrently-backgrounded stubs (msb ssh serve + ssh -L) can't interleave
# their writes into a corrupted line on the shared $CALLS append fd.
_line="sbx"; for a in "$@"; do _line="$_line $a"; done
printf '%s\n' "$_line" >>"$CALLS"
case "${1:-}" in
  version) printf 'sbx version: v%s abc123\n' "${STUB_SBX_VERSION:-0.39.0}" ;;
  --help|-h) printf 'SBX-TOPLEVEL-HELP\n' ;;
  ls)
    [ "${STUB_SBX_LS_FAIL:-0}" = "1" ] && exit 1
    [ -f "$STUBDIR/.sandbox_list" ] && cat "$STUBDIR/.sandbox_list"
    exit 0 ;;
  create)
    [ "${STUB_SBX_CREATE_FAIL:-0}" = "1" ] && exit 1
    : >"$STUBDIR/.created"; exit 0 ;;
  exec)
    snippet=""; prev=""
    for a in "$@"; do [ "$prev" = "-c" ] && { snippet="$a"; break; }; prev="$a"; done
    case "$snippet" in
      *"ACQ_ADR0030_IMAGE_DIAGNOSTIC=1"*)
        if [ "${STUB_IMAGE_CONTRACT:-present}" = "missing" ]; then
          printf '  ok: HOME is /home/agent\n'
          printf '  ok: running as agent user\n'
          printf '  ok: /nix exists\n'
          printf '  warning: devenv is not on PATH\n'
          printf '           fix: install devenv in the base image or a create-time kit\n'
          printf '  warning: no shell startup hook for ~/.rc.d found\n'
          printf '           fix: source ~/.rc.d snippets from shell startup in deterministic order\n'
          printf '  summary: 2 warning(s); diagnostics only, create/run are not blocked\n'
        else
          printf '  ok: HOME is /home/agent\n'
          printf '  ok: running as agent user\n'
          printf '  ok: /nix exists\n'
          printf '  ok: nix is on PATH\n'
          printf '  ok: devenv is on PATH\n'
          printf '  ok: direnv is on PATH\n'
          printf '  ok: /home/agent is writable\n'
          printf '  ok: passwordless sudo probe works\n'          printf '  ok: ~/.rc.d exists\n'
          printf '  ok: shell startup references ~/.rc.d\n'
          printf '  summary: 0 warning(s); diagnostics only, create/run are not blocked\n'
        fi
        exit 0 ;;
    esac
    # `opencode --version` is the postinstall functionality probe (bare argv,
    # not an `sh -c`). By default model the BROKEN state (exit 1) so the
    # postinstall path runs; STUB_OPENCODE_OK=1 makes it "already runnable".
    # A test can also plant $STUBDIR/.opencode_fixed so the FIRST probe fails
    # but a later one (after postinstall ran) succeeds.
    case " $* " in
      *" opencode --version "*)
        if [ "${STUB_OPENCODE_OK:-0}" = "1" ] || [ -f "$STUBDIR/.opencode_fixed" ]; then
          printf 'opencode 1.18.12\n'; exit 0
        fi
        exit 1 ;;
    esac
    case "$snippet" in
      *"startup-complete"*) printf 'ready\n' ;;
      *"echo ok"*) printf 'ok\n' ;;
      *present*)
        [ "${STUB_SBX_FEATURES_PRESENT:-0}" = 1 ] && printf 'present\n'
        exit 0 ;;
      *'%{http_code}'*)
        # check_key runs `curl … -w '%{http_code}'; printf '|%s' "$?"`, so the
        # real probe emits `<http_code>|<curl_exit>`. Model that shape.
        # STUB_KEY_UNREACHABLE=1 models curl failing to connect (TLS reset /
        # HTTP 000 / nonzero exit) — the network-unreachable case.
        # STUB_KEY_UNREACHABLE=35 models the Sig 2 "pinned public address"
        # variant (KFM §30): DNS was bypassed by pinning USAi's public IP, so the
        # name resolved but the TLS/connect handshake still failed (curl exit 35)
        # because the endpoint is reachable only via the corporate tunnel. Like
        # any other connect failure it must classify as "unreachable", NOT a bad
        # key and NOT a DNS-resolver hint.
        # STUB_KEY_UNRESOLVED=1 models DNS NXDOMAIN (curl exit 6) — the
        # split-horizon-DNS case.
        if [ "${STUB_KEY_UNRESOLVED:-0}" = "1" ]; then
          printf '000|6'
        elif [ "${STUB_KEY_UNREACHABLE:-0}" = "35" ]; then
          printf '000|35'
        elif [ "${STUB_KEY_UNREACHABLE:-0}" != "0" ]; then
          printf '000|56'
        else
          printf '%s|0' "${STUB_KEY_STATUS:-200}"
        fi ;;
      *'${ACQ_WORKSPACE:-}'*)
        [ -n "${STUB_RECORDED_WORKSPACE+x}" ] || exit 1
        printf '%s' "$STUB_RECORDED_WORKSPACE" ;;
      *"postinstall.mjs"*)
        # Model a successful postinstall: mark opencode fixed so the follow-up
        # `opencode --version` probe passes.
        touch "$STUBDIR/.opencode_fixed"; exit 0 ;;
      *) exit 0 ;;
    esac ;;
  run)
    [ "${2:-}" = "--help" ] && printf 'SBX-RUN-HELP\n'
    # Agent arguments require an agent positional before `--`. SBX otherwise
    # forwards the separator to its shell launcher, where Bash rejects it.
    [ "${2:-}" = "--name" ] && [ "${4:-}" = "--" ] && exit 2
    exit 0
    ;;
  stop) exit 0 ;;
  start) exit 0 ;;
  rm)   exit 0 ;;
  cp)   exit 0 ;;
  ports) exit 0 ;;
  kit)  exit 0 ;;
  settings) exit 0 ;;
  secret)
    # `secret ls` returns the optional fixture (to simulate existing secrets);
    # everything else is logged (must NOT contain actual key values) and no-ops.
    if [ "${2:-}" = "ls" ]; then
      if [ -n "${SBX_LS_FIXTURE:-}" ] && [ -f "$SBX_LS_FIXTURE" ]; then
        cat "$SBX_LS_FIXTURE"
      else
        printf 'SCOPE TYPE NAME SECRET\n\nCUSTOM SECRETS\nSCOPE TARGETS ENV PLACEHOLDER SECRET\n'
      fi
      exit 0
    fi
    exit 0 ;;
  *) exit 0 ;;
esac
STUB
  chmod +x "$STUBDIR/sbx"

  # Stub `msb` (microsandbox) the same way, logging every call to $CALLS.
  # IMPORTANT: this stub DRAINS STDIN (`cat >/dev/null`) like a real `msb exec`
  # / `msb ssh` does. That is what surfaced the loop-stdin-consumption bug (a
  # `while read … done <<heredoc` whose body calls msb would otherwise lose all
  # records after the first). Keeping the stub faithful guards against regressions.
  cat >"$STUBDIR/msb" <<'MSBSTUB'
#!/usr/bin/env bash
_line="msb"; for a in "$@"; do _line="$_line $a"; done
printf '%s\n' "$_line" >>"$CALLS"
_msb_sub="${1:-}"
case "$_msb_sub" in
  --version|-V) printf 'msb %s\n' "${STUB_MSB_VERSION:-0.6.9}"; exit "${STUB_MSB_VERSION_RC:-0}" ;;
  --help|-h) printf 'MSB-TOPLEVEL-HELP for msb\n' ;;
  doctor)
    # Model host-readiness. Default: ready (exit 0), so the happy path is silent.
    # STUB_MSB_DOCTOR_UNFIT=1 models a not-ready host that STAYS unfit even after
    # --fix. STUB_MSB_DOCTOR_FIXABLE=1 models a host that is unfit until
    # `msb doctor --fix` runs, then ready (the --fix call plants a marker).
    # STUB_MSB_DOCTOR_READS_STDIN=1 makes the call READ stdin (like a prompting
    # `msb doctor --fix`); acq must redirect </dev/null or it would hang — the
    # `cat` drains and returns promptly only because acq closed stdin.
    [ "${STUB_MSB_DOCTOR_READS_STDIN:-0}" = "1" ] && cat >/dev/null 2>&1
    case " $* " in
      *" --fix "*) [ "${STUB_MSB_DOCTOR_FIXABLE:-0}" = "1" ] && : >"$STUBDIR/.msb_fixed"; exit 0 ;;
    esac
    if [ "${STUB_MSB_DOCTOR_FIXABLE:-0}" = "1" ] && [ -f "$STUBDIR/.msb_fixed" ]; then exit 0; fi
    if [ "${STUB_MSB_DOCTOR_UNFIT:-0}" = "1" ] || [ "${STUB_MSB_DOCTOR_FIXABLE:-0}" = "1" ]; then exit 1; fi
    exit 0 ;;
  create)
    _image="${@: -1}"
    if [ -n "${STUB_MSB_CREATE_FAIL_IMAGE:-}" ] && [ "$_image" = "$STUB_MSB_CREATE_FAIL_IMAGE" ]; then
      printf '%s\n' "${STUB_MSB_CREATE_FAIL_MESSAGE:-manifest unknown}" >&2
      exit "${STUB_MSB_CREATE_FAIL_RC:-1}"
    fi
    : >"$STUBDIR/.msb_created" ;;
  inspect)
    # `msb inspect <name> --format json` — emit a create-time published-ports
    # JSON fixture if the test planted one, else nothing (models an absent field
    # / no ports so _acq_msb_ports_from_inspect must degrade gracefully).
    # STUB_MSB_INSPECT_FAIL_TIMES=N fails the first N inspects (with a stderr
    # line) and then succeeds, modelling a transient inspect failure.
    _inspect_fails=$(cat "$STUBDIR/.msb_inspect_fails" 2>/dev/null || echo 0)
    if [ "$_inspect_fails" -lt "${STUB_MSB_INSPECT_FAIL_TIMES:-0}" ]; then
      echo $((_inspect_fails + 1)) >"$STUBDIR/.msb_inspect_fails"
      echo "error: stub inspect failure" >&2
      exit 1
    fi
    # STUB_MSB_INSPECT_MODE serves the real observed `msb inspect --format json` shape
    # for a sandbox created by acq (msb 0.7.7): `.active_config.mounts[]` with
    # {type, guest, host, options:{readonly,...}}. Modes: ro-ok (host-config mount is
    # the read-only Bind of acq's host config dir), rw (readonly false), missing (no
    # host-config mount), dup (two mounts at the guest path), overlap-rw (a writable
    # mount above the guest path), wrong-host (read-only Bind of another directory),
    # not-bind (type is not Bind), null (active_config null; STUB_MSB_INSPECT_NULL_TIMES=N
    # makes only the first N answers null), badjson, noshape (mounts is not a list).
    if [ -n "${STUB_MSB_INSPECT_MODE:-}" ]; then
      _sb="${2:-}"
      _sum=$(printf '%s' "$_sb" | cksum | cut -d' ' -f1)
      _safe=$(printf '%s' "$_sb" | tr -c 'A-Za-z0-9._-' '_')
      _cfg="${ACQ_PROVENANCE_DIR}/msb/${_safe}.${_sum}.config"
      _mode="$STUB_MSB_INSPECT_MODE"
      if [ "$_mode" = "null" ] || [ -n "${STUB_MSB_INSPECT_NULL_TIMES:-}" ]; then
        _nulls=$(cat "$STUBDIR/.msb_inspect_nulls" 2>/dev/null || echo 0)
        if [ "$_mode" = "null" ] || [ "$_nulls" -lt "${STUB_MSB_INSPECT_NULL_TIMES:-0}" ]; then
          echo $((_nulls + 1)) >"$STUBDIR/.msb_inspect_nulls"
          printf '{"name":"%s","config":{"spec":{"mounts":null}},"active_config":null}\n' "$_sb"
          exit 0
        fi
        [ "$_mode" = "null" ] && _mode=ro-ok
      fi
      [ "$_mode" = "badjson" ] && { printf 'this is not json {{\n'; exit 0; }
      python3 - "$_mode" "$_sb" "$_cfg" "${ACQ_HOST_CONFIG_GUEST_DIR:-/var/lib/acq/host}" <<'PYSTUB'
import json, sys
mode, name, cfg, guest = sys.argv[1:5]
def mount(g, h, ro, typ="Bind"):
    return {"type": typ, "guest": g, "host": h,
            "options": {"readonly": ro, "noexec": False, "nosuid": False, "nodev": False},
            "follow_root_symlinks": False, "host_permissions": "private",
            "stat_virtualization": "strict", "quota_mib": None}
ws = mount("/tmp/ws", "/tmp/ws", False)
prov = mount("/var/lib/acq/provider-input", "/tmp/prov", True)
hcfg = mount(guest, cfg, True)
mounts = [ws, prov, hcfg]
if mode == "rw": mounts = [ws, prov, mount(guest, cfg, False)]
elif mode == "missing": mounts = [ws, prov]
elif mode == "dup": mounts = [ws, prov, hcfg, mount(guest, cfg, True)]
elif mode == "overlap-rw": mounts = [ws, prov, hcfg, mount("/var/lib/acq", "/tmp/other", False)]
elif mode == "wrong-host": mounts = [ws, prov, mount(guest, "/tmp/some/other/dir", True)]
elif mode == "not-bind": mounts = [ws, prov, mount(guest, cfg, True, typ="Named")]
elif mode == "noshape": mounts = {"unexpected": True}
d = {"name": name, "config": {"spec": {"mounts": None}, "mounts": mounts},
     "active_config": {"mounts": mounts}}
print(json.dumps(d))
PYSTUB
      exit 0
    fi
    [ -f "$STUBDIR/.msb_inspect_json" ] && cat "$STUBDIR/.msb_inspect_json" ;;
  list|ls)
    [ "${STUB_MSB_LIST_FAIL:-0}" = "1" ] && exit 1
    # `msb list --running -q` (running-state probe, ADR-0017 stopped detection):
    # emit the RUNNING fixture if the caller asked for --running, else the full
    # existence fixture. A test that wants a sandbox to appear STOPPED plants it
    # in .msb_sandbox_list (exists) but NOT in .msb_running_list (not running).
    _want_running=0
    for a in "$@"; do [ "$a" = "--running" ] && _want_running=1; done
    # STUB_MSB_LIST_FAIL_RUNNING=1 fails only the `--running` listing (the one
    # that tells acq which sandboxes to offer a restart after a key rotation).
    if [ "$_want_running" = "1" ] && [ "${STUB_MSB_LIST_FAIL_RUNNING:-0}" = "1" ]; then exit 1; fi
    if [ "$_want_running" = "1" ]; then
      [ -f "$STUBDIR/.msb_running_list" ] && cat "$STUBDIR/.msb_running_list"
    else
      [ -f "$STUBDIR/.msb_sandbox_list" ] && cat "$STUBDIR/.msb_sandbox_list"
    fi ;;
  exec)
    snippet=""; prev=""
    for a in "$@"; do [ "$prev" = "-c" ] && { snippet="$a"; break; }; prev="$a"; done
    # `opencode --version` postinstall functionality probe (bare argv). Default
    # broken (exit 1) so the postinstall path runs; STUB_OPENCODE_OK=1 or a
    # planted .opencode_fixed marker (written by a successful postinstall.mjs
    # below) makes it succeed.
    case " $* " in
      *" opencode --version "*)
        if [ "${STUB_OPENCODE_OK:-0}" = "1" ] || [ -f "$STUBDIR/.opencode_fixed" ]; then
          printf 'opencode 1.18.12\n'; exit 0
        fi
        exit 1 ;;
    esac
    case "$snippet" in
      *"ACQ_ADR0030_IMAGE_DIAGNOSTIC=1"*)
        if [ "${STUB_IMAGE_CONTRACT:-present}" = "missing" ]; then
          printf '  ok: HOME is /home/agent\n'
          printf '  ok: running as agent user\n'
          printf '  ok: /nix exists\n'
          printf '  warning: devenv is not on PATH\n'
          printf '           fix: install devenv in the base image or a create-time kit\n'
          printf '  warning: no shell startup hook for ~/.rc.d found\n'
          printf '           fix: source ~/.rc.d snippets from shell startup in deterministic order\n'
          printf '  summary: 2 warning(s); diagnostics only, create/run are not blocked\n'
        else
          printf '  ok: HOME is /home/agent\n'
          printf '  ok: running as agent user\n'
          printf '  ok: /nix exists\n'
          printf '  ok: nix is on PATH\n'
          printf '  ok: devenv is on PATH\n'
          printf '  ok: direnv is on PATH\n'
          printf '  ok: /home/agent is writable\n'
          printf '  ok: passwordless sudo probe works\n'          printf '  ok: ~/.rc.d exists\n'
          printf '  ok: shell startup references ~/.rc.d\n'
          printf '  summary: 0 warning(s); diagnostics only, create/run are not blocked\n'
        fi
        exit 0 ;;
      *"echo ok"*) printf 'ok\n' ;;
      *'%{http_code}'*)
        # Match check_key's `<http_code>|<curl_exit>` shape (see the sbx stub).
        if [ "${STUB_KEY_UNREACHABLE:-0}" = "1" ]; then
          printf '000|56'
        else
          printf '%s|0' "${STUB_KEY_STATUS:-200}"
        fi ;;
      *"postinstall.mjs"*) touch "$STUBDIR/.opencode_fixed"; exit 0 ;;
      # The ensure-agent-user block is one big `sh -c` (useradd/mkdir/chown + a
      # `su agent … test -w /home/agent` writability check). Match it FIRST (it
      # also contains `command -v useradd`, which the generic command-v case
      # below would otherwise swallow). STUB_HOME_NOT_WRITABLE=1 models an
      # unwritable home so the block exits 1 and provision must abort.
      *"test -w /home/agent"*)
        [ "${STUB_HOME_NOT_WRITABLE:-0}" = "1" ] && exit 1 || exit 0 ;;
      # The agent login-shell setup block: passwd-shell sync + the
      # acq-login-profile bridge. Matched by its marker string BEFORE the
      # generic command-v / getent arms (the block contains both).
      *"acq-login-profile"*) exit 0 ;;
      # The passwd-shell read the session paths (shell/attach) run. Unset
      # STUB_AGENT_PASSWD_SHELL models an absent agent entry (exit 1, session
      # falls back to /bin/sh), matching the marker-read convention below.
      *"getent passwd agent"*)
        [ -n "${STUB_AGENT_PASSWD_SHELL+x}" ] || exit 1
        printf '%s\n' "$STUB_AGENT_PASSWD_SHELL" ;;
      # The host-side bash probe deciding the agent's passwd shell.
      # Default PRESENT (the default image ships bash); STUB_GUEST_BASH=0
      # models a bash-less base. MUST precede the generic command-v arm.
      *"command -v bash"*)
        [ "${STUB_GUEST_BASH:-1}" = "0" ] && exit 1 || printf '/bin/bash\n' ;;
      # ADR-0035 readonly mount probe. The 0711 mount root is traversable, not
      # listable: known 0555 payload paths remain executable without directory
      # read permission. A writable mount must still be rejected.
      *"test -d '/var/lib/acq/host'"*)
        [ "${STUB_HOST_CONFIG_MOUNT:-1}" = "0" ] && exit 1 || exit 0 ;;
      *".acq-ro-probe"*)
        [ "${STUB_HOST_CONFIG_WRITABLE:-0}" = "1" ] && exit 2 || exit 0 ;;
      # `command -v <agent>` (agent-presence probe): controllable so the install
      # path can be exercised. By default the agent is ABSENT (exit 1) so install
      # runs; STUB_AGENT_PRESENT=1 makes it "present" (skips install). The prereq
      # `command -v node/git/curl/...` checks stay "present" (exit 0).
      *"command -v 'opencode'"*|*"command -v 'claude'"*|*"command -v 'shell'"*)
        [ "${STUB_AGENT_PRESENT:-0}" = "1" ] && exit 0 || exit 1 ;;
      # ADR-0021 ssh-agent forwarding: the `_acq_msb_check_socat` probe runs
      # `command -v socat` in the guest. Model the DEFAULT image as having socat
      # (exit 0); STUB_SOCAT_PRESENT=0 forces a MISS (exit 1) so the missing-socat
      # branch (warn + skip the bridge) can be exercised. This arm MUST precede
      # the generic `command -v` arm below, which would otherwise report every
      # tool (socat included) as present and make STUB_SOCAT_PRESENT inert.
      *"command -v socat"*)
        [ "${STUB_SOCAT_PRESENT:-1}" = "0" ] && exit 1 || exit 0 ;;
      # ADR-0021: the in-guest socat bridge (`nohup socat UNIX-LISTEN:…
      # VSOCK-CONNECT:2:<port>`) started by _acq_msb_start_ssh_agent_bridge.
      # Model a successful bridge start (exit 0). Match BEFORE the generic cases.
      *"socat UNIX-LISTEN"*) exit 0 ;;
      # ADR-0021: the forwarded-agent liveness probe run by
      # _acq_msb_warn_if_agent_unreachable. The probe reads BOTH ssh-add's exit
      # code AND its message, because the reboot dead-bridge case and a healthy
      # empty keyring BOTH exit 1 — only the text disambiguates them (real
      # ssh-add: dead backend => exit 1 "...communication with agent failed";
      # empty keyring => exit 1 "The agent has no identities."; missing socket =>
      # exit 2 "Error connecting to agent..."). The guest command runs
      # `ssh-add -l 2>&1`, folding stderr into stdout, so the message is on the
      # msb-exec STDOUT that acq captures — model that by emitting EVERY message
      # to STDOUT here (the stub's stdout == the outer msb-exec stdout).
      #   default                       -> exit 0, "<key>"          (has keys; quiet)
      #   STUB_AGENT_NO_KEYS=1          -> exit 1, "no identities"  (empty; quiet)
      #   STUB_AGENT_UNREACHABLE=1      -> exit 1, "communication with agent failed"
      #                                     (the reboot dead-bridge case; WARN)
      #   STUB_AGENT_NO_SOCKET=1        -> exit 2, "Error connecting to agent"
      #                                     (socket path gone; WARN)
      # The probe retries up to 3x then does a final `ssh-add -l`; every attempt
      # hits this same arm, so a stable knob yields a stable classification. This
      # arm MUST precede the generic `command -v` catch-all so `command -v ssh-add`
      # (probed first, present by default) is unaffected while the -l probe is
      # controllable.
      *"ssh-add -l"*)
        if [ "${STUB_AGENT_UNREACHABLE:-0}" = "1" ]; then
          printf 'error fetching identities: communication with agent failed\n'; exit 1
        elif [ "${STUB_AGENT_NO_SOCKET:-0}" = "1" ]; then
          printf 'Error connecting to agent: No such file or directory\n'; exit 2
        elif [ "${STUB_AGENT_NO_KEYS:-0}" = "1" ]; then
          printf 'The agent has no identities.\n'; exit 1
        else
          printf '256 SHA256:stubkey stub@host (ED25519)\n'; exit 0
        fi ;;
      *"command -v"*) : ;;          # prereqs "present" (empty missing set)
      *"test -f "*) exit 1 ;;       # markers absent
      *"test -s "*) exit 0 ;;       # copied files present
      # ADR-0035 stores agent/workspace/ssh-auth-sock/kit-env on the host. Test
      # knobs are seeded there by seed_host_config, so no guest marker arm remains.
      *) : ;;
    esac ;;
  ssh)
    # `msb ssh authorize …` is logged (above) and is a no-op. `msb ssh serve …`
    # is BACKGROUNDED by acq, which then probes it with kill -0 after a settle
    # window to confirm the listener came up; stay alive past that window so the
    # publish path sees a healthy serve (STUB_MSB_SERVE_DIE=1 models a serve that
    # dies immediately, e.g. bind failure). A plain `msb ssh` is a no-op.
    case "${2:-}" in
      serve)
        [ "${STUB_MSB_SERVE_DIE:-0}" = "1" ] && exit 1
        # Stay alive just past acq's liveness settle window so the kill -0 probe
        # sees a healthy listener, then exit. Detach stdout/stderr FIRST so this
        # backgrounded child never holds the harness's capture pipe open (a
        # lingering fd here blocks the parent's output read → CI hangs).
        exec >/dev/null 2>&1
        sleep "${STUB_MSB_SERVE_ALIVE:-0.6}" ;;
      *) : ;;
    esac ;;
  stop)
    # STUB_MSB_STOP_FAIL=1 models a `msb stop` that errors (e.g. the sandbox was
    # already stopped) so the `acq restart` best-effort-bounce path (N1) can be
    # exercised: the dispatcher must NOT abort and must still proceed to `start`.
    [ "${STUB_MSB_STOP_FAIL:-0}" = "1" ] && exit 1 || : ;;
  start)
    # STUB_MSB_START_FAIL=NAME makes `msb start NAME` fail (the sandbox restart
    # path after a key rotation).
    [ "${STUB_MSB_START_FAIL:-}" = "${2:-}" ] && [ -n "${2:-}" ] && exit 1
    # Model the real `msb start`, which re-reads the sandbox's persisted
    # `--secret ENV@HOST` bindings and REQUIRES the value to be present in the
    # host env. Record which of the bound secret env vars were present at start
    # time so a test can assert acq_backend_start exported them before starting.
    { [ -n "${USAI_API_KEY:-}" ] && printf 'USAI_API_KEY=present\n' >>"$CALLS"; } || true
    { [ -n "${GITHUB_TOKEN:-}" ] && printf 'GITHUB_TOKEN=present\n' >>"$CALLS"; } || true
    : ;;
  remove|rm)
    # STUB_MSB_RM_FAIL=1 models a failed `msb remove` (e.g. sandbox not found)
    # for the ADR-0022 terminate volume-cleanup matrix.
    [ "${STUB_MSB_RM_FAIL:-0}" = "1" ] && exit 1 || : ;;
  copy|cp) : ;;
  modify)
    if [ "${STUB_MSB_MODIFY_FAIL:-}" = "${2:-}" ]; then
      echo 'synthetic backend: restart required; no changes applied' >&2
      exit 1
    fi
    if [ "${STUB_MSB_MODIFY_RESTART_REQUIRED:-0}" = 1 ]; then
      case " $* " in *' --restart '*) ;; *) exit 1 ;; esac
      [ -n "${GITHUB_TOKEN:-}" ] || exit 1
    fi
    : ;;
  volume)
    # ADR-0022 derived-volume cleanup: `msb volume ls -q` lists names from the
    # fixture a test plants; `msb volume rm NAME` is logged (above) and no-ops.
    if [ "${2:-}" = "ls" ]; then
      [ -f "$STUBDIR/.msb_volume_list" ] && cat "$STUBDIR/.msb_volume_list"
    fi
    : ;;
  *) : ;;
esac
# Drain piped stdin ONLY for subcommands a real `msb` actually reads it on
# (a remote exec / ssh forwards stdin), and ONLY when stdin is not a TTY.
# Real msb never blocks on an interactive terminal here; draining a TTY would
# hang forever waiting for EOF when a test invokes `msb exec` foreground
# without redirecting stdin. Restricting to non-TTY still models a real remote
# exec consuming a PIPE, which is what surfaces the loop-stdin-consumption bug
# this guard exists for (a `while read … done <<heredoc` whose body calls msb).
case "$_msb_sub" in
  exec|ssh) [ -t 0 ] || cat >/dev/null 2>&1 || true ;;
esac
exit 0
MSBSTUB
  chmod +x "$STUBDIR/msb"

  # Stub `ssh` and `ssh-keygen` for the ADR-0015 post-hoc port path. Both log
  # every call to $CALLS. `ssh -N -L …` would normally block foregrounded; the
  # stub logs, opens a local listener for the requested -L host port, then stays
  # alive briefly so acq's liveness + listener probes see a HEALTHY forward. A
  # test that wants to model an immediately-dying forward sets STUB_SSH_DIE=1.
  # `ssh-keygen -f` writes throwaway key + .pub files so key setup proceeds.
  cat >"$STUBDIR/ssh" <<'SSHSTUB'
#!/usr/bin/env bash
_line="ssh"; for a in "$@"; do _line="$_line $a"; done
printf '%s\n' "$_line" >>"$CALLS"
[ "${STUB_SSH_DIE:-0}" = "1" ] && exit 1
_lspec=""; _prev=""
for a in "$@"; do [ "$_prev" = "-L" ] && { _lspec="$a"; break; }; _prev="$a"; done
_pid=""
if [ -n "$_lspec" ] && [ "${STUB_SSH_NO_LISTENER:-0}" != "1" ]; then
  _hport="${_lspec#127.0.0.1:}"
  _hport="${_hport%%:*}"
  python3 - "$_hport" <<'PY' >/dev/null 2>&1 &
import socket
import sys
import time
port = int(sys.argv[1])
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port))
s.listen(5)
end = time.time() + 5
while time.time() < end:
    s.settimeout(0.2)
    try:
        conn, _ = s.accept()
        conn.close()
    except socket.timeout:
        pass
s.close()
PY
  _pid="$!"
fi
trap '[ -z "$_pid" ] || { kill "$_pid" 2>/dev/null || true; wait "$_pid" 2>/dev/null || true; }; exit 0' TERM INT HUP
exec >/dev/null 2>&1
sleep "${STUB_SSH_ALIVE:-0.6}"
[ -z "$_pid" ] || { kill "$_pid" 2>/dev/null || true; wait "$_pid" 2>/dev/null || true; }
exit 0
SSHSTUB
  chmod +x "$STUBDIR/ssh"

  cat >"$STUBDIR/ssh-keygen" <<'KEYGENSTUB'
#!/usr/bin/env bash
_line="ssh-keygen"; for a in "$@"; do _line="$_line $a"; done
printf '%s\n' "$_line" >>"$CALLS"
# Emit throwaway key material at -f <path> so downstream authorize/forward runs.
# ONLY inside $STUBDIR: a stub must never write to host paths. This bit for
# real — a fixture `git commit` that forgot to disable signing made git invoke
# this stub via the host's gpg.format=ssh config, and the unguarded write
# clobbered the user's real ~/.ssh public key file. Refuse loudly instead so
# the offending test fails and gets fixed.
_f=""; _prev=""
for a in "$@"; do [ "$_prev" = "-f" ] && { _f="$a"; break; }; _prev="$a"; done
if [ -n "$_f" ]; then
  case "$_f" in
    "$STUBDIR"/*)
      mkdir -p "$(dirname "$_f")" 2>/dev/null || true
      printf 'STUB-PRIVATE-KEY\n' >"$_f"
      printf 'ssh-ed25519 AAAASTUBPUBKEY acq-msb\n' >"${_f}.pub"
      ;;
    *)
      printf 'ssh-keygen stub: refusing to write outside STUBDIR: %s\n' "$_f" >&2
      exit 1
      ;;
  esac
fi
exit 0
KEYGENSTUB
  chmod +x "$STUBDIR/ssh-keygen"

  PATH="$STUBDIR:$STUBDIR/transport:$PATH"
  export PATH CALLS STUBDIR
  # Adapter-only child shells source a backend without common.sh, but provisioning
  # still crosses the provider-input boundary. BASH_ENV sources a self-contained
  # definition rather than relying on Bash's exported-function import behavior.
  cat > "$STUBDIR/provider-input-boundary.sh" <<'BOUNDARY'
acq_provider_input_root() {
  local backend="${1:-}" name="${2:-}" safe_backend safe_name name_sum
  [ -n "$backend" ] && [ -n "$name" ] || return 1
  safe_backend=$(printf '%s' "$backend" | tr -c 'A-Za-z0-9._-' '_')
  safe_name=$(printf '%s' "$name" | tr -c 'A-Za-z0-9._-' '_')
  name_sum=$(printf '%s' "$name" | cksum 2>/dev/null | cut -d' ' -f1 2>/dev/null || echo 0)
  printf '%s/provider-input/%s/%s.%s\n' "$ACQ_PROVENANCE_DIR" "$safe_backend" "$safe_name" "$name_sum"
}
  acq_provider_input_prepare() {
     local root generation
     root=$(acq_provider_input_root "$1" "$2") || return 1
     mkdir -p "$root/generations" || return 1
     generation=$(mktemp -d "$root/generations/generation.test.XXXXXXXX") || return 1
     mkdir -p "$generation/models/providers" || return 1
     printf '%s\n' "$generation"
  }
  acq_provider_input_project() { acq_provider_input_prepare "$@" >/dev/null; }
  acq_provider_input_discard() { rm -rf -- "$3"; }
acq_provider_input_remove() {
  local backend="$1" name="$2" root parent expected_parent
  root=$(acq_provider_input_root "$backend" "$name") || return 1
  expected_parent="$ACQ_PROVENANCE_DIR/provider-input/$(printf '%s' "$backend" | tr -c 'A-Za-z0-9._-' '_')"
  parent=${root%/*}
  [ "$parent" = "$expected_parent" ] || return 1
  case "$root" in "$expected_parent"/*.*) ;; *) return 1 ;; esac
  [ ! -L "$root" ] || return 1
  [ -d "$parent" ] && [ ! -L "$parent" ] || return 1
  rm -rf -- "$root"
}
acq_provider_input_lock_acquire() {
  local root lock parent
  root=$(acq_provider_input_root "$1" "$2") || return 1
  parent=${root%/*}
  mkdir -p "$parent" || return 1
  lock="${root}.lock"
  # As the real lock: the exclusive owner-file create decides, not mkdir.
  mkdir "$lock" 2>/dev/null || return 1
  ( set -C; printf '%s\n' "$$" > "$lock/owner" ) 2>/dev/null || return 1
  printf '%s\n' "$lock"
}
acq_provider_input_lock_release() {
  case "${1:-}" in "$ACQ_PROVENANCE_DIR"/provider-input/*/*.lock) rm -f -- "$1/owner"; rmdir "$1" 2>/dev/null || true ;; *) return 1 ;; esac
}
  acq_provider_input_msb_mount() {
    local generation="$2" host_generation
    if command -v host_path >/dev/null 2>&1; then
      host_generation=$(host_path "$generation") || return 1
    else
      host_generation="$generation"
    fi
    printf '%s:%s/%s:ro\n' "$host_generation" "${ACQ_PROVIDER_INPUT_GUEST_DIR:-/var/lib/acq/provider-input}" "${generation##*/}"
  }
  acq_provider_input_guest_root() {
    local backend="$1" generation="$3"
    case "$backend" in
      sbx) printf '%s\n' "$generation" ;;
      msb) printf '%s/%s\n' "${ACQ_PROVIDER_INPUT_GUEST_DIR:-/var/lib/acq/provider-input}" "${generation##*/}" ;;
      *) return 1 ;;
    esac
  }
  acq_provider_input_sbx_mount() { printf '%s:ro\n' "$2"; }
_acq_provider_input_guardian_start() { _ACQ_PROVIDER_INPUT_GUARDIAN_PID=$$; export _ACQ_PROVIDER_INPUT_GUARDIAN_PID; }
_acq_provider_input_guardian_stop() { _ACQ_PROVIDER_INPUT_GUARDIAN_PID=''; }
_acq_provider_input_guardian_signal_children() { return 0; }
BOUNDARY
  cat > "$STUBDIR/bash-env" <<BASH_ENV
. "$STUBDIR/provider-input-boundary.sh"
BASH_ENV
  export BASH_ENV="$STUBDIR/bash-env"
  # Keep acq's post-background liveness probe fast in tests (real default is 1s).
  # The stubbed serve/ssh children outlive this window; failure tests still model
  # a dead child or absent listener explicitly.
  export ACQ_MSB_SERVE_SETTLE="0.1" ACQ_MSB_FORWARD_SETTLE="0.1"
  # Make the create-time host-port contention probe (ADR-0034) deterministic and
  # socket-free: every port reports FREE unless a test names it in
  # ACQ_MSB_HOST_PORTS_BUSY. Without this the verdict would depend on what the
  # developer's machine happens to be listening on, so a chosen ephemeral port
  # could be reported busy and turn a green suite red on one host only.
  export ACQ_MSB_HOST_PROBE_STUB=1
  # Export ACQ_SCRIPT_DIR so acq can locate its backends.
  export ACQ_SCRIPT_DIR="$REPO_ROOT"
  # Force the acq secret store to a throwaway file backend (never touch the real
  # OS keychain in tests). On Windows ACQ_SECRET_STORE_DIR alone only relocates
  # the DPAPI files, so the file backend is forced explicitly; tests of the
  # keychain and DPAPI backends unset it.
  export ACQ_SECRET_STORE_DIR="$STUBDIR/secrets"
  export ACQ_SECRET_FORCE_FILE=1
  # Force acq's state dir (ssh keys, port PIDs — ADR-0015) under the throwaway
  # STUBDIR so tests never write to the real ~/.local/state/acq.
  export ACQ_STATE_DIR="$STUBDIR/state"
  # Isolate the host-side kit-bundle provenance store to this
  # test's temp dir so provenance reads/writes never touch the real XDG state.
  export ACQ_PROVENANCE_DIR="$STUBDIR/provenance"
  # The XDG cache and the two kit caches go under the stub home too (the bats
  # helper points HOME at "$STUBDIR/home"). A developer who exports
  # XDG_CACHE_HOME or a kit-cache path would otherwise have the suite write
  # generated kits (for example sbx startup-barrier specs) into their real
  # ~/.cache. Each value is what acq derives from that HOME with nothing set,
  # so tests of the default paths still see the defaults; a test of the
  # fallback itself unsets the variable it exercises.
  export XDG_CACHE_HOME="$STUBDIR/home/.cache"
  export ACQ_SBX_KIT_CACHE="$XDG_CACHE_HOME/acq/sbx-kits"
  export ACQ_MSB_KIT_CACHE="$XDG_CACHE_HOME/acq/kits"
  # Neutralize the developer's real kit customizations: an inherited
  # ACQ_EXTRA_KITS changes _build_kit_list's output, making local test runs
  # diverge from CI.
  # Tests that exercise extras set these themselves.
  unset ACQ_EXTRA_KITS ACQ_EXTRA_KIT_SOURCES
}

cleanup_stubs() { [ -n "${STUBDIR:-}" ] && { chmod -R u+w "$STUBDIR" 2>/dev/null || true; rm -rf "$STUBDIR"; }; }

# Source acq for its functions (ACQ_SOURCE_ONLY guard).
# shellcheck disable=SC1090
load_acq() {
  ACQ_SOURCE_ONLY=1 . "$ACQ"
  export ACQ_TEST_PATTERNS_REF="$PATTERNS_KIT_REF"
  # Also load the sbx adapter since acq_resolve_backend would normally do it.
  # shellcheck source=acq.backends/sbx.sh
  . "${REPO_ROOT}/acq.backends/sbx.sh"
  # Build the kit list (normally called by acq_resolve_backend).
  _build_kit_list
  # Do NOT `set +e` here (the pre-ADR-0025 bespoke runner did): bats detects a
  # failing command via errexit inherited into the @test body, so disabling it
  # in setup() makes every assertion in the suite pass vacuously.
}

# Seed host-authoritative config values for session-path tests. Unset knobs model
# absent keys and exercise the adapter's documented fallbacks.
seed_host_config() {
  local backend="${1:-msb}" name="${2:-}"
  [ -n "$name" ] || return 0
  command -v acq_host_config_write >/dev/null 2>&1 || return 0
  [ -n "${STUB_RECORDED_AGENT+x}" ] && acq_host_config_write "$backend" "$name" agent "$STUB_RECORDED_AGENT"
  [ -n "${STUB_RECORDED_WORKSPACE+x}" ] && acq_host_config_write "$backend" "$name" workspace "$STUB_RECORDED_WORKSPACE"
  [ -n "${STUB_RECORDED_SSH_AUTH_SOCK+x}" ] && acq_host_config_write "$backend" "$name" ssh-auth-sock "$STUB_RECORDED_SSH_AUTH_SOCK"
  [ -n "${STUB_RECORDED_KIT_ENV+x}" ] && acq_host_config_write "$backend" "$name" kit-env "$STUB_RECORDED_KIT_ENV"
  return 0
}
export -f seed_host_config 2>/dev/null || true
