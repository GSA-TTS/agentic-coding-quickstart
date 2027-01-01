#!/bin/bash
#
# acq.backends/sbx.sh — sbx backend adapter for acq
#
# Implements the adapter contract defined in
# docs/adr/0010-acq-pluggable-backends.md ("Adapter contract"). Each
# acq_backend_* function maps the acq contract to the sbx CLI.
#
# ---------------------------------------------------------------------------
# Neutral-kit consumption (Phase 2 / 1.2.x)
# ---------------------------------------------------------------------------
# Kits are now authored in the neutral hybrid/v1 vocabulary (acq-kits/ in the
# patterns repo). sbx cannot consume that schema natively (it expects its own
# schemaVersion "2" spec), so this adapter fetches each neutral kit and uses
# kit-translate.sh to SYNTHESIZE an equivalent sbx-v2 kit directory locally,
# then hands the local dir to `sbx --kit` / `sbx kit add`. The payloads and
# behavior are carried verbatim, so the observable result for an sbx user is
# identical to Phase 1. See docs/adr/0011-msb-backend-and-neutral-kits.md.

# Capability flags (per the ADR-0010 contract). common.sh may gate features on
# these once multiple backends coexist.
# shellcheck disable=SC2034
ACQ_BACKEND_NAME="sbx"
# shellcheck disable=SC2034
ACQ_BACKEND_SUPPORTS_PORT_FORWARD=1
# shellcheck disable=SC2034
ACQ_BACKEND_SUPPORTS_SNAPSHOTS=0
# shellcheck disable=SC2034
ACQ_BACKEND_CAN_RESUME=1
# shellcheck disable=SC2034
ACQ_BACKEND_SUPPORTS_CREDENTIAL_REWRITE=1

# Shared agent catalog for consistent agent tokens and image names. common.sh
# normally sources this, but some tests source this adapter directly; guard so
# a re-source is cheap and so the
# catalog helpers (acq_is_known_agent, …) are always defined.
if ! command -v acq_is_known_agent >/dev/null 2>&1; then
  # shellcheck source=acq.backends/agents.sh
  . "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/agents.sh"
fi
# Absolute-only XDG/HOME resolution, for the same reason.
if ! command -v acq_xdg_dir >/dev/null 2>&1; then
  # shellcheck source=acq.backends/userdirs.sh
  . "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/userdirs.sh"
fi

USAI_PROVIDER_HOST="${USAI_PROVIDER_HOST:-api.gsa.usai.gov}"
USAI_PROVIDER_BIND_HOSTS="${USAI_PROVIDER_BIND_HOSTS:-$USAI_PROVIDER_HOST}"
USAI_PROVIDER_KEY_ENV="${USAI_PROVIDER_KEY_ENV:-USAI_API_KEY}"
USAI_PROVIDER_MODELS_URL="${USAI_PROVIDER_MODELS_URL:-https://${USAI_PROVIDER_HOST}/api/v1/models}"

# Minimum sbx version required.
#
# Bumped 0.38.0 -> 0.39.0: acq exports the guest-visible workspace markers
# (ACQ_WORKSPACE, and ACQ_CLONE under --clone; ADR-0027) through
# `sbx create --env`, and `-e`/`--env` first exists in sbx 0.39.0. The markers
# ride EVERY create with a workspace, not just --clone, and sbx rejects an
# unknown flag outright — so on 0.38.x this fails the whole create, not just
# the marker. Gating the flag instead would leave a floor-compliant user with
# kits that silently do nothing, which is what the markers were added to fix.
#
# Bumped 0.35.0 -> 0.38.0: the neutral-kit translator emits the sbx **v2 kit
# grammar**, which only sbx >= 0.38.0 accepts. On 0.37.x the v2 fields are not
# understood and sbx fails with a RAW decode error (e.g. `field permissions not
# found`) instead of a version message — an opaque, self-inflicted mismatch. A
# real floor here makes that self-diagnosing: acq refuses up front rather than
# letting a create fail deep inside sbx's kit decoder. (0.35.0 was originally
# required so `sbx kit add` recreated the sandbox preserving state; the
# v2-grammar requirement supersedes that.)
MIN_SBX_VERSION="0.39.0"

# Max seconds to wait for `sbx exec` to become usable.
ACQ_EXEC_READY_TIMEOUT="${ACQ_EXEC_READY_TIMEOUT:-60}"

# Max seconds to wait for acq's final startup marker after `sbx create` returns.
ACQ_SBX_STARTUP_BARRIER_TIMEOUT="${ACQ_SBX_STARTUP_BARRIER_TIMEOUT:-60}"

# Guest-visible marker written by the final acq-generated startup kit. Because
# sbx dispatches background startup commands without waiting, this only gates
# non-background startup commands that appear before acq's barrier kit.
ACQ_SBX_STARTUP_BARRIER_PATH="/tmp/acq/startup-complete"

# Absolute path where the usai-provider kit stages its OpenCode config.
USAI_KIT_CONFIG_PATH="/home/agent/usai-config/opencode.jsonc"

# Where synthesized sbx-v2 kits (translated from the neutral hybrid/v1 kits)
# are materialized for this run. The resolver runs outside the expansion: a
# failing command substitution in an assignment would trip errexit while this
# file is sourced.
_acq_ud=$(acq_xdg_dir XDG_CACHE_HOME .cache) || _acq_ud=""
ACQ_SBX_KIT_CACHE="${ACQ_SBX_KIT_CACHE:-${_acq_ud:+$_acq_ud/acq/sbx-kits}}"
unset _acq_ud

# Module-scope flag: set to 1 once the ssh-agent trust-boundary notice has been
# printed, so it appears at most once per process. See ADR-0021.
_ACQ_SBX_SSH_AGENT_NOTICE_SHOWN=0

# Module-scope flag: set to 1 once the ADR-0022 custom-image (--template) notice
# has been printed, so it appears at most once per process.
_ACQ_SBX_IMAGE_NOTICE_SHOWN=0
_ACQ_SBX_ATTEMPT_GENERATION=""
_ACQ_SBX_ATTEMPT_PYTHON=""
_ACQ_SBX_ATTEMPT_ACTIVE=""
_ACQ_SBX_CREATE_STARTED=""

_acq_sbx_cleanup_uncreated_attempt() {
  [ -n "${_ACQ_SBX_ATTEMPT_ACTIVE:-}" ] || return 0
  if [ -z "${_ACQ_SBX_CREATE_STARTED:-}" ] || _acq_sbx_confirm_absent "${_ACQ_SBX_ATTEMPT_NAME:-}"; then
    acq_provider_input_discard sbx "$_ACQ_SBX_ATTEMPT_NAME" "$_ACQ_SBX_ATTEMPT_GENERATION" "$_ACQ_SBX_ATTEMPT_PYTHON" || true
  fi
  _ACQ_SBX_ATTEMPT_GENERATION=""
  _ACQ_SBX_ATTEMPT_PYTHON=""
  _ACQ_SBX_ATTEMPT_ACTIVE=""
  _ACQ_SBX_CREATE_STARTED=""
}

# ---------------------------------------------------------------------------
# Version comparison
# ---------------------------------------------------------------------------

version_ge() {
  local a="$1" b="$2" i a_part b_part
  local -a a_arr b_arr
  IFS='.' read -r -a a_arr <<EOF
$a
EOF
  IFS='.' read -r -a b_arr <<EOF
$b
EOF
  for i in 0 1 2; do
    a_part=${a_arr[i]:-0}; b_part=${b_arr[i]:-0}
    a_part=${a_part%%[!0-9]*}; b_part=${b_part%%[!0-9]*}
    a_part=${a_part:-0}; b_part=${b_part:-0}
    if [ "$a_part" -gt "$b_part" ]; then echo 0; return; fi
    if [ "$a_part" -lt "$b_part" ]; then echo 1; return; fi
  done
  echo 0
}

# ---------------------------------------------------------------------------
# acq_backend_check_version — sbx presence + version floor ONLY; fail closed
# ---------------------------------------------------------------------------
# Kept separate from acq_backend_prepare so verbs that only touch existing
# sandbox state can be guarded with the cheap check. On sbx the two are currently
# the same work (there is no host-readiness probe here), but the split keeps the
# adapter contract identical across backends — acq calls check_version on
# state-touching verbs and prepare on provisioning verbs. See ADR-0032.
acq_backend_check_version() {
  if ! command -v sbx >/dev/null 2>&1; then
    echo "error: sbx CLI not found on PATH. Install sbx >= $MIN_SBX_VERSION." >&2
    echo "       See README.md (Step 2: Install sbx CLI)." >&2
    exit 1
  fi

  local raw current
  raw=$(sbx version 2>/dev/null || true)
  current=$(printf '%s\n' "$raw" | grep -oE 'v?[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n1 | sed 's/^v//')

  if [ -z "$current" ]; then
    echo "acq: warning: could not determine sbx version (need >= $MIN_SBX_VERSION); continuing." >&2
    return 0
  fi

  if [ "$(version_ge "$current" "$MIN_SBX_VERSION")" -ne 0 ]; then
    echo "error: acq requires sbx >= $MIN_SBX_VERSION, but found $current." >&2
    echo "       acq sets the guest workspace markers with 'sbx create --env'," >&2
    echo "       and --env first exists in sbx 0.39.0; an older sbx rejects the" >&2
    echo "       unknown flag and fails the whole create." >&2
    echo "       sbx >= 0.38.0 is also required because acq's neutral-kit" >&2
    echo "       translator emits the sbx v2 kit grammar, which older sbx builds" >&2
    echo "       reject with an opaque decode error (e.g. 'field permissions not" >&2
    echo "       found') rather than a version message." >&2
    echo "       Upgrade sbx (see README.md, Step 2) and retry." >&2
    exit 1
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_prepare — sbx version floor check
# ---------------------------------------------------------------------------

acq_backend_prepare() {
  acq_backend_check_version
}

# ---------------------------------------------------------------------------
# acq_backend_exists — check if a named sandbox exists
# ---------------------------------------------------------------------------

acq_backend_exists() {
  local listed
  listed=$(sbx ls -q 2>/dev/null) || return 1
  _acq_list_has_line "$1" "$listed"
}

# Return success only when sbx successfully lists sandboxes and NAME is absent.
# A failed list probe is indeterminate and must never authorize projection
# replacement or cleanup.
_acq_sbx_confirm_absent() {
  local name="$1" listed
  listed=$(sbx ls -q 2>/dev/null) || return 1
  # A name that cannot appear as one listed line cannot be confirmed absent:
  # treat it as indeterminate, never as permission to clean up.
  _acq_name_is_one_line "$name" || return 1
  ! _acq_list_has_line "$name" "$listed"
}

# ---------------------------------------------------------------------------
# Ensure kit source prefixes are on sbx's kit.allowedSources allowlist.
# ---------------------------------------------------------------------------

_acq_sbx_kit_sources_manual_hint() {
  local reason="$1" cmd cur
  echo "acq: warning: $reason." >&2
  # KIT_SOURCE_PREFIXES can legitimately be empty (every trusted source removed, or
  # _build_kit_list not run yet); on bash 3.2 a bare "${arr[@]}" of an empty array is
  # an unbound-variable error under set -u, so it is expanded with the ${arr[@]+...}
  # guard everywhere.
  if command -v jq >/dev/null 2>&1; then
    cur=$(sbx settings get kit.allowedSources 2>/dev/null || true)
    printf '%s' "$cur" | jq -e 'type == "array"' >/dev/null 2>&1 || cur='["docker.io/"]'
    cmd=$(printf '%s' "$cur" | jq -c --args \
      'reduce $ARGS.positional[] as $p (.; if index($p) then . else . + [$p] end)' \
      ${KIT_SOURCE_PREFIXES[@]+"${KIT_SOURCE_PREFIXES[@]}"} 2>/dev/null)
  fi
  if [ -z "${cmd:-}" ]; then
    local _acc='["docker.io/"' _p
    for _p in ${KIT_SOURCE_PREFIXES[@]+"${KIT_SOURCE_PREFIXES[@]}"}; do
      _acc="$_acc,\"$_p\""
    done
    cmd="$_acc]"
  fi
  echo "      If kit resolution fails, review the current value and run:" >&2
  echo "        sbx settings set kit.allowedSources $(_acq_sbx_sh_quote "$cmd")" >&2
}

# _acq_sbx_sh_quote VALUE — VALUE as one single-quoted shell word (each ' is
# written as '\''), so a printed recovery command pastes back intact whatever
# the JSON holds.
_acq_sbx_sh_quote() {
  printf "'%s'" "$(printf '%s' "${1:-}" | sed "s/'/'\\\\''/g")"
}

# _acq_sbx_prefix_remains PREFIX REPO — true when a source that stays trusted
# once REPO is removed still needs PREFIX: the pinned control plane (always
# trusted independently of discovery registration), another registry entry, or an
# ACQ_EXTRA_KIT_SOURCES grant. GitHub ignores letter case, so prefixes compare
# ASCII-lower-cased.
_acq_sbx_prefix_remains() {
  local key cp_key remaining
  key=$(_acq_ascii_lower "$1")
  cp_key=$(_acq_ascii_lower "$(_acq_kit_source_owner_prefix "$ACQ_KIT_SOURCE_DEFAULT_REPO")")
  [ "$key" != "$cp_key" ] || return 0
  remaining=$(acq_kit_source_prefixes "$2") || remaining=""
  printf '%s\n' "$remaining" | LC_ALL=C tr '[:upper:]' '[:lower:]' | grep -Fxq -- "$key"
}

# acq_backend_kit_source_revoked REPO — a trusted kit source was removed. sbx's
# kit.allowedSources is owner-granular (host/owner/) and _acq_sbx_ensure_kit_sources_allowed
# only ever UNIONS, so a revoked source stayed fetchable until the setting was
# edited by hand. Recompute against what REMAINS trusted once REPO is gone: the
# owner prefix is dropped only when nothing remaining still needs it
# (_acq_sbx_prefix_remains). Entries compare ASCII-lower-cased and every
# letter-case variant of the prefix is dropped with it, since sbx would honour
# any of them. Returns 0 only when the backend allowlist is verified to no
# longer grant a prefix nothing needs; any inability to read, write, or verify
# returns 1 with a recovery command, never a quiet 0.
acq_backend_kit_source_revoked() {
  local repo="${1:-}" prefix key current desired verify
  # shellcheck disable=SC2016  # $k is a jq variable, not a shell one
  local grants='any(.[]; type == "string" and ascii_downcase == $k)'
  [ -n "$repo" ] || return 0
  prefix=$(_acq_kit_source_owner_prefix "$repo")
  _acq_sbx_prefix_remains "$prefix" "$repo" && return 0
  key=$(_acq_ascii_lower "$prefix")
  if ! command -v sbx >/dev/null 2>&1 || ! command -v jq >/dev/null 2>&1; then
    _acq_sbx_kit_source_revoke_failed "$prefix" "sbx and jq are both needed to update kit.allowedSources"
    return 1
  fi
  current=$(sbx settings get kit.allowedSources 2>/dev/null) || current=""
  if ! printf '%s' "$current" | jq -e 'type == "array"' >/dev/null 2>&1; then
    _acq_sbx_kit_source_revoke_failed "$prefix" "could not read kit.allowedSources as a JSON array"
    return 1
  fi
  if ! printf '%s' "$current" | jq -e --arg k "$key" "$grants" >/dev/null 2>&1; then
    return 0
  fi
  desired=$(printf '%s' "$current" | jq -c --arg k "$key" \
    'map(select((type == "string" and ascii_downcase == $k) | not))' 2>/dev/null)
  if [ -z "$desired" ]; then
    _acq_sbx_kit_source_revoke_failed "$prefix" "could not compute the updated allowlist"
    return 1
  fi
  if ! sbx settings set kit.allowedSources "$desired" </dev/null >/dev/null 2>&1; then
    _acq_sbx_kit_source_revoke_failed "$prefix" "could not write kit.allowedSources" "$desired"
    return 1
  fi
  verify=$(sbx settings get kit.allowedSources 2>/dev/null) || verify=""
  if ! printf '%s' "$verify" | jq -e 'type == "array"' >/dev/null 2>&1; then
    _acq_sbx_kit_source_revoke_failed "$prefix" "could not read kit.allowedSources back after the update" "$desired"
    return 1
  fi
  if printf '%s' "$verify" | jq -e --arg k "$key" "$grants" >/dev/null 2>&1; then
    _acq_sbx_kit_source_revoke_failed "$prefix" "kit.allowedSources still lists it after the update" "$desired"
    return 1
  fi
  echo "acq: removed $prefix from sbx kit.allowedSources." >&2
  return 0
}

# _acq_sbx_kit_source_revoke_failed PREFIX REASON [DESIRED_JSON] — the loud half
# of the fail-closed contract: say what is still permitted and how to fix it.
_acq_sbx_kit_source_revoke_failed() {
  local prefix="$1" reason="$2" desired="${3:-}"
  echo "acq: error: $reason, so sbx kit.allowedSources still permits '$prefix'." >&2
  echo "     Revocation is NOT complete: the source stays registered because the sbx" >&2
  echo "     backend could still fetch kits from that owner." >&2
  if [ -n "$desired" ]; then
    echo "     Run:   sbx settings set kit.allowedSources $(_acq_sbx_sh_quote "$desired")" >&2
  else
    echo "     Review: sbx settings get kit.allowedSources   (remove '$prefix', then 'sbx settings set kit.allowedSources <json-array>')" >&2
  fi
  echo "     Then re-run: acq kit-source rm <repo>" >&2
}

_acq_sbx_ensure_kit_sources_allowed() {  local current desired

  if ! command -v jq >/dev/null 2>&1; then
    _acq_sbx_kit_sources_manual_hint "jq not found; cannot safely update the allowlist"
    return 0
  fi

  current=$(sbx settings get kit.allowedSources 2>/dev/null || true)

  if ! printf '%s' "$current" | jq -e 'type == "array"' >/dev/null 2>&1; then
    _acq_sbx_kit_sources_manual_hint "could not read kit.allowedSources as a JSON array"
    return 0
  fi

  desired=$(printf '%s' "$current" | jq -c --args \
    'reduce $ARGS.positional[] as $p (.; if index($p) then . else . + [$p] end)' \
    ${KIT_SOURCE_PREFIXES[@]+"${KIT_SOURCE_PREFIXES[@]}"} 2>/dev/null)
  if [ -z "$desired" ]; then
    _acq_sbx_kit_sources_manual_hint "failed to compute updated allowlist"
    return 0
  fi

  if [ "$(printf '%s' "$current" | jq -cS .)" = "$(printf '%s' "$desired" | jq -cS .)" ]; then
    return 0
  fi

  if sbx settings set kit.allowedSources "$desired" </dev/null >/dev/null 2>&1; then
    echo "acq: updated sbx kit.allowedSources to: $(printf '%s' "$desired" | jq -r '.[]' | tr '\n' ' ')" >&2
  else
    _acq_sbx_kit_sources_manual_hint "could not write kit.allowedSources"
  fi
}

# Warn (stderr, never stdout) when a neutral kit declares files[] entries with
# `readonly: true`. msb stages those from a read-only host mount; sbx has no
# equivalent yet, so the translated kit copies them into the guest, where a
# passwordless-sudo agent can rewrite them. This is the documented interim
# state (Option D) in docs/adr/0037-sbx-trusted-startup-parity.md; the kit still
# applies unchanged. Emitted once per translation, i.e. once per kit per
# create or kit-add. Silent for kits with no readonly files.
_acq_sbx_warn_readonly_files() {
  local kitdir="$1" spec ro_paths kname
  spec="${kitdir}/spec.yaml"
  [ -f "$spec" ] || return 0
  ro_paths=$(kit_spec_files "$spec" 2>/dev/null | awk -F'\t' '$5 == "true" { print $1 }' | tr '\n' ' ' | sed 's/ $//') || ro_paths=""
  [ -n "$ro_paths" ] || return 0
  kname=$(kit_spec_field "$spec" name 2>/dev/null || true)
  echo "acq(sbx): WARNING: kit '${kname:-unknown}' marks startup files readonly: ${ro_paths}" >&2
  echo "acq(sbx):   On sbx these are guest-resident copies with NO integrity guarantee" >&2
  echo "acq(sbx):   against a sudo guest (the agent can rewrite them). This is the" >&2
  echo "acq(sbx):   documented interim state in docs/adr/0037-sbx-trusted-startup-parity.md." >&2
  echo "acq(sbx):   The kit still applies. msb stages these files from a read-only host mount." >&2
}

# ---------------------------------------------------------------------------
# Neutral-kit → sbx-v2 translation
# ---------------------------------------------------------------------------
# Given a neutral kit ref (remote git+https or local dir), fetch it and
# synthesize a local sbx-v2 kit directory. Echoes the local sbx-v2 kit dir. A
# fetched kit that is already sbx-v2 (an extra kit authored for sbx) is used
# as-is after the same payload check. Any failure returns non-zero with no
# output, so callers never hand sbx a raw ref (see the fetch branch below).
_acq_sbx_translate_kit() {
  local kitref="$1" slug fetchdir kitdir out namespace
  # Offline/test escape hatch: pass the ref through unchanged. Used by the
  # offline unit harness (no network) and by any environment that pre-resolves
  # kits. Never set this in production — sbx would then receive a neutral
  # hybrid/v1 ref it cannot parse.
  if [ -n "${ACQ_SBX_KIT_PASSTHROUGH:-}" ]; then
    printf '%s\n' "$kitref"
    return 0
  fi
  # kit-translate.sh is sourced by common.sh, so this only fails in a broken
  # install. Fail closed rather than let sbx fetch the kit unchecked. The ref is
  # not named: kit_ref_display, which redacts it, lives in that same file.
  if ! command -v kit_translate_fetch >/dev/null 2>&1; then
    echo "acq(sbx): error: the kit translator is not loaded; not applying the kit." >&2
    return 1
  fi

  acq_require_base "sbx kit cache" "$ACQ_SBX_KIT_CACHE" || return 1
  slug=$(printf '%s' "$kitref" | tr -c 'A-Za-z0-9._-' '_')
  # Historical fetch/slug directories may be repositories. Preserve them and
  # publish only metadata-free payloads in a distinct namespace; never follow a
  # namespace symlink back into the old layout.
  namespace="${ACQ_SBX_KIT_CACHE}/fetch-payload-v2"
  fetchdir="${namespace}/${slug}"
  out="${ACQ_SBX_KIT_CACHE}/v2/${slug}"

  if { [[ "$kitref" == git+http* ]] && [ -L "$namespace" ]; } ||
      ! kitdir=$(kit_translate_fetch "$kitref" "$fetchdir"); then
    # Fail closed on every fetch failure. Handing the raw ref to sbx would let
    # sbx fetch and apply the kit itself, skipping acq's ref checks (no
    # credentials in the URL, a safe dir=, the fetched commit matching the pin)
    # and its payload checks. A plain network failure is not passed through
    # either: acq's built-in kits are neutral hybrid/v1 kits that sbx cannot
    # parse, so its own fetch could not apply them, and the msb adapter already
    # stops on any fetch failure. kit-translate.sh has printed the reason (and,
    # for a git failure, the credential-helper remedy). The offline harness
    # uses ACQ_SBX_KIT_PASSTHROUGH above instead.
    echo "acq(sbx): error: could not fetch kit; not applying: $(kit_ref_display "$kitref")" >&2
    return 1
  fi

  # Only translate kits that are neutral hybrid/v1. If the fetched kit is
  # already an sbx-v2 kit (an extra kit authored for sbx), pass its dir through.
  local schema
  schema=$(kit_spec_field "${kitdir}/spec.yaml" schemaVersion 2>/dev/null || true)
  case "$schema" in
    hybrid/v1)
      # Named through kit_ref_display only: the cache path is a slug of the raw
      # ref, so it would repeat anything the ref carries.
      acq_debug "translate(sbx): $(kit_ref_display "$kitref")"
      rm -rf "$out"
      kit_translate_to_sbx "$kitdir" "$out" >/dev/null || {
        # Fail closed: handing the raw ref to sbx would skip acq's payload checks.
        echo "acq(sbx): error: kit translation failed; not applying: $(kit_ref_display "$kitref")" >&2
        return 1
      }
      _acq_sbx_warn_readonly_files "$kitdir"
      printf '%s\n' "$out"
      ;;
    *)
      # Not a neutral kit (an sbx-v2 kit authored for sbx): use the fetched dir
      # as-is, after the same payload check the neutral path applies.
      if [ -d "$kitdir" ] && ! kit_tree_symlinks_within "$kitdir" "$kitdir"; then
        echo "acq(sbx): error: kit payload links outside the kit; not applying: $(kit_ref_display "$kitref")" >&2
        return 1
      fi
      printf '%s\n' "$kitdir"
      ;;
  esac
}

# Emit --kit flags for all kits (built-ins + extras), translating each neutral
# hybrid/v1 kit to a local sbx-v2 kit dir first. One token per line.
_acq_sbx_kit_flags() {
  local k local_kit
  for k in "${KITS[@]}"; do
    local_kit=$(_acq_sbx_translate_kit "$k") || return 1
    printf '%s\n%s\n' "--kit" "$local_kit"
  done
}

_acq_sbx_git_identity_kit() {
  command -v acq_host_git_identity_env >/dev/null 2>&1 || return 0
  command -v acq_host_git_global_config_env >/dev/null 2>&1 || return 0
  command -v _kit_yaml_quote >/dev/null 2>&1 || return 0
  local envrecs configrecs allrecs slug
  envrecs=$(acq_host_git_identity_env)
  configrecs=$(acq_host_git_global_config_env)
  allrecs=$(printf '%s\n%s\n' "$envrecs" "$configrecs" | sed '/^$/d')
  [ -n "$allrecs" ] || return 0
  slug=$(printf '%s' "$allrecs" | cksum | cut -d' ' -f1)

  acq_require_base "sbx kit cache" "$ACQ_SBX_KIT_CACHE" || return 1
  local dir="${ACQ_SBX_KIT_CACHE}/generated/git-identity-${slug}"
  mkdir -p "$dir"
  {
    printf 'schemaVersion: "2"\n'
    printf 'kind: mixin\n'
    printf 'name: acq-git-identity-%s\n' "$slug"
    printf 'displayName: ACQ Git Identity\n'
    printf 'description: Forward host git identity into the guest\n'
    # sbx-v2's real InstallCommand struct (confirmed live against sbx v0.43.0)
    # has NO env field — only command/user/description. Both envrecs (raw
    # GIT_* vars) and configrecs (ACQ_GIT_USER_*) go through the ONE
    # mechanism sbx-v2 actually supports for guest env: the top-level
    # `environment.variables` map, which sbx injects natively into every
    # phase, install included. The install command below then just reads
    # ACQ_GIT_USER_NAME/ACQ_GIT_USER_EMAIL from that same block — no
    # separate install-scoped env is needed or exists.
    if [ -n "$allrecs" ]; then
      printf 'environment:\n  variables:\n'
      printf '%s\n' "$allrecs" | while IFS= read -r rec; do
        [ -n "$rec" ] || continue
        printf '    %s: %s\n' "${rec%%=*}" "$(_kit_yaml_quote "${rec#*=}")"
      done
    fi
    if [ -n "$configrecs" ]; then
      printf 'setup:\n  install:\n    - command: |\n'
      printf '        [ -n "${ACQ_GIT_USER_NAME:-}" ] && git config --global user.name "$ACQ_GIT_USER_NAME" 2>/dev/null || true\n'
      printf '        [ -n "${ACQ_GIT_USER_EMAIL:-}" ] && git config --global user.email "$ACQ_GIT_USER_EMAIL" 2>/dev/null || true\n'
      printf '      description: %s\n' \
        "$(_kit_yaml_quote 'Apply the forwarded host git identity (from the environment.variables block above) to the guest global git config')"
    fi
  } >"$dir/spec.yaml"
  printf '%s\n' "$dir"
}

_acq_sbx_startup_barrier_kit() {
  local token="$1" dir
  acq_require_base "sbx kit cache" "$ACQ_SBX_KIT_CACHE" || return 1
  dir="${ACQ_SBX_KIT_CACHE}/generated/startup-barrier-${token}"
  mkdir -p "$dir"
  cat >"$dir/spec.yaml" <<EOF
schemaVersion: "2"
kind: mixin
name: acq-startup-barrier
displayName: ACQ Startup Barrier
description: Marks completion of prior non-background startup commands for acq
setup:
  startup:
    - command:
        - sh
        - -c
        - |
          mkdir -p /tmp/acq
          printf '%s\\n' '$token' > /tmp/acq/startup-complete
EOF
  printf '%s\n' "$dir"
}

_acq_sbx_apply_git_identity_kit() {
  local name="$1" git_identity_kit _kadd_rc=0
  _ACQ_SBX_LAST_KIT_ADD_SUCCEEDED=0
  git_identity_kit=$(_acq_sbx_git_identity_kit)
  [ -n "$git_identity_kit" ] || return 0
  _acq_sbx_kit_add "$name" "$git_identity_kit" || _kadd_rc=$?
  case $_kadd_rc in
    0) _ACQ_SBX_LAST_KIT_ADD_SUCCEEDED=1; return 0 ;;
    3) _acq_sbx_print_recreate_notice "$name" ;;
    *) echo "acq: warning: 'sbx kit add' (git identity env) failed for '$name' (see error above)." >&2 ;;
  esac
  return 0
}

# ---------------------------------------------------------------------------
# Wait for sbx exec to become ready in a sandbox (after create or restart).
# ---------------------------------------------------------------------------

_acq_sbx_wait_for_exec_ready() {
  local name="$1" deadline out
  deadline=$(( $(date +%s) + ACQ_EXEC_READY_TIMEOUT ))
  while :; do
    out=$(sbx exec "$name" -- sh -c 'echo ok' </dev/null 2>/dev/null | tr -d '\r') || out=""
    case "$out" in
      *ok*) return 0 ;;
    esac
    [ "$(date +%s)" -ge "$deadline" ] && return 1
    sleep 2
  done
}

_acq_sbx_wait_for_startup_barrier() {
  local name="$1" token="$2" deadline out
  deadline=$(( $(date +%s) + ACQ_SBX_STARTUP_BARRIER_TIMEOUT ))
  while :; do
    out=$(sbx exec "$name" -- sh -c \
      "test \"\$(cat '$ACQ_SBX_STARTUP_BARRIER_PATH' 2>/dev/null)\" = '$token' && echo ready" \
      </dev/null 2>/dev/null | tr -d '\r') || out=""
    case "$out" in
      *ready*) return 0 ;;
    esac
    [ "$(date +%s)" -ge "$deadline" ] && return 1
    sleep 2
  done
}

# Probe a feature inside a sandbox. Returns 0=absent, 1=present, 2=probe failed.
# IMPORTANT: `snippet` MUST end with " && echo present" — e.g.:
#   "test -f '/path/to/file' && echo present"
# The %% strip removes that suffix to build the if-condition; a snippet that
# does not include it will produce a malformed wrapped command silently.
# Note: >/dev/null 2>&1 suppresses the test's stderr, so a probe that fails
# for an unexpected reason (e.g. bad path syntax) returns "absent" and triggers
# a spurious kit-add rather than a hard error.
_acq_sbx_kit_feature_absent() {
  local name="$1" snippet="$2" out tries=0
  # Defensive: catch callers that forget the " && echo present" suffix.
  if [ "${snippet}" = "${snippet%% && echo present}" ]; then
    echo "acq: internal error: _acq_sbx_kit_feature_absent: snippet must end with ' && echo present': ${snippet}" >&2
    return 2
  fi
  local wrapped="if ${snippet%% && echo present}"' >/dev/null 2>&1; then echo present; else echo absent; fi'
  while [ "$tries" -lt 5 ]; do
    tries=$((tries + 1))
    out=$(sbx exec "$name" -- sh -c "$wrapped" </dev/null 2>/dev/null | tr -d '\r')
    case "$out" in
      *present*) return 1 ;;
      *absent*)  return 0 ;;
    esac
    sleep 2
  done
  return 2
}

# ---------------------------------------------------------------------------
# acq_backend_provision — create a sandbox with kits applied
# ---------------------------------------------------------------------------
# Host ssh-agent forwarding: sbx forwards the host ssh-agent IMPLICITLY — the
# sbx CLI wires it into the guest whenever the host SSH_AUTH_SOCK is set (the
# same opt-in signal acq's neutral helper uses). So the neutral host-socket
# forwarding vocabulary (common.sh acq_host_socket_forwards) is a NO-OP on sbx:
# there is nothing to translate here, and adding an explicit forward would
# duplicate what the sbx CLI already does. Only msb needs the --vsock + in-guest
# socat bridge translation. See ADR-0021.
#
# acq still surfaces a one-time trust-boundary notice here (see the top of
# acq_backend_provision) so the implicit forward is a conscious choice, mirroring
# the notice msb prints when it actively wires the forward.

_acq_backend_provision_unlocked() {
  _acq_sbx_ensure_kit_sources_allowed
  local name="$1"
  shift
  local agent
  agent=$(first_positional "$@")
  # Host ssh-agent trust-boundary notice (ADR-0021). sbx forwards the host
  # ssh-agent into the guest IMPLICITLY whenever SSH_AUTH_SOCK is set, so — as on
  # msb — a user who always exports it (tmux/screen/profile persistence) could
  # forward their agent into a guest running untrusted code without a deliberate
  # per-run choice. Print a one-time notice naming the opt-out and the ssh-add -c
  # mitigation so the forward is a conscious choice, not silent. The sbx CLI owns
  # the actual forwarding; acq only surfaces the decision.
  if [ -n "${SSH_AUTH_SOCK:-}" ] && [ "${_ACQ_SBX_SSH_AGENT_NOTICE_SHOWN:-0}" != "1" ]; then
    _ACQ_SBX_SSH_AGENT_NOTICE_SHOWN=1
    echo "acq(sbx): sbx forwards your host ssh-agent into the guest because SSH_AUTH_SOCK" \
         "is set. Guest code can use every key the agent holds while the sandbox runs;" \
         "unset SSH_AUTH_SOCK to opt out, or run 'ssh-add -c' to confirm each use. See ADR-0021." >&2
  fi
  # Strip any user-supplied --name (and its value) since we pass --name
  # explicitly. While scanning, note whether the user passed their own
  # --template/-t: if so, we must NOT inject a neutral --image (ADR-0022) on top
  # of it (the explicit flag wins and double --template would be ambiguous).
  #
  # NOTE the `skip` branch must `continue` WITHOUT re-adding the arg: it is the
  # value of a dropped `--name`, so appending it would leave a stray positional
  # (e.g. `shell <name> <ws>` — sbx then reads <name> as the workspace and the
  # real workspace as an extra mount, so the intended workspace looks "missing"
  # and acq prompts to create it; the piped decline then cancels the create).
  local _stripped=(); local skip=0; local _user_template=0
  for arg in "$@"; do
    if [ "$skip" -eq 1 ]; then skip=0; continue; fi
    case "$arg" in
      --name) skip=1; continue ;;
      --name=*) continue ;;
      --template|-t) _user_template=1 ;;
      --template=*|-t=*) _user_template=1 ;;
    esac
    _stripped+=("$arg")
  done

  # Neutral base image (ADR-0022): map --image/ACQ_IMAGE to `sbx create --template
  # <ref>`. sbx's --template accepts any OCI image ref that satisfies the published
  # base-image contract (see docs/BACKEND_GUIDE.md). Only inject when the user did
  # NOT already pass their own --template/-t. Surface the one-time caveats sbx
  # cannot handle for the user: the agent token must match the image's agent
  # variant; a private/non-Docker-Hub image needs `sbx secret set --registry`; a
  # locally-built image needs `sbx template load` first.
  local _tf=()
  local _neutral_image=""
  if command -v acq_resolve_neutral_image >/dev/null 2>&1; then
    _neutral_image=$(acq_resolve_neutral_image)
  fi
  if [ "$agent" = "opencode" ] && [ "$_user_template" -eq 0 ] \
     && { [ -z "$_neutral_image" ] || acq_is_base_image "$_neutral_image"; }; then
    _tf=(--template "${_neutral_image:-$ACQ_DEFAULT_BASE_IMAGE}")
    ACQ_REQUIRED_AGENT_KIT="opencode"
    ACQ_DEFAULT_OPENCODE_GENERIC=1
  else
    ACQ_REQUIRED_AGENT_KIT=""
    ACQ_DEFAULT_OPENCODE_GENERIC=""
  fi
  if [ -n "$_neutral_image" ]; then
    if [ "$_user_template" -eq 1 ]; then
      echo "acq(sbx): both --image ('$_neutral_image') and an explicit --template were given;" >&2
      echo "acq(sbx):   honoring your --template and ignoring --image (ADR-0022)." >&2
    else
      _tf=(--template "$_neutral_image")
      if ! acq_is_base_image "$_neutral_image" && [ "${_ACQ_SBX_IMAGE_NOTICE_SHOWN:-0}" != "1" ]; then
        _ACQ_SBX_IMAGE_NOTICE_SHOWN=1
        echo "acq(sbx): using custom base image via 'sbx create --template $_neutral_image' (ADR-0022)." >&2
        echo "acq(sbx):   Ensure the AGENT matches the image's agent variant, the image meets the" >&2
        echo "acq(sbx):   base-image contract (docs/BACKEND_GUIDE.md), and — for a private/non-Docker-Hub" >&2
        echo "acq(sbx):   image — that pull creds are stored ('sbx secret set --registry <host>'), or a" >&2
        echo "acq(sbx):   locally-built image is imported first ('sbx template load <tar>')." >&2
      fi
    fi
  fi

  # SBX derives and injects its native agent kit from the positional agent token
  # even when --template selects a generic image. The generic OpenCode path adds
  # the pinned OpenCode kit itself, so pass `shell` to SBX to avoid a duplicate
  # native `opencode` kit. Keep $agent for acq provenance and attach behavior.
  local _sbx_args=("${_stripped[@]}") _arg _prev="" _idx
  if [ "${ACQ_DEFAULT_OPENCODE_GENERIC:-}" = "1" ]; then
    for _idx in "${!_sbx_args[@]}"; do
      _arg="${_sbx_args[$_idx]}"
      if _takes_value "$_prev"; then
        _prev="$_arg"
        continue
      fi
      case "$_arg" in
        -*) _prev="$_arg"; continue ;;
      esac
      _sbx_args[$_idx]=shell
      break
    done
  fi

  # Neutral --clone (ADR-0027): acq owns the flag, so re-inject sbx's native
  # `--clone` here (the acq dispatch stripped it and exported ACQ_CLONE).
  local _cf=()
  [ "${ACQ_CLONE:-0}" = "1" ] && _cf=(--clone)

  # Guest-visible workspace markers identify the primary path and clone status,
  # same contract as msb: ACQ_WORKSPACE always, ACQ_CLONE=1 under --clone.
  # sbx mounts the primary at its LOGICAL absolute host path (`.` resolves to
  # $PWD-form, not realpath; verified sbx 0.42.1), so resolve the same way or
  # `cd "$ACQ_WORKSPACE"` misses the mount on a symlinked path like /tmp.
  # CDPATH is cleared so a relative workspace resolves against $PWD only (a
  # CDPATH hit would both pick another directory and echo it into the value).
  local _ef=() _primary_ws
  _primary_ws=$(workspace_path "$@")
  [ -n "$_primary_ws" ] && { _primary_ws=$(CDPATH='' cd -- "$_primary_ws" 2>/dev/null && pwd) || _primary_ws=""; }
  if [ -n "$_primary_ws" ]; then
    _ef=(--env "ACQ_WORKSPACE=${_primary_ws}")
    [ "${ACQ_CLONE:-0}" = "1" ] && _ef+=(--env ACQ_CLONE=1)
  fi

  _build_kit_list "$agent" || return 1
  if acq_backend_exists "$name"; then
    echo "acq(sbx): error: sandbox '$name' already exists; refusing to alter its provider inputs." >&2
    return 1
  fi
  if ! _acq_sbx_confirm_absent "$name"; then
    echo "acq(sbx): error: could not confirm sandbox '$name' is absent; preserving provider inputs." >&2
    return 1
  fi
  # Prepare an immutable generation before create, but leave current untouched.
  # This sandbox mounts the exact generation; publication follows successful
  # creation, so an older sandbox mounting current cannot observe a loser.
  local _provider_generation
  local _provider_python
  _provider_python=$(_acq_provider_input_path_python) || return 2
  if ! _provider_generation=$(acq_provider_input_prepare sbx "$name" "$_provider_python"); then
    echo "acq(sbx): error: provider input projection failed for '$name'." >&2
    return 1
  fi
  _ACQ_SBX_ATTEMPT_NAME="$name"
  _ACQ_SBX_ATTEMPT_GENERATION="$_provider_generation"
  _ACQ_SBX_ATTEMPT_PYTHON="$_provider_python"
  _ACQ_SBX_ATTEMPT_ACTIVE=1
  # Provider credentials must exist in sbx's proxy table BEFORE create (create
  # snapshots it). USAi keeps its own pre-create gate; this covers every other
  # provider selected from the credential-bindings registry, using the facts of
  # the generation we just prepared.
  if ! acq_provider_credentials_gate sbx "$name" "$_provider_generation"; then
    _acq_sbx_cleanup_uncreated_attempt
    return 1
  fi
  local _hcfg_dir
  _hcfg_dir=$(acq_host_config_dir sbx "$name") || return 1
  mkdir -p "$_hcfg_dir" || return 1
  chmod 711 "$_hcfg_dir" || return 1
  # SBX positional syntax is AGENT PRIMARY_WORKSPACE [OTHER_WORKSPACE[:ro]...].
  # The provider generation therefore follows every existing workspace: placing
  # it before the agent makes it a kit path, while placing it first after the
  # agent makes it an invalid read-only primary workspace.
  local _provider_mount_val
  _provider_mount_val=$(acq_provider_input_sbx_mount "$name" "$_provider_generation") || {
    _acq_sbx_cleanup_uncreated_attempt
    return 1
  }
  _ef+=(--env "ACQ_PROVIDER_INPUT_ROOT=$(acq_provider_input_guest_root sbx "$name" "$_provider_generation")")
  # SBX requires the first workspace after the agent to be read/write. Append
  # the provider generation after all existing workspace positionals so its
  # read-only marker cannot become the primary workspace.
  local _sbx_args_final=("${_sbx_args[@]}" "$_provider_mount_val")

  local kf=() _kflags
  if ! _kflags=$(_acq_sbx_kit_flags); then
    echo "acq(sbx): error: a kit could not be prepared; not creating the sandbox." >&2
    return 1
  fi
  while IFS= read -r line; do [ -n "$line" ] && kf+=("$line"); done <<EOF
$_kflags
EOF
  local _git_identity_kit=""
  _git_identity_kit=$(_acq_sbx_git_identity_kit)
  [ -n "$_git_identity_kit" ] && kf+=(--kit "$_git_identity_kit")
  local _startup_barrier_token
  _startup_barrier_token="acq-$$-$(date +%s)-$RANDOM-$RANDOM"
  kf+=(--kit "$(_acq_sbx_startup_barrier_kit "$_startup_barrier_token")")

  acq_debug "sbx create --name $name ${_cf[*]:-} ${_ef[*]:-} ${_tf[*]:-} ${kf[*]} ${_sbx_args_final[*]:-}"
  # Stale host state is cleared only after this create succeeds, avoiding races
  # with a concurrent create and destructive guesses when `sbx ls` fails.
  acq_spin_start "Creating sandbox '$name'"
  local _rc=0 _backend_pid
  _ACQ_SBX_CREATE_STARTED=1
  sbx create --name "$name" ${_cf[@]+"${_cf[@]}"} ${_ef[@]+"${_ef[@]}"} ${_tf[@]+"${_tf[@]}"} "${kf[@]}" ${_sbx_args_final[@]+"${_sbx_args_final[@]}"} &
  _backend_pid=$!
  _acq_provider_input_guardian_register_if_active "$_backend_pid" || { kill "$_backend_pid" 2>/dev/null || true; wait "$_backend_pid" 2>/dev/null || true; return 1; }
  wait "$_backend_pid" || _rc=$?
  acq_spin_stop "Creating sandbox '$name'"
  # Record host-side bundle provenance ONLY after a successful create — a failed
  # create must not leave a record claiming the sandbox is current.
  if [ "$_rc" -eq 0 ]; then
    # A successful create may have produced a live sandbox even if a later
    # readiness/provenance step fails; never discard its mounted generation.
    _ACQ_SBX_ATTEMPT_ACTIVE=""
    if ! _acq_provider_input_publish "$(acq_provider_input_root sbx "$name")" "$_provider_generation" "$_provider_python"; then
      echo "acq(sbx): error: sandbox '$name' was created but provider inputs could not be published." >&2
      return 1
    fi
    # Host state is fixed from what the host observed (this create succeeded with
    # these kit flags), BEFORE the guest-written startup barrier is consulted. The
    # barrier is a readiness signal a guest can satisfy early, so no record may
    # depend on it. Clear stale same-name state first, then seed.
    acq_host_config_clear_instance_state sbx "$name"
    _acq_sbx_seed_extra_kit_record "$name"
    _acq_sbx_seed_builtin_kit_record "$name"
    acq_spin_start "Waiting for kit startup in '$name'"
    if ! _acq_sbx_wait_for_startup_barrier "$name" "$_startup_barrier_token"; then
      acq_spin_stop "Waiting for kit startup in '$name'"
      echo "acq(sbx): startup commands did not finish within ${ACQ_SBX_STARTUP_BARRIER_TIMEOUT}s." >&2
      echo "          Refusing to keep a sandbox whose kit-managed config was not" >&2
      echo "          confirmed complete before attach; removing '$name'." >&2
      _acq_backend_terminate_unlocked "$name" >/dev/null 2>&1 || \
        echo "acq(sbx): warning: could not remove '$name'; run 'acq rm $name' before retrying." >&2
      return 1
    fi
    acq_spin_stop "Waiting for kit startup in '$name'"
    if ! acq_provenance_write sbx "$name" "$agent"; then
      echo "acq(sbx): error: could not record provenance for '$name'." >&2
      echo "          Removing the new sandbox because safe reattach requires complete state." >&2
      _acq_backend_terminate_unlocked "$name" >/dev/null 2>&1 || \
        echo "acq(sbx): warning: could not remove '$name'; run 'acq rm $name' before retrying." >&2
      return 1
    fi
    if [ "$agent" = "opencode" ]; then
      # Reattach grammar is determined by the create-time SBX agent token. Persist
      # it host-side so a missing record never guesses between shell and OpenCode.
      local _opencode_mode=legacy-opencode
      [ "${ACQ_DEFAULT_OPENCODE_GENERIC:-}" = "1" ] && _opencode_mode=generic-opencode
      if ! acq_host_config_write sbx "$name" generic-opencode "$_opencode_mode"; then
        echo "acq(sbx): error: could not record OpenCode launch mode for '$name'." >&2
        echo "          Removing the new sandbox because acq cannot safely choose SBX grammar." >&2
        _acq_backend_terminate_unlocked "$name" >/dev/null 2>&1 || \
          echo "acq(sbx): warning: could not remove '$name'; run 'acq rm $name' before retrying." >&2
        return 1
      fi
    fi
    acq_workspace_record_write sbx "$name" "$_primary_ws" || true
    # Backend parity (ADR-0030): sbx DELIVERS ~/.rc.d/*.sh via kit files[] but,
    # unlike msb's .profile bridge, nothing SOURCES them at login. Write the same
    # bridge here at create time so a kit-dropped snippet actually runs. This is a
    # post-create `sbx exec`, NOT a startup-bearing kit, so it does not interact
    # with the sbx >= 0.38 live-extend refusal (that gate only rejects `sbx kit
    # add` of setup.startup kits — see _acq_sbx_kit_add). The helper waits for
    # exec readiness itself, so this also works when no extra-kit marker write
    # happened before it.
    _acq_sbx_ensure_rc_bridge "$name"
    # Persist the CLI (`--kit`) / extra kit refs alongside provenance so a later
    # resume heal can reload them (see acq_cli_kits_write). Best-effort.
    acq_cli_kits_write sbx "$name" || true
  elif [ -n "$_neutral_image" ] && command -v acq_registry_auth_hint >/dev/null 2>&1; then
    # A custom --image/--template create failed. sbx already printed its raw
    # error (e.g. "unauthorized"); add the acq remediation for THIS image's
    # registry (store creds) or a locally-built image (import first), so the
    # user is not left with only the backend's bare denial. ADR-0022.
    echo "acq(sbx): 'sbx create' failed for '$name' with custom image '$_neutral_image'." >&2
    acq_registry_auth_hint sbx "$_neutral_image"
  fi
  if [ "$_rc" -ne 0 ] && _acq_sbx_confirm_absent "$name"; then
    _acq_sbx_cleanup_uncreated_attempt
  fi
  return "$_rc"
}

acq_backend_provision() {
  ( local lock rc
    _acq_provider_input_guardian_start || exit 1
    lock=$(acq_provider_input_lock_acquire sbx "$1" "$_ACQ_PROVIDER_INPUT_GUARDIAN_PID") || { _acq_provider_input_guardian_stop; exit 1; }
    # Only this shell runs the cleanup, never a child that inherited the traps.
    acq_trap_owner_mark
    trap 'rc=$?; acq_trap_owner_is_self || exit "$rc"; _acq_sbx_cleanup_uncreated_attempt; acq_provider_input_lock_release "${lock:-}" || true; _acq_provider_input_guardian_stop; exit "$rc"' EXIT
    trap '_acq_provider_input_signal_exit 129' HUP
    trap '_acq_provider_input_signal_exit 130' INT
    trap '_acq_provider_input_signal_exit 143' TERM
    _acq_backend_provision_unlocked "$@"; rc=$?; exit "$rc" )
}

# ---------------------------------------------------------------------------
# _acq_sbx_seed_extra_kit_record — write host extra-kits state at CREATE
# ---------------------------------------------------------------------------
# The re-attach heal decides whether an extra kit is already applied from this
# host record (see acq_backend_ensure_kits_applied step 4). A guest marker is not
# a trust boundary because a passwordless-sudo guest can forge it. Recording the
# original ref once per line lets create and heal agree without trusting guest
# state. Built-in kits are tracked separately (`builtin-kits`, below).
#
# ACQ_CLI_KITS (`--kit` on the CLI) are recorded for completeness even though the
# current sbx heal loop only re-drives ACQ_EXTRA_KITS. This is safe, not a
# functional suppression input: on sbx, `--kit` refs are baked in as create-time
# `sbx create --kit` flags and never re-applied mid-life (unlike msb, which folds
# ACQ_CLI_KITS into its heal). The record is a suppression list, so a recorded CLI
# ref can only ever be matched if the SAME ref is also supplied via ACQ_EXTRA_KITS
# — and in that degenerate case skipping re-apply is the correct outcome (the kit
# was already applied at create). So the CLI entries are a truthful record of what
# was applied at create; they can never wrongly suppress a needed apply.
_acq_sbx_seed_extra_kit_record() {
  local name="$1" _mkk _records=""
  local _mk=()
  [ -n "$ACQ_EXTRA_KITS" ] && split_noglob _mk "$ACQ_EXTRA_KITS"
  [ "${#ACQ_CLI_KITS[@]}" -gt 0 ] && _mk+=("${ACQ_CLI_KITS[@]}")
  # Nothing to record. A later heal treats absent host state as untrusted and
  # applies any requested extra kit rather than consulting guest-writable state.
  [ "${#_mk[@]}" -gt 0 ] || return 0
  for _mkk in ${_mk[@]+"${_mk[@]}"}; do
    _records="${_records}${_records:+$'\n'}${_mkk}"
  done
  acq_host_config_write sbx "$name" extra-kits "$_records" || \
    echo "acq: warning: could not record extra kits for '$name'; re-attach may re-attempt them." >&2
}

# ---------------------------------------------------------------------------
# Host-authoritative built-in kit state (host config key `builtin-kits`)
# ---------------------------------------------------------------------------
# The re-attach heal decides whether the Zscaler CA, USAi config and playbook
# built-in kits need (re)applying from this host record, never from a guest
# `sbx exec` probe: a passwordless-sudo guest can create the probed files and so
# control the answer. One line per kit: "<kit-name> <pinned-ref>". Recording the
# ref makes a record from an older bundle stale (the ref no longer matches), so a
# bundle bump re-applies the kit instead of trusting the old record.
#
# Legacy default: a sandbox created before this record existed has no
# `builtin-kits` key. Absent or non-matching host state means "not recorded as
# applied", so the heal re-applies (fail toward re-apply, never toward skip). On
# sbx >= 0.38 that re-apply of a startup-bearing kit is refused with the
# recreate notice; the record is only written on success, so such a sandbox
# keeps prompting for recreate until it is recreated.

# True if KIT at REF is recorded as applied. Usage: ... NAME KIT REF
_acq_sbx_builtin_kit_recorded() {
  local recorded
  recorded=$(acq_host_config_read sbx "$1" builtin-kits)
  grep -Fxq -- "$2 $3" <<<"$recorded"
}

# Record KIT at REF (replacing any older line for KIT). Usage: ... NAME KIT REF
_acq_sbx_builtin_kit_record() {
  local name="$1" kit="$2" ref="$3" recorded kept
  recorded=$(acq_host_config_read sbx "$name" builtin-kits)
  kept=$(printf '%s\n' "$recorded" | awk -v k="$kit " 'NF && index($0, k) != 1')
  acq_host_config_write sbx "$name" builtin-kits "${kept}${kept:+$'\n'}${kit} ${ref}" || \
    echo "acq: warning: could not record built-in kit '$kit' for '$name'; re-attach may re-attempt it." >&2
}

# Create-time seed: the kits the heal consults, as passed to the `sbx create` that
# the host just observed succeed. This is the host-observable fact; it does not
# claim the guest's kit startup commands succeeded (the startup barrier is a guest
# file and is deliberately not an input here). Seeded before the barrier wait.
_acq_sbx_seed_builtin_kit_record() {
  local name="$1" records
  records="zscaler-ca-certificate ${ZSCALER_KIT}"
  # The selected provider kit, as the heal resolves it (first selected ref). An empty
  # selection records nothing; a selection that cannot be resolved records nothing, so
  # a later heal re-checks rather than trusting a record acq could not form.
  local _prov_refs _prov_ref
  if _prov_refs=$(_acq_selected_provider_kit_refs 2>/dev/null); then
    _prov_ref=$(printf '%s\n' "$_prov_refs" | head -n1)
    [ -z "$_prov_ref" ] || records="${records}"$'\n'"${USAI_PROVIDER_KIT_NAME} ${_prov_ref}"
  fi
  records="${records}"$'\n'"agentic-coding-playbook ${PLAYBOOK_KIT}"
  acq_host_config_write sbx "$name" builtin-kits "$records" || \
    echo "acq: warning: could not record built-in kits for '$name'; re-attach may re-apply them." >&2
}

# Heal decision: 0 = apply, 1 = skip. Authority is the host record only. The
# guest probe (SNIPPET, as for _acq_sbx_kit_feature_absent) runs solely under
# ACQ_DEBUG as a non-authoritative diagnostic and never changes the decision.
# Usage: _acq_sbx_builtin_kit_needs_apply NAME KIT REF SNIPPET
_acq_sbx_builtin_kit_needs_apply() {
  local name="$1" kit="$2" ref="$3" snippet="$4" _prc=0
  [ "${ACQ_FORCE_KIT_REAPPLY:-0}" = "1" ] && return 0
  _acq_sbx_builtin_kit_recorded "$name" "$kit" "$ref" || return 0
  if [ -n "${ACQ_DEBUG:-}" ]; then
    _acq_sbx_kit_feature_absent "$name" "$snippet" || _prc=$?
    [ "$_prc" -eq 0 ] && acq_debug "heal(sbx): host records '$kit' applied but the guest probe reports it absent (diagnostic only; not re-applying)"
  fi
  return 1
}

# ---------------------------------------------------------------------------
# _acq_sbx_ensure_rc_bridge — write the login-profile rc.d sourcing bridge
# ---------------------------------------------------------------------------
# sbx delivers kit-owned ~/.rc.d/*.sh files (via kit files[]), but sbx's agent
# templates ship no ~/.profile that sources them, so on sbx a dropped snippet
# never runs — the exact parity gap this closes (ADR-0030). msb writes an
# equivalent bridge in _acq_msb_ensure_agent_shell; the rc-sourcing block is the
# ONE shared text from common.sh (acq_login_profile_rc_block) so the two
# backends cannot silently drift. The block gates itself to bash and sources
# ~/.rc.d in C-collation (deterministic lexical) order.
#
# Unlike msb, sbx's agent user already has a working login shell, so this ONLY
# adds the rc.d bridge (no shell/passwd sync). It writes ~/.profile only when acq
# owns it outright (missing/empty, or the acq-rc marker present AND still just
# this bridge), so a user/image ~/.profile or lines other tools appended survive
# untouched — the same discipline msb applies.
#
# Runs as a post-create `sbx exec` (NOT a startup-bearing kit), so it is
# unaffected by the sbx >= 0.38 refusal to live-extend a sandbox with
# setup.startup kits (_acq_sbx_kit_add) — no regression to that handling.
# Fail-soft: any error leaves rc.d unsourced (delivery still happened), never
# blocks the run. In offline/no-network mode (ACQ_SBX_KIT_PASSTHROUGH) the real
# `sbx exec` is stubbed by the unit harness, so no live sandbox is required.
_acq_sbx_ensure_rc_bridge() {
  local name="$1" rc_block bridge_lines
  command -v acq_login_profile_rc_block >/dev/null 2>&1 || return 0
  if ! _acq_sbx_wait_for_exec_ready "$name"; then
    echo "acq(sbx): warning: sandbox '$name' not exec-ready; could not install the ~/.rc.d login bridge." >&2
    echo "acq(sbx):   kit-dropped ~/.rc.d/*.sh snippets will not be sourced at login." >&2
    return 0
  fi
  rc_block=$(acq_login_profile_rc_block)
  # Header lines written before the block (the marker comment). Bound computed
  # host-side so the "acq owns it outright" guard tracks the shared block's real
  # size instead of a literal that could silently go stale if the block grows.
  bridge_lines=$(( 1 + $(printf '%s\n' "$rc_block" | wc -l) ))
  # The block is threaded to the guest as a positional arg ($1), never
  # interpolated into the single-quoted sh -c string (the block contains single
  # quotes, which would otherwise close the outer quote).
  sbx exec "$name" -- sh -c '
    set -e
    rc_block="$1"
    max_lines="$2"
    profile="$HOME/.profile"
    if [ ! -s "$profile" ] || { grep -qs acq-login-profile-rc "$profile" && [ "$(wc -l < "$profile")" -le "$max_lines" ]; }; then
      {
        echo "# acq-login-profile-rc: written by acq (do not edit this block)."
        printf "%s\n" "$rc_block"
      } > "$profile"
    fi
  ' sh "$rc_block" "$bridge_lines" </dev/null >/dev/null 2>&1 || {
    echo "acq(sbx): warning: could not install the ~/.rc.d login bridge in '$name';" >&2
    echo "acq(sbx):   kit-dropped ~/.rc.d/*.sh snippets will not be sourced at login." >&2
    return 0
  }
}

acq_backend_recorded_agent() {
  local agent
  agent=$(acq_provenance_field sbx "$1" agent)
  if [ -n "$agent" ] && acq_agent_safe_token "$agent"; then
    printf '%s\n' "$agent"
  fi
}

acq_backend_workspace_for() {
  acq_provenance_field sbx "$1" workspace
}

_acq_sbx_attach_command() {
  local name="$1" agent
  agent=$(acq_backend_recorded_agent "$name")
  [ "$agent" = "opencode" ] && acq_agent_kit_entrypoint opencode && return 0
  [ -n "$agent" ] || agent="bash"
  printf '%s\n' "$agent"
}

# SBX requires an agent positional before `-- AGENT_ARGS`. Generic OpenCode
# sandboxes were created with SBX's `shell` token to avoid its native OpenCode
# kit, while the pinned kit supplies `opencode` as the command to run.
_acq_sbx_attach_agent() {
  local name="$1" agent
  case "$(acq_host_config_read sbx "$name" generic-opencode 2>/dev/null || true)" in
    generic-opencode|1)
    printf '%s\n' shell
    ;;
    *)
    agent=$(acq_backend_recorded_agent "$name")
    printf '%s\n' "${agent:-shell}"
    ;;
  esac
}

_acq_sbx_opencode_launch_mode() {
  local name="$1" agent mode
  agent=$(acq_backend_recorded_agent "$name")
  [ "$agent" = "opencode" ] || return 0
  mode=$(acq_host_config_read sbx "$name" generic-opencode 2>/dev/null || true)
  case "$mode" in
    generic-opencode|1) printf '%s\n' generic-opencode; return 0 ;;
    legacy-opencode) printf '%s\n' "$mode"; return 0 ;;
    "")
      echo "acq(sbx): error: cannot determine OpenCode launch mode for '$name'." >&2
      echo "          Its host launch-mode record is missing, so acq will not fall back" >&2
      echo "          to legacy SBX grammar. Remove and recreate this sandbox." >&2
      return 1
      ;;
    *)
      echo "acq(sbx): error: invalid OpenCode launch mode record for '$name'." >&2
      echo "          Remove and recreate this sandbox." >&2
      return 1
      ;;
  esac
}

# ---------------------------------------------------------------------------
# acq_backend_run — run a command inside a sandbox
# ---------------------------------------------------------------------------

acq_backend_run() {
  local name="$1"
  shift
  _acq_sbx_apply_git_identity_kit "$name"
  # Expect `-- CMD...` separator. No `-u agent` needed: sbx's agent templates
  # bake the unprivileged `agent` user (UID 1000, HOME=/home/agent) as the
  # default exec user, unlike a plain msb OCI base (which defaults to root).
  if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
      && command -v acq_session_is_user >/dev/null 2>&1 && acq_session_is_user \
      && command -v acq_guest_exec_script >/dev/null 2>&1 && [ "${1:-}" = "--" ]; then
    shift
    sbx exec "$name" -- sh -c "$(acq_guest_exec_script)" sh "$@"
  else
    sbx exec "$name" "$@"
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_shell — interactive human shell
# ---------------------------------------------------------------------------
# The one lifecycle moment the neutral surface didn't cover: `acq run NAME`
# relaunches the recorded agent and `acq exec` is non-interactive. sbx
# allocates the PTY itself via `exec -it`; exec hands it the terminal directly.
acq_backend_shell() {
  _acq_sbx_apply_git_identity_kit "$1"
  if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
      && command -v acq_guest_shell_script >/dev/null 2>&1; then
    exec sbx exec -it "$1" -- bash -lc "$(acq_guest_shell_script)" sh bash
  else
    exec sbx exec -it "$1" bash
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_attach — interactive attach
# ---------------------------------------------------------------------------

acq_backend_attach() {
  local name="$1"
  shift
  if [ "${_ACQ_SBX_HEAL_WAIT_FAILED_NAME:-}" = "$name" ]; then
    echo "acq: refusing to attach to '$name' because kit heal did not finish." >&2
    return 1
  fi
  local agent sbx_agent ws opencode_mode generic_opencode
  opencode_mode=$(_acq_sbx_opencode_launch_mode "$name") || return 1
  generic_opencode=""
  [ "$opencode_mode" = "generic-opencode" ] && generic_opencode=1
  agent=$(_acq_sbx_attach_command "$name")
  sbx_agent=$(_acq_sbx_attach_agent "$name")
  ws=$(acq_backend_workspace_for "$name")
  if [ "$#" -gt 0 ] && [ "$1" = "--" ]; then
    shift
    local _attach_cmd=() _sbx_args=()
    if [ "$agent" = "opencode" ] \
        && [ "$generic_opencode" = "1" ]; then
      case "${1:-}" in
        -*) _attach_cmd=("$agent" "$@") ;;  # agent flags, including short options
        *)  _attach_cmd=("$@") ;;             # explicit command escape
      esac
    else
      _attach_cmd=("$@")
    fi
    if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
        && command -v acq_guest_exec_script >/dev/null 2>&1; then
      if [ -n "$ws" ]; then
        _sbx_args=(env "ACQ_WORKSPACE=$ws" sh -c "$(acq_guest_exec_script)" sh "${_attach_cmd[@]}")
      else
        _sbx_args=(sh -c "$(acq_guest_exec_script)" sh "${_attach_cmd[@]}")
      fi
    else
      _sbx_args=("${_attach_cmd[@]}")
    fi
    if [ "$generic_opencode" = "1" ]; then
      _sbx_args=(-lc 'exec "$@"' sh "${_sbx_args[@]}")
    fi
    sbx run --name "$name" "$sbx_agent" -- "${_sbx_args[@]}"
  else
    local _sbx_args=()
    if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
        && command -v acq_guest_exec_script >/dev/null 2>&1; then
      if [ -n "$ws" ]; then
        _sbx_args=(env "ACQ_WORKSPACE=$ws" sh -c "$(acq_guest_exec_script)" sh "$agent")
      else
        _sbx_args=(sh -c "$(acq_guest_exec_script)" sh "$agent")
      fi
    else
      if [ "$agent" = "opencode" ] \
          && [ "$generic_opencode" = "1" ]; then
        _sbx_args=("$agent")
      else
        sbx run --name "$name"
        return
      fi
    fi
    if [ "$generic_opencode" = "1" ]; then
      _sbx_args=(-lc 'exec "$@"' sh "${_sbx_args[@]}")
    fi
    sbx run --name "$name" "$sbx_agent" -- "${_sbx_args[@]}"
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_stop / acq_backend_terminate / acq_backend_list / acq_backend_cp
# ---------------------------------------------------------------------------

acq_backend_stop() {
  sbx stop "$1"
}

# NO acq_backend_start on sbx — DELIBERATELY.
#
# The sbx CLI has no `start` (or `restart`) subcommand (`sbx --help`: create,
# exec, run, stop, rm, … — no start). sbx also has no equivalent of msb's
# "start but stay detached": with no attached session, sbx auto-idles a sandbox
# to the stopped state, and it is transparently resumed by the next `sbx run` /
# `sbx exec` (verified by hand). So there is nothing for a standalone resume
# primitive to do, and an earlier `sbx start "$1"` here was calling a
# non-existent subcommand (would fail with an unknown-command error).
#
# Because this function is intentionally undefined, the acq `start`/`restart`
# dispatcher's `command -v acq_backend_start` guard capability-gates those verbs
# on sbx with a clear message. The resume-on-attach path (`acq run <stopped>`)
# still works: acq_backend_ensure_kits_applied heals via `sbx kit add`/`sbx exec`
# and attach via `sbx run`, all of which auto-start a stopped sandbox — no
# explicit start needed. See ADR-0017 for the reconciled sbx lifecycle model.

_acq_backend_terminate_unlocked() {
  local rc
  local _backend_pid
  sbx rm --force "$1" & _backend_pid=$!
  _acq_provider_input_guardian_register_if_active "$_backend_pid" || { kill "$_backend_pid" 2>/dev/null || true; wait "$_backend_pid" 2>/dev/null || true; return 1; }
  rc=0
  wait "$_backend_pid" || rc=$?
  if [ "$rc" -ne 0 ] && ! _acq_sbx_confirm_absent "$1"; then
    return "$rc"
  fi
  # Remove the host-authoritative config dir, including extra-kit suppression
  # state. Best-effort, never blocks removal.
  acq_host_config_remove sbx "$1" || true
  acq_provider_input_remove sbx "$1" || true
  return "$rc"
}

acq_backend_terminate() {
  ( local lock rc
    _acq_provider_input_guardian_start || exit 1
    lock=$(acq_provider_input_lock_acquire sbx "$1" "$_ACQ_PROVIDER_INPUT_GUARDIAN_PID") || { _acq_provider_input_guardian_stop; exit 1; }
    # Only this shell runs the cleanup, never a child that inherited the traps.
    acq_trap_owner_mark
    trap 'rc=$?; acq_trap_owner_is_self || exit "$rc"; acq_provider_input_lock_release "${lock:-}" || true; _acq_provider_input_guardian_stop; exit "$rc"' EXIT
    trap '_acq_provider_input_signal_exit 129' HUP
    trap '_acq_provider_input_signal_exit 130' INT
    trap '_acq_provider_input_signal_exit 143' TERM
    _acq_backend_terminate_unlocked "$@"; rc=$?; exit "$rc" )
}

acq_backend_list() {
  sbx ls "$@"
}

acq_backend_cp() {
  sbx cp "$1" "$2"
}

acq_backend_ports() {
  local name="$1"
  shift
  sbx ports "$name" "$@"
}

# ---------------------------------------------------------------------------
# _acq_sbx_kit_add — run `sbx kit add` and classify the outcome
# ---------------------------------------------------------------------------
# sbx 0.38 restricts `sbx kit add` to mixin kits that declare ONLY
# environment.variables, setup.install, and permissions.network.allow. A kit
# that declares setup.startup (every built-in kit acq ships, and any realistic
# extra kit) is REFUSED mid-life with an error like:
#   ERROR: kit "…" declares setup.startup, which the kit-add recreate flow does
#   not yet apply; recreate the sandbox from scratch via `sbx rm` + `sbx create
#   --kit` …
# (See https://docs.docker.com/ai/sandboxes/customize/kits-v2/#execution-order —
# "sbx kit add" supports mixin kits limited to environment.variables,
# setup.install, and permissions.network.allow. To use other fields, recreate.)
#
# Older acq swallowed sbx's stderr (`sbx kit add … >/dev/null 2>&1`) and printed
# a generic per-kit warning plus a "Recover with: sbx kit add …" hint that could
# never work — hiding the real cause. This helper CAPTURES stderr and classifies:
#   0 — success
#   3 — refused because the kit declares setup.startup (recreate required)
#   1 — any other failure (stderr echoed so the real cause is visible)
# Usage: _acq_sbx_kit_add SANDBOX LOCAL_KIT_DIR
_acq_sbx_kit_add() {
  local name="$1" local_kit="$2" err rc
  # An empty kit means translation refused it (the reason is printed above);
  # never hand sbx an empty path. Callers treat 1 as an ordinary failure.
  if [ -z "$local_kit" ]; then
    echo "acq(sbx): error: no usable kit to add to '$name' (it was refused above)." >&2
    return 1
  fi
  # CRITICAL: acq runs under `set -e`. A refusal (the common case this whole
  # helper exists to classify) makes `sbx kit add` exit non-zero, which would
  # abort the entire heal at THIS assignment — before rc/classification run —
  # if it were not guarded. Capture stderr and the real exit code without
  # letting `set -e` fire: run the command, then read `$?` on the next line.
  # The `|| rc=$?` idiom both suppresses `set -e` AND records the true status
  # (a bare `err=$(...)` followed by `rc=$?` would abort under `set -e`; a
  # trailing `|| true` would clobber the status to 0).
  err=$(sbx kit add "$name" "$local_kit" </dev/null 2>&1 >/dev/null) && rc=0 || rc=$?
  if [ "$rc" -eq 0 ]; then
    return 0
  fi
  case "$err" in
    # Heuristic: the classification is pinned to sbx 0.38's wording (see ADR-0009
    # and the doc link above). This only ever runs when sbx is already confirmed
    # >= MIN_SBX_VERSION (0.39.0) — acq_backend_prepare enforces that version floor
    # at every dispatch entry point before any heal — so the match is bounded to
    # the versions whose wording it targets, not applied blindly to arbitrary
    # future/older sbx. `setup.startup` is the primary discriminator; the prose
    # alternates catch reworded variants sbx may emit for the same refusal (e.g.
    # "declares startup", "startup … recreate", "create a new sandbox"). If a
    # future sbx reworks the message past all of these, a genuine refusal degrades
    # to rc=1 (real stderr surfaced, ok=0) — safe (no false "current"), but the
    # noise this fix removes could return; the MIN_SBX_VERSION bump that ships that
    # rewording is the re-verify trigger to broaden the patterns here.
    *setup.startup*|*"declares startup"*|*startup*recreate*|\
    *"can only be used when creating a new sandbox"*|\
    *"create a new sandbox"*|*"recreate the sandbox"*)
      return 3
      ;;
  esac
  # Any other failure: surface sbx's own diagnostic (no silent failure).
  [ -n "$err" ] && printf '%s\n' "$err" >&2
  return 1
}

# One-shot guard so the sbx-0.38 recreate advisory prints at most once per heal,
# not once per refused kit. Reset at the top of acq_backend_ensure_kits_applied.
_ACQ_SBX_RECREATE_NOTICE_SHOWN=0

# Print the consolidated "recreate to extend/refresh" message (once). $1 is the
# sandbox name.
_acq_sbx_print_recreate_notice() {
  local name="$1"
  [ "${_ACQ_SBX_RECREATE_NOTICE_SHOWN:-0}" = "1" ] && return 0
  _ACQ_SBX_RECREATE_NOTICE_SHOWN=1
  echo "acq: sbx >= 0.38 cannot extend a live sandbox with startup-bearing kits" >&2
  echo "     (every built-in acq kit declares startup commands). The kit set is" >&2
  echo "     fixed at create time on this sbx version." >&2
  echo "     To pick up the current bundle, recreate the sandbox (this discards" >&2
  echo "     its session/context):" >&2
  echo "       acq rm '$name' && acq run opencode /path/to/your/project" >&2
}

# ---------------------------------------------------------------------------
# acq_backend_apply_kit — inject a kit into an existing sandbox mid-life
# ---------------------------------------------------------------------------

acq_backend_apply_kit() {
  local name="$1" kitref="$2" local_kit rc
  local_kit=$(_acq_sbx_translate_kit "$kitref") || return 1
  # `set -e`-safe: _acq_sbx_kit_add returns 3 (refusal) or 1 (other failure) as
  # its NORMAL signalling. A bare call on its own line would abort under `set -e`
  # before we read $?. Capture the status inline.
  rc=0; _acq_sbx_kit_add "$name" "$local_kit" || rc=$?
  if [ "$rc" -eq 3 ]; then
    _acq_sbx_print_recreate_notice "$name"
    return 1
  fi
  return "$rc"
}

# ---------------------------------------------------------------------------
# acq_backend_ensure_kits_applied — heal a pre-kit sandbox in place
# ---------------------------------------------------------------------------
# Injects any built-in kit (Zscaler CA, USAi, playbook) not recorded as applied
# at its current pinned ref in the HOST config store (key `builtin-kits`); the
# guest is never consulted for that decision (see the helpers above). When
# ACQ_FORCE_KIT_REAPPLY=1 (set by acq_bundle_reapply for a stale-bundle refresh)
# it re-adds ALL built-in kits regardless of the record.
# Returns 0 only if every built-in kit is present-or-successfully-applied, so a
# caller can gate a provenance write on real success (never claim currency after
# a failed apply).

acq_backend_ensure_kits_applied() {
  local name="$1"
  # A kit ref refused at input (latched by _build_kit_list) stops the heal, as
  # the Python acq does; the caller warns and attaches anyway.
  if command -v _acq_require_kit_refs >/dev/null 2>&1 && ! _acq_require_kit_refs; then
    echo "acq: the kits of sandbox '$name' were not re-applied (see above)." >&2
    return 1
  fi
  local force="${ACQ_FORCE_KIT_REAPPLY:-0}"
  local ok=1
  local healed=0
  local _kadd_rc=0
  _ACQ_SBX_HEAL_WAIT_FAILED_NAME=""
  # Reset the once-per-heal sbx-0.38 recreate advisory guard (see
  # _acq_sbx_print_recreate_notice). Without this reset, a second heal in the
  # same process would suppress the notice.
  _ACQ_SBX_RECREATE_NOTICE_SHOWN=0
  if command -v acq_provider_selection_load >/dev/null 2>&1; then
    acq_provider_selection_load sbx "$name" || return 1
  fi

  _acq_sbx_ensure_kit_sources_allowed

  # Neutral kits must be translated to local sbx-v2 kit dirs before sbx kit add.
  # Each built-in kit is fetched and translated only inside its needs-apply
  # branch, so a re-attach whose kits are all recorded as applied makes no fetch
  # (and prints no fetch error when offline). A failed translation counts as a
  # failed add.
  local playbook_local="" zscaler_local=""
  # The default provider is DATA (provider_kit), so heal resolves the selected
  # ref instead of naming the USAi kit. An invalid selection FAILS CLOSED here:
  # silently healing without the provider kit would leave a half-configured sandbox.
  local provider_local="" provider_ref="" provider_refs
  if ! provider_refs=$(_acq_selected_provider_kit_refs); then
    echo "acq(sbx): error: the configured provider kit could not be resolved;" >&2
    echo "            refusing to heal '$name' without it." >&2
    return 1
  fi
  provider_ref=$(printf '%s\n' "$provider_refs" | head -n1)

  # 1) Zscaler CA kit — FIRST, so its CA trust is in place before any later kit
  # makes an outbound HTTPS request. Behind a TLS-intercepting proxy (Zscaler),
  # the USAi and playbook kits fail with a TLS 'unexpected eof' unless the
  # intercepting CA is already trusted.
  if _acq_sbx_builtin_kit_needs_apply "$name" zscaler-ca-certificate "$ZSCALER_KIT" 'test -e /usr/local/share/ca-certificates/zscaler-ca.crt && echo present'; then
    echo "acq: '$name' is missing the Zscaler CA kit; injecting with 'sbx kit add'..." >&2
    # `set -e`-safe: _acq_sbx_kit_add's non-zero returns (3=refusal, 1=other) are
    # normal signalling — capture the status inline so the loop is not aborted.
    _kadd_rc=0
    if zscaler_local=$(_acq_sbx_translate_kit "$ZSCALER_KIT"); then
      _acq_sbx_kit_add "$name" "$zscaler_local" || _kadd_rc=$?
    else
      _kadd_rc=1
    fi
    case $_kadd_rc in
      0) healed=1; _acq_sbx_builtin_kit_record "$name" zscaler-ca-certificate "$ZSCALER_KIT"; echo "acq: Zscaler CA kit injected into '$name'." >&2 ;;
      3) _acq_sbx_print_recreate_notice "$name"; ok=0 ;;
      *) echo "acq: warning: 'sbx kit add' (Zscaler CA kit) failed for '$name' (see error above)." >&2; ok=0 ;;
    esac
  fi

  # 2) Default provider kit. The kit is DATA (the selected provider ref), and whether
  # it needs applying is decided from the host `builtin-kits` record, never from a
  # guest probe. The record slot keeps the historical USAi kit name as its key so
  # records written by earlier acq versions still match; its ref is the selected
  # provider ref, so changing the provider kit re-applies it.
  if [ -n "$provider_ref" ] \
      && _acq_sbx_builtin_kit_needs_apply "$name" "$USAI_PROVIDER_KIT_NAME" "$provider_ref" "test -f '$USAI_KIT_CONFIG_PATH' && echo present"; then
    echo "acq: '$name' is missing the provider kit; injecting with 'sbx kit add'..." >&2
    _kadd_rc=0
    if provider_local=$(_acq_sbx_translate_kit "$provider_ref"); then
      _acq_sbx_kit_add "$name" "$provider_local" || _kadd_rc=$?
    else
      _kadd_rc=1
    fi
    case $_kadd_rc in
      0)
        healed=1
        sbx exec "$name" -- sh -c \
          'f="$HOME/.config/opencode/opencode.jsonc"; if [ -L "$f" ] && [ ! -e "$f" ]; then rm -f "$f"; fi' \
          </dev/null >/dev/null 2>&1 || true
        _acq_sbx_builtin_kit_record "$name" "$USAI_PROVIDER_KIT_NAME" "$provider_ref"
        echo "acq: provider kit injected into '$name'." >&2
        ;;
      3) _acq_sbx_print_recreate_notice "$name"; ok=0 ;;
      *) echo "acq: warning: 'sbx kit add' (provider kit) failed for '$name' (see error above)." >&2; ok=0 ;;
    esac
  fi

  # 3) Playbook kit. Probe the playbook footprint that survives BOTH delivery
  # eras: the historical git clone (~/.agentic-coding-playbook/.git) AND the
  # current REST-tarball delivery (patterns v1.8.0+), which lands the tree with
  # NO .git. The symlink farm consumes AGENTS.md, so its presence is the
  # delivery-agnostic signal; probing for .git reported the playbook "absent"
  # forever on tarball-provisioned sandboxes.
  if _acq_sbx_builtin_kit_needs_apply "$name" agentic-coding-playbook "$PLAYBOOK_KIT" 'test -e "$HOME/.agentic-coding-playbook/AGENTS.md" && echo present'; then
    echo "acq: '$name' is missing the playbook kit; injecting with 'sbx kit add'..." >&2
    _kadd_rc=0
    if playbook_local=$(_acq_sbx_translate_kit "$PLAYBOOK_KIT"); then
      _acq_sbx_kit_add "$name" "$playbook_local" || _kadd_rc=$?
    else
      _kadd_rc=1
    fi
    case $_kadd_rc in
      0) healed=1; _acq_sbx_builtin_kit_record "$name" agentic-coding-playbook "$PLAYBOOK_KIT"; echo "acq: playbook kit injected into '$name'. Restart the agent to pick it up." >&2 ;;
      3) _acq_sbx_print_recreate_notice "$name"; ok=0 ;;
      *) echo "acq: warning: 'sbx kit add' (playbook kit) failed for '$name' (see error above)." >&2; ok=0 ;;
    esac
  fi

  # 3b) git-ssh-sign kit. The original heal loop omitted this built-in kit; a
  # forced reapply (stale-bundle refresh) MUST cover the whole bundle, so
  # re-add it when forcing. On a normal heal we leave the historical behavior
  # (the kit self-heals via the playbook clone) unchanged.
  if [ "$force" = "1" ]; then
    local gitsshsign_local
    gitsshsign_local=$(_acq_sbx_translate_kit "$GITSSHSIGN_KIT")
    _kadd_rc=0; _acq_sbx_kit_add "$name" "$gitsshsign_local" || _kadd_rc=$?
    case $_kadd_rc in
      0) healed=1; echo "acq: git-ssh-sign kit refreshed in '$name'." >&2 ;;
      3) _acq_sbx_print_recreate_notice "$name"; ok=0 ;;
      *) echo "acq: warning: 'sbx kit add' (git-ssh-sign kit) failed for '$name' (see error above)." >&2; ok=0 ;;
    esac
  fi

  if [ "$force" = "1" ] && command -v acq_backend_recorded_agent >/dev/null 2>&1; then
    local agent refresh_kit_ref refresh_local refresh_idx support_count handled_support_count label
    agent=$(acq_backend_recorded_agent "$name")
    _build_kit_list "$agent"
    support_count="${ACQ_BUILTIN_SUPPORT_KIT_COUNT:-4}"
    handled_support_count=$(_acq_builtin_support_kit_names | wc -l | tr -d ' ')
    refresh_idx=0
    for refresh_kit_ref in "${KITS[@]}"; do
      refresh_idx=$((refresh_idx + 1))
      [ "$refresh_idx" -le "$handled_support_count" ] && continue
      [ "$refresh_idx" -le "${ACQ_BUILTIN_KIT_COUNT:-4}" ] || break
      label="agent kit"
      [ "$refresh_idx" -le "$support_count" ] && label="support kit"
      refresh_local=$(_acq_sbx_translate_kit "$refresh_kit_ref")
      _kadd_rc=0; _acq_sbx_kit_add "$name" "$refresh_local" || _kadd_rc=$?
      case $_kadd_rc in
        0) echo "acq: $label refreshed in '$name'." >&2 ;;
        3) _acq_sbx_print_recreate_notice "$name"; ok=0 ;;
        *) echo "acq: warning: 'sbx kit add' ($label) failed for '$name' (see error above)." >&2; ok=0 ;;
      esac
    done
  fi

  _acq_sbx_apply_git_identity_kit "$name"
  [ "${_ACQ_SBX_LAST_KIT_ADD_SUCCEEDED:-0}" = "1" ] && healed=1

  # 4) Extra kits (tracked by host config). Extra kits may be neutral or already
  #    sbx-v2; _acq_sbx_translate_kit handles both. The host record contains one
  #    ORIGINAL ref per line (stable across runs), not the translated local dir.
  #    Extra-kit failures do not affect the built-in bundle's provenance verdict.
  local applied k local_extra
  applied=$(acq_host_config_read sbx "$name" extra-kits)
  local _extras=()
  [ -n "$ACQ_EXTRA_KITS" ] && split_noglob _extras "$ACQ_EXTRA_KITS"
  for k in ${_extras[@]+"${_extras[@]}"}; do
    # Whole-line match (the marker is written one ref per line via printf
    # '%s\n'). A substring test would wrongly treat a ref that is a prefix of an
    # already-applied ref (e.g. `…&dir=kit` vs `…&dir=kit-extended`) as applied.
    if grep -Fxq -- "$k" <<<"$applied"; then
      continue
    fi
    # A ref acq refuses at input is never announced, fetched or recorded; the
    # refusal names the problem, not the ref.
    kit_ref_shape_check "$k" "ACQ_EXTRA_KITS" || continue
    echo "acq: applying extra kit to '$name': $(kit_ref_display "$k")" >&2
    _kadd_rc=0
    if local_extra=$(_acq_sbx_translate_kit "$k"); then
      _acq_sbx_kit_add "$name" "$local_extra" || _kadd_rc=$?
    else
      _kadd_rc=1
    fi
    case $_kadd_rc in
      0)
        healed=1
        acq_host_config_append sbx "$name" extra-kits "$k" || \
          echo "acq: warning: could not record extra kit '$(kit_ref_display "$k")' for '$name'; re-attach may re-attempt it." >&2
        ;;
      3) _acq_sbx_print_recreate_notice "$name" ;;
      *) echo "acq: warning: 'sbx kit add' (extra kit) failed for '$name' (see error above)." >&2 ;;
    esac
  done

  # Record host-side provenance ONLY if every built-in kit is present-or-applied.
  # A failed apply must not write a record claiming the sandbox
  # is current. Best-effort write: a provenance write failure never fails the run.
  if [ "$ok" -eq 1 ]; then
    if [ "$healed" -eq 1 ]; then
      # sbx kit add recreates the sandbox. Current sbx v2 docs say kit-add only
      # supports synchronous install-time changes, but still wait for exec to be
      # usable again before a re-attach path can continue to agent attach.
      if ! _acq_sbx_wait_for_exec_ready "$name"; then
        _ACQ_SBX_HEAL_WAIT_FAILED_NAME="$name"
        echo "acq: warning: '$name' did not become exec-ready after kit heal." >&2
        return 1
      fi
    fi
    acq_provenance_write sbx "$name" || true
    return 0
  fi
  return 1
}

# ---------------------------------------------------------------------------
# Service → (host, env) mapping shared by both backends' secret feeds.
# ---------------------------------------------------------------------------
# The acq secret store holds the raw value under acq.<service>. Each backend
# needs to know which HOST(s) the credential is injected for and (for the
# placeholder/env path) which ENV var. Keep this table backend-neutral here so
# sbx.sh and msb.sh agree on the mapping.
#   usai   -> $USAI_PROVIDER_HOST          $USAI_PROVIDER_KEY_ENV
#   github -> github.com,api.github.com   GITHUB_TOKEN (sbx built-in service)
#   other  -> the provider's validated facts.json (providerId -> host, keyEnv),
#             resolved through acq's credential-bindings registry. This is what
#             lets a provider kit hosted outside the pinned Patterns release be
#             injected with no per-provider code here.
# Echoes "host1[,host2] <TAB> ENVVAR"; empty for unknown services.
_acq_service_hosts_env() {
  local provider_binding provider_host provider_env
  case "$1" in
    github) printf 'github.com,api.github.com\tGITHUB_TOKEN\n' ;;
    *)
      # Providers (the default one included) resolve from acq's registry + the
      # validated facts; there is no `usai` branch. The sandbox is passed
      # explicitly so a standalone `acq secret set -g <id>` uses the pinned host
      # and rm/rotate use a sandbox's recorded facts.
      if command -v acq_provider_binding_host_env >/dev/null 2>&1 \
          && provider_binding=$(acq_provider_binding_host_env "$1" "${2:-}" 2>/dev/null); then
        provider_host=$(printf '%s' "$provider_binding" | cut -f1)
        provider_env=$(printf '%s' "$provider_binding" | cut -f2)
        if [ -n "$provider_host" ] && [ -n "$provider_env" ]; then
          printf '%s\t%s\n' "$provider_host" "$provider_env"
          return 0
        fi
      fi
      printf '\t\n'
      ;;
  esac
}

# ---------------------------------------------------------------------------
# acq_backend_secret_set — store in the acq secret store, then feed sbx's proxy
# ---------------------------------------------------------------------------
#
# Phase 2: credentials are owned by acq's backend-neutral store
# (acq.backends/secret-store.sh), not sbx's. `acq secret set` writes the value
# into the acq store (keychain / 0600 file) keyed acq.<service> or
# acq.<sandbox>.<service>, then synthesizes the equivalent sbx secret so the sbx
# proxy performs the on-the-wire injection (the sbx runtime still needs the
# value in its own proxy config; we feed it from the acq store, piped via stdin,
# never argv). msb reads the same acq store at provision (see msb.sh).
#
# Usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]

# Known sbx built-in services (the proxy injects these transparently).
_ACQ_SBX_BUILTIN_SERVICES=" anthropic github gitlab google-cloud openai aws azure "

acq_backend_secret_set() {
  local service="${1:-}"
  shift || true

  if [ -z "$service" ]; then
    echo "acq: secret set: missing service name" >&2
    echo "     usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]" >&2
    exit 1
  fi

  # Parse scope: -g or a sandbox name must be the first argument.
  local scope_flag="" scope_name=""
  case "$service" in
    -g|--global)
      scope_flag="-g"
      service="${1:-}"
      shift || true
      ;;
    -*)
      # Unknown flag before service name — fall through to error below.
      ;;
    *)
      # Could be a sandbox name or the service. Peek at remaining args to decide:
      # if the next positional looks like a service (no leading -) and this arg
      # doesn't match a known service or "usai", treat it as a sandbox name.
      local _next="${1:-}"
      case "$_next" in
        ""|-*)
          # No more positionals or next is a flag — service is already set.
          ;;
        *)
          # Two bare positionals: first is sandbox name, second is service.
          scope_name="$service"
          service="$_next"
          shift || true
          ;;
      esac
      ;;
  esac

  if [ -z "$service" ]; then
    echo "acq: secret set: missing service name" >&2
    echo "     usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]" >&2
    exit 1
  fi

  if [ -z "$scope_flag" ] && [ -z "$scope_name" ]; then
    echo "acq: secret set: scope required — use -g for global or provide a sandbox name" >&2
    echo "     usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]" >&2
    echo "     examples:" >&2
    echo "       acq secret set -g usai                          # global" >&2
    echo "       acq secret set my-sandbox usai                  # sandbox-scoped" >&2
    exit 1
  fi

  # Collect remaining flags; detect --host and --env presence. host_explicit
  # marks a --host the USER supplied (vs one filled from the service mapping
  # below): an explicit host must win over any compiled-in binding.
  local host="" env_var="" extra_flags=() host_explicit=0
  local prev=""
  for arg in "$@"; do
    if [ "$prev" = "--host" ]; then
      # Repeated --host flags ACCUMULATE (comma-joined, the multi-host form
      # set-custom already takes) — last-wins would silently drop endpoints.
      host="${host:+${host},}$arg"; host_explicit=1
      extra_flags+=("$arg")
      prev=""
      continue
    elif [ "$prev" = "--env" ]; then
      env_var="$arg"
      extra_flags+=("$arg")
      prev=""
      continue
    fi
    case "$arg" in
      --host=*) host="${host:+${host},}${arg#--host=}"; host_explicit=1; extra_flags+=("$arg") ;;
      --env=*)  env_var="${arg#--env=}"; extra_flags+=("$arg") ;;
      --host)   prev="--host"; extra_flags+=("$arg") ;;
      --env)    prev="--env";  extra_flags+=("$arg") ;;
      *)        extra_flags+=("$arg") ;;
    esac
  done

  # Fill in defaults for known custom-endpoint services. NOTE: services that are
  # sbx BUILT-INS (github, anthropic, ...) must NOT be given a DEFAULT host/env
  # here — they use `sbx secret set <service>` so the sbx proxy injects them
  # natively. Only non-built-in services (usai) get a host/env mapping →
  # set-custom. An EXPLICIT --host is different: it survives untouched
  # for any service and forces the set-custom route below, but a built-in still
  # gets no auto-filled env, so the --env requirement is enforced next.
  case "$_ACQ_SBX_BUILTIN_SERVICES" in
    *" $service "*) : ;;   # built-in: no default host/env
    *)
      local svc_hosts svc_env
      svc_hosts=$(_acq_service_hosts_env "$service" "$scope_name" | cut -f1)
      svc_env=$(_acq_service_hosts_env "$service" "$scope_name" | cut -f2)
      [ -z "$host" ] && [ -n "$svc_hosts" ] && host="${svc_hosts%%,*}"   # primary host
      [ -z "$env_var" ] && [ -n "$svc_env" ] && env_var="$svc_env"
      ;;
  esac

  # An explicit --host with no env var (neither --env nor a service mapping)
  # cannot be bound: the custom-secret path injects by ENV placeholder. Fail
  # BEFORE storing anything — silently discarding the flags bound the token to
  # the wrong endpoint with exit 0, the worst of the options.
  if [ "$host_explicit" -eq 1 ] && [ -z "$env_var" ]; then
    echo "acq: secret set: --host ${host} needs --env ENV as well ('$service' has no env mapping)." >&2
    echo "     usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]" >&2
    return 1
  fi
  # Validate the env var name BEFORE storing: it reaches sbx set-custom argv and
  # the endpoint sidecar (whose own charset refusal is best-effort — a swallowed
  # refusal would leave rm with no key to find the placeholder later).
  if [ -n "$env_var" ] && ! printf '%s' "$env_var" | LC_ALL=C grep -qE '^[A-Za-z_][A-Za-z0-9_]*$'; then
    echo "acq: secret set: invalid env var name '$env_var' (must match [A-Za-z_][A-Za-z0-9_]*)." >&2
    return 1
  fi
  # --env ALONE on a built-in name is a contradiction: the native service route
  # ignores env, but a set env var would steer the existence pre-check into the
  # CUSTOM table — missing an existing native entry, whose overwrite prompt
  # would then eat the piped secret value. Bind host+env together or neither.
  case "$_ACQ_SBX_BUILTIN_SERVICES" in
    *" $service "*)
      if [ "$host_explicit" -eq 0 ] && [ -n "$env_var" ]; then
        echo "acq: secret set: --env on built-in '$service' needs --host HOST too (a custom" >&2
        echo "     endpoint binds host+env); omit both to feed sbx's native service." >&2
        return 1
      fi
      ;;
  esac

  # Duplicate custom entries: when sbx already holds more than one custom secret
  # for this env var and host in the target scope, refuse BEFORE anything is
  # stored. Running sandboxes were injected with one of those placeholders and
  # acq cannot tell which, so the user must choose which to keep. A built-in
  # service fed natively (no explicit --host) has no custom entry to check.
  local _dup_custom=1 _dup_rerun
  case "$_ACQ_SBX_BUILTIN_SERVICES" in
    *" $service "*) [ "$host_explicit" -eq 1 ] || _dup_custom=0 ;;
  esac
  if [ "$_dup_custom" -eq 1 ] && [ -n "$env_var" ] && [ -n "$host" ]; then
    if [ -n "$scope_flag" ]; then _dup_rerun="acq secret set -g ${service}"; else _dup_rerun="acq secret set ${scope_name} ${service}"; fi
    # The global USAi key has an in-place update that keeps the placeholder.
    if [ "$service" = "usai" ] && [ -n "$scope_flag" ]; then
      _dup_rerun="acq usai-rotate-api-key to update the entry you keep (or ${_dup_rerun} after removing them all)"
    fi
    _acq_sbx_refuse_duplicate_custom "$scope_flag" "$scope_name" "$env_var" "$host" \
      "nothing was stored" "$_dup_rerun" || return 1
  fi

  # --- Step 1: store the value in the acq-owned secret store (keychain/file). --
  # This is the source of truth both backends read from. The value is read from
  # a TTY (silent) or piped stdin and never appears in argv.
  local acq_sandbox=""
  [ -n "$scope_name" ] && acq_sandbox="$scope_name"
  if command -v acq_secret_set_interactive >/dev/null 2>&1; then
    # Pass the resolved host/env so a CUSTOM endpoint's mapping is persisted as a
    # non-secret sidecar; built-ins pass empty host/env (their
    # mapping is compiled in) so nothing extra is recorded.
    acq_secret_set_interactive "$service" "$acq_sandbox" "$host" "$env_var" || return 1
  else
    echo "acq: internal error: secret store not loaded" >&2
    return 1
  fi

  # --- Step 2: feed sbx's proxy from the acq store so sbx does the injection. --
  # sbx's runtime needs the value in its own proxy config to rewrite outbound
  # requests. Per the sbx CLI contract (verified against sbx 0.35.x):
  #   - `sbx secret set <service>` (built-ins: github, anthropic, ...) reads the
  #     value from STDIN. It has no stdin --force; if the secret already exists
  #     it prompts "Overwrite? (y/N)" — which would consume our piped value as
  #     the answer. So we PRE-CHECK existence and stop with an rm hint rather
  #     than piping into a prompt.
  #   - `sbx secret set-custom` (usai and other custom hosts) does NOT read
  #     stdin; the value comes via --value/--token (argv-visible) and there is
  #     no --force (it errors on "already exists"). To avoid putting the secret
  #     on argv AND to avoid the already-exists error, we DO NOT pass --value.
  #     Instead we detect an existing entry and, if absent, run set-custom
  #     interactively so sbx collects the value at its own prompt.
  #
  # In all cases the real value is already safely in the acq store; sbx is just
  # the injection runtime. We never place the value on argv.
  local exit_code=0
  local is_builtin=0 builtin_name=0
  case "$_ACQ_SBX_BUILTIN_SERVICES" in
    *" $service "*) is_builtin=1; builtin_name=1 ;;
  esac
  # An explicit --host overrides the compiled-in service binding: a
  # self-hosted endpoint (e.g. gitlab.<agency>.gov) must go through set-custom.
  # Feeding `sbx secret set gitlab` would bind the token to sbx's gitlab.com
  # proxy service and silently discard the requested host.
  if [ "$host_explicit" -eq 1 ]; then is_builtin=0; fi

  # A hostless (native) re-set supersedes any earlier --host mapping: drop a
  # stale endpoint sidecar so msb provisioning and `acq secret rm` stop
  # honoring an endpoint the user no longer intends.
  if [ "$is_builtin" -eq 1 ] && command -v acq_secret_meta_delete >/dev/null 2>&1; then
    acq_secret_meta_delete "$service" "$acq_sandbox" || true
  fi

  # Existence pre-check (idempotency): sbx errors/prompts if the secret exists.
  # We list and match by service (built-in) or env var (custom). If present,
  # stop with a precise rm hint (non-destructive per project decision).
  #
  # sbx scope translation for the hints: GLOBAL is the DEFAULT now, so a global
  # `sbx secret rm` passes NO scope arg; a sandbox scope is `--sandbox NAME`. The
  # old `-g` is deprecated/removed on set/rm/set-custom (see the "sbx CLI secret
  # scope-flag change" note in docs/VERIFY_BACKENDS_HANDOFF.md).
  local scope_desc rm_scope
  if [ -n "$scope_flag" ]; then scope_desc="global"; rm_scope=""; else scope_desc="sandbox '$scope_name'"; rm_scope="--sandbox $scope_name"; fi

  # When a built-in NAME takes the custom route (explicit --host), also refuse
  # on a stale NATIVE entry for that name — e.g. one created when
  # --host was silently discarded. Left in place, sbx would keep injecting the
  # token to its native endpoint even after set-custom succeeds.
  if [ "$builtin_name" -eq 1 ] && [ "$is_builtin" -eq 0 ] && \
     _acq_sbx_secret_exists "$scope_flag" "$scope_name" "$service" ""; then
    echo "acq: stored '$service' in the acq secret store, but sbx has a NATIVE" >&2
    echo "     '$service' service entry in ${scope_desc} that would keep injecting to" >&2
    echo "     sbx's own endpoint. Remove it, then re-run:" >&2
    echo "       sbx secret rm ${service}${rm_scope:+ $rm_scope}" >&2
    return 1
  fi

  if _acq_sbx_secret_exists "$scope_flag" "$scope_name" "$service" "$env_var"; then
    echo "acq: stored '$service' in the acq secret store, but sbx already has a" >&2
    echo "     secret for it in ${scope_desc}. sbx won't overwrite non-interactively." >&2
    echo "     Remove the existing sbx secret, then re-run to re-feed the proxy:" >&2
    echo "       sbx secret ls" >&2
    if [ "$is_builtin" -eq 1 ]; then
      echo "       sbx secret rm ${service}${rm_scope:+ $rm_scope}" >&2
    else
      # Name the placeholders sbx lists for this env var in the scope (any host:
      # a same-env entry makes sbx refuse too), never a generic one.
      local _ex_list _ex_ph _ex_named=0
      _ex_list=$(_acq_sbx_custom_placeholders "$scope_flag" "$scope_name" "$env_var" "") || _ex_list=""
      while IFS= read -r _ex_ph; do
        if [ -n "$_ex_ph" ] && _acq_sbx_placeholder_ok "$_ex_ph"; then
          echo "       sbx secret rm --placeholder ${_ex_ph}${rm_scope:+ $rm_scope} -f" >&2
          _ex_named=1
        fi
      done <<EOF
$_ex_list
EOF
      if [ "$_ex_named" -eq 0 ]; then
        echo "       sbx secret rm --placeholder <the placeholder 'sbx secret ls' lists for ${env_var}>${rm_scope:+ $rm_scope} -f" >&2
      fi
    fi
    if [ -n "$scope_flag" ]; then
      echo "       acq secret set -g ${service}" >&2
    else
      echo "       acq secret set ${scope_name} ${service}" >&2
    fi
    return 1
  fi

  if [ "$is_builtin" -eq 1 ]; then
    # Built-in service: value on STDIN (sbx's documented non-interactive form).
    local secret_value builtin_scope_args=()
    secret_value=$(acq_secret_resolve "$service" "$acq_sandbox" 2>/dev/null || true)
    if [ -z "$secret_value" ]; then
      echo "acq: warning: stored '$service' but could not read it back to feed sbx." >&2
      return 1
    fi
    # sbx scope translation: GLOBAL is the DEFAULT for service secrets now, so a
    # global set passes NO scope flag (the old `-g`/`--global` is deprecated and
    # emits a warning). A sandbox scope is `--sandbox NAME`. See the "sbx CLI
    # secret scope-flag change" note in docs/VERIFY_BACKENDS_HANDOFF.md.
    if [ -z "$scope_flag" ]; then builtin_scope_args+=(--sandbox "$scope_name"); fi
    # Empty-array-safe expansion: for the GLOBAL scope builtin_scope_args stays
    # empty (no --sandbox), and `"${arr[@]}"` on an empty array is a fatal
    # "unbound variable" under `set -u` on bash 3.2 (the macOS system bash). The
    # `[@]+…` guard expands to nothing when the array is empty. bash 4+ tolerates
    # the bare form, so this only bit macOS users on the `acq secret set -g` path.
    printf '%s\n' "$secret_value" | sbx secret set ${builtin_scope_args[@]+"${builtin_scope_args[@]}"} "$service"
    exit_code=$?
    secret_value=""
  else
    # Custom endpoint (usai, ...): set-custom has no stdin/--force. The value
    # can only reach sbx via --value (argv-visible) — which violates the "never
    # in argv" rule — or via sbx's own interactive prompt. We choose:
    #   - interactive stdin (a TTY): run set-custom so sbx prompts once. The acq
    #     store already holds the canonical value; we do not echo it on argv.
    #   - piped stdin (no TTY, e.g. `printf ... | acq secret set -g usai`): sbx
    #     set-custom cannot read the piped value and would block on its prompt.
    #     Rather than hang or expose the value on argv, store in the acq store
    #     and tell the user the one manual sbx command to run. (The acq store is
    #     the source of truth; msb reads it directly with no sbx step.)
    if [ -z "$host" ] && [ -z "$env_var" ]; then
      echo "acq: '$service' has no host/env mapping and is not a built-in sbx service." >&2
      echo "     Provide --host HOST --env ENV, or use a known service (usai, github, ...)." >&2
      return 1
    fi
    local cmd_args=("secret" "set-custom")
    # sbx scope translation for set-custom: GLOBAL is the DEFAULT (the `-g`/
    # `--global` flag was REMOVED from set-custom), a sandbox scope is
    # `--sandbox NAME`. See docs/VERIFY_BACKENDS_HANDOFF.md "sbx CLI secret
    # scope-flag change".
    if [ -z "$scope_flag" ]; then cmd_args+=(--sandbox "$scope_name"); fi
    local svc_hosts h
    if [ "$host_explicit" -eq 1 ]; then
      # The user's --host wins over the static service mapping.
      svc_hosts="$host"
    else
      svc_hosts=$(_acq_service_hosts_env "$service" "$scope_name" | cut -f1)
      [ -z "$svc_hosts" ] && svc_hosts="$host"
    fi
    local _oldifs="$IFS"; IFS=','
    for h in $svc_hosts; do [ -n "$h" ] && cmd_args+=("--host" "$h"); done
    IFS="$_oldifs"
    cmd_args+=("--env" "${env_var:-}")
    local skip_next=0 arg
    for arg in "${extra_flags[@]+"${extra_flags[@]}"}"; do
      if [ "$skip_next" -eq 1 ]; then skip_next=0; continue; fi
      case "$arg" in
        --host|--env) skip_next=1 ;;
        --host=*|--env=*) ;;
        *) cmd_args+=("$arg") ;;
      esac
    done

    if [ -t 0 ] && [ -z "${ACQ_SECRET_TEST_VALUE:-}" ]; then
      # Interactive TTY: let sbx prompt for the value once.
      echo "acq: enter the SAME value at sbx's prompt to finish configuring '$service':" >&2
      sbx "${cmd_args[@]}"
      exit_code=$?
    else
      # Non-interactive (piped) or test: cannot feed sbx set-custom without argv
      # exposure. Value is safely in the acq store; print the exact sbx command.
      echo "acq: stored '$service' in the acq secret store." >&2
      if [ "${ACQ_BACKEND:-}" = "msb" ] || [ "${ACQ_RESOLVED_BACKEND:-}" = "msb" ]; then
        : # msb reads the acq store directly at provision; no sbx step needed.
      else
        echo "acq: to finish non-interactively, sbx needs the value on the command line" >&2
        echo "     (visible in shell history):" >&2
        echo "       sbx ${cmd_args[*]} --value <the-secret>" >&2
        if [ -n "$scope_flag" ]; then
          echo "     Or run 'acq secret set -g ${service}' from a terminal." >&2
        else
          echo "     Or run 'acq secret set ${scope_name} ${service}' from a terminal." >&2
        fi
      fi
      exit_code=0
    fi
  fi

  if [ "$exit_code" -ne 0 ]; then
    echo "" >&2
    echo "acq: value stored in the acq secret store, but feeding the sbx proxy failed." >&2
    echo "     If sbx says 'already exists', remove it and retry:" >&2
    echo "       sbx secret ls && sbx secret rm --placeholder <placeholder>${rm_scope:+ $rm_scope}" >&2
  fi
  return "$exit_code"
}

acq_backend_secret_propagate() {
  local scope="${1:-}" service="${2:-}" scope_flag="" scope_name=""
  case "$scope" in
    -g|--global) scope_flag="-g" ;;
    ""|-*) echo "acq(sbx): secret propagate: missing scope" >&2; return 1 ;;
    *) scope_name="$scope" ;;
  esac
  if [ -z "$service" ]; then
    echo "acq(sbx): secret propagate: missing service name" >&2
    return 1
  fi
  if [ -n "$scope_name" ]; then
    acq_backend_exists "$scope_name" || return 0
  elif [ -z "$(sbx ls -q 2>/dev/null)" ]; then
    return 0
  fi
  local rerun_cmd
  if [ -n "$scope_flag" ]; then
    rerun_cmd="acq --backend sbx secret set -g ${service}"
  else
    rerun_cmd="acq --backend sbx secret set ${scope_name} ${service}"
  fi
  local sidecar host env_var meta
  if command -v acq_secret_meta_resolve >/dev/null 2>&1; then
    meta=$(acq_secret_meta_resolve "$service" "$scope_name" 2>/dev/null) || meta=""
  fi
  if [ -n "$meta" ]; then
    host=$(printf '%s' "$meta" | cut -f1)
    env_var=$(printf '%s' "$meta" | cut -f2)
    sidecar=1
  else
    host=$(_acq_service_hosts_env "$service" "$scope_name" | cut -f1)
    env_var=$(_acq_service_hosts_env "$service" "$scope_name" | cut -f2)
    sidecar=0
  fi

  local existing_env=""
  [ "$sidecar" -eq 1 ] && existing_env="$env_var"
  if [ "$service" != "usai" ]; then
    if _acq_sbx_secret_exists "$scope_flag" "$scope_name" "$service" "$existing_env"; then
      echo "acq(sbx): stored '$service' in the acq secret store, but existing sbx" >&2
      echo "          sandbox(es) still need this secret updated." >&2
      echo "          sbx cannot safely overwrite this secret non-interactively; run:" >&2
      echo "          ${rerun_cmd}" >&2
      return 1
    fi
    return 0
  fi

  # Every placeholder for this env var and host in the scope: with more than
  # one, acq cannot tell which the sandboxes hold, so it refuses rather than
  # update whichever sbx happens to list first.
  local placeholder cmd_args=("secret" "set-custom")
  placeholder=$(_acq_sbx_custom_placeholders "$scope_flag" "$scope_name" "$env_var" "$host") || placeholder=""
  if [ "$(printf '%s\n' "$placeholder" | grep -c .)" -gt 1 ]; then
    # `acq --backend sbx secret set` would refuse on the entry that is kept, so
    # point at the commands that update it in place: rotation for the global
    # key, or the original msb command, which re-runs this propagation.
    local dup_rerun="acq --backend msb secret set ${scope_name} ${service}"
    if [ -n "$scope_flag" ]; then
      dup_rerun="acq usai-rotate-api-key to update the entry you keep (or acq --backend msb secret set -g ${service})"
    fi
    _acq_sbx_print_duplicate_custom "$scope_flag" "$scope_name" "$env_var" "$host" \
      "the sbx sandboxes were not updated" "$dup_rerun" "$placeholder"
    return 1
  fi
  if [ -n "$placeholder" ] && ! _acq_sbx_placeholder_ok "$placeholder"; then
    echo "acq(sbx): sbx lists the USAi placeholder with unexpected characters; check 'sbx secret ls'." >&2
    return 1
  fi
  if [ -z "$placeholder" ]; then
    echo "acq(sbx): stored 'usai' in the acq secret store, but no existing sbx" >&2
    echo "          USAi placeholder was found for this scope. Run:" >&2
    echo "          ${rerun_cmd}" >&2
    return 1
  fi
  if [ -z "$scope_flag" ]; then cmd_args+=(--sandbox "$scope_name"); fi
  cmd_args+=(--host "$host" --env "$env_var" --placeholder "$placeholder")
  if [ ! -t 0 ] && [ -z "${ACQ_SECRET_TEST_VALUE:-}" ]; then
    echo "acq(sbx): stored 'usai' in the acq secret store, but existing sbx" >&2
    echo "          sandbox(es) still need the proxy placeholder updated." >&2
    echo "          Run from a terminal: ${rerun_cmd}" >&2
    return 1
  fi
  if [ -t 0 ] && [ -z "${ACQ_SECRET_TEST_VALUE:-}" ]; then
    echo "acq(sbx): enter the same USAi key at sbx's prompt to update its proxy." >&2
  fi
  sbx "${cmd_args[@]}"
}

# ---------------------------------------------------------------------------
# acq_backend_secret_rm [-g | SANDBOX] SERVICE  (sbx backend)
# ---------------------------------------------------------------------------
# Remove a secret acq owns: delete it from the acq store AND clear sbx's proxy
# entry, so no injected value lingers. Idempotent (absent secret is success).
# Scope parsing mirrors acq_backend_secret_set: -g/--global, or a leading bare
# sandbox name before the service. This is the counterpart to `acq secret set`;
# for a raw sbx placeholder removal the user can still call `sbx secret rm`
# directly (that path is passed through by the acq dispatcher).
acq_backend_secret_rm() {
  local service="${1:-}"
  shift || true

  local scope_flag="" scope_name=""
  case "$service" in
    -g|--global)
      scope_flag="-g"; service="${1:-}"; shift || true ;;
    -*)
      ;;
    *)
      local _next="${1:-}"
      case "$_next" in
        ""|-*) ;;
        *) scope_name="$service"; service="$_next"; shift || true ;;
      esac
      ;;
  esac

  if [ -z "$service" ]; then
    echo "acq: secret rm: missing service name" >&2
    echo "     usage: acq secret rm [-g | SANDBOX] <service>" >&2
    return 1
  fi
  if [ -z "$scope_flag" ] && [ -z "$scope_name" ]; then
    echo "acq: secret rm: scope required — use -g for global or provide a sandbox name" >&2
    echo "     usage: acq secret rm [-g | SANDBOX] <service>" >&2
    return 1
  fi

  local acq_sandbox=""
  [ -n "$scope_name" ] && acq_sandbox="$scope_name"

  # Capture the endpoint sidecar BEFORE step 1 deletes it: a built-in name set
  # with an explicit --host was fed to sbx as a CUSTOM secret, and its
  # sidecar env is the only key that can find that placeholder in step 2.
  # EXACT scope only — the resolve variant's sandbox->global fallback would let
  # a global sidecar's env steer a sandbox-scoped destructive removal.
  local sidecar_env="" sidecar_host="" sidecar_meta=""
  if command -v acq_secret_meta_resolve_exact >/dev/null 2>&1; then
    sidecar_meta=$(acq_secret_meta_resolve_exact "$service" "$acq_sandbox" 2>/dev/null) || sidecar_meta=""
    sidecar_host=$(printf '%s' "$sidecar_meta" | cut -f1)
    sidecar_env=$(printf '%s' "$sidecar_meta" | cut -f2)
  fi

  local is_builtin=0
  case "$_ACQ_SBX_BUILTIN_SERVICES" in
    *" $service "*) is_builtin=1 ;;
  esac

  # Find the custom secret to clear BEFORE anything is removed. A custom row is
  # matched on scope, env var AND host (the sidecar records what was actually
  # bound; otherwise the service mapping), so a secret for the same env var on
  # another host is never removed. More than one matching row is refused, as
  # for `secret set` and rotation: running sandboxes hold one of those
  # placeholders and acq cannot tell which, so it removes none of them (and
  # keeps the acq store entry). A built-in with no sidecar has no custom row.
  local rm_env="" rm_host="" rm_placeholders=""
  if [ "$is_builtin" -eq 1 ]; then
    rm_env="$sidecar_env"; rm_host="$sidecar_host"
  else
    rm_env="${sidecar_env:-$(_acq_service_hosts_env "$service" "$scope_name" | cut -f2)}"
    rm_host="${sidecar_host:-$(_acq_service_hosts_env "$service" "$scope_name" | cut -f1)}"
  fi
  # An unreadable listing is unknown state, not proof of absence. Retain
  # the stored credential and sidecar so the removal can be retried intact.
  rm_placeholders=$(_acq_sbx_custom_placeholders "$scope_flag" "$scope_name" "$rm_env" "$rm_host") || {
    echo "acq: secret rm: sbx's secret list could not be read; nothing was removed." >&2
    echo "     Check 'sbx secret ls' and retry the removal." >&2
    return 1
  }
  if [ "$(printf '%s\n' "$rm_placeholders" | grep -c .)" -gt 1 ]; then
    local _rm_again="acq secret rm -g ${service}"
    [ -n "$scope_flag" ] || _rm_again="acq secret rm ${scope_name} ${service}"
    _acq_sbx_print_duplicate_custom "$scope_flag" "$scope_name" "$rm_env" "${rm_host:-any host}" \
      "nothing was removed" "$_rm_again" "$rm_placeholders"
    return 1
  fi
  if [ -n "$rm_placeholders" ] && ! _acq_sbx_placeholder_ok "$rm_placeholders"; then
    echo "acq: secret rm: sbx lists the placeholder for ${rm_env} with unexpected characters;" >&2
    echo "     nothing was removed. Check 'sbx secret ls' and remove it with sbx directly." >&2
    return 1
  fi

  # 1) Remove from the acq store (source of truth). Idempotent.
  local removed_store=0
  if command -v acq_secret_delete >/dev/null 2>&1; then
    local key
    # _acq_secret_key fails closed on an ambiguous (dotted) name; such a name
    # could never have been stored, so treat rm as a no-op success
    # (the `|| key=""` keeps `set -e` from aborting the rm path).
    key=$(_acq_secret_key "$service" "$acq_sandbox") || key=""
    [ -n "$key" ] && acq_secret_delete "$key" && removed_store=1
  fi
  # Also drop the non-secret endpoint sidecar for this service/scope (idempotent).
  command -v acq_secret_meta_delete >/dev/null 2>&1 && \
    acq_secret_meta_delete "$service" "$acq_sandbox" || true

  # 2) Clear sbx's proxy entry so it stops injecting. Built-in services are
  #    removed by service name (positional); custom services (usai, ...) by their
  #    placeholder (--placeholder). GLOBAL is the DEFAULT now, so a global rm
  #    passes NO scope arg; a sandbox scope is `--sandbox NAME` (the old
  #    `-g`/`--global` is deprecated — see the "sbx CLI secret scope-flag change"
  #    note in docs/VERIFY_BACKENDS_HANDOFF.md).
  #    ALWAYS pass -f: `sbx secret rm` otherwise prompts "Remove? (y/N)" on a TTY
  #    and BLOCKS waiting for input (observed hanging verify-backends). acq's rm
  #    is non-interactive by contract. Also </dev/null as belt-and-suspenders so
  #    no sbx prompt can ever consume our stdin. Best-effort — a missing sbx
  #    entry is not an error.
  # Empty-array-safe expansion below: for the GLOBAL scope scope_args stays
  # empty, and `"${arr[@]}"` on an empty array is a fatal "unbound variable"
  # under `set -u` on bash 3.2 (the macOS system bash) — the same class as the
  # builtin_scope_args guard in the set path. Every `acq secret rm -g <built-in>`
  # on stock macOS crashed here before the guard.
  local scope_args=()
  [ -z "$scope_flag" ] && scope_args+=(--sandbox "$scope_name")

  if [ "$is_builtin" -eq 1 ]; then
    sbx secret rm "$service" ${scope_args[@]+"${scope_args[@]}"} -f </dev/null >/dev/null 2>&1 || true
  fi
  # A custom endpoint (usai, ...), or a built-in set with an explicit --host
  # (which lives in sbx as a CUSTOM secret), is removed by the one placeholder
  # found above (there is no --host on `secret rm`).
  if [ -n "$rm_placeholders" ]; then
    sbx secret rm --placeholder "$rm_placeholders" ${scope_args[@]+"${scope_args[@]}"} -f </dev/null >/dev/null 2>&1 || true
  fi

  local where="global"
  [ -n "$scope_name" ] && where="sandbox '$scope_name'"
  if [ "$removed_store" -eq 1 ]; then
    echo "acq: removed '$service' secret (${where}) from the acq store and sbx proxy." >&2
  else
    echo "acq: no '$service' secret found in the acq store (${where}); cleared sbx proxy anyway." >&2
  fi
  return 0
}

# ---------------------------------------------------------------------------
# _acq_sbx_secret_exists SCOPE_FLAG SCOPE_NAME SERVICE ENV_VAR -> 0 if present
# ---------------------------------------------------------------------------
# Scope- AND section-AWARE existence check against `sbx secret ls`. The listing
# has TWO tables:
#
#   SCOPE      TYPE     NAME    SECRET                 <- built-in services
#   <scope>    service  github  (stored)
#
#   CUSTOM SECRETS
#   SCOPE      TARGETS  ENV     PLACEHOLDER  SECRET    <- custom secrets
#   <scope>    <host>   USAI_…  sbx-cs-…     ****
#
# A built-in service (github, ...) is identified by its NAME in the built-in
# table; a custom service (usai, ...) by its ENV var in the CUSTOM table. We must
# match in the CORRECT section, and only when the row's SCOPE column equals the
# request scope — an earlier version blind-substring-matched the whole listing,
# so github under ANY scope (or a stray token in either table) produced a false
# positive that wrongly refused to seed the target scope.
#
# Args: SCOPE_FLAG (`-g` or empty), SCOPE_NAME (sandbox, or empty for global),
#       SERVICE, ENV_VAR (empty for a built-in service).
# Target scope string: `(global)` for -g, else the sandbox name.
# Returns 0 only on a scoped, section-correct match; 1 otherwise / on ls failure.
_acq_sbx_secret_exists() {
  local scope_flag="$1" scope_name="$2" service="$3" env_var="$4"
  local listing want_scope
  listing=$(sbx secret ls 2>/dev/null) || return 1
  if [ -n "$scope_flag" ]; then want_scope="(global)"; else want_scope="$scope_name"; fi

  # want_section: "builtin" (match NAME) for a built-in service, else "custom"
  # (match ENV). needle is the token to find in that section's row.
  local want_section needle
  if [ -n "$env_var" ]; then want_section="custom"; needle="$env_var"
  else want_section="builtin"; needle="$service"; fi

  printf '%s\n' "$listing" | awk \
    -v scope="$want_scope" -v needle="$needle" -v want="$want_section" '
    # Section tracking: everything before the "CUSTOM SECRETS" marker is the
    # built-in table; everything after is the custom table.
    /^CUSTOM SECRETS/ { section = "custom"; next }
    NF == 0 { next }
    # Skip each table header row (starts with the literal SCOPE column label).
    $1 == "SCOPE" { next }
    {
      cur = (section == "custom") ? "custom" : "builtin"
      if (cur == want && $1 == scope) {
        # Built-in: NAME is field 3 (SCOPE TYPE NAME). Custom: ENV is field 3
        # (SCOPE TARGETS ENV). Both live at $3 given single-token scope/target;
        # also scan remaining fields defensively in case of extra spacing.
        for (i = 2; i <= NF; i++) if ($i == needle) { found = 1; exit }
      }
    }
    END { exit(found ? 0 : 1) }
  '
}

acq_backend_key_present() {
  local service="${1:-}" scope_sandbox="${2:-}" provider_binding provider_env
  case "$service" in
    *)
      # Every provider (the default one included) is registry-driven: injectable
      # once sbx's table carries its KEY_ENV for this scope. A service acq does
      # not model keeps the permissive default.
      if command -v acq_provider_binding_host_env >/dev/null 2>&1 \
          && provider_binding=$(acq_provider_binding_host_env "$service" "$scope_sandbox" 2>/dev/null); then
        provider_env=$(printf '%s' "$provider_binding" | cut -f2)
        [ -n "$provider_env" ] || return 1
        if [ -n "$scope_sandbox" ] \
            && _acq_sbx_secret_exists "" "$scope_sandbox" "$service" "$provider_env"; then
          return 0
        fi
        _acq_sbx_secret_exists -g "" "$service" "$provider_env"
        return $?
      fi
      return 0
      ;;
  esac
}

# ---------------------------------------------------------------------------
# _acq_sbx_custom_placeholders SCOPE_FLAG SCOPE_NAME ENV_VAR [HOST] -> placeholders
# ---------------------------------------------------------------------------
# Every placeholder sbx lists for a CUSTOM secret (the CUSTOM SECRETS table of
# `sbx secret ls`: SCOPE TARGETS ENV PLACEHOLDER SECRET) in exactly this scope
# whose ENV is ENV_VAR, one per line, nothing when there is none. With HOST
# (comma-separated hosts) a row must also have every one of its TARGETS among
# them, the match the Python acq uses, so a secret for the same env var on
# another host is not counted; an empty HOST matches any host. ENV is located
# by value and the next field is the placeholder, robust to a multi-token
# TARGETS cell. Returns 1 when the listing fails or its table cannot be parsed.
# With an empty ENV, validate the listing without selecting a custom entry.
_acq_sbx_custom_placeholders() {
  local scope_flag="$1" scope_name="$2" env_var="$3" host="${4:-}" listing want_scope
  listing=$(sbx secret ls 2>/dev/null) || return 1
  if [ -n "$scope_flag" ]; then want_scope="(global)"; else want_scope="$scope_name"; fi
  printf '%s\n' "$listing" | awk \
    -v scope="$want_scope" -v env="$env_var" -v host="$host" '
    function within(targets,   n, t, k, ok) {
      if (host == "") return 1
      n = split(targets, t, ",")
      for (k = 1; k <= n; k++) if (t[k] == "" || !(t[k] in want)) return 0
      return n > 0
    }
    BEGIN { m = split(host, h, ","); for (k = 1; k <= m; k++) if (h[k] != "") want[h[k]] = 1 }
    /^SCOPE[[:space:]]+TYPE[[:space:]]+NAME[[:space:]]+SECRET/ { known = 1; next }
    /^CUSTOM SECRETS/ { known = 1; in_custom = 1; next }
    NF == 0 { next }
    !in_custom { if (!known || NF != 4) bad = 1; next }
    $1 == "SCOPE" { if ($2 != "TARGETS" || $3 != "ENV" || $4 != "PLACEHOLDER") bad = 1; next }
    NF < 5 || $(NF-2) !~ /^[A-Za-z_][A-Za-z0-9_]*$/ { bad = 1; next }
    $1 == scope {
      for (i = 2; i < NF; i++) {
        if ($i == env && within($(i-1))) { print $(i+1); break }
      }
    }
    END { if (!known || bad) exit 1 }
  '
}

# _acq_sbx_placeholder_ok P — a placeholder acq will put on a command line or
# print in a copy-paste command: letters, digits, '.', '_' and '-', not
# starting with '-' (which sbx would read as a flag).
_acq_sbx_placeholder_ok() {
  # The characters are listed one by one: a glob range such as A-Z follows the
  # locale's collation and could admit non-ASCII letters under UTF-8.
  case "${1:-}" in
    "" | -* | *[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-]*) return 1 ;;
  esac
  return 0
}

# ---------------------------------------------------------------------------
# _acq_sbx_print_duplicate_custom SCOPE_FLAG SCOPE_NAME ENV_VAR HOST OUTCOME RERUN PLACEHOLDERS
# ---------------------------------------------------------------------------
# The refusal for a scope where sbx holds more than one custom secret for the
# same env var and host. acq cannot tell which placeholder the running
# sandboxes were injected with, so it neither picks one nor removes any. The
# message names every placeholder and prints one copy-pasteable removal per
# entry, in the same form acq itself uses (`sbx secret rm --placeholder P -f`,
# plus `--sandbox NAME` for a sandbox scope). OUTCOME says what acq did (for
# example "nothing was stored"); RERUN is the command to run afterwards.
_acq_sbx_print_duplicate_custom() {
  local scope_flag="$1" scope_name="$2" env_var="$3" host="$4" outcome="$5" rerun="$6" list="$7"
  local where rm_scope="" count ph
  if [ -n "$scope_flag" ]; then where="the global scope"; else where="sandbox '$scope_name'"; rm_scope=" --sandbox $scope_name"; fi
  count=$(printf '%s\n' "$list" | grep -c . || true)
  echo "acq(sbx): sbx holds ${count} custom secrets for ${env_var} on ${host} in ${where}," >&2
  echo "          so acq cannot tell which one your sandboxes use; ${outcome}." >&2
  echo "          Placeholders: $(printf '%s\n' "$list" | LC_ALL=C tr -c 'A-Za-z0-9._\n-' '?' | tr '\n' ' ' | sed 's/ *$//')" >&2
  echo "          Warning: a running sandbox may hold one of these placeholders. A sandbox" >&2
  echo "          whose placeholder you remove can no longer reach ${host} until it is" >&2
  echo "          recreated (or rebound as ADR-0008 describes). Remove the entries your" >&2
  echo "          sandboxes do not use; one command per entry:" >&2
  while IFS= read -r ph; do
    [ -n "$ph" ] || continue
    if _acq_sbx_placeholder_ok "$ph"; then
      echo "            sbx secret rm --placeholder ${ph}${rm_scope} -f" >&2
    else
      echo "            (one placeholder holds unexpected characters; find it with 'sbx secret ls')" >&2
    fi
  done <<EOF
$list
EOF
  echo "          then re-run: ${rerun}" >&2
}

# _acq_sbx_refuse_duplicate_custom SCOPE_FLAG SCOPE_NAME ENV_VAR HOST OUTCOME RERUN
# Returns 1 (after printing the refusal) when sbx lists more than one custom
# secret for ENV_VAR on HOST in the scope; 0 otherwise, including when the
# listing cannot be read (the caller's own existence checks then decide).
_acq_sbx_refuse_duplicate_custom() {
  local list
  list=$(_acq_sbx_custom_placeholders "$1" "$2" "$3" "$4") || return 0
  [ "$(printf '%s\n' "$list" | grep -c .)" -gt 1 ] || return 0
  _acq_sbx_print_duplicate_custom "$1" "$2" "$3" "$4" "$5" "$6" "$list"
  return 1
}

# ---------------------------------------------------------------------------
# acq_backend_rotate_key — rotate the global USAi key (per ADR-0012)
# ---------------------------------------------------------------------------
# Rotate the global USAi custom secret in sbx, PRESERVING its proxy
# placeholder so existing sandboxes keep resolving to the new value. Carried
# verbatim from the former scripts/rotate-apikey (which is now a thin shim that
# calls `acq usai-rotate-api-key`). Never places the secret value on argv — sbx
# prompts for the new key at its own prompt. Returns non-zero on failure.
acq_backend_rotate_key() {
  local usai_host="$USAI_PROVIDER_HOST"
  local usai_models_url="$USAI_PROVIDER_MODELS_URL"
  local usai_env="$USAI_PROVIDER_KEY_ENV"

  # The global USAi custom secrets: rows in the global scope whose ENV is the
  # provider key env AND whose TARGETS is the provider host, so a secret for the
  # same env var on another host is never mistaken for this one.
  local placeholders
  placeholders=$(_acq_sbx_custom_placeholders -g "" "$usai_env" "$usai_host") || {
    echo "acq(sbx): could not read the sbx secret table ('sbx secret ls')." >&2
    return 1
  }

  if [ -z "$placeholders" ]; then
    echo "acq(sbx): $usai_env not found. Run 'acq secret ls' to check." >&2
    return 1
  fi

  # More than one global entry (for example left by a rotation from before
  # ADR-0008) is refused, never consolidated: each running sandbox was injected
  # with one of those placeholders at create, and acq cannot tell which one, so
  # removing all of them and recreating one would cut sandboxes off. The
  # refusal names every placeholder with its removal command and changes
  # nothing; the user chooses which to keep.
  if [ "$(printf '%s\n' "$placeholders" | grep -c .)" -gt 1 ]; then
    local outcome="nothing was changed"
    [ -z "${ACQ_PROPAGATING_SECRET:-}" ] || outcome="the sbx sandboxes were not re-fed"
    _acq_sbx_print_duplicate_custom -g "" "$usai_env" "$usai_host" \
      "$outcome" "acq usai-rotate-api-key" "$placeholders"
    return 1
  fi

  # One entry: set-custom with its placeholder updates it in place, so running
  # sandboxes that already injected it keep resolving to the new secret.
  # Omitting --value makes sbx prompt for the new key (no shell-history leak).
  # Global is the default (no `-g`); see the "sbx CLI secret scope-flag change"
  # note in docs/VERIFY_BACKENDS_HANDOFF.md.
  local placeholder="$placeholders"
  if ! _acq_sbx_placeholder_ok "$placeholder"; then
    echo "acq(sbx): sbx lists the USAi placeholder with unexpected characters; check 'sbx secret ls'." >&2
    return 1
  fi
  sbx secret set-custom --host "$usai_host" \
        --env "$usai_env" --placeholder "$placeholder" || {
    echo "acq(sbx): 'sbx secret set-custom' failed." >&2
    return 1
  }

  if [ -n "${ACQ_PROPAGATING_SECRET:-}" ]; then
    echo "acq(sbx): updated the USAi proxy placeholder for existing sbx sandbox(es)." >&2
    return 0
  fi

  # Validate the new key in a throwaway sandbox so we don't depend on any
  # particular pre-existing sandbox. Created here, removed on exit.
  local validation_sbx="acq-keycheck-$$"
  # shellcheck disable=SC2064
  trap "sbx rm '$validation_sbx' -f >/dev/null 2>&1 || true" EXIT

  # `sbx create` needs an authenticated sbx session. If it has expired, sbx
  # triggers an interactive browser login — and if its output is swallowed and
  # it's unbounded, rotation appears to hang with no explanation. Two guards:
  # (1) do NOT silence stderr, so any login prompt is
  # visible; (2) bound the create with a timeout so an interactive-login
  # handshake can never hang indefinitely. sbx has no non-interactive
  # auth-status probe, so the timeout is the safety net.
  local create_timeout="${ROTATE_VALIDATE_TIMEOUT:-120}"
  local rc=0
  acq_spin_start "Validating the new key in a temporary sandbox"
  if command -v timeout >/dev/null 2>&1; then
    timeout "$create_timeout" sbx create --name "$validation_sbx" shell . >/dev/null || rc=$?
  else
    sbx create --name "$validation_sbx" shell . >/dev/null || rc=$?
  fi
  acq_spin_stop "Validating the new key in a temporary sandbox"
  if [ "$rc" != "0" ]; then
    if [ "$rc" = "124" ]; then
      echo "Validation timed out after ${create_timeout}s — sbx likely needed an interactive login." >&2
      echo "Run 'sbx login', then 'acq run' (it validates the key on next attach)." >&2
    else
      echo "Could not create a validation sandbox; skipping check." >&2
      echo "The key was rotated. Run 'sbx login' if needed, then 'acq run' — it validates on next attach." >&2
    fi
    trap - EXIT
    return 0
  fi

  local status
  status=$(sbx exec "$validation_sbx" -- sh -c \
     "curl -sS -o /dev/null -w '%{http_code}' \
      -H \"Authorization: Bearer \$${usai_env}\" \
      $usai_models_url" 2>/dev/null || true)

  acq_backend_terminate "$validation_sbx" >/dev/null 2>&1 || true
  trap - EXIT

  if [ "$status" = "200" ]; then
    echo "Key validated (HTTP 200). You're good to go." >&2
    return 0
  fi
  echo "acq(sbx): key validation failed (HTTP ${status:-unknown}). Double-check the key and rotate again." >&2
  return 1
}

# ---------------------------------------------------------------------------
# acq_backend_version / acq_backend_doctor
# ---------------------------------------------------------------------------

acq_backend_version() {
  sbx version 2>/dev/null || echo "(sbx version unknown)"
}

acq_backend_doctor() {
  local ver
  ver=$(sbx version 2>/dev/null | grep -oE 'v?[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n1 || echo "?")
  printf '[sbx: installed %s]\n' "$ver"
}

acq_backend_doctor_sandbox() {
  local name="$1"
  sbx exec "$name" -- env HOME=/home/agent sh -c "$(acq_image_contract_doctor_script)"
}

# ---------------------------------------------------------------------------
# is_known_agent — used by the acq run dispatch
# ---------------------------------------------------------------------------

is_known_agent() {
  acq_is_known_agent "$1"
}
