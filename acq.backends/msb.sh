#!/bin/bash
#
# acq.backends/msb.sh — microsandbox (msb) backend adapter for acq
#
# Implements the adapter contract defined in
# docs/adr/0010-acq-pluggable-backends.md ("Adapter contract"). Each
# acq_backend_* function maps the acq contract onto the microsandbox `msb` CLI.
#
# Sourced by acq (via acq_resolve_backend) after common.sh (which sources
# kit-translate.sh) is already loaded. Never run directly.
#
# ---------------------------------------------------------------------------
# CLI VERIFICATION STATUS
# ---------------------------------------------------------------------------
# The flag/subcommand shapes below were verified against the microsandbox CLI
# `msb 0.6.6` (superradcompany/microsandbox v0.6.6, linux/aarch64) via
# `msb --tree` and per-command `--help`. Confirmed present in 0.6.6:
#   - `msb create --name … --net-rule <TOKENS> --trust-host-cas --tls-intercept
#      --secret <ENV@HOST> --copy-file <SRC:DST> --env <K=V> IMAGE`
#   - `msb exec [FLAGS] <NAME> [-u USER] -- CMD…` — msb 0.6.7 accepts the option
#      flags (`-u`, `-t`, `-w`, `-e`) either BEFORE or AFTER <NAME> (getopt-style,
#      order-independent, verified via `msb --tree` / the live openchamber-on-msb
#      verify). This adapter uses flags-after-NAME for the kit-command/marker
#      paths and flags-before-NAME for the interactive attach + `acq exec` paths;
#      both are valid. (A future cleanup could normalize to one order once
#      re-checked against a newer msb; both forms work on the pinned msb.)
#   - `msb list|ls [-q] [--running]`, `msb stop`, `msb remove|rm [-f]`,
#     `msb copy|cp SRC DST`, `msb ssh [SANDBOX] [-- CMD…]`, `msb ssh authorize`,
#     `msb run … -p HOST:GUEST` (published ports), `msb doctor`.
#   - Volume surface (ADR-0023): `msb create … --mount-named
#     NAME:PATH:kind=disk,size=SIZE` (create-or-reuse disk-backed named volume),
#     `--tmpfs PATH:SIZE`, and `msb volume ls -q` / `msb volume rm NAME` for the
#     terminate-time cleanup of derived volumes. LIVE-VERIFIED end-to-end on
#     msb 0.6.12 (macOS HVF) via `scripts/verify-backends --only msb` (17/17):
#     the derived disk volume mounts at boot on a dedicated virtio-blk device
#     of the declared size, and is removed again on `acq rm`. NOTE: msb refuses
#     tiny ext4 disk images ("image size is too small for ext4 formatting";
#     floor 128M on 0.6.12) — kits should stay well above it (~256m floor).
# net-rule grammar (verified from --help): `<action>[:<direction>]@<target>
#   [:<proto>[:<ports>]]`. For a literal hostname the target is the BARE FQDN,
#   e.g. `allow@api.gsa.usai.gov` (per the msb --help example
#   `allow@example.com:tcp:443`).
#
# NOT LIVE-VERIFIED (no /dev/kvm + no nested sandboxes in the build env — see
# ADR-0011 "Validation"): the end-to-end create→exec→attach loop, the exact
# `msb ls` column layout parsed by acq_backend_exists, and secret round-trip to
# a USAi 200. These are marked inline and deferred to a sandbox-capable host.

# Capability flags (declared per the ADR-0010 contract; values per the
# acq-design §7 msb column, corrected to what msb 0.6.6 actually offers).
# shellcheck disable=SC2034
ACQ_BACKEND_NAME="msb"
# ACQ_BACKEND_SUPPORTS_PORT_FORWARD gates the POST-HOC `acq ports` verb (matching
# sbx's meaning). msb has no post-hoc NAT publish, but it DOES have a post-hoc
# path (confirmed via `msb --tree` on msb 0.6.7): `msb ssh serve <sandbox>` opens
# a host-side SSH listener against a RUNNING sandbox, and OpenSSH `-L` local
# forwarding then tunnels a guest port to the host with no restart. acq_backend_ports
# wires that (ADR-0015), so this is now 1 — post-hoc `acq ports --publish H:G` works.
# shellcheck disable=SC2034
ACQ_BACKEND_SUPPORTS_PORT_FORWARD=1        # post-hoc publish via `msb ssh serve` + OpenSSH -L forwarding (ADR-0015)
# shellcheck disable=SC2034
ACQ_BACKEND_SUPPORTS_SNAPSHOTS=0           # msb HAS `msb snapshot`, but acq exposes NO `snapshot` verb; wiring one is beyond sbx parity (sbx has none), so this flag reflects what acq surfaces (0), not what msb can do
# shellcheck disable=SC2034
ACQ_BACKEND_CAN_RESUME=1                   # msb stop / msb start preserve state
# shellcheck disable=SC2034
ACQ_BACKEND_SUPPORTS_CREDENTIAL_REWRITE=1  # msb --secret ENV@HOST + --tls-intercept

# Shared agent catalog for consistent agent tokens and image names. common.sh
# normally sources this, but some tests source this adapter directly; guard so
# a re-source is cheap and so the
# catalog helpers (acq_is_known_agent, acq_agent_template_image, …) are always
# defined when this file's functions run.
if ! command -v acq_is_known_agent >/dev/null 2>&1; then
  # shellcheck source=acq.backends/agents.sh
  . "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/agents.sh"
fi
# Absolute-only XDG/HOME/ACQ_STATE_DIR resolution, for the same reason.
if ! command -v acq_xdg_dir >/dev/null 2>&1; then
  # shellcheck source=acq.backends/userdirs.sh
  . "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/userdirs.sh"
fi

_acq_msb_select_kits() {
  local agent="${1:-}"
  if command -v _build_kit_list >/dev/null 2>&1; then
    _build_kit_list "$agent"
  elif ! declare -p KITS >/dev/null 2>&1 || [ "${#KITS[@]}" -eq 0 ]; then
    KITS=("$ZSCALER_KIT" "$USAI_KIT" "$PLAYBOOK_KIT" "$GITSSHSIGN_KIT")
    ACQ_BUILTIN_KIT_COUNT="${#KITS[@]}"
    ACQ_BUILTIN_SUPPORT_KIT_COUNT="${#KITS[@]}"
  fi
}

# Host-authoritative config store (ADR-0035). Normally defined in common.sh
# (sourced before this adapter by acq_resolve_backend), but offline session paths
# source this adapter directly in tests. Guard-source it so acq_host_config_* is
# available in either path.
if ! command -v acq_host_config_read >/dev/null 2>&1; then
  # shellcheck source=acq.backends/common.sh
  . "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/common.sh"
fi
# The --clone host-side git calls clear the inherited git environment with
# _kit_git_isolate (kit-translate.sh). common.sh sources that file only when
# ACQ_SCRIPT_DIR is set, so load it from beside this adapter when it is
# missing. If it still is not defined, those calls refuse to run
# (_acq_msb_git_ws_prep).
if ! declare -F _kit_git_isolate >/dev/null 2>&1 &&
  [ -f "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/kit-translate.sh" ]; then
  # shellcheck source=acq.backends/kit-translate.sh
  . "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/kit-translate.sh"
fi

# Keep the adapter-local validator used by attach while delegating the canonical
# token policy to the shared agent catalog.
_acq_msb_safe_agent_token() {
  acq_agent_safe_token "$1"
}

# ---------------------------------------------------------------------------
# _acq_msb_cli — invoke the msb CLI with MSYS argument rewriting disabled
# ---------------------------------------------------------------------------
# Under MSYS/Cygwin (Git Bash) the runtime rewrites POSIX-looking argv values to
# Windows form when it launches a native program. That corrupts the paths acq
# hands msb: a colon-delimited mount (`--volume C:/host:/c/guest`) becomes a
# broken `HOST;GUEST` list, and guest-only values (`-w /c/guest`,
# `--env K=/c/guest`, `--mount-named n:/guest:…`) are turned into `C:/…`.
#
# acq therefore computes BOTH forms explicitly — host_path() for values a native
# tool resolves on the host, canonicalize_path() for values that name something
# inside the guest — and msb must receive them verbatim.
# MSYS2_ARG_CONV_EXCL='*' disables the rewrite for this one child; it is inert
# off MSYS, so POSIX hosts are unaffected. `msb` is invoked WITHOUT `command` so
# a shell-function shim (tests) or the PATH executable is honored as before; the
# env assignment still reaches the real process either way. See ADR-0029.
#
# IMPORTANT — background (provider-input lock) call sites:
# The three background call sites (create × 2, remove × 1) that register with the
# provider-input guardian use the MSYS2_ARG_CONV_EXCL='*' prefix INLINE rather
# than going through this function. That causes bash to fork + exec-optimize into
# the actual `msb` binary in one step, so $! is the backend executable's own PID.
# Using _acq_msb_cli() in background would interpose an extra bash subshell level,
# leaving the real binary as an unreachable grandchild that survives TERM sent to
# the wrapper PID — the parent process the guardian registered would die but the
# actual backend executable could outlive it and keep the lock ambiguous.
# All synchronous (foreground) call sites continue to use _acq_msb_cli() normally.
_acq_msb_cli() {
  case "${1:-}" in --version|-V) ;; *) acq_backend_check_version ;; esac
  MSYS2_ARG_CONV_EXCL='*' msb "$@"
}

# Minimum msb version required. Two reasons pin this to 0.6.9:
#   1. 0.6.8 is the first release with the `--net-default-egress` /
#      `--net-default-ingress` split that the balanced-egress baseline (on by
#      default, ADR-0018/0019) relies on — earlier 0.6.x had the neutral net
#      rules, --trust-host-cas, and --secret used here, but only the symmetric
#      `--net-default`, so a plain `acq create` would pass an unknown flag to a
#      0.6.0-0.6.7 binary and clap would hard-error.
#   2. 0.6.9 is the first release where the semantic `allow@dns` macro parses
#      correctly on release builds (the upstream release-build parser fix). On
#      <= 0.6.8 that macro hard-failed on release binaries, so the gateway-DNS
#      grant had to be emitted as an expanded udp/tcp:53 pair. The baseline
#      emitter now uses `allow@dns` directly (see ADR-0018), which requires 0.6.9.
# Fail closed on the floor instead (acq_backend_prepare) so the failure mode is a
# clear version message, not a raw clap error or DNS parse failure mid-create.
# shellcheck source=acq.backends/msb-version-policy.sh
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/msb-version-policy.sh"

# Lowest msb version on which acq relies on a `:ro` host-config mount for trusted
# `readonly: true` kit code (ADR-0035 Mechanism 2). 0.7.7 is the version the mount
# behavior was verified on, live (a host-side canary, scripts/qualify-msb-ro-mount) and
# in the upstream source: msb's host-side virtiofs server denies every mutating
# operation on a mount whose `ro` option is set, independent of the guest. Older
# versions were not checked and are refused; prerelease or unparsable versions are
# refused too. This is a floor, not a guarantee: the per-sandbox `msb inspect` check
# below is what confirms THIS sandbox's mount was created read-only.
MSB_RO_MOUNT_MIN_VERSION="0.7.7"

# Default OCI image for provisioned non-OpenCode sandboxes. We default to the SAME image
# family sbx uses: `docker/sandbox-templates:shell-docker`, an Ubuntu-based
# agent template. It ALREADY ships the non-root `agent` user (with passwordless
# sudo), node, git, curl, and ca-certificates (the four kits' runtime
# prerequisites), AND an agent-writable npm global prefix
# (/usr/local/share/npm-global) — so `npm install -g` by the agent user works
# without sudo and without EACCES. Defaulting here makes msb match sbx by
# construction and removes the need to synthesize the agent user / sudo on a
# plain OCI base. It is pullable from Docker Hub without registry auth.
#
# We deliberately do NOT apt-install prerequisites at runtime: the kit net-rules
# lock egress to only the kits' own hosts (api.gsa.usai.gov, github.com, ...),
# so a package mirror is unreachable during provision. This still matters for a
# custom base — bake the tools into the image rather than expecting a runtime
# install. Override with ACQ_MSB_IMAGE to bring your own (e.g. a lighter or
# org-internal image, or a plain OCI base) — a custom image must still provide
# the prerequisites; see the prerequisite contract below.
#
# ADR-0022 (neutral --image / ACQ_IMAGE): the backend-agnostic image knob resolves
# to this variable when ACQ_MSB_IMAGE is not itself set. Precedence: an explicitly
# set ACQ_MSB_IMAGE (the most-specific, backend-scoped var) WINS over the neutral
# ACQ_IMAGE, with a one-time notice, so a user who deliberately set the msb var is
# never silently overridden. The resolution runs at provision time (not here at
# source time) via _acq_msb_resolve_image, because the neutral value may be set by
# the `--image` flag after this file is sourced.
ACQ_MSB_IMAGE="${ACQ_MSB_IMAGE:-}"
_ACQ_MSB_DEFAULT_IMAGE="docker.io/docker/sandbox-templates:shell-docker"
_ACQ_MSB_IMAGE_NOTICE_SHOWN=0

# _acq_msb_resolve_image AGENT — set the OCI image `msb create` should use,
# applying the ADR-0022 precedence: explicit ACQ_MSB_IMAGE > neutral
# --image/ACQ_IMAGE > generic OpenCode base > agent-derived sandbox-template image > built-in default.
# Prints a one-time notice if BOTH the backend var and the neutral image are set
# (backend var wins). Idempotent notice (once per process).
_ACQ_MSB_RESOLVED_IMAGE=""
_ACQ_MSB_RESOLVED_IMAGE_SOURCE=""
_acq_msb_resolve_image() {
  local agent="${1:-shell}"
  local neutral=""
  if command -v acq_resolve_neutral_image >/dev/null 2>&1; then
    neutral=$(acq_resolve_neutral_image)
  fi
  if [ -n "${ACQ_MSB_IMAGE:-}" ]; then
    if [ -n "$neutral" ] && [ "$neutral" != "$ACQ_MSB_IMAGE" ] \
       && [ "${_ACQ_MSB_IMAGE_NOTICE_SHOWN:-0}" != "1" ]; then
      _ACQ_MSB_IMAGE_NOTICE_SHOWN=1
      echo "acq(msb): both ACQ_MSB_IMAGE and a neutral image (--image/ACQ_IMAGE) are set;" >&2
      echo "acq(msb):   using the backend-specific ACQ_MSB_IMAGE='$ACQ_MSB_IMAGE'" >&2
      echo "acq(msb):   (most-specific wins; see ADR-0022). Unset ACQ_MSB_IMAGE to use the" >&2
      echo "acq(msb):   neutral image '$neutral'." >&2
    fi
    _ACQ_MSB_RESOLVED_IMAGE="$ACQ_MSB_IMAGE"
    _ACQ_MSB_RESOLVED_IMAGE_SOURCE="backend"
    return 0
  fi
  if [ -n "$neutral" ]; then
    _ACQ_MSB_RESOLVED_IMAGE="$neutral"
    _ACQ_MSB_RESOLVED_IMAGE_SOURCE="neutral"
    return 0
  fi
  if [ "$agent" = "opencode" ]; then
    _ACQ_MSB_RESOLVED_IMAGE="$ACQ_DEFAULT_OPENCODE_DEVENV_IMAGE"
    _ACQ_MSB_RESOLVED_IMAGE_SOURCE="generic-opencode-default"
    return 0
  fi
  if [ "$agent" = "shell" ]; then
    # The `shell` positional uses acq's own base image, like the Python backend and the
    # sbx base kit: a plain bash workload on the pinned devenv image, never Docker's
    # sandbox-templates template (ADR-0069).
    _ACQ_MSB_RESOLVED_IMAGE="$ACQ_DEFAULT_OPENCODE_DEVENV_IMAGE"
    _ACQ_MSB_RESOLVED_IMAGE_SOURCE="acq-base-default"
    return 0
  fi
  if _ACQ_MSB_RESOLVED_IMAGE=$(acq_agent_template_image "$agent" 2>/dev/null) \
     && [ "$_ACQ_MSB_RESOLVED_IMAGE" != "$_ACQ_MSB_DEFAULT_IMAGE" ]; then
    _ACQ_MSB_RESOLVED_IMAGE_SOURCE="agent-default"
    return 0
  fi
  _ACQ_MSB_RESOLVED_IMAGE="$_ACQ_MSB_DEFAULT_IMAGE"
  _ACQ_MSB_RESOLVED_IMAGE_SOURCE="builtin-default"
}

# _acq_msb_image_not_found_error STDERR — 0 if `msb create`'s error text means
# the image REF does not exist (so an agent-derived default may fall back to the
# shell image), 1 otherwise. Live-verified against msb on Docker Hub and ghcr.io:
# BOTH a nonexistent Docker Hub tag AND a private/nonexistent ghcr.io repo report
#   error: image error: registry error: ... OCI API errors: [OCI API error: manifest unknown]
# i.e. the registry returns `manifest unknown` for not-found regardless of
# whether the repo is private. We therefore treat `manifest unknown` (and the
# other classic not-found phrasings) as fall-back-eligible, but NOT auth/network
# failures (`unauthorized`, TLS, connection refused, …): those are real problems
# with the requested image that must surface, not be papered over by a fallback.
# The auth/network deny-list is checked FIRST so a message that somehow carries
# both never falls back.
_acq_msb_image_not_found_error() {
  case "$1" in
    *unauthorized*|*Unauthorized*|*authentication\ required*|*denied*|*Denied*|*forbidden*|*Forbidden*|*TLS*|*tls*|*timeout*|*connection\ refused*|*no\ route*) return 1 ;;
    *manifest\ unknown*|*name\ unknown*|*not\ found*|*Not\ found*|*No\ such\ image*|*repository\ does\ not\ exist*) return 0 ;;
    *) return 1 ;;
  esac
}

# Prerequisite tools the pinned four kits need at runtime, expected to be
# PRESENT IN THE BASE IMAGE (the default sandbox-templates:shell-docker provides
# all four):
#   node          — usai-provider merge-global-config.mjs
#   git           — agentic-coding-playbook clone + git-ssh-sign
#   curl          — health/verification checks
#   update-ca-certificates — zscaler-ca-certificate trust rebuild
# Before applying kits, the adapter VERIFIES these are present and warns if not
# (it does NOT install them — see the note above about locked egress). Set
# ACQ_MSB_SKIP_PREREQ_CHECK=1 to skip the check entirely.
ACQ_MSB_SKIP_PREREQ_CHECK="${ACQ_MSB_SKIP_PREREQ_CHECK:-}"

# Where fetched neutral kits are materialized for this run (msb has no native
# kit mechanism, so acq drives the parsed operations itself).
# (The resolvers run outside the expansions below: a failing command
# substitution in an assignment would trip errexit while this file is sourced.)
_acq_ud=$(acq_xdg_dir XDG_CACHE_HOME .cache) || _acq_ud=""
ACQ_MSB_KIT_CACHE="${ACQ_MSB_KIT_CACHE:-${_acq_ud:+$_acq_ud/acq/kits}}"
unset _acq_ud

# Max seconds to wait for `msb exec` to work after create (the guest boots in
# the background; kit application must not race it). Mirrors sbx's
# ACQ_EXEC_READY_TIMEOUT.
ACQ_MSB_EXEC_READY_TIMEOUT="${ACQ_MSB_EXEC_READY_TIMEOUT:-${ACQ_EXEC_READY_TIMEOUT:-60}}"

# USAi provider facts for --secret binding; common.sh owns the canonical values.
USAI_PROVIDER_HOST="${USAI_PROVIDER_HOST:-api.gsa.usai.gov}"
USAI_PROVIDER_BIND_HOSTS="${USAI_PROVIDER_BIND_HOSTS:-$USAI_PROVIDER_HOST}"
USAI_PROVIDER_KEY_ENV="${USAI_PROVIDER_KEY_ENV:-USAI_API_KEY}"
ACQ_MSB_USAI_HOST="$USAI_PROVIDER_BIND_HOSTS"

# GitHub credential hosts for the msb --secret binding. Bind the REST API and
# git-transport hosts so both API calls and HTTPS git clone/push can substitute
# the token on the wire. The env var name is GITHUB_TOKEN (the neutral
# service->env mapping; kits also accept GH_TOKEN).
ACQ_MSB_GITHUB_HOST="${ACQ_MSB_GITHUB_HOST:-github.com,api.github.com,codeload.github.com}"

# _acq_msb_service_binding SERVICE [SANDBOX] -> "ENVVAR<TAB>HOST" for services
# the msb adapter binds via `--secret ENV@HOST`, or empty for services it does
# not bind. Single source of truth for the bind (provision), rotate (set), and
# unbind (secret rm) paths.
#
# GENERIC custom endpoints: usai + github keep their
# compiled-in mapping (so their behavior/tests are unchanged), but ANY OTHER
# service now resolves its (env, host) from the acq secret store's non-secret
# endpoint sidecar (acq_secret_meta_resolve, written by `acq secret set SVC
# --host H --env E`). So an arbitrary custom endpoint stored with a host/env is
# bound generically instead of being stored-but-inert. Absence of a sidecar =>
# empty (no binding), preserving prior behavior for services with no mapping.
#
# HOST may be a comma-separated multi-host list (mirroring sbx set-custom);
# msb's `--secret ENV@HOST[,HOST...]` accepts that form (verified msb 0.6.7).
# The optional SANDBOX arg gives scoped-sidecar precedence over the global one.
_acq_msb_service_binding() {
  local _service="$1" _sandbox="${2:-}" _meta _host _env _rc
  # Sidecar FIRST: an explicit `--host` recorded at `acq secret set`
  # must win over the compiled-in usai/github mapping — the sbx backend gives
  # the user's host the same precedence, and a compiled-in short-circuit here
  # silently re-bound a self-hosted token to the default endpoint. Absent
  # sidecar => compiled-in mapping for usai/github, empty (no binding) for
  # anything else — prior behavior unchanged.
  if command -v acq_secret_meta_resolve >/dev/null 2>&1; then
    _rc=0
    _meta=$(_acq_msb_secret_meta_binding "$_service" "$_sandbox" 2>/dev/null) || _rc=$?
    case "$_rc" in
      0) printf '%s\n' "$_meta"; return 0 ;;
      2) ;; # Truly absent metadata permits the registry/default fallback.
      *) return 1 ;;
    esac
  fi
  case "$_service" in
    github)
      _acq_msb_binding_ok GITHUB_TOKEN "$ACQ_MSB_GITHUB_HOST" || return 1
      printf '%s\t%s\n' "GITHUB_TOKEN" "$ACQ_MSB_GITHUB_HOST"; return 0 ;;
  esac
  # Providers (the default one included) are resolved from acq's registry + the
  # validated facts, never from a compiled-in table: there is no `usai` branch.
  if command -v acq_provider_binding_host_env >/dev/null 2>&1; then
    # Unknown custom services are genuinely unmapped. A known provider whose
    # facts/registry cannot be resolved is a failure, not permission to skip it.
    _rc=0
    _meta=$(acq_provider_binding_host_env "$_service" "$_sandbox" 2>/dev/null) || _rc=$?
    if [ "$_rc" -ne 0 ]; then
      [ "$_rc" -eq 1 ] || return 1
      _acq_msb_provider_unknown "$_service" "$_sandbox" || return 1
      printf '\t\n'; return 0
    fi
    if [ -n "$_meta" ]; then
      local _tab
      _tab=$(printf '\t')
      case "$_meta" in *"$_tab"*) ;; *) return 1 ;; esac
      _host=${_meta%%"$_tab"*}; _env=${_meta#*"$_tab"}
      _acq_msb_binding_ok "$_env" "$_host" || return 1
      printf '%s\t%s\n' "$_env" "$_host"
      return 0
    fi
    return 1
  fi
  printf '\t\n'
}

# Endpoint identity is independent of ambient delivery selection. Only a service
# absent from both the credential registry/defaults and target facts is unknown.
# Lookup failures must not turn a known provider into a successful unmapped skip.
_acq_msb_provider_unknown() {
  local service="$1" sandbox="$2" key_env ids
  command -v acq_provider_credential_key_env >/dev/null 2>&1 || return 1
  command -v acq_provider_sandbox_provider_ids >/dev/null 2>&1 || return 1
  key_env=$(acq_provider_credential_key_env "$service" 2>/dev/null) || return 1
  [ -z "$key_env" ] || return 1
  ids=$(acq_provider_sandbox_provider_ids "${ACQ_RESOLVED_BACKEND:-}" "$sandbox" 2>/dev/null) || return 1
  if grep -Fxq -- "$service" <<<"$ids"; then return 1; fi
  return 0
}

# Strict MSB sidecar lookup: 2 means absent; 1 means malformed/unreadable.
# Never allow an invalid scoped record to fall through to a global endpoint.
# Keep the legacy shared resolver's contract unchanged for other backends.
_acq_msb_secret_meta_binding() {
  local service="$1" sandbox="${2:-}" scope key file line host env tab
  tab=$(printf '\t')
  if [ -e "$ACQ_SECRET_META_DIR" ] || [ -L "$ACQ_SECRET_META_DIR" ]; then
    [ -d "$ACQ_SECRET_META_DIR" ] && [ -r "$ACQ_SECRET_META_DIR" ] && [ -x "$ACQ_SECRET_META_DIR" ] || return 1
  fi
  for scope in "$sandbox" ""; do
    key=$(_acq_secret_key "$service" "$scope") || return 1
    file=$(_acq_secret_meta_file_for "$key") || return 1
    if [ -e "$file" ] || [ -L "$file" ]; then
      [ -f "$file" ] && [ -r "$file" ] || return 1
      IFS= read -r line < "$file" || return 1
      case "$line" in *"$tab"*) ;; *) return 1 ;; esac
      host=${line%%"$tab"*}; env=${line#*"$tab"}
      _acq_msb_binding_ok "$env" "$host" || return 1
      printf '%s\t%s\n' "$env" "$host"; return 0
    fi
    [ -n "$sandbox" ] || break
  done
  return 2
}

# Discover relevant sidecars without discarding invalid filesystem entries.
# The shared legacy listing intentionally lists regular files only; restart must
# also validate effective directories/dangling links, with scoped precedence.
_acq_msb_secret_meta_services() {
  local sandbox="$1" file base rest service seen=" " services=()
  if [ -e "$ACQ_SECRET_META_DIR" ] || [ -L "$ACQ_SECRET_META_DIR" ]; then
    [ -d "$ACQ_SECRET_META_DIR" ] && [ -r "$ACQ_SECRET_META_DIR" ] && [ -x "$ACQ_SECRET_META_DIR" ] || return 1
  else
    return 0
  fi
  for file in "$ACQ_SECRET_META_DIR"/*; do
    [ -e "$file" ] || [ -L "$file" ] || continue
    base=${file##*/}; service=""
    case "$base" in acq.*) rest=${base#acq.} ;; *) continue ;; esac
    if [ -n "$sandbox" ] && [ "${base#acq.${sandbox}.}" != "$base" ]; then
      service=${base#acq.${sandbox}.}
      # Legacy dotted scopes/services are ambiguous, not current service names.
      case "$service" in *.*) continue ;; esac
    else
      case "$rest" in *.*) continue ;; *) service="$rest" ;; esac
    fi
    [ -n "$service" ] || continue
    case "$seen" in *" $service "*) continue ;; esac
    seen="$seen$service "
    services+=("$service")
  done
  # Validate only the effective record, never a global record it shadows.
  for service in ${services[@]+"${services[@]}"}; do
    _acq_msb_secret_meta_binding "$service" "$sandbox" >/dev/null 2>&1 || { _acq_msb_binding_error "$service"; return 1; }
    printf '%s\n' "$service"
  done
}

# The kits expect an unprivileged `agent` user with HOME=/home/agent (the sbx
# agent-template contract). The default image already provides it; but a plain
# OCI base override (e.g. node:22-bookworm) does not, so the adapter creates it
# at provision (see _acq_msb_ensure_agent_user), addressing it by NAME — the uid
# is whatever the base image leaves free (1000 is often taken by a pre-existing
# user, e.g. `node` on node:22-bookworm).

# Guest memory and vCPU allocation.
# ---------------------------------------------------------------------------
# msb 0.6.x defaults a sandbox to 512 MiB RAM and 1 vCPU (see the microsandbox
# config defaults DEFAULT_MEMORY_MIB=512 / DEFAULT_CPUS=1). The microVM has NO
# swap, so a process that exceeds guest RAM is OOM-killed by the guest kernel and
# simply prints "Killed". A Node.js agent TUI like opencode blows past 512 MiB
# immediately, so a create with no memory flag left the user with an agent that
# started and was instantly killed. sbx sizes its
# agent templates generously; msb runs a plain base and must be told, so acq
# passes a generous default here (4 GiB / 2 vCPU) and lets it be tuned.
#
# `msb create` accepts `-m/--memory SIZE` and `-c/--cpus N` (verified against the
# microsandbox SandboxOpts). SIZE takes a single-char unit suffix: `G`/`g` = GiB,
# `M`/`m` = MiB, and a bare number = MiB (there is NO multi-char MiB/GiB suffix).
# So `4G`, `4096`, and `4g` are equivalent. Set ACQ_MSB_MEMORY empty to omit the
# flag and fall back to msb's 512 MiB default (uses `-`, not `:-`, so an
# explicitly-empty value disables the flag rather than re-defaulting). Same for
# ACQ_MSB_CPUS.
ACQ_MSB_MEMORY="${ACQ_MSB_MEMORY-4G}"
ACQ_MSB_CPUS="${ACQ_MSB_CPUS-2}"

# Guest DNS. msb forwards guest queries from its HOST-SIDE network stack to the
# host's resolvers, so a corporate/tunnel resolver (Zscaler's 100.64.0.x) is
# reachable and answers exactly what the host sees. That matters for
# split-horizon names: on a ZPA host, gitlab.login.gov and api.gsa.usai.gov
# resolve to private 100.64.x addresses that ride the tunnel's allow-listed
# path, while a public resolver returns the public load balancer, which rejects
# the flow (403) or has no route. Earlier acq versions pinned 1.1.1.1 on the
# assumption the host resolver was unreachable from the microVM; that predates
# the host-side stack (verified on msb 0.6.16). Leave empty to use the host's
# resolvers; set to force a specific resolver.
ACQ_MSB_DNS_NAMESERVER="${ACQ_MSB_DNS_NAMESERVER:-}"

# msb's DNS rebind protection drops answers that point at private ranges,
# which is exactly what split-horizon/ZPA names resolve to (100.64.x), so the
# name silently resolves to nothing. acq turns it off only where that applies:
# when the host's own resolvers sit in 100.64.0.0/10, the CGNAT range ZPA uses
# for both its resolvers and its synthetic app addresses (see
# _acq_msb_host_resolvers_in_cgnat). A host without such resolvers gains
# nothing from the relaxation and keeps msb's default. What the protection
# guards: msb maps a kit's allow@host rule onto the resolved IP, and without it
# an allowed domain whose DNS an attacker influences could steer the guest at
# private space (other tunnel app segments, the msb gateway) under that rule.
# Mitigations that remain: only named kit hosts are allowed under
# strict/balanced, answers come from the host's corporate resolver over the
# tunnel, IP-group rules (allow@public) never admit private addresses, and
# injected secrets are bound to the upstream TLS identity so a rebound endpoint
# cannot receive them. Three values: empty = auto (above); 1/true/on = always
# keep the protection; 0/false/off = always disable it (the escape hatch when
# detection misses, e.g. the tunnel was down at create time).
ACQ_MSB_DNS_REBIND_PROTECTION="${ACQ_MSB_DNS_REBIND_PROTECTION:-}"
case "$(printf '%s' "$ACQ_MSB_DNS_REBIND_PROTECTION" | tr '[:upper:]' '[:lower:]')" in
  "")             ;;
  1|true|yes|on)  ACQ_MSB_DNS_REBIND_PROTECTION="1" ;;
  0|false|no|off) ACQ_MSB_DNS_REBIND_PROTECTION="0" ;;
  *)
    printf 'acq(msb): WARNING: invalid ACQ_MSB_DNS_REBIND_PROTECTION=%s (expected 1|0|empty); using auto\n' "$ACQ_MSB_DNS_REBIND_PROTECTION" >&2
    ACQ_MSB_DNS_REBIND_PROTECTION=""
    ;;
esac

# _acq_msb_host_resolver_lines — the resolver listing msb's host-side stack
# will use. /etc/resolv.conf on every platform: on macOS configd writes it from
# the global DNS state (State:/Network/Global/DNS), the one source msb reads,
# whereas `scutil --dns` also lists domain-scoped supplemental resolvers msb
# never consults. Tests override this to feed a fixture.
_acq_msb_host_resolver_lines() {
  cat /etc/resolv.conf 2>/dev/null
  return 0
}

# _acq_msb_host_resolvers_in_cgnat — true when any host resolver sits in
# 100.64.0.0/10 (second octet 64-127), the ZPA signature.
_acq_msb_host_resolvers_in_cgnat() {
  local ip o2
  for ip in $(_acq_msb_host_resolver_lines | awk '$1 == "nameserver" { print $2 }'); do
    case "$ip" in 100.*.*.*) ;; *) continue ;; esac
    o2=${ip#100.}; o2=${o2%%.*}
    case "$o2" in ""|*[!0-9]*) continue ;; esac
    if [ "$o2" -ge 64 ] && [ "$o2" -le 127 ]; then return 0; fi
  done
  return 1
}

# ---------------------------------------------------------------------------
# TLS-interception UPSTREAM trust (corporate MITM proxy, e.g. Zscaler)
# ---------------------------------------------------------------------------
# SCOPE: this block is defense-in-depth for the case where a corporate
# TLS-intercepting proxy GENUINELY TERMINATES an outbound endpoint (presents its
# own corporate-signed leaf). It is NOT a cure-all for "the guest can't reach the
# network"; see docs/KNOWN_FAILURE_MODES.md §30, which separates that broad-egress
# failure (stale msb state; fixed by a data wipe + reinstall) and the USAi
# split-horizon DNS failure (needs a resolver that can see the internal zone) from
# this genuine-interception case.
#
# acq enables msb `--tls-intercept` so msb can substitute injected secrets on the
# wire (see the --tls-intercept block in acq_backend_provision). That runs a
# HOST-SIDE TLS proxy which re-originates an outbound TLS connection to the real
# server. Behind a terminating corporate proxy that "real server" is the proxy
# itself, presenting a corporate-signed leaf, so msb's proxy must trust the
# CORPORATE ROOT on its UPSTREAM leg.
#
# msb verifies that upstream leg against the host's native trust store. Crucially,
# `--trust-host-cas` does NOT help here — it only ships host CAs into the GUEST,
# not into the proxy's upstream verifier. When the host's native-cert enumeration
# does not surface the corporate root (uneven on macOS: it depends on which
# keychain / trust-settings domain the root lives in), the upstream handshake
# fails AFTER the guest-facing TLS already completed, and the guest client sees
# `curl: (56) … unexpected eof` for every terminated host — not a 401.
#
# FIX: pass the corporate root explicitly to msb's UPSTREAM verifier via
# `--tls-upstream-ca-cert <PEM>` (msb ADDS it to the native roots; the flag is
# repeatable / a file may bundle multiple certs). Two ways to supply it:
#
#   1. ACQ_MSB_UPSTREAM_CA_CERT — explicit path(s) to PEM file(s) (colon- or
#      space-separated). Highest precedence; passed through verbatim. Use this
#      when you already have the corporate root on disk, or on non-macOS hosts.
#
#   2. Auto-detect (macOS default, on). When no explicit path is set, acq exports
#      the host's search-list root CAs to a PEM under its state dir and passes
#      THAT. This captures the corporate root exactly as the host trusts it,
#      sidestepping the native-cert loader's keychain/trust-settings gaps. Toggle
#      off with ACQ_MSB_UPSTREAM_CA_AUTODETECT=0.
#
# Normalized like the other on/off toggles. Auto-detect only runs on macOS (it
# uses the `security` tool); elsewhere it is a no-op and only the explicit path
# (option 1) applies.
ACQ_MSB_UPSTREAM_CA_CERT="${ACQ_MSB_UPSTREAM_CA_CERT:-}"
ACQ_MSB_UPSTREAM_CA_AUTODETECT="${ACQ_MSB_UPSTREAM_CA_AUTODETECT-1}"
case "$(printf '%s' "$ACQ_MSB_UPSTREAM_CA_AUTODETECT" | tr '[:upper:]' '[:lower:]')" in
  ""|0|false|no|off) ACQ_MSB_UPSTREAM_CA_AUTODETECT="" ;;
  *)                 ACQ_MSB_UPSTREAM_CA_AUTODETECT="1" ;;
esac

# Where the auto-detected host CA bundle is written for the upstream verifier.
_acq_ud=$(acq_state_dir) || _acq_ud=""
ACQ_MSB_UPSTREAM_CA_FILE="${ACQ_MSB_UPSTREAM_CA_FILE:-${_acq_ud:+$_acq_ud/msb/host-upstream-cas.pem}}"
unset _acq_ud

# REPRODUCTION / TESTING toggle. A host whose corporate proxy does NOT intercept
# api.gsa.usai.gov / github.com (e.g. those domains are on a proxy bypass list)
# cannot locally reproduce the upstream-trust failure, because the msb proxy talks
# straight to the real endpoints. Setting ACQ_MSB_NO_UPSTREAM_CA=1 SUPPRESSES the
# fix (emits no --tls-upstream-ca-cert even when one is available), so the sandbox
# behaves as an environment where native-cert loading misses the corporate root.
# Use it to confirm the failure and that the fix resolves it. Off by default.
ACQ_MSB_NO_UPSTREAM_CA="${ACQ_MSB_NO_UPSTREAM_CA:-}"

# Balanced egress baseline (ADR-0018)
# ---------------------------------------------------------------------------
# msb defaults guest egress to NONE, so without a baseline an msb sandbox is far
# more locked down than an sbx one (whose "balanced" policy allows a broad set of
# dev hosts: AI services, package registries, code/container hosts, cloud infra,
# OS packages, cert-validation hosts). To reach parity, acq applies the SAME host
# set as the sbx "balanced" policy by default: it emits `--net-default-egress deny`
# plus an `allow@<host>:tcp:<port>` rule per entry in the vendored host list, on top
# of the kits' own caps.network.allow. Egress is therefore restricted TO the balanced
# set (deny-by-default + allowlist), matching sbx "balanced". The deny-default is
# scoped to EGRESS only (ADR-0019): ingress keeps msb's baseline `allow` so
# create-time `-p HOST:GUEST` published ports stay reachable (a symmetric
# `--net-default deny` would RST inbound to them).
#
# Network egress posture is selected by the NEUTRAL tier vocabulary
# `ACQ_NETWORK_TIER` (strict|balanced|open, default balanced), which the patterns
# network-tiers contract (agentic-coding-patterns ADR-0002) defines for all
# backends. This adapter maps the tier to msb's native egress primitive at
# provision time (see acq_backend_provision):
#
#   strict   = deny-by-default egress, kit caps.network.allow ONLY (no baseline).
#              The most locked-down posture; recommended for GFE / high-assurance.
#   balanced = deny-by-default egress + the curated baseline (the sbx "balanced"
#              mirror in msb-balanced-hosts.txt, ADR-0018) UNIONED with the kits'
#              own allow rules. The default when unspecified.
#   open     = unrestricted egress (no deny-default). Testing only, never GFE;
#              gated behind an explicit confirmation (see ACQ_NETWORK_TIER below).
#
# ALL tiers keep deny-by-default EXCEPT open; the tier only sizes the baseline
# allowlist. This normalizes to a lowercase enum, fail-closed to `balanced` on an
# invalid value.
#
# DEPRECATED ALIAS — `ACQ_MSB_BALANCED_EGRESS` predates the neutral tier and is
# retained for one deprecation window. It maps into the tier fail-safe (tighter,
# never looser): a "1"/on value -> `balanced`; a "0"/off/empty value -> `strict`
# (NOT the old permissive no-deny-default behavior — an upgrade must never
# silently loosen egress). `ACQ_NETWORK_TIER` wins when both are set. A one-time
# notice points the user at the neutral selector. The alias is removed in a
# future major (the msb-emitter rename is tracked separately).
_acq_msb_balanced_egress_alias=""    # "" = unset, "balanced"/"strict" once resolved
if [ "${ACQ_MSB_BALANCED_EGRESS+set}" = set ]; then
  case "$(printf '%s' "$ACQ_MSB_BALANCED_EGRESS" | tr '[:upper:]' '[:lower:]')" in
    ""|0|false|no|off) _acq_msb_balanced_egress_alias="strict" ;;
    *)                 _acq_msb_balanced_egress_alias="balanced" ;;
  esac
fi

if [ -n "${ACQ_NETWORK_TIER+set}" ] && [ -n "$ACQ_NETWORK_TIER" ]; then
  # Neutral selector present and non-empty: it wins outright.
  _acq_net_tier_source="$ACQ_NETWORK_TIER"
elif [ -n "$_acq_msb_balanced_egress_alias" ]; then
  # Only the deprecated alias is set: honor it (fail-safe mapping above) and warn
  # once. Kept a plain guarded stderr note (no reusable warn-once helper exists).
  _acq_net_tier_source="$_acq_msb_balanced_egress_alias"
  if [ -z "${_ACQ_NETWORK_TIER_ALIAS_WARNED:-}" ]; then
    printf 'acq(msb): notice: ACQ_MSB_BALANCED_EGRESS is deprecated; use ACQ_NETWORK_TIER (strict|balanced|open).\n' >&2
    printf 'acq(msb):   mapped ACQ_MSB_BALANCED_EGRESS=%s -> ACQ_NETWORK_TIER=%s. A former "off" now means strict\n' "$ACQ_MSB_BALANCED_EGRESS" "$_acq_msb_balanced_egress_alias" >&2
    printf 'acq(msb):   (deny-by-default, kit hosts only) — set ACQ_NETWORK_TIER=open if you truly need unrestricted egress.\n' >&2
    _ACQ_NETWORK_TIER_ALIAS_WARNED=1
  fi
else
  _acq_net_tier_source="balanced"
fi

ACQ_NETWORK_TIER="$(printf '%s' "$_acq_net_tier_source" | tr '[:upper:]' '[:lower:]')"
case "$ACQ_NETWORK_TIER" in
  strict|balanced|open) ;;
  *)
    printf 'acq(msb): WARNING: invalid ACQ_NETWORK_TIER=%s (expected strict|balanced|open); falling back to balanced\n' "$_acq_net_tier_source" >&2
    ACQ_NETWORK_TIER="balanced"
    ;;
esac
unset _acq_net_tier_source _acq_msb_balanced_egress_alias

# The `open` tier disables deny-by-default egress entirely — an explicit,
# audited escape hatch, never a default and never appropriate for GFE. It is
# gated like `--privileged`: it requires an explicit confirmation token
# (ACQ_NETWORK_TIER_CONFIRM_OPEN=1) or acq fails closed at provision time. This
# is validated in acq_backend_provision (not here) so a stale env var that is
# never used to provision cannot abort an unrelated acq invocation.
ACQ_NETWORK_TIER_CONFIRM_OPEN="${ACQ_NETWORK_TIER_CONFIRM_OPEN:-}"

# Path to the vendored host list (a verbatim mirror of `sbx policy inspect
# local-policy`; see acq.backends/msb-balanced-hosts.txt). Override to point at a
# site-specific list. ACQ_SCRIPT_DIR is exported by the acq entry point (and set
# by the offline test harness before this adapter is sourced).
ACQ_MSB_BALANCED_HOSTS_FILE="${ACQ_MSB_BALANCED_HOSTS_FILE:-${ACQ_SCRIPT_DIR:-.}/acq.backends/msb-balanced-hosts.txt}"

# ---------------------------------------------------------------------------
# Post-hoc port publish state (ADR-0015)
# ---------------------------------------------------------------------------
# acq manages its OWN ssh keypair (never the user's ~/.ssh) under its state dir,
# and records the `msb ssh serve` + `ssh -L` PIDs per sandbox so `acq rm`/stop can
# tear them down. State lives under $XDG_STATE_HOME/acq (falling back to
# ~/.local/state/acq); override the whole root with ACQ_STATE_DIR (tests do).
# Only absolute values are honored (see userdirs.sh). A relative ACQ_STATE_DIR is
# refused by the entry point before any adapter loads; here it resolves to empty
# rather than to a directory under the current one, and so do the defaults
# derived from it (empty, never root-anchored).
ACQ_STATE_DIR="$(acq_state_dir)" || ACQ_STATE_DIR=""
ACQ_MSB_SSH_DIR="${ACQ_MSB_SSH_DIR:-${ACQ_STATE_DIR:+$ACQ_STATE_DIR/ssh}}"
ACQ_MSB_SSH_KEY="${ACQ_MSB_SSH_KEY:-${ACQ_MSB_SSH_DIR:+$ACQ_MSB_SSH_DIR/msb_id_ed25519}}"
ACQ_MSB_SSH_KNOWN_HOSTS="${ACQ_MSB_SSH_KNOWN_HOSTS:-${ACQ_MSB_SSH_DIR:+$ACQ_MSB_SSH_DIR/known_hosts}}"
ACQ_MSB_PORTS_DIR="${ACQ_MSB_PORTS_DIR:-${ACQ_STATE_DIR:+$ACQ_STATE_DIR/ports}}"
ACQ_MSB_CLONES_DIR="${ACQ_MSB_CLONES_DIR:-${ACQ_STATE_DIR:+$ACQ_STATE_DIR/clones}}"
# Create-time startup-script staging state (ADR-0017). The staged host file list
# is reset per provision; declare it at module scope so cleanup references are
# always defined even if provision is not the entry point.
_ACQ_MSB_STARTUP_STAGE_FILES=()
_ACQ_MSB_STARTUP_STAGED=""
_ACQ_MSB_ATTEMPT_GENERATION=""
_ACQ_MSB_ATTEMPT_PYTHON=""
_ACQ_MSB_ATTEMPT_CLONE=""
_ACQ_MSB_ATTEMPT_ACTIVE=""
_ACQ_MSB_CREATE_STARTED=""

_acq_msb_cleanup_uncreated_attempt() {
  [ -n "${_ACQ_MSB_ATTEMPT_ACTIVE:-}" ] || return 0
  if [ -z "${_ACQ_MSB_CREATE_STARTED:-}" ] || _acq_msb_confirm_absent "${_ACQ_MSB_ATTEMPT_NAME:-}"; then
    [ -z "${_ACQ_MSB_ATTEMPT_CLONE:-}" ] || _acq_msb_clone_cleanup "$_ACQ_MSB_ATTEMPT_NAME"
    acq_provider_input_discard msb "$_ACQ_MSB_ATTEMPT_NAME" "$_ACQ_MSB_ATTEMPT_GENERATION" "$_ACQ_MSB_ATTEMPT_PYTHON" || true
  fi
  _ACQ_MSB_ATTEMPT_GENERATION=""
  _ACQ_MSB_ATTEMPT_PYTHON=""
  _ACQ_MSB_ATTEMPT_CLONE=""
  _ACQ_MSB_ATTEMPT_ACTIVE=""
  _ACQ_MSB_CREATE_STARTED=""
}
# Per-kit readonly-file rewrite table: declared guest path -> read-only mount
# path. Trusted startup code is never executed from a guest-writable copy.
_ACQ_MSB_RO_REWRITE_FROM=()
_ACQ_MSB_RO_REWRITE_TO=()
# SSH user for the serve listener. `msb ssh serve` authorizes a key host-wide;
# the login user on the loopback listener defaults to root (override if a
# deployment's msb serve expects a different account).
ACQ_MSB_SSH_USER="${ACQ_MSB_SSH_USER:-root}"

# ---------------------------------------------------------------------------
# Host ssh-agent / socket forwarding over msb --vsock (ADR-0021)
# ---------------------------------------------------------------------------
# msb >= 0.6.9 exposes a HOST unix socket at guest AF_VSOCK CID 2:PORT via a
# create-time `--vsock HOST_PATH:PORT[/stream|/dgram]` flag. git/ssh in the guest
# speak a unix socket path (SSH_AUTH_SOCK), not vsock, so an in-guest socat
# bridge translates the vsock route back to a unix socket. See ADR-0021.
#
# Fixed guest vsock port for the ssh-agent route (avoids msb's reserved 123).
# SINGLE SOURCE OF TRUTH for the port: the neutral helper in common.sh emits the
# --vsock route on this port and the in-guest socat bridge connects to it, so
# they must never diverge. If a user overrides ACQ_SSH_AGENT_VSOCK_PORT (the
# neutral name common.sh reads), honor it here too so the route and the bridge
# stay in lockstep; otherwise both default to 3552.
ACQ_MSB_SSH_AGENT_VSOCK_PORT="${ACQ_MSB_SSH_AGENT_VSOCK_PORT:-${ACQ_SSH_AGENT_VSOCK_PORT:-3552}}"
# Where SSH_AUTH_SOCK points inside the guest — the unix socket the socat bridge
# listens on and forwards to the host agent over vsock.
ACQ_MSB_SSH_AGENT_GUEST_SOCK="${ACQ_MSB_SSH_AGENT_GUEST_SOCK:-/home/agent/.acq/ssh-agent.sock}"
# Defense-in-depth: the guest sock path is interpolated into a root/agent `sh -c`
# string when starting the socat bridge and writing the marker. It is acq's own
# constant, but a user MAY override it — reject anything but an absolute path in a
# word-safe charset so a stray quote/space can never break out of the `sh -c`.
# Validate the WHOLE string with a negated character class (a `/[chars]*` glob
# would only check the second character), and require a leading slash.
case "$ACQ_MSB_SSH_AGENT_GUEST_SOCK" in
  /*) : ;;  # must be absolute
  *)
    echo "acq(msb): warning: ignoring non-absolute ACQ_MSB_SSH_AGENT_GUEST_SOCK='$ACQ_MSB_SSH_AGENT_GUEST_SOCK'; using default." >&2
    ACQ_MSB_SSH_AGENT_GUEST_SOCK="/home/agent/.acq/ssh-agent.sock"
    ;;
esac
case "$ACQ_MSB_SSH_AGENT_GUEST_SOCK" in
  *[!A-Za-z0-9._/-]*)
    echo "acq(msb): warning: ignoring unsafe ACQ_MSB_SSH_AGENT_GUEST_SOCK='$ACQ_MSB_SSH_AGENT_GUEST_SOCK'; using default." >&2
    ACQ_MSB_SSH_AGENT_GUEST_SOCK="/home/agent/.acq/ssh-agent.sock"
    ;;
esac
# Host-side home of the per-sandbox managed ssh-agent route links (ADR-0021,
# reboot-proof route). The automatic ssh-agent --vsock route names
# "<dir>/<sandbox>.sock", a symlink acq re-points at the current host
# SSH_AUTH_SOCK on every bridge (re)start; msb dials that path per guest
# connection and follows the link, so the persisted route never goes stale when
# the host agent moves (macOS launchd mints a new socket path per login).
ACQ_MSB_SSH_AGENT_LINK_DIR="${ACQ_STATE_DIR:+$ACQ_STATE_DIR/msb/ssh-agent}"
# msb connect()s to the link path itself, so it must fit a sockaddr_un: 104
# bytes on macOS including the NUL terminator (108 on Linux). Budget for the
# smaller platform.
ACQ_MSB_SUN_PATH_MAX=103
# The ssh-agent forward feature needs msb >= 0.6.9 (first release with --vsock).
# Keep a feature-specific constant so the forward path stays self-documenting.
MIN_MSB_VSOCK_VERSION="0.6.9"
# Share the ssh-agent guest port with common.sh's neutral helper so both sides
# agree on the port (the helper emits it, this adapter translates it). This is
# the SAME value as ACQ_MSB_SSH_AGENT_VSOCK_PORT above by construction, so the
# published --vsock route and the socat bridge's VSOCK-CONNECT target match.
ACQ_SSH_AGENT_VSOCK_PORT="${ACQ_SSH_AGENT_VSOCK_PORT:-$ACQ_MSB_SSH_AGENT_VSOCK_PORT}"
# Module-scope flag: set to 1 during provision when an ssh-agent forward is
# emitted, so provision knows to start the bridge and record the marker. Reset
# per provision. acq_backend_start reads the persisted marker instead.
_ACQ_MSB_SSH_AGENT_FORWARDING=0
# Module-scope flag: set to 1 once the ssh-agent trust-boundary notice has been
# printed, so the "forwarding host ssh-agent" notice appears at most once per
# process even if the vsock-flag helper runs more than once. See ADR-0021.
_ACQ_MSB_SSH_AGENT_NOTICE_SHOWN=0
# Module-scope flag: set to 1 once the "cannot probe host port availability"
# notice has been printed, so a provision publishing several ports on a shell
# without /dev/tcp says it once instead of per port. See ADR-0034.
_ACQ_MSB_HOST_PROBE_NOTICE_SHOWN=0

# Module-level monotonic counter for ephemeral serve-port selection. The call
# site is `sport=$(_acq_msb_pick_ephemeral_port)` — a COMMAND SUBSTITUTION, which
# runs in a subshell, so a plain shell variable incremented inside the helper
# would never persist back to the caller (every publish would recompute the same
# value — exactly the bug this avoids). The counter is therefore persisted in a small
# file under the ports state dir so consecutive publishes in one process read
# distinct, increasing values. Seeded from a per-process random base.
_ACQ_MSB_PORT_SEQ_FILE="${ACQ_MSB_PORTS_DIR:+$ACQ_MSB_PORTS_DIR/.port-seq}"

# Per-process random base offset for ephemeral serve-port selection, evaluated
# ONCE when this file is sourced (not per call). Spreads different processes
# across the range while the persisted per-call counter provides distinct
# offsets WITHIN a process. $$, $RANDOM (bash; empty under POSIX sh,
# handled by the ${RANDOM:-0} default), and the seconds clock give spread.
_ACQ_MSB_PORT_BASE="${_ACQ_MSB_PORT_BASE:-$(( ($$ + ${RANDOM:-0} + $(date +%s 2>/dev/null || echo 0)) % 40000 ))}"

# ---------------------------------------------------------------------------
# Version parsing (comparison and constants live in msb-version-policy.sh)
# ---------------------------------------------------------------------------

# Parse `msb --version` → bare X.Y.Z. Only final releases are accepted:
# prerelease/build-suffixed output such as 0.7.3-rc1 must fail closed rather
# than being treated as the fixed final 0.7.3.
_acq_msb_version() {
  local raw
  if ! raw=$(_acq_msb_cli --version 2>/dev/null); then
    return 0
  fi
  printf '%s\n' "$raw" | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?([+-][^[:space:]]*)?' | head -n1 || true
}

_acq_msb_version_is_final() {
  case "$1" in
    *[-+]* ) return 1 ;;
    * ) return 0 ;;
  esac
}

# ---------------------------------------------------------------------------
# acq_backend_check_version — CLI presence + version floor ONLY; fail closed
# ---------------------------------------------------------------------------
# Split out of acq_backend_prepare so verbs that merely TOUCH existing sandbox
# state (ls/stop/start/rm/exec/...) can be guarded too, without paying for the
# `msb doctor` host-readiness probe that only provisioning needs. Without this,
# those verbs reached msb unguarded and surfaced raw upstream errors — most
# visibly `database schema is newer than this msb binary` from a blocked 0.7.x
# that had already migrated the catalog. Cheap: one `msb --version`, no network,
# no host mutation. See ADR-0032.
acq_backend_check_version() {
  if ! command -v msb >/dev/null 2>&1; then
    echo "error: msb (microsandbox) CLI not found on PATH. Install msb >= $MIN_MSB_VERSION:" >&2
    echo "         brew install GSA-TTS/tap/microsandbox-acq        # version-pinned" >&2
    echo "         ./scripts/verify-msb-pin --install               # verified release bundle" >&2
    echo "       Upstream installers support --version since 0.7.15; a release-asset URL" >&2
    echo "       alone is not a pin. acq uses checksum-verified exact $MSB_PINNED_VERSION bundles." >&2
    echo "       See docs/BACKEND_GUIDE.md (msb backend) for details." >&2
    exit 1
  fi

  local current
  current=$(_acq_msb_version)
  if [ -z "$current" ] || ! _acq_msb_version_is_final "$current"; then
    echo "error: acq could not determine a supported final msb version." >&2
    echo "       msb --version must report a final release like 'msb $MSB_PINNED_VERSION'" >&2
    echo "       or 'msb $MSB_FIXED_VERSION'. Local, dev, prerelease, or unparseable" >&2
    echo "       builds are refused so acq does not open sandbox state with an" >&2
    echo "       unverified migration policy." >&2
    exit 1
  fi
  if [ "$(_acq_msb_version_ge "$current" "$MIN_MSB_VERSION")" -ne 0 ]; then
    echo "error: acq requires msb >= $MIN_MSB_VERSION, but found $current." >&2
    echo "       Install exact msb $MSB_PINNED_VERSION:" >&2
    echo "         brew install GSA-TTS/tap/microsandbox-acq" >&2
    echo "         ./scripts/verify-msb-pin --install" >&2
    exit 1
  fi
  if _acq_msb_version_blocked "$current"; then
    echo "error: acq refuses msb $current because msb $MSB_BLOCKED_VERSION_MIN-$MSB_BLOCKED_VERSION_MAX" >&2
    echo "       migrate existing 0.6.x sandbox state one-way, into a form the 0.6.x" >&2
    echo "       line cannot read." >&2
    echo "       Known-defective migration release. Stop writers and back up MSB_HOME" >&2
    echo "       consistently, then install exact msb $MSB_PINNED_VERSION:" >&2
    echo "         ./scripts/verify-msb-pin --install" >&2
    echo "       Alternative — roll back to msb $MSB_ROLLBACK_VERSION. If this msb ALREADY migrated" >&2
    echo "       your sandbox state, swapping the binary is NOT enough; the catalog" >&2
    echo "       must be rolled back first, and only THIS msb can do it:" >&2
    echo "         msb self downgrade $MSB_ROLLBACK_VERSION" >&2
    echo "       Do NOT run 'msb self downgrade' from an older msb: it cannot roll" >&2
    echo "       these migrations back, and the failed attempt leaves an" >&2
    echo "       interrupted-downgrade record that blocks msb catalog access." >&2
    echo "       See docs/KNOWN_FAILURE_MODES.md for details." >&2
    exit 1
  fi
  if _acq_msb_version_untested "$current"; then
    _acq_msb_untested_diagnostic "$current"
    exit 1
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_prepare — version floor + host readiness; fail closed
# ---------------------------------------------------------------------------

acq_backend_prepare() {
  acq_backend_check_version

  # msb needs host virtualization (KVM on Linux, HVF on macOS, WHP on Windows).
  # Run the readiness check FOR the user (so the happy path needs no manual `msb
  # doctor` step and shows nothing). Only speak up when the host is NOT ready:
  # try an automatic `msb doctor --fix`, re-check, and — if still unfit — surface
  # an actionable message with where to get help. Do not hard-fail here:
  # provision fails closed with msb's own error if the host is truly unusable,
  # and ACQ_SKIP_MSB_DOCTOR=1 opts out entirely (e.g. an environment where the
  # check is unreliable). The check itself is best-effort (any error running it
  # is treated as "cannot determine" and stays silent).
  [ -n "${ACQ_SKIP_MSB_DOCTOR:-}" ] && return 0
  command -v msb >/dev/null 2>&1 || return 0
  # All `msb doctor` invocations redirect stdin from /dev/null (file convention):
  # `msb doctor --fix` may prompt, and acq holds stdin open, so an un-redirected
  # call would hang indefinitely on the exact unfit-host path this targets.
  if _acq_msb_cli doctor </dev/null >/dev/null 2>&1; then
    return 0
  fi
  # Not ready — attempt the fix automatically, then re-check. `msb doctor --fix`
  # MUTATES host state (kvm group, device permissions), so announce it on stderr
  # BEFORE running rather than mutating silently (AGENTS.md classifies infra
  # changes as approval-worthy; ACQ_SKIP_MSB_DOCTOR=1 opts out entirely).
  echo "acq: host not ready for microVMs — running 'msb doctor --fix' to set it up" >&2
  echo "      (set ACQ_SKIP_MSB_DOCTOR=1 to skip this and fix it yourself)." >&2
  _acq_msb_cli doctor --fix </dev/null >/dev/null 2>&1 || true
  if _acq_msb_cli doctor </dev/null >/dev/null 2>&1; then
    acq_debug "msb doctor: host ready after --fix"
    return 0
  fi
  echo "acq: your machine isn't ready to run microVMs yet." >&2
  echo "      msb needs host virtualization (KVM on Linux, Apple Silicon's" >&2
  echo "      hypervisor on macOS, or the Windows Hypervisor Platform on Windows)." >&2
  echo "      acq tried 'msb doctor --fix' automatically but the host is still not" >&2
  echo "      ready. For details run 'msb doctor', see docs/howto/acq.md#msb-host-setup," >&2
  echo "      or ask us for help at agentic-coding@gsa.gov." >&2
}

# ---------------------------------------------------------------------------
# acq_backend_exists — 0 if a named sandbox exists, else 1
# ---------------------------------------------------------------------------
# `msb list -q` prints one sandbox name per line (verified via --tree: "-q
# Show only sandbox names"). Match the whole line exactly.
# NOTE: not live-verified against a running daemon; the -q contract is from the
# CLI help. If the column layout differs on a real host, adjust the parse.

acq_backend_exists() {
  local listed
  listed=$(_acq_msb_cli list -q 2>/dev/null) || return 1
  _acq_list_has_line "$1" "$listed"
}

# Return success only when msb successfully lists sandboxes and NAME is absent.
# A failed list probe is indeterminate, not evidence that a live sandbox is gone.
_acq_msb_confirm_absent() {
  local name="$1" listed
  listed=$(_acq_msb_cli list -q 2>/dev/null) || return 1
  # A name that cannot appear as one listed line cannot be confirmed absent:
  # treat it as indeterminate, never as permission to clean up.
  _acq_name_is_one_line "$name" || return 1
  ! _acq_list_has_line "$name" "$listed"
}

# ---------------------------------------------------------------------------
# _acq_msb_is_running NAME — 0 if the named sandbox is currently RUNNING, else 1
# ---------------------------------------------------------------------------
# `msb list --running -q` prints one RUNNING sandbox name per line (the `-q`
# name-only contract from acq_backend_exists, plus the `--running` filter
# documented at the top of this file: `msb list|ls [-q] [--running]`). A sandbox
# that exists (acq_backend_exists) but is absent from the running list is stopped.
# We reuse the SAME `msb list -q` line-match pattern acq_backend_exists uses (no
# new probe shape is invented — only the `--running` filter is added), so the
# stopped-state detection tracks the established inspection convention.
# NOTE: like acq_backend_exists, the `--running` column contract is from the CLI
# help and is not live-verified against a running daemon; if the layout differs on
# a real host, adjust here and in acq_backend_exists together.
_acq_msb_is_running() {
  local listed
  listed=$(_acq_msb_cli list --running -q 2>/dev/null) || return 1
  _acq_list_has_line "$1" "$listed"
}

# ---------------------------------------------------------------------------
# _acq_msb_bind_one ARRVAR NAMESVAR SVC NAME ENV HOST — resolve one service's
# secret value (acq store, scoped→global) and, if found, export it into the ENV
# host var (transient) + collect a `--secret ENV@HOST` flag. Returns 0 if a
# store value was bound, 1 if no value (allowing an env fallback), 2 if unsafe.
# The real value moves via a TRANSIENT exported env var, never argv.
_acq_msb_bind_one() {
  local _arrn="$1" _namesn="$2" _svc="$3" _name="$4" _env="$5" _host="$6" _val
  # These fields can originate from a facts.json or a host-config record, so they
  # are validated BEFORE they reach eval/export/argv: only a bare ENV identifier
  # and a bare DNS name can ever be interpolated below.
  _acq_msb_binding_ok "$_env" "$_host" || return 2
  _val=$(acq_secret_resolve "$_svc" "$_name" 2>/dev/null) && [ -n "$_val" ] || return 1
  # shellcheck disable=SC2163  # dynamic export of the resolved binding env var
  export "$_env=$_val"; _val=""
  eval "$_namesn+=(\"\$_env\")"
  eval "$_arrn+=(--secret \"\${_env}@\${_host}\")"
  acq_debug "msb secret: binding ${_env}@${_host} for '$_svc' (from acq store)"
  return 0
}

# _acq_msb_bind_secrets_into ARRVAR NAMESVAR NAME — resolve + export the secret
# values a sandbox needs, and collect the matching `--secret ENV@HOST` flags.
# ---------------------------------------------------------------------------
# Single source of truth for WHICH secrets a sandbox binds and HOW their real
# values reach the msb child process. Both `msb create` (provision) and
# `msb start` (resume) read each bound secret's value from a HOST environment
# variable named in the persisted `--secret ENV@HOST` binding; msb never keeps
# the value, so the value must be present in the environment at BOTH create and
# every start. Provision used to inline this; resume (acq_backend_start) omitted
# it entirely, which made `msb start` fail with "host environment variable
# USAI_API_KEY is not set". Factoring it here guarantees start binds the
# identical set create did.
#
# The caller passes the NAMES of two arrays by reference: ARRVAR receives the
# `--secret ENV@HOST` flag tokens (for create; start ignores them since msb
# already persisted the bindings), and NAMESVAR receives the exported env-var
# names so the caller can unset them after the msb child has read them. The real
# value moves via a TRANSIENT exported env var (never argv, never the kit spec),
# exactly as before.
#
# SCOPE: usai (always, if a value resolves or is pre-exported), github
# (conditionally), and any generic custom endpoint recorded via
# `acq secret set SVC --host H --env E` (enumerated from the non-secret sidecar).
# This mirrors the SCOPE notes at the top of this file; see also
# _acq_msb_service_binding and _acq_msb_bind_one (the per-service primitive).
_acq_msb_bind_secrets_into() {
  local _arrn="$1" _namesn="$2" _name="$3"

  if command -v acq_secret_resolve >/dev/null 2>&1; then
    # github hosts resolve through the SAME binding table set/rm/refeed use
    # (_acq_msb_service_binding), so a `--host` sidecar recorded at
    # `acq secret set` overrides the compiled-in endpoint here too instead
    # of being written-but-ignored at provision.
    #
    # Providers (the default one included) are bound by the generic provider loop
    # below; only the github HOST service keeps a compiled-in branch.

    # GitHub: bind the token to the API and git-transport hosts. acq store first,
    # then a pre-exported GITHUB_TOKEN, then GH_TOKEN (CI). Absent token => no
    # binding; the playbook kit then degrades gracefully (warns, no rules/skills).
    local _gh_binding _gh_env _gh_host
    _gh_binding=$(_acq_msb_service_binding github "$_name") || { _acq_msb_binding_error github; return 1; }
    _gh_env=$(printf '%s' "$_gh_binding" | cut -f1)
    _gh_host=$(printf '%s' "$_gh_binding" | cut -f2)
    _acq_msb_binding_ok "$_gh_env" "$_gh_host" || { _acq_msb_binding_error github; return 1; }
    if ! _acq_msb_bind_one "$_arrn" "$_namesn" github "$_name" "$_gh_env" "$_gh_host"; then
      if [ -n "${GITHUB_TOKEN:-}" ]; then
        eval "$_arrn+=(--secret \"\${_gh_env}@\${_gh_host}\")"
        acq_debug "msb secret: binding ${_gh_env}@${_gh_host} (from env)"
      elif [ -n "${GH_TOKEN:-}" ]; then
        export GITHUB_TOKEN="$GH_TOKEN"
        eval "$_namesn+=(\"GITHUB_TOKEN\")"
        eval "$_arrn+=(--secret \"\${_gh_env}@\${_gh_host}\")"
        acq_debug "msb secret: binding ${_gh_env}@${_gh_host} (from GH_TOKEN env)"
      fi
    fi

    # GENERIC custom endpoints. usai + github were bound explicitly above. Any
    # OTHER service stored via `acq secret set SVC --host H --env E` recorded a
    # non-secret (host, env) sidecar; bind each such service generically here so
    # it is no longer stored-but-inert. Iterate the endpoint sidecars for this
    # sandbox scope + global, deduping by env var (a scoped mapping shadows the
    # global; usai/github are skipped — already bound).
    if command -v acq_secret_meta_list >/dev/null 2>&1; then
      local _svc _binding _env _host _names_snapshot _services _bind_rc
      _services=$(_acq_msb_secret_meta_services "$_name") || return 1
      while IFS= read -r _svc; do
        [ -n "$_svc" ] || continue
        case "$_svc" in usai|github) continue ;; esac  # bound explicitly above
        _binding=$(_acq_msb_service_binding "$_svc" "$_name") || { _acq_msb_binding_error "$_svc"; return 1; }
        _env=$(printf '%s' "$_binding" | cut -f1)
        _host=$(printf '%s' "$_binding" | cut -f2)
        [ -n "$_env" ] && [ -n "$_host" ] || continue
        _acq_msb_binding_ok "$_env" "$_host" || { _acq_msb_binding_error "$_svc"; return 1; }
        # Skip if this env var was already collected (e.g. usai/github, or a dup).
        eval "_names_snapshot=\" \${${_namesn}[*]-} \""
        case "$_names_snapshot" in *" $_env "*) continue ;; esac
        _bind_rc=0
        _acq_msb_bind_one "$_arrn" "$_namesn" "$_svc" "$_name" "$_env" "$_host" || _bind_rc=$?
        [ "$_bind_rc" -ne 2 ] || return 1
      done <<EOF
$_services
EOF
    fi

    # Provider kits: every provider id acq knows for this sandbox (the
    # credential-bindings registry unioned with the facts recorded at create)
    # resolves its (env, host) from validated facts, so a provider kit hosted
    # outside the pinned Patterns release binds with no per-provider code here.
    # A value pre-exported by CI is bound from the host environment, matching the
    # USAi/GitHub fallbacks — otherwise a CI run would pass the gate and create a
    # sandbox with a dead credential.
    if command -v acq_provider_binding_host_env >/dev/null 2>&1; then
      local _pid _pbinding _penv _phost _pnames _pexported _providers
      _providers=$(acq_provider_delivery_ids "$_name") || return 1
      while IFS= read -r _pid; do
        [ -n "$_pid" ] || continue
        # `github` is bound above from the compiled-in host table; every provider
        # (the default one included) comes through this loop.
        case "$_pid" in github) continue ;; esac
        # _acq_msb_service_binding is the single source for provision, rotate and
        # unbind: an explicit `acq secret set <id> --host H --env E` sidecar (written
        # by the user on the host, never by a kit) wins, else the registry/facts
        # binding. Provisioning from the registry alone would bind a different
        # host than the one rotate and `secret rm` act on.
        _pbinding=$(_acq_msb_service_binding "$_pid" "$_name" 2>/dev/null) || { _acq_msb_binding_error "$_pid"; return 1; }
        _penv=$(printf '%s' "$_pbinding" | cut -f1)
        _phost=$(printf '%s' "$_pbinding" | cut -f2)
        [ -n "$_penv" ] && [ -n "$_phost" ] || continue
        _acq_msb_binding_ok "$_penv" "$_phost" || { _acq_msb_binding_error "$_pid"; return 1; }
        eval "_pnames=\" \${${_namesn}[*]-} \""
        case "$_pnames" in *" $_penv "*) continue ;; esac
        if ! _acq_msb_bind_one "$_arrn" "$_namesn" "$_pid" "$_name" "$_penv" "$_phost"; then
          # Indirect expansion only after the same mapping guard as stored values.
          _pexported=$(_acq_provider_env_value "$_penv")
          if [ -n "$_pexported" ]; then
            eval "$_arrn+=(--secret \"\${_penv}@\${_phost}\")"
            acq_debug "msb secret: binding ${_penv}@${_phost} for '$_pid' (from env)"
          fi
          _pexported=""
        fi
      done <<PROVIDERS
$_providers
PROVIDERS
    fi
  elif acq_provider_selection_active 2>/dev/null || ! command -v acq_provider_selection_active >/dev/null 2>&1; then
    # No secret store loaded (e.g. a minimal harness): fall back to a host-exported
    # value for the DEFAULT provider, derived from the same registry data. This is
    # the facts-free fallback that keeps a pre-merge sandbox resumable.
    local _default_env _default_host
    _default_env=$(acq_provider_credential_key_env "$(acq_provider_default_id 2>/dev/null)" 2>/dev/null) || return 1
    _default_host=$(acq_provider_credential_hosts "$(acq_provider_default_id 2>/dev/null)" 2>/dev/null) || return 1
    if [ -n "$_default_env" ] || [ -n "$_default_host" ]; then
      _acq_msb_binding_ok "$_default_env" "$_default_host" || return 1
      if [ -n "$(_acq_provider_env_value "$_default_env")" ]; then
        eval "$_arrn+=(--secret \"\${_default_env}@\${_default_host}\")"
      fi
    fi
  fi
  return 0
}

# ---------------------------------------------------------------------------
# acq_backend_start NAME — start (resume) a stopped sandbox (ADR-0017)
# ---------------------------------------------------------------------------
# `msb start` resumes a stopped sandbox, preserving its persisted state
# (ACQ_BACKEND_CAN_RESUME=1). Microsandbox's `start_detached` replays only a
# persisted `runtime.entrypoint`/`runtime.cmd` on start — NOT a bare
# `--script-path`-registered script (source-verified; see ADR-0017 and
# _acq_msb_stage_startup_script). So starting alone does NOT deterministically
# bring kit `startup`/`background` services back up; that restoration is done by
# the acq `start`/`restart` verb re-driving acq_backend_ensure_kits_applied
# (which re-runs startup via the idempotent exec path). This function is the thin
# resume primitive; the dispatcher owns the heal that follows.
#
# PORT SYMMETRY: acq_backend_stop tears down post-hoc `msb ssh serve` + `ssh -L`
# port tunnels (ADR-0015) because a stopped guest can no longer serve them. There
# is NO matching re-establish primitive here: those tunnels are created on demand
# by `acq ports --publish` against a RUNNING sandbox and are not persisted, so a
# resumed sandbox simply has no post-hoc tunnels until the user re-publishes.
# (Create-time `-p HOST:GUEST` NAT mappings are part of the sandbox config and
# are restored by msb itself on start.) Left as a deliberate no-op with this note.
#
# READINESS (S1 fix): `msb start` returns as soon as the resume is registered,
# but the guest boots asynchronously — so the FIRST `msb exec` after a start can
# race the boot (same failure mode as post-create). We therefore BLOCK on
# _acq_msb_wait_for_exec_ready here so that EVERY caller (the acq start/restart
# verb, the start-if-stopped block inside acq_backend_ensure_kits_applied, and
# any future caller) gets a booted, exec-ready guest — the heal's first exec can
# never race the boot regardless of entry path. On the verb path,
# acq_backend_start runs BEFORE ensure_kits_applied's _acq_msb_is_running check;
# without a wait here that check would see the sandbox already running and skip
# its own readiness wait, letting the first heal exec race the boot. Encapsulating
# the wait in the resume primitive keeps the dispatcher backend-neutral (no
# msb-specific readiness logic leaks into acq). _acq_msb_wait_for_exec_ready is
# defined below in this file (single source, reused by the post-create and the
# start-if-stopped paths). The wait is best-effort: a timeout emits a warning
# rather than aborting, mirroring the start-if-stopped path.
#
# SECRETS (fix): `msb start` re-reads the sandbox's persisted `--secret ENV@HOST`
# bindings and REQUIRES each named value to be present in the host environment at
# start time — msb does not retain the value across a stop. Provision exported
# these before `msb create`; resume must do the SAME before `msb start`, or msb
# fails with "host environment variable USAI_API_KEY is not set". We re-derive
# the identical binding set from the acq store via _acq_msb_bind_secrets_into
# (shared with provision), export the values transiently, run `msb start`, then
# unset them so the values never linger. The collected --secret flags are unused
# here (msb already persisted the bindings at create); only the exported values
# matter for start.
acq_backend_start() {
  local _name="$1"
  if command -v acq_provider_selection_load >/dev/null 2>&1; then
    acq_provider_selection_load msb "$_name" || return 1
  fi
  # Provider facts are resolved from the sandbox's own generation/record (see
  # acq_provider_binding), and the DEFAULT provider falls back to the shipped
  # trust-anchor data — so a pre-merge sandbox still resumes with no facts file.
  local _start_secret_flags=() _start_secret_names=()
  if ! _acq_msb_bind_secrets_into _start_secret_flags _start_secret_names "$_name"; then
    local _failed_name
    for _failed_name in ${_start_secret_names[@]+"${_start_secret_names[@]}"}; do unset "$_failed_name"; done
    echo 'acq(msb): cannot resolve safe credential bindings; sandbox not started.' >&2
    return 1
  fi
  local _start_rc=0
  _acq_msb_cli start "$_name" || _start_rc=$?
  # Clear the transient secret env vars immediately after `msb start` read them
  # (runs on both success and failure so no exported value lingers).
  local _sev
  for _sev in ${_start_secret_names[@]+"${_start_secret_names[@]}"}; do
    unset "$_sev"
  done
  [ "$_start_rc" -eq 0 ] || return "$_start_rc"
  _acq_msb_wait_for_exec_ready "$_name" || \
    echo "acq(msb): warning: $_name did not become exec-ready after start." >&2
  # The host ssh-agent forward's --vsock route persists in the sandbox config
  # across stop/start, but the in-guest socat bridge process dies on stop, so it
  # must be (re)started here too. Gated on the persisted marker (no provision ran
  # this path, so _ACQ_MSB_SSH_AGENT_FORWARDING is not set). See ADR-0021.
  _acq_msb_start_ssh_agent_bridge "$_name"
}

# ---------------------------------------------------------------------------
# _acq_msb_wait_for_exec_ready NAME — block until `msb exec` works in the guest
# ---------------------------------------------------------------------------
# msb create returns as soon as the sandbox is registered, but the guest boots
# in the background. Copying files / running kit commands before exec works
# races the boot. Poll a trivial exec until it succeeds (or time out). Mirrors
# sbx.sh's _acq_sbx_wait_for_exec_ready.
#
# Each probe emits a timestamped acq_debug breadcrumb (attempt #, rc, output) so
# that if provision ever stalls in this loop it is visible which probe hung —
# use `ACQ_DEBUG=1` (or `verify-backends -x`) to see it.
_acq_msb_wait_for_exec_ready() {
  local name="$1" deadline out _rc _attempt=0 _now
  deadline=$(( $(date +%s) + ACQ_MSB_EXEC_READY_TIMEOUT ))
  while :; do
    _attempt=$(( _attempt + 1 ))
    acq_debug "msb exec-ready probe #${_attempt} for $name"
    out=$(_acq_msb_cli exec "$name" -- sh -c 'echo ok' </dev/null 2>/dev/null | tr -d '\r')
    _rc=$?
    acq_debug "msb exec-ready probe #${_attempt}: rc=${_rc} out='${out}'"
    case "$out" in
      *ok*) acq_debug "msb exec-ready: $name (after ${_attempt} probe(s))"; return 0 ;;
    esac
    _now=$(date +%s)
    if [ "$_now" -ge "$deadline" ]; then
      acq_debug "msb exec-ready: giving up on $name after ${_attempt} probe(s) / ${ACQ_MSB_EXEC_READY_TIMEOUT}s"
      return 1
    fi
    sleep 2
  done
}

# ---------------------------------------------------------------------------
# Kit application helpers (msb drives the neutral spec itself)
# ---------------------------------------------------------------------------
#
# DESIGN NOTE — the staging boundary: create-time `--script-path` for the
# startup phase, `msb exec` for install and every mid-life apply (ADR-0017).
# ---------------------------------------------------------------------------
# msb 0.6.7 offers first-class script registration on `create`/`run`:
#   --script NAME=BODY        (inline; escape-decoded; shebang from --shell)
#   --script-raw NAME=BODY    (exact bytes, no shebang)
#   --script-path NAME:PATH   (body read verbatim from a host file)
# Registered scripts land executable at /.msb/scripts/<name>, on the guest PATH.
#
# An earlier revision of this adapter kept ALL kit-command staging on `msb exec`
# and treated `--script*` as net-negative, on the grounds that kit commands run
# both at create AND mid-life and that the exec path never interpolates kit
# bytes into a shell string. Both of those observations are still true — but they
# do NOT apply to one specific slice, and ADR-0017 carves that slice out:
#
#   THE ONE CLEAN WIN IS THE CREATE-TIME, RE-RUNNABLE STARTUP BODY.
#   A kit's `startup`-phase commands are re-run on EVERY apply (they carry no
#   run-once marker — unlike install), and they are exactly what a microsandbox-
#   native restart (`msb stop`+`msb start`, or a reboot that restarts the guest)
#   must replay to bring kit background supervisors back up. microsandbox can
#   replay them itself only if it holds them as a registered startup script. So
#   we now STAGE the startup phase as a single create-time script registered via
#   `--script-path` (see _acq_msb_stage_startup_script). That is a genuinely
#   create-time-only, re-runnable command body whose natural form is a script
#   file — the narrow case the older note itself named as the clean win, which
#   ADR-0017 confirms now exists in the pinned vocabulary (the `startup` phase).
#
#   WHY `--script-path` (not --script / --script-raw): the body is read VERBATIM
#   from a host file, so we never hand microsandbox a shell string assembled from
#   kit content, and we do not depend on shebang derivation from --shell — the
#   generated body carries its own `#!/bin/sh`. The generated file emits each kit
#   argv token single-quote-escaped (SI-10): kit bytes become quoted data inside
#   a here-shaped command line, never an interpolated program fragment.
#
# THE BOUNDARY — what stays on `msb exec`, and WHY it MUST:
#
#   1) INSTALL PHASE stays exec-based. install commands are run-once, gated by a
#      host-authoritative marker keyed on a hash of the argv
#      (_acq_msb_exec_install: `install-<cksum>` in host config), so a
#      passwordless-sudo guest cannot suppress the step. A create-time
#      script re-runs on every restart by design — the OPPOSITE of run-once — so
#      folding install into the startup script would break its idempotency
#      contract. install therefore stays out of the staged script entirely.
#
#   2) MID-LIFE APPLY stays exec-based. _acq_msb_apply_kit_dir is also driven
#      long after create by acq_backend_apply_kit (`acq kit apply NAME KITREF`)
#      and by acq_backend_ensure_kits_applied (the re-attach heal loop). A
#      create-time flag cannot register a script into an ALREADY-RUNNING sandbox,
#      so the mid-life path MUST stay exec-based regardless. Create-time staging
#      owns the reboot/`msb start` replay path; exec owns the in-place kit-add /
#      heal path. They are complementary, not a fork: do not collapse one into
#      the other.
#
#   3) FILE STAGING IS ORTHOGONAL. files[] stage via `msb copy` + verify + chown
#      (_acq_msb_copy_file_verified); paths are charset-validated and never
#      interpolated. `--script-path` covers only the startup COMMAND body, not
#      files[], so it does not subsume that path.
#
# INCREMENT BOUNDARY (ADR-0017 delivers this in two steps). This adapter now
# implements BOTH the create-time startup-script staging AND the restart-durable
# behavior that consumes it:
#
#   * The acq `start`/`restart` verb calls acq_backend_start (`msb start`) then
#     re-drives acq_backend_ensure_kits_applied, which re-applies the pinned kits
#     idempotently and RE-RUNS the startup phase via `msb exec` — restoring kit
#     `startup`/`background` services on resume. A stopped sandbox is also started
#     automatically at the TOP of ensure_kits_applied, so `acq run
#     <stopped-sandbox>` heals then attaches. This is the deterministic path and
#     needs no native persistence.
#
# A native `msb start` OUTSIDE acq is intentionally NOT supported: microsandbox's
# start_detached replays only runtime.entrypoint/runtime.cmd (not the
# --script-path-registered script), AND — more fundamentally — `msb start`
# requires the sandbox's `--secret ENV@HOST` host env vars to be present, which
# only acq injects (see acq_backend_start). So a raw `msb start` of a
# secret-bound sandbox fails before any startup question arises. Always resume
# via `acq start`/`acq restart`.
#
# The `--script-path` registration itself is runtime-neutral: it only stages the
# body on the guest PATH (/.msb/scripts/acq-startup) so a kit author or the exec
# heal can invoke it by name; microsandbox does not auto-run it at start.
# install + mid-life apply stay exec-based.

# Fetch a kit ref into the cache and echo its local dir. Returns 1 on failure.
_acq_msb_fetch_kit() {
  local kitref="$1" slug dest namespace
  # Offline/test escape hatch: when ACQ_MSB_KIT_LOCAL_DIR is set, resolve REMOTE
  # (git+) kit refs to that local directory instead of fetching. Mirrors the sbx
  # adapter's ACQ_SBX_KIT_PASSTHROUGH: it keeps the offline unit harness fully
  # network-free even when acq is invoked as a CHILD process (e.g. `acq start`),
  # where a test cannot shadow this function. LOCAL kit paths are still used
  # as-is (a test that passes an explicit local kit dir must get THAT dir), so
  # the hatch only diverts refs that would otherwise hit the network. Never set
  # in production — a real kit body is required there.
  if [ -n "${ACQ_MSB_KIT_LOCAL_DIR:-}" ]; then
    case "$kitref" in
      git+*|*://*) printf '%s\n' "$ACQ_MSB_KIT_LOCAL_DIR"; return 0 ;;
    esac
  fi
  # Derive a stable cache subdir from the ref (sha + dir tail).
  acq_require_base "msb kit cache" "$ACQ_MSB_KIT_CACHE" || return 1
  # Legacy slug directories contain Git repositories. Leave them untouched;
  # only materialize metadata-free payloads in the versioned namespace.
  namespace="${ACQ_MSB_KIT_CACHE}/payload-v2"
  case "$kitref" in
    git+http*)
      if [ -L "$namespace" ]; then
        echo 'acq(msb): refusing a symlink kit cache namespace' >&2
        return 1
      fi
      ;;
  esac
  slug=$(printf '%s' "$kitref" | tr -c 'A-Za-z0-9._-' '_' )
  dest="${namespace}/${slug}"
  kit_translate_fetch "$kitref" "$dest"
}

# Emit the --net-rule flags for a kit's caps.network.allow into the named array.
# Usage: _acq_msb_net_rules_into ARRVAR SPEC
# Uses the codebase's eval-by-name array pattern (see common.sh split_noglob;
# chosen over bash-4.3 namerefs for macOS bash 3.2 compatibility). Each host is
# validated to look like a DNS name/wildcard BEFORE it reaches eval, so a
# malformed or malicious spec value can't smuggle shell metacharacters in.
_acq_msb_net_rules_into() {
  local _arr="$1" _spec="$2" _host _target _warned_crl=0
  eval "$_arr=()"
  while IFS= read -r _host; do
    [ -n "$_host" ] || continue
    # msb net-rule grammar: `<action>[:<direction>]@<target>[:<proto>[:<ports>]]`.
    # The target for a literal hostname is the BARE FQDN — the msb --help example
    # is `allow@example.com:tcp:443`. (An earlier acq bug emitted `allow@domain:HOST`,
    # which msb read as the single-label target "domain" and rejected as ambiguous;
    # a real multi-label FQDN like api.gsa.usai.gov is unambiguous as a bare domain,
    # so no `domain=` prefix is needed — and using one can break DNS resolution.)
    # Strip any :port the neutral spec carries (msb keys on the domain; the daemon
    # handles ports/DNS for the allowed host), then reuse the balanced-egress target
    # normalizer so per-kit `**.host` wildcards get the same msb suffix form.
    _host="${_host%%:*}"
    case "$_host" in
      "crl*."*)
        if [ "$_warned_crl" -eq 0 ]; then
          echo "acq(msb): note: broadening 'crl*.' kit net-allow entries to parent domains" >&2
          echo "acq(msb):   suffixes (msb has no intra-label glob; widens vs. sbx wildcard)." >&2
          _warned_crl=1
        fi
        ;;
    esac
    _target=$(_acq_msb_balanced_target "$_host" "kit net-allow entry") || continue
    eval "$_arr+=(--net-rule \"allow@\${_target}\")"
  done <<EOF
$(kit_spec_net_allow "$_spec")
EOF
}

# _acq_msb_balanced_target HOST [CONTEXT] — echo the msb `--net-rule` TARGET for
# one host token, or nothing (rc 1) if it must be dropped. CONTEXT labels warnings
# and defaults to "balanced entry" for the baseline caller. Translates the
# wildcard forms (ADR-0018):
#   - `**.h`  (sbx multi-label glob) -> msb suffix `*.h` (apex + any depth)
#   - `crl*.h` (intra-label glob msb can't express) -> broadened to `*.<parent>`;
#     the CALLER emits the one-time widening warning (keyed off the `crl*.` input)
#   - anything else -> the host unchanged (exact domain)
# The result is charset-guarded ([A-Za-z0-9.*_-]), `*` is accepted only as the
# leading `*.` wildcard, and the name must be two or more well-formed labels, so
# the value is safe to place in an argv via the caller's eval-by-name append
# (SI-10). The two-label floor drops single-label `*.` suffixes (msb rejects them
# for blast radius) AND single-label exact targets: msb reads `any`, `public`,
# `private`, `multicast`, `host`, and `dns` as GROUP keywords, so an entry such as
# `any:443` would otherwise become `allow@any:tcp:443` and reopen all egress.
_acq_msb_balanced_target() {
  local _host="$1" _context="${2:-balanced entry}" _target
  case "$_host" in
    "**."*)   _target="*.${_host#**.}" ;;
    "crl*."*) _target="*.${_host#crl*.}" ;;
    *)        _target="$_host" ;;
  esac

  # Charset-guard the FINAL target (defense-in-depth before any eval append).
  case "$_target" in
    ""|*[!A-Za-z0-9.*_-]*)
      echo "acq(msb): warning: skipping non-hostname ${_context}: ${_host}" >&2
      return 1
      ;;
  esac

  # Split off the one permitted wildcard form, then require a well-formed name:
  # no other `*`, no empty label, no label starting or ending with `-`.
  local _name="$_target"
  case "$_target" in "*."*) _name="${_target#??}" ;; esac
  case "$_name" in
    *"*"*|.*|*.|*..*|-*|*-|*.-*|*-.*)
      echo "acq(msb): warning: skipping non-hostname ${_context}: ${_host}" >&2
      return 1
      ;;
  esac

  # Require two or more labels. A single-label suffix (`*.com`) is refused by
  # msb; a single-label exact target (`any`, `public`, `host`, ...) is an msb
  # group keyword that would widen egress. Drop both.
  case "$_name" in
    *.*) : ;;
    *)
      echo "acq(msb): warning: skipping single-label ${_context} (msb rejects a single-label suffix and reads a single label as a group such as any/public/host): ${_target}" >&2
      return 1
      ;;
  esac

  printf '%s\n' "$_target"
}

# _acq_msb_balanced_port_ok PORT — 0 if PORT is a valid TCP port (integer
# 1..65535, no leading zero), else 1. An empty PORT means "any port" and is
# handled by the caller (not passed here). Guards a kit-derived value before it
# reaches an argv. Rejects a leading zero (e.g. `0443`) so a custom hosts file
# can't emit an octal-looking `:tcp:0443` token.
_acq_msb_balanced_port_ok() {
  case "$1" in
    ""|0*|*[!0-9]*) return 1 ;;
  esac
  [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# _acq_msb_balanced_parse_line LINE HOSTVAR PORTVAR — strip a trailing comment,
# trim surrounding whitespace, and split the remaining `host[:port]` into the
# named HOSTVAR/PORTVAR (port empty when absent). Returns 1 (host set empty) for
# a blank/comment-only line so the caller can `continue`. Keeps the parse out of
# _acq_msb_balanced_rules_into so that stays under the 50-line limit.
_acq_msb_balanced_parse_line() {
  local _l="$1" _hn="$2" _pn="$3"
  _l="${_l%%#*}"                          # strip trailing comment
  _l="${_l#"${_l%%[![:space:]]*}"}"       # ltrim
  _l="${_l%"${_l##*[![:space:]]}"}"       # rtrim
  if [ -z "$_l" ]; then
    eval "$_hn=''"; eval "$_pn=''"
    return 1
  fi
  # Split host/port on the LAST colon (hosts have no other colon).
  case "$_l" in
    *:*) eval "$_pn=\"\${_l##*:}\""; eval "$_hn=\"\${_l%:*}\"" ;;
    *)   eval "$_hn=\"\$_l\""; eval "$_pn=''" ;;
  esac
  return 0
}

# _acq_msb_balanced_rules_into ARRVAR — append the sbx-"balanced" egress baseline
# (ADR-0018) as msb `--net-rule` tokens to the array named ARRVAR. Reads the
# vendored host list (ACQ_MSB_BALANCED_HOSTS_FILE, a verbatim mirror of `sbx
# policy inspect local-policy`) and translates each `host:port` line into a rule,
# per the msb grammar (`allow[:egress]@<target>[:<proto>[:<ports>]]`):
#   - PORT: trailing `:port` -> `:tcp:<port>` (sbx "balanced" is TCP; a host on
#     both :80 and :443 yields TWO rules, one per line, preserved).
#   - WILDCARD / intra-label glob: see _acq_msb_balanced_target.
#   - Also emits a gateway-DNS rule FIRST so the guest can resolve the allowed
#     hosts: under `--net-default-egress deny` the high-level DNS auto-grant does
#     not apply, so a low-level rule must grant it explicitly. We use msb's
#     semantic `allow@dns` macro, which acq can rely on because it requires
#     msb >= 0.6.9 (the upstream release-build parser fix). Pairs with
#     --dns-nameserver. (See the DNS block below and ADR-0018.)
# A missing/unreadable file is a non-fatal warning (kits still add their egress).
# Uses the eval-by-name array pattern (macOS bash 3.2 compat), like the siblings.
_acq_msb_balanced_rules_into() {
  local _arr="$1" _file="${ACQ_MSB_BALANCED_HOSTS_FILE}"
  eval "$_arr=()"

  if [ ! -r "$_file" ]; then
    echo "acq(msb): warning: balanced-egress host list not readable: ${_file}" >&2
    echo "acq(msb):   msb sandbox egress will be limited to the kits' own hosts." >&2
    return 0
  fi

  # DNS first: without it the guest cannot resolve any allowed host under
  # --net-default-egress deny, since the high-level gateway-DNS auto-grant only
  # fires for the `--net` PROFILES (public/private/host), not for a rule-only deny
  # default.
  #
  # We use msb's semantic `allow@dns` macro, which expands to the gateway `host`
  # group on port 53 for both UDP and TCP. This macro was broken on released msb
  # builds up to and including 0.6.8: its parser guarded the target token with a
  # `debug_assert_eq!` that is compiled OUT of release binaries, so the iterator
  # was never advanced past the `dns` target and the same token was re-read as the
  # protocol slot, hard-failing with `the dns target supports tcp, udp, or any,
  # not dns`. microsandbox 0.6.9 fixed this (the upstream release-build parser fix
  # now advances the target iterator before the assert), and acq requires
  # msb >= 0.6.9 (MIN_MSB_VERSION), so the macro is safe to use here. See ADR-0018.
  eval "$_arr+=(--net-rule \"allow@dns\")"

  local _line _host _port _target _warned_crl=0
  while IFS= read -r _line || [ -n "$_line" ]; do
    _acq_msb_balanced_parse_line "$_line" _host _port || continue

    # One-time widening warning for the intra-label glob (keyed off the input).
    case "$_host" in
      "crl*."*)
        if [ "$_warned_crl" -eq 0 ]; then
          echo "acq(msb): note: broadening 'crl*.' balanced entries to a parent domain" >&2
          echo "acq(msb):   suffix (msb has no intra-label glob; widens vs. sbx 'balanced')." >&2
          _warned_crl=1
        fi
        ;;
    esac

    _target=$(_acq_msb_balanced_target "$_host") || continue

    if [ -n "$_port" ]; then
      if ! _acq_msb_balanced_port_ok "$_port"; then
        echo "acq(msb): warning: skipping balanced entry with bad port: ${_line}" >&2
        continue
      fi
      eval "$_arr+=(--net-rule \"allow@\${_target}:tcp:\${_port}\")"
    else
      eval "$_arr+=(--net-rule \"allow@\${_target}\")"
    fi
  done < "$_file"
}

# Emit the create-time `-p HOST:GUEST` flags for a kit's published ports into the
# named array. Usage: _acq_msb_port_flags_into ARRVAR SPEC
#
# Thin wrapper over _acq_msb_port_flags_from_records for a SINGLE spec. The
# provision path does NOT use it: it accumulates every kit's records and emits
# once after the kit loop, so cross-kit duplicates collapse and a CLI override
# can compose (see acq_backend_provision and ADR-0034).
_acq_msb_port_flags_into() {
  _acq_msb_port_flags_from_records "$1" <<EOF
$(kit_spec_published_ports "$2")
EOF
}

# Union published-port records by GUEST port, LAST WINS — the same composition
# rule _acq_msb_volume_records_dedupe applies to volumes. Two kits that publish
# the same guest port must yield ONE `-p` flag (msb rejects a duplicate guest
# mapping), and last-wins is what lets a later record (a CLI `--publish`, see
# ADR-0034) override an earlier kit's entry. stdin -> stdout; blank lines
# dropped; survivors keep the position of their LAST occurrence.
_acq_msb_port_records_dedupe() {
  awk -F'\t' '
    $1 != "" { recs[NR]=$0; last[$1]=NR }
    END { for (i=1;i<=NR;i++) if (i in recs) { split(recs[i],f,"\t"); if (last[f[1]]==i) print recs[i] } }
  '
}

# Report whether the HOST port PORT is already spoken for, as one word:
#   busy    — something is listening on 127.0.0.1:PORT right now
#   free    — the connect was refused, so nothing is listening
#   unknown — the probe itself could not run (see below)
#
# The probe is a bash /dev/tcp connect, i.e. it tests the REAL host listener
# rather than any backend's declared configuration: msb's inspect output reports
# the mapping msb was ASKED for, and that record stays unchanged even when another
# process owns the port, so it cannot answer whether the port is available. See
# ADR-0034; closing that reporting gap is separate, deliberately-deferred work.
# Always the literal IPv4 loopback, never `localhost`: a `::1`-first resolution
# against an IPv4-only listener does not fail fast, it HANGS.
# `unknown` is real and must not be mistaken for `free`: a bash built without
# net redirection answers "No such file or directory". Callers warn on it and
# proceed (the pre-ADR-0034 behavior) rather than silently claiming the port.
#
# Test seams, mirroring _acq_msb_pick_ephemeral_port's ACQ_MSB_FORCE_SERVE_PORT:
# ACQ_MSB_HOST_PORTS_BUSY is a space/comma list of ports reported busy,
# ACQ_MSB_HOST_PROBE_STUB=1 reports every other port free WITHOUT touching a
# socket (so the offline suite never depends on what the developer's machine
# happens to be listening on), and ACQ_MSB_HOST_PROBE_UNKNOWN=1 forces the
# indeterminate verdict. Real use leaves all three unset and probes for real.
_acq_msb_host_port_status() {
  local _p="$1" _out _rc=0 _b
  [ "${ACQ_MSB_HOST_PROBE_UNKNOWN:-0}" = "1" ] && { echo unknown; return 0; }
  for _b in $(printf '%s' "${ACQ_MSB_HOST_PORTS_BUSY:-}" | tr ',' ' '); do
    [ "$_b" = "$_p" ] && { echo busy; return 0; }
  done
  [ "${ACQ_MSB_HOST_PROBE_STUB:-0}" = "1" ] && { echo free; return 0; }
  # The redirection runs in a command substitution, so fd 3 dies with the
  # subshell — no explicit close, and no fd leak into the caller.
  _out=$( { exec 3<>"/dev/tcp/127.0.0.1/${_p}"; } 2>&1 ) || _rc=$?
  if [ "$_rc" -eq 0 ]; then echo busy; return 0; fi
  # Only a refused connection PROVES nothing is listening. Anything else — an
  # unexpected message, or a failure with no message at all — is "cannot tell",
  # never optimistically "free".
  case "$_out" in
    *[Cc]"onnection refused"*) echo free ;;
    *)                         echo unknown ;;
  esac
}

# Echo a host port that is free right now, for a published guest port whose kit
# left `host:` unspecified. Reuses the existing loopback-range picker and probes
# each candidate, retrying a busy one a bounded number of times. Candidates in
# the space-separated TAKEN list (ports this create already maps, not yet bound,
# so the probe would call them free) are skipped. Usage:
#   _acq_msb_pick_free_host_port [TAKEN]
# Returns:
#   0 — the echoed port probed FREE
#   2 — the echoed port could not be probed (acq cannot tell; the caller decides
#       whether to say so — it must, because the caller is not a subshell and
#       this helper always is, being called via command substitution, so a
#       "printed once" flag set here would never survive back, the same trap
#       _ACQ_MSB_PORT_SEQ_FILE exists to avoid)
#   1 — every candidate was busy; the caller must fail the create
_acq_msb_pick_free_host_port() {
  local _taken=" ${1:-} " _try=0 _p
  while [ "$_try" -lt 12 ]; do
    _try=$(( _try + 1 ))
    _p=$(_acq_msb_pick_ephemeral_port)
    case "$_taken" in *" $_p "*) continue ;; esac
    case "$(_acq_msb_host_port_status "$_p")" in
      busy)    continue ;;
      unknown) printf '%s\n' "$_p"; return 2 ;;
      *)       printf '%s\n' "$_p"; return 0 ;;
    esac
  done
  return 1
}

# Print the "could not probe host port availability" notice AT MOST ONCE per
# provision, whichever branch discovers it — a requested host port and a chosen
# one are the same fact from the caller's side ("acq did not check"), and it must
# never be mistaken for "acq checked and it was free". A provision publishing
# several ports on a bash without network redirection says it once, not per port.
# Always returns 0 so it can sit in a `case`/`&&` arm without affecting flow.
_acq_msb_probe_unknown_notice() {
  [ "$_ACQ_MSB_HOST_PROBE_NOTICE_SHOWN" -eq 0 ] || return 0
  _ACQ_MSB_HOST_PROBE_NOTICE_SHOWN=1
  echo "acq(msb): note: cannot probe host port availability on this shell;" \
       "publishing ports without a contention check." >&2
  return 0
}

# Return 0 if the explicitly requested host port HOST may be mapped to GUEST,
# 1 (with the reason on stderr) if not. TAKEN is the space-separated list of host
# ports this create already maps. Usage:
#   _acq_msb_explicit_host_ok HOST GUEST TAKEN
_acq_msb_explicit_host_ok() {
  local _host="$1" _guest="$2" _taken="$3"
  # Nothing is bound until msb create runs, so the probe below cannot see a
  # host port this same create already maps (two `--publish` pins, or a pin
  # and a kit's `host:`). Refuse it here instead of handing msb two `-p`
  # flags for one host port.
  case " $_taken " in
    *" $_host "*)
      echo "acq(msb): error: host port ${_host} is requested for more than one guest" >&2
      echo "          port (again for guest port ${_guest}). Give each its own host port." >&2
      return 1
      ;;
  esac
  case "$(_acq_msb_host_port_status "$_host")" in
    busy)
      echo "acq(msb): error: host port ${_host} (for guest port ${_guest}) is already" >&2
      echo "          in use on 127.0.0.1. acq will not substitute a different port for" >&2
      echo "          an explicitly requested one. Free it, or request another host port." >&2
      return 1
      ;;
    # Unprobeable: publish the requested port (the behavior before this check
    # existed) but say so. An EXPLICIT request is the case where a wrong
    # answer is most visible to the caller, so it must not be the quiet one.
    unknown) _acq_msb_probe_unknown_notice ;;
  esac
  return 0
}

# Turn validated `guest<TAB>proto<TAB>name<TAB>host` records on STDIN into
# create-time `-p HOST:GUEST` flags in the named array. Usage:
#   _acq_msb_port_flags_from_records ARRVAR <<EOF ... records ... EOF
#
# ADR-0014 supplies the records (ports are ints 1..65535, so they cannot smuggle
# shell metacharacters); ADR-0034 defines what an EMPTY host column means:
#
#   host set    — an explicit request. If something is already listening there we
#                 FAIL, loudly and without substituting another port: the caller
#                 asked for a predictable address and a silent substitution is
#                 exactly the "started fine, unreachable" failure this replaces.
#   host empty  — the kit left the host side to the backend, so acq picks a FREE
#                 loopback port per sandbox. Defaulting it to the guest port
#                 (the old behavior) made every sandbox from one kit request the
#                 same host port, so the second one lost the race in silence.
#
# Either way, when the availability probe cannot run at all, the port is published
# and a notice says the check did not happen — never silently.
#
# msb -p also accepts BIND_ADDR:HOST:GUEST and /udp, but the neutral schema stays
# TCP + default loopback bind for sbx parity, so neither is emitted. Uses the
# eval-by-name array pattern (macOS bash 3.2 compat), like _acq_msb_net_rules_into.
# Returns non-zero if any record could not be mapped; the caller must abort the
# create rather than bring up a sandbox with a missing port.
_acq_msb_port_flags_from_records() {
  local _arr="$1" _rec _guest _host _rc=0 _prc _taken=""
  eval "$_arr=()"
  # Parse fields with cut, NOT `IFS=<tab> read`: tab is IFS whitespace, so a
  # bare read COLLAPSES adjacent empty fields — an entry with guest + host but
  # no protocol/name ("3000<TAB><TAB><TAB>8080") would read the host column
  # into the protocol position and emit `-p 3000:3000` instead of `-p 8080:3000`
  # (same pitfall as the kit_spec_files consumer in _acq_msb_apply_kit_dir).
  while IFS= read -r _rec; do
    [ -n "$_rec" ] || continue
    _guest=$(printf '%s' "$_rec" | cut -f1)
    _host=$(printf '%s' "$_rec" | cut -f4)
    [ -n "$_guest" ] || continue
    # Defense-in-depth: the validator already guarantees integer ports, but
    # re-check before the value reaches an argv via eval.
    case "$_guest$_host" in
      *[!0-9]*)
        echo "acq(msb): warning: skipping non-integer published port: ${_host}:${_guest}" >&2
        continue
        ;;
    esac
    if [ -n "$_host" ]; then
      _acq_msb_explicit_host_ok "$_host" "$_guest" "$_taken" || { _rc=1; continue; }
    else
      _prc=0
      _host=$(_acq_msb_pick_free_host_port "$_taken") || _prc=$?
      if [ "$_prc" -eq 1 ]; then
        echo "acq(msb): error: could not find a free host port for guest port ${_guest}." >&2
        _rc=1
        continue
      fi
      # _prc 2 == the probe could not run; same "publish, but say so" contract.
      [ "$_prc" -eq 2 ] && _acq_msb_probe_unknown_notice
    fi
    _taken="${_taken} ${_host}"
    eval "$_arr+=(-p \"\${_host}:\${_guest}\")"
  done
  return "$_rc"
}

# Emit create-time storage flags from `path<TAB>type<TAB>size` volume records
# on STDIN into the named array. Usage:
#   _acq_msb_volume_flags_from_records ARRVAR SANDBOX <<EOF ... records ... EOF
#
# ADR-0023: records come from kit_spec_volumes (path absolute + charset-safe,
# type ""|tmpfs, size byte-size grammar), UNIONED across kits by
# _acq_msb_volume_records_dedupe before reaching here. Mapping, mirroring the
# sbx kit-spec v2 §5.7 semantics:
#   block (type "")  -> --mount-named acq-<sandbox>-<pathslug>-<crc>:<path>:kind=disk,size=<size>
#   tmpfs            -> --tmpfs <path>:<size>
# The named volume is derived DETERMINISTICALLY from sandbox name + path slug +
# a POSIX-cksum CRC of the raw path, so acq_backend_terminate can find and
# remove it by prefix — msb named volumes otherwise persist independently under
# ~/.microsandbox/volumes/ and would silently accumulate (sbx kit volumes die
# with `sbx rm`; the derived name + terminate cleanup restores that lifecycle).
# The CRC is required for identity, not just readability: the slug is LOSSY
# (/data/app and /data.app both slug to data-app), so without it two distinct
# volumes could derive the same name and silently share one disk. --mount-named
# is create-or-reuse: a leftover same-name volume with incompatible settings
# fails the create loudly rather than silently changing the volume. Mounts land
# at boot, before any exec is possible — the same no-race-with-startup
# guarantee as sbx volumes. Like the sbx side, mounts land UNSEEDED (msb named
# volumes shadow image content at the path). Records are parsed with cut, not
# `IFS=<tab> read` (tab is IFS whitespace, so a bare read collapses the empty
# type field into size). Uses the eval-by-name array pattern (macOS bash 3.2
# compat), like _acq_msb_port_flags_into.
_acq_msb_volume_flags_from_records() {
  local _arr="$1" _name="$2" _rec _path _type _size _slug _ck
  eval "$_arr=()"
  while IFS= read -r _rec; do
    [ -n "$_rec" ] || continue
    _path=$(printf '%s' "$_rec" | cut -f1)
    _type=$(printf '%s' "$_rec" | cut -f2)
    _size=$(printf '%s' "$_rec" | cut -f3)
    [ -n "$_path" ] || continue
    # Defense-in-depth: the validator already guarantees an absolute path and
    # safe charsets, but re-check before the values reach an argv via eval.
    case "$_path" in
      /*) ;;
      *)
        echo "acq(msb): warning: skipping volume with non-absolute path: ${_path}" >&2
        continue
        ;;
    esac
    if printf '%s%s' "$_path" "$_size" | LC_ALL=C grep -q '[^A-Za-z0-9._/-]'; then
      echo "acq(msb): warning: skipping volume with unsafe path/size: ${_path}:${_size}" >&2
      continue
    fi
    if [ "$_type" = "tmpfs" ]; then
      eval "$_arr+=(--tmpfs \"\${_path}:\${_size}\")"
    else
      # Slug: strip the leading /, map everything outside [A-Za-z0-9] to '-',
      # squeeze runs (e.g. /var/lib/docker -> var-lib-docker); the CRC suffix
      # disambiguates paths the lossy slug would collapse together.
      _slug=$(printf '%s' "${_path#/}" | tr -c 'A-Za-z0-9' '-' | tr -s '-')
      _slug="${_slug%-}"
      _ck=$(printf '%s' "$_path" | cksum | cut -d' ' -f1)
      eval "$_arr+=(--mount-named \"acq-\${_name}-\${_slug}-\${_ck}:\${_path}:kind=disk,size=\${_size}\")"
    fi
  done
}

# Spec-based convenience wrapper: emit one kit's volume flags. Usage:
#   _acq_msb_volume_flags_into ARRVAR SPEC SANDBOX
# Provision does NOT use this — it unions records across ALL kits first (see
# _acq_msb_volume_records_dedupe) so same-path declarations cannot emit
# conflicting flags.
_acq_msb_volume_flags_into() {
  local _spec="$2"
  _acq_msb_volume_flags_from_records "$1" "$3" <<EOF
$(kit_spec_volumes "$_spec")
EOF
}

# Union volume records by path, LAST WINS — the same composition rule sbx
# applies to its own volumes (kit-spec v2 §5.7), so a kit combination that
# works on sbx works identically on msb instead of emitting two conflicting
# --mount-named flags for one path (create-or-reuse would fail the create on
# the size mismatch). stdin -> stdout; blank lines dropped; surviving records
# keep the position of their LAST occurrence.
_acq_msb_volume_records_dedupe() {
  awk -F'\t' '
    $1 != "" { recs[NR]=$0; last[$1]=NR }
    END { for (i=1;i<=NR;i++) if (i in recs) { split(recs[i],f,"\t"); if (last[f[1]]==i) print recs[i] } }
  '
}

# Remove the named volumes acq derived for SANDBOX's kit `volumes:` entries
# (acq-<sandbox>-<pathslug>, see _acq_msb_volume_flags_into). Best-effort and
# always returns 0: a host with no derived volumes is a quiet no-op. Volume
# names are read into an array FIRST — `msb volume rm` inside a piped while
# would drain the loop's stdin (the recorded loop-stdin-consumption pitfall).
# NOTE: prefix-matched, so a sandbox name that is itself a prefix of another
# sandbox's name + '-' (e.g. `web` vs `web-2`) could match the longer sandbox's
# volumes; accepted for now — see ADR-0023.
_acq_msb_remove_derived_volumes() {
  local _name="$1" _vol _vols=()
  while IFS= read -r _vol; do
    case "$_vol" in
      "acq-${_name}-"*) _vols+=("$_vol") ;;
    esac
  done <<EOF
$(_acq_msb_cli volume ls -q 2>/dev/null)
EOF
  local _i
  for _i in ${_vols[@]+"${!_vols[@]}"}; do
    if _acq_msb_cli volume rm "${_vols[$_i]}" >/dev/null 2>&1 </dev/null; then
      acq_debug "removed derived volume ${_vols[$_i]}"
    else
      echo "acq(msb): warning: could not remove derived volume: ${_vols[$_i]}" >&2
    fi
  done
  return 0
}

# Apply a single fetched kit directory to a running sandbox NAME.
# Honors backend_shortcuts.msb (currently: zscaler trust_host_cas, handled at
# provision time — see acq_backend_provision; here we skip the file/command
# path for a shortcut kit). Drops files and runs install/initFiles/startup
# commands via `msb exec`.
#
# RESOLVED (agentic-coding-playbook kit on msb): the playbook kit fetches private
# GitHub content via a pinned source tarball for reproducibility. Current msb
# also substitutes the GitHub token on the wire for the API and HTTPS
# git-transport hosts bound above, so direct HTTPS clone/push is eligible too.
_acq_msb_apply_kit_dir() {
  local name="$1" kitdir="$2" mergedn="${3:-}"
  local spec="${kitdir}/spec.yaml"
  if [ ! -f "$spec" ]; then
    echo "acq(msb): kit spec not found: $spec" >&2
    return 1
  fi

  # Backend shortcut: if this kit declares a non-empty backend_shortcuts.msb,
  # the native primitive was already applied at provision time — skip the
  # generic files/commands path for this kit.
  if kit_spec_has_shortcut "$spec" msb; then
    return 0
  fi

  # 1) Drop files[] (msb cp host→guest). Files are staged from the kit's files/
  #    tree via the spec's source: field.
  #    kit_spec_files emits tab-separated "path<TAB>mode<TAB>phase<TAB>source<TAB>readonly"
  #    with possibly-empty middle fields; parse each field explicitly with cut
  #    (a bare `IFS=<tab> read` collapses adjacent empty tab fields).
  #    IMPORTANT: read ALL records into an array FIRST. If we iterated the
  #    heredoc directly, the `msb copy`/`msb exec` calls inside the loop body
  #    would consume the loop's stdin and only the first file would be processed
  #    (this is exactly what dropped merge-global-config.mjs).
  local _frecs=() fline _file_records
  _file_records=$(kit_spec_files "$spec") || {
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
  }
  while IFS= read -r fline; do
    [ -n "$fline" ] && _frecs+=("$fline")
  done <<EOF
$_file_records
EOF

  local path mode phase source _readonly src _i
  _ACQ_MSB_RO_REWRITE_FROM=()
  _ACQ_MSB_RO_REWRITE_TO=()
  # The mount gate (record, version, msb's own mount record, guest probe) is evaluated
  # lazily, once, at the first readonly file this kit declares, so kits without readonly
  # files pay none of its cost (an inspect, a python3 spawn and the probes).
  local _hcfg_mount_ok=0 _hcfg_rc=0 _hcfg_done=0
  for _i in ${_frecs[@]+"${!_frecs[@]}"}; do
    fline="${_frecs[$_i]}"
    path=$(printf '%s' "$fline" | cut -f1)
    mode=$(printf '%s' "$fline" | cut -f2)
    phase=$(printf '%s' "$fline" | cut -f3)
    source=$(printf '%s' "$fline" | cut -f4)
    _readonly=$(printf '%s' "$fline" | cut -f5)
    [ -n "$path" ] || continue
    src=""
    if [ -n "$source" ]; then
      # The payload must be a regular file inside the kit (symlinks resolved);
      # a source that resolves elsewhere on the host is skipped. The resolved
      # path is what gets copied, so the checked file is the copied file.
      if ! src=$(kit_source_resolve "$kitdir" "$source"); then
        echo "acq(msb): warning: skipping kit file '$path': its source is not a regular file inside the kit directory" >&2
        [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
        continue
      fi
      if [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" = 1 ] && [ ! -r "$src" ]; then
        echo "acq(msb): error: kit source is not a readable file: $src" >&2
        return 1
      fi
    fi
    if [ "$_readonly" = "true" ] && [ -n "$src" ] && [ -f "$src" ] && [ "$_hcfg_done" -eq 0 ]; then
      _hcfg_done=1
      _acq_msb_host_config_mount_available "$name" || _hcfg_rc=$?
      [ "$_hcfg_rc" -eq 0 ] && _hcfg_mount_ok=1
    fi
    if [ "$_readonly" = "true" ] && [ -n "$src" ] && [ -f "$src" ] && [ "$_hcfg_rc" -ge 2 ]; then
      # Recorded read-only create, but the mount is not confirmed read-only. Never
      # stage or run trusted code from it and never degrade to a guest copy.
      if [ "$_hcfg_rc" -eq 4 ]; then
        echo "acq(msb): error: cannot place read-only kit file '$path' for '$name': msb ${_ACQ_MSB_RO_MOUNT_VERSION:-<unknown version>} is below acq's minimum (${MSB_RO_MOUNT_MIN_VERSION}) for relying on a read-only mount, or its version could not be read as a final release." >&2
        echo "acq(msb):   Update msb (acq installs ${MSB_PINNED_VERSION}), or see ADR-0035." >&2
      elif [ "$_hcfg_rc" -eq 5 ]; then
        echo "acq(msb): error: cannot place read-only kit file '$path' for '$name': ${_ACQ_MSB_RO_MOUNT_REASON:-the msb record does not show a read-only host-config mount}." >&2
        echo "acq(msb):   acq will not run trusted code from a mount msb does not report as read-only. Recreate the sandbox, or see KNOWN_FAILURE_MODES 49." >&2
      elif [ "$_hcfg_rc" -eq 2 ]; then
        echo "acq(msb): error: cannot place read-only kit file '$path' for '$name': the host-config mount looks WRITABLE from the guest, so code staged there would not be trusted." >&2
      else
        echo "acq(msb): error: cannot place read-only kit file '$path' for '$name': the host-config mount is not a confirmed read-only mount (the guest probe did not confirm it)." >&2
      fi
      echo "acq(msb):   No guest-copy fallback is taken because the sandbox was created with a read-only host config; recreate the sandbox." >&2
      return 1
    fi
    if [ "$_readonly" = "true" ] && [ -n "$src" ] && [ -f "$src" ] && [ "$_hcfg_mount_ok" -eq 1 ]; then
      local _ro_guest
      if _ro_guest=$(_acq_msb_stage_readonly_file "$name" "$path" "$src"); then
        _ACQ_MSB_RO_REWRITE_FROM+=("$path")
        _ACQ_MSB_RO_REWRITE_TO+=("$_ro_guest")
      else
        # Recorded read-only create: never degrade to a guest-writable copy.
        echo "acq(msb): error: could not stage read-only kit file '$path' for '$name'." >&2
        echo "acq(msb):   No guest-copy fallback is taken because the sandbox was created with a read-only host config; fix the host state directory and re-run, or recreate the sandbox." >&2
        return 1
      fi
    fi
    if { [ "$_readonly" != "true" ] || [ "$_hcfg_mount_ok" -ne 1 ]; } && [ -n "$src" ] && [ -f "$src" ]; then
      if [ "$_readonly" = "true" ]; then
        echo "acq(msb): warning: sandbox '$name' has no ADR-0035 read-only host-config record (older sandbox, or its create did not complete); copying readonly kit file '$path' into the guest for compatibility. Recreate the sandbox to get tamper-resistant readonly startup code." >&2
      fi
      _acq_msb_copy_file_verified "$name" "$src" "$path" "$mode" || {
        echo "acq(msb): error: could not place kit file at ${name}:${path}" >&2
        echo "acq(msb):   subsequent kit commands that read it will fail." >&2
        return 1
      }
    fi
  done

  # 2) Persist environment[] for session replay. Threading `-e NAME=value` onto
  #    the kit's own commands (step 3) covers provisioning only; the block exists
  #    for agent-runtime config (see ADR-0011: OPENCODE_CONFIG-style vars), so
  #    the validated entries are persisted to the host config store and replayed
  #    as `-e` flags. A passwordless-sudo guest cannot inject environment into a
  #    later agent session. Entries are never interpolated into shell syntax.
  local _kit_env=()
  _acq_msb_collect_kit_env_into _kit_env "$spec" || return 1
  if [ "${#_kit_env[@]}" -gt 0 ]; then
    local _kev
    for _kev in "${_kit_env[@]}"; do
      acq_host_config_append msb "$name" kit-env "$_kev" || {
        echo "acq(msb): warning: could not persist kit env for '$name'; its environment[] will not reach agent sessions" >&2
        [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
      }
    done
  fi

  # 3) Run commands[]. Reassemble each argv record and exec it as the given uid.
  #    install → run once (idempotent, marker-gated); initFiles/startup → every
  #    apply. msb has no create-time-only hook, so install collapses to a
  #    marker-gated exec (design §3 lifecycle table).
  #
  #    Commands run with the MERGED env of the whole kit set, not just this kit's
  #    (ADR-0033). Full-set callers pass its array name; the mid-life single-kit
  #    path (`acq kit apply`) has none, so it recovers the sandbox's persisted
  #    merged value with THIS kit's entries layered last (last-value-wins). The
  #    re-layering matters: step 2's append only warns on failure, so the marker
  #    can be stale — without it the kit's own env would be silently dropped.
  local _merged_env=() _merged_envn="$mergedn"
  if [ -z "$_merged_envn" ]; then
    local _persisted_env=()
    _acq_msb_persisted_kit_env_into _persisted_env "$name"
    _acq_msb_dedupe_env_into _merged_env \
      ${_persisted_env[@]+"${_persisted_env[@]}"} ${_kit_env[@]+"${_kit_env[@]}"}
    _merged_envn=_merged_env
  fi
  _acq_msb_run_commands "$name" "$spec" "$_merged_envn"
}

# _acq_msb_reset_kit_env NAME — remove the persisted host kit-env key so a
# FULL-set kit application (provision, heal) rebuilds it from the current kits'
# environment[] only. Without this, the per-kit append in _acq_msb_apply_kit_dir
# would retain entries a kit no longer declares — removed runtime config
# (feature toggles, host selectors) silently surviving every heal. The
# single-kit `acq kit apply` verb deliberately does NOT reset: a mid-life add
# is additive, and replay's last-value-wins handles its overrides. Best-effort:
# a failed reset degrades to the previous stale-retention behavior, never
# aborts the apply.
_acq_msb_reset_kit_env() {
  acq_host_config_clear msb "$1" kit-env
}

# True iff the installed msb is a final X.Y.Z release at or above
# MSB_RO_MOUNT_MIN_VERSION. Prerelease, build-suffixed, unparsable or older versions
# are refused. Sets _ACQ_MSB_RO_MOUNT_VERSION to what was seen, for the caller's message.
_ACQ_MSB_RO_MOUNT_VERSION=""
_acq_msb_ro_mount_version_ok() {
  local _v
  _v=$(_acq_msb_version)
  _ACQ_MSB_RO_MOUNT_VERSION="$_v"
  [ -n "$_v" ] || return 1
  _acq_msb_version_is_final "$_v" || return 1
  case "$_v" in
    [0-9]*.[0-9]*.[0-9]*) ;;
    *) return 1 ;;
  esac
  [ "$(_acq_msb_version_ge "$_v" "$MSB_RO_MOUNT_MIN_VERSION")" -eq 0 ]
}

# The backend-recorded check below was reviewed for the POSIX msb backend. msb on
# Windows uses a different filesystem backend that was not reviewed, so acq does not
# rely on the mount there.
_acq_msb_ro_mount_platform_ok() {
  case "$(uname -s 2>/dev/null)" in
    MINGW*|MSYS*|CYGWIN*) return 1 ;;
  esac
  return 0
}

# Python 3, required for the structured parse of `msb inspect` JSON (a security
# decision must not rest on grep/sed heuristics). Absent => the check fails closed.
_acq_msb_ro_python() {
  command -v python3 2>/dev/null
}

# Reads `msb inspect --format json` on stdin; argv: GUEST_DIR HOST_DIR... Exit 0 and
# prints "ok" only if exactly one mount sits at GUEST_DIR, is type Bind, has
# options.readonly == true, its host path is (after realpath) one of HOST_DIR..., and
# no OTHER mount at, above or below GUEST_DIR is writable. Exit 3 (retriable) if
# .active_config is null; exit 1 with a reason for anything else, including an
# unexpected shape. Never prints the JSON.
IFS= read -r -d '' _ACQ_MSB_RO_INSPECT_PY <<'PYEOF' || true
import json, os, posixpath, sys

def out(code, msg):
    print(msg)
    sys.exit(code)

guest = sys.argv[1]
expected = [e for e in sys.argv[2:] if e]
try:
    data = json.load(sys.stdin)
except Exception:
    out(1, "msb inspect output is not valid JSON")
if not isinstance(data, dict):
    out(1, "msb inspect output has an unexpected shape (not an object)")
ac = data.get("active_config")
if ac is None:
    out(3, "msb reports no active config for the sandbox yet (active_config is null)")
if not isinstance(ac, dict):
    out(1, "msb inspect active_config has an unexpected shape")
mounts = ac.get("mounts")
if not isinstance(mounts, list):
    out(1, "msb inspect active_config has no mounts list")

def norm(p):
    if not isinstance(p, str) or not p.startswith("/"):
        return None
    return posixpath.normpath("/" + p.lstrip("/"))

target = norm(guest)
entries = []
for m in mounts:
    if not isinstance(m, dict):
        out(1, "msb inspect lists a mount with an unexpected shape")
    if m.get("guest") is None:
        continue
    if norm(m.get("guest")) is None:
        out(1, "msb inspect lists a mount with an unexpected guest path")
    entries.append((norm(m.get("guest")), m))
same = [m for g, m in entries if g == target]
if not same:
    out(1, "msb lists no mount at %s" % guest)
if len(same) > 1:
    out(1, "msb lists more than one mount at %s" % guest)
m = same[0]
if m.get("type") != "Bind":
    out(1, "the mount at %s is not a Bind mount" % guest)
opts = m.get("options")
if not isinstance(opts, dict) or opts.get("readonly") is not True:
    out(1, "msb does not record the mount at %s as read-only" % guest)
host = m.get("host")
if not isinstance(host, str) or not host:
    out(1, "the mount at %s has no host path" % guest)
if os.path.realpath(host) not in [os.path.realpath(e) for e in expected]:
    out(1, "the mount at %s is not backed by this sandbox's acq host config directory" % guest)
for g, o in entries:
    if o is m:
        continue
    if g == "/" or target.startswith(g + "/") or g.startswith(target + "/"):
        oo = o.get("options")
        if not isinstance(oo, dict) or oo.get("readonly") is not True:
            out(1, "another mount (%s) that is not read-only overlaps %s" % (g, guest))
out(0, "ok")
PYEOF

# Ask msb itself, from the host, what it recorded for NAME's host-config mount. This is
# what the backend was told to enforce for THIS sandbox; a guest cannot alter it.
# Returns 0 if the recorded mount is the read-only Bind of acq's host config dir; else
# non-zero with a human reason in _ACQ_MSB_RO_MOUNT_REASON. A null active_config right
# after boot is retried a few times (ACQ_MSB_RO_INSPECT_RETRIES, default 3, one second
# apart); everything else fails closed at once.
_ACQ_MSB_RO_MOUNT_REASON=""
_acq_msb_ro_mount_recorded_readonly() {
  local name="$1" py hcfg hcfg_canon hcfg_host json res rc tries max
  _ACQ_MSB_RO_MOUNT_REASON=""
  if ! _acq_msb_ro_mount_platform_ok; then
    _ACQ_MSB_RO_MOUNT_REASON="this platform's msb filesystem backend was not reviewed for read-only enforcement"
    return 1
  fi
  py=$(_acq_msb_ro_python) || py=""
  if [ -z "$py" ]; then
    _ACQ_MSB_RO_MOUNT_REASON="python3 is required to read msb's mount record and was not found"
    return 1
  fi
  hcfg=$(acq_host_config_dir msb "$name") || hcfg=""
  if [ -z "$hcfg" ]; then
    _ACQ_MSB_RO_MOUNT_REASON="acq has no host config directory for this sandbox"
    return 1
  fi
  hcfg_canon="$hcfg"
  if command -v _acq_provider_input_canonical_path >/dev/null 2>&1; then
    hcfg_canon=$(_acq_provider_input_canonical_path "$hcfg" 2>/dev/null) || hcfg_canon="$hcfg"
  fi
  hcfg_host="$hcfg_canon"
  if command -v host_path >/dev/null 2>&1; then
    hcfg_host=$(host_path "$hcfg_canon" 2>/dev/null) || hcfg_host="$hcfg_canon"
  fi
  max="${ACQ_MSB_RO_INSPECT_RETRIES:-3}"
  case "$max" in ""|*[!0-9]*) max=3 ;; esac
  [ "$max" -ge 1 ] || max=1
  tries=0
  while :; do
    tries=$((tries + 1))
    if ! json=$(_acq_msb_cli inspect "$name" --format json 2>/dev/null </dev/null); then
      _ACQ_MSB_RO_MOUNT_REASON="'msb inspect' failed, so the recorded mount could not be read"
      return 1
    fi
    rc=0
    res=$(printf '%s' "$json" | "$py" -I -c "$_ACQ_MSB_RO_INSPECT_PY" "$ACQ_HOST_CONFIG_GUEST_DIR" "$hcfg" "$hcfg_canon" "$hcfg_host" 2>/dev/null) || rc=$?
    case "$rc" in
      0) [ "$res" = "ok" ] && return 0
         _ACQ_MSB_RO_MOUNT_REASON="the mount record check returned an unexpected result"; return 1 ;;
      3) if [ "$tries" -lt "$max" ]; then sleep "${ACQ_MSB_RO_INSPECT_RETRY_SLEEP:-1}"; continue; fi
         _ACQ_MSB_RO_MOUNT_REASON="$res"; return 1 ;;
      *) _ACQ_MSB_RO_MOUNT_REASON="${res:-the mount record check failed}"; return 1 ;;
    esac
  done
}

# Whether sandbox NAME's trusted :ro host-config mount may be relied on for
# readonly kit code. Return codes:
#   0  all hold: a host ro-host-config record; msb at or above the version floor;
#      msb's own `inspect` record shows the host-config mount as the one read-only
#      Bind of acq's host config directory; and the guest probe did not contradict it
#   1  no host record (legacy sandbox, or a create that never completed): the caller
#      takes the compatibility path and copies the file into the guest, with its warning
#   2  all of the above but the guest probe finds the mount WRITABLE
#   3  all of the above but the guest probe does not confirm the mount (absent,
#      unreadable, or the probe could not run)
#   4  recorded, but the msb version is below the floor, a prerelease, or unparsable
#   5  recorded, but msb's own record does not show the read-only host-config mount
#      (reason in _ACQ_MSB_RO_MOUNT_REASON)
# Authority: enforcement of `:ro` is msb's, on the host: its virtiofs server denies
# mutating operations on a read-only mount whatever the guest does (a guest root can
# even relabel its own mount flags). What acq checks is that msb RECORDED this
# sandbox's mount as read-only, read from the host with `msb inspect`, which a guest
# cannot forge. That confirms the setting msb was asked to enforce; it is not
# independent proof of enforcement, so a future upstream regression would not be
# caught here (scripts/qualify-msb-ro-mount is the optional re-check). The create-time
# record (key ro-host-config) proves only that acq asked for the mount. The guest
# probe is a diagnostic that can only make acq stricter: a guest with root controls
# `test`/`sh` and can answer a probe however it likes, so a zero exit proves nothing,
# while a "writable" answer is always taken at face value (fail closed).
_acq_msb_host_config_mount_available() {
  local name="$1" _probe_rc=0
  [ "$(acq_host_config_read msb "$name" ro-host-config)" = "1" ] || return 1
  _acq_msb_ro_mount_version_ok || return 4
  _acq_msb_ro_mount_recorded_readonly "$name" || return 5
  _acq_msb_host_config_mount_probe "$name" || _probe_rc=$?
  case "$_probe_rc" in
    0) return 0 ;;
    2) return 2 ;;
    *) return 3 ;;
  esac
}

# DIAGNOSTIC ONLY. Exit 0: the guest reports a present mount that it could not write;
# 1: mount absent/unreadable; 2: guest root could write to it. A zero exit is the
# guest's own claim and is NOT proof of anything (see the authority note above); only
# the non-zero answers carry weight, and they can only make acq stricter. Exit 2
# relies on `msb exec` passing the guest exit code through unchanged, which is not
# live-verified; if a different code is returned the writable case is reported as
# "not confirmed" (code 3). Both fail closed, so only the message differs.
_acq_msb_host_config_mount_probe() {
  local name="$1"
  _acq_msb_cli exec "$name" -u agent -- sh -c \
    "test -d '$ACQ_HOST_CONFIG_GUEST_DIR' && test -x '$ACQ_HOST_CONFIG_GUEST_DIR'" \
    </dev/null >/dev/null 2>&1 || return 1
  # A failed redirection on the special builtin ':' terminates some POSIX
  # shells with status 2. Contain it in a subshell so only a successful write
  # selects our explicit WRITABLE status; denial returns the probe's status 0.
  _acq_msb_cli exec "$name" -u 0 -- sh -c \
    '_dir=$1; _tmp="$_dir/.acq-ro-probe.$$"; if ( : > "$_tmp" ) 2>/dev/null; then rm -f "$_tmp" 2>/dev/null; exit 2; fi; exit 0' \
    sh "$ACQ_HOST_CONFIG_GUEST_DIR" </dev/null >/dev/null 2>&1
}

_acq_msb_stage_readonly_file() {
  local name="$1" guestpath="$2" src="$3"
  local cfgdir slug crc dest
  cfgdir=$(acq_host_config_dir msb "$name") || return 1
  slug=$(printf '%s' "${guestpath#/}" | tr -c 'A-Za-z0-9' '-' | tr -s '-')
  slug="${slug%-}"
  crc=$(printf '%s' "$guestpath" | cksum 2>/dev/null | cut -d' ' -f1 2>/dev/null || echo 0)
  mkdir -p "${cfgdir}/kit-files" 2>/dev/null || return 1
  chmod 711 "$cfgdir" "${cfgdir}/kit-files" 2>/dev/null || true
  dest="${cfgdir}/kit-files/${slug}.${crc}"
  cp -f "$src" "$dest" 2>/dev/null || return 1
  chmod 0555 "$dest" 2>/dev/null || true
  printf '%s/kit-files/%s.%s\n' "$ACQ_HOST_CONFIG_GUEST_DIR" "$slug" "$crc"
}

_acq_msb_ro_rewrite_token() {
  local token="$1" i
  for i in ${_ACQ_MSB_RO_REWRITE_FROM[@]+"${!_ACQ_MSB_RO_REWRITE_FROM[@]}"}; do
    if [ "$token" = "${_ACQ_MSB_RO_REWRITE_FROM[$i]}" ]; then
      printf '%s\n' "${_ACQ_MSB_RO_REWRITE_TO[$i]}"
      return 0
    fi
  done
  printf '%s\n' "$token"
}

# Copy a host file into the guest and VERIFY it is readable there before
# returning. Also chown files under /home/agent to the agent user (they are
# copied as root, but the kits' startup commands read them as the agent user;
# see _acq_msb_ensure_agent_user). The verify poll is belt-and-suspenders — msb
# copy/exec persistence is synchronous in practice, but a short readiness poll
# costs nothing and gives a clear error if a copy genuinely didn't land.
_acq_msb_copy_file_verified() {
  local name="$1" src="$2" path="$3" mode="$4"

  # Guard the guest path up front: it is interpolated into root `sh -c` strings
  # below (mkdir/test) and passed to chmod/chown. kit_spec_files already drops
  # unsafe paths, but re-check here so this function is safe regardless of caller
  # (a single-quote-bearing path would otherwise break out of the sh -c quoting).
  case "$path" in
    /*) ;;
    *) echo "acq(msb): refusing kit file with non-absolute path: '$path'" >&2; return 1 ;;
  esac
  case "$path" in
    *[!A-Za-z0-9._/-]*)
      echo "acq(msb): refusing kit file with unsafe path: '$path'" >&2
      return 1
      ;;
  esac

  local dir; dir=$(dirname "$path")

  # `msb copy SRC DST` SRC is a HOST file native msb reads (DST keeps its
  # `name:/guest/path` form), so hand msb the host form. See ADR-0029.
  local _srchost="$src"
  if command -v host_path >/dev/null 2>&1; then
    _srchost=$(host_path "$src")
  fi

  _acq_msb_cli exec "$name" -u 0 -- sh -c "mkdir -p '$dir'" >/dev/null 2>&1 || true
  if ! _acq_msb_cli copy "$_srchost" "${name}:${path}" >/dev/null 2>&1; then
    echo "acq(msb): warning: 'msb copy' failed for ${name}:${path}" >&2
  fi

  # Verify the file is present + non-empty in the guest, retrying briefly to
  # absorb copy/boot lag.
  local deadline attempt=0 ok=0
  deadline=$(( $(date +%s) + ${ACQ_MSB_COPY_SETTLE_TIMEOUT:-20} ))
  while :; do
    if _acq_msb_cli exec "$name" -u 0 -- sh -c "test -s '$path'" >/dev/null 2>&1; then
      ok=1; break
    fi
    attempt=$((attempt + 1))
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "acq(msb): warning: ${name}:${path} not observable after copy" \
           "(${attempt} checks); retrying copy once." >&2
      _acq_msb_cli copy "$_srchost" "${name}:${path}" >/dev/null 2>&1 || true
      _acq_msb_cli exec "$name" -u 0 -- sh -c "test -s '$path'" >/dev/null 2>&1 && ok=1
      break
    fi
    sleep 1
  done
  [ "$ok" -eq 1 ] || return 1

  # chmod, then chown files that live under the agent's home so the agent user
  # (which runs the startup commands) can read/execute them. The path was
  # validated at function entry; mode is re-checked octal and passed to chmod as
  # a separate argv element (never interpolated into an sh -c string).
  if [ -n "$mode" ]; then
    case "$mode" in
      [0-7][0-7][0-7]|[0-7][0-7][0-7][0-7]) : ;;
      *) echo "acq(msb): refusing chmod: non-octal mode '$mode' for '$path'" >&2; mode="" ;;
    esac
  fi
  if [ -n "$mode" ]; then
    # Host measurements show a multi-second penalty for direct permission argv,
    # absent when the same operation runs through a guest shell. Keep the shell
    # program fixed and pass all command/data tokens as positional arguments.
    _acq_msb_cli exec "$name" -u 0 -- sh -c '"$@"' sh chmod "$mode" "$path" >/dev/null 2>&1 || true
  fi
  case "$path" in
    /home/agent/*)
      # The parent chain was created as root above (mkdir -p as -u 0), so the
      # intermediate dirs this file introduced under the home (e.g. .local,
      # .local/bin for ~/.local/bin/opencode) are root-owned. A later kit
      # startup command runs AS THE AGENT USER and its `mkdir -p ~/.local/...`
      # then hits EACCES, killing a `set -eu` detached startup silently. Chown
      # the TOP-MOST created subdir under /home/agent recursively so the whole
      # chain (dirs + file) is agent-owned — not merely the leaf file. Do NOT
      # chown /home/agent itself (already agent-owned; recursing all of home
      # would stomp other kits' intentional root-owned drops). By NAME (agent),
      # never a numeric uid — the agent uid is provisioned, not necessarily 1000.
      local rel top
      rel=${path#/home/agent/}   # e.g. .local/bin/opencode  (or FILE if dropped in ~)
      top=${rel%%/*}             # e.g. .local               (or FILE)
      # top must be a real, non-traversing component. (The entry-point charset
      # check permits `.`, so `..` could slip through; guard it explicitly so we
      # never chown outside the home, e.g. /home/agent/.. == /home.)
      case "$top" in
        ''|.|..) : ;;
        *)
          # -P (no-dereference, the chown default but stated explicitly): never
          # follow a symlink a kit may have staged under the tree, so `chown -R`
          # cannot be redirected to chown files OUTSIDE /home/agent. Defense in
          # depth — the tree is inside the ephemeral guest and the top component
          # is already ../. guarded above.
          _acq_msb_cli exec "$name" -u 0 -- sh -c '"$@"' sh chown -R -P agent "/home/agent/$top" >/dev/null 2>&1 || true
          ;;
      esac
      ;;
  esac
  acq_debug "msb copy verified: ${name}:${path}"
  return 0
}

# Parse and execute a kit spec's commands[] against sandbox NAME.
#
# Args: NAME SPEC [MERGEDENV_ARRVAR]
# MERGEDENV_ARRVAR names an array of already-merged NAME=value tokens covering the
# FULL effective kit set (_acq_msb_merge_kit_env_into). Omitted, the env falls back
# to this spec's own environment[] — see _acq_msb_apply_kit_dir step 3.
_acq_msb_run_commands() {
  local name="$1" spec="$2" mergedn="${3:-}"

  # The guest env threaded onto every command's `msb exec` as `-e NAME=value`.
  # Names are already validated by kit_spec_env and re-validated on marker replay;
  # each value is one argv element, never re-split by a shell.
  local _kit_env=()
  if [ -n "$mergedn" ]; then
    eval "_kit_env=(\${${mergedn}[@]+\"\${${mergedn}[@]}\"})"
  else
    _acq_msb_collect_kit_env_into _kit_env "$spec" || return 1
  fi

  # The git guards are owned per kit even though the env is merged — see
  # _acq_msb_env_tokens_with_guards_into.
  local _own_env=() _own_guard_tok=()
  _acq_msb_collect_kit_env_into _own_env "$spec" || return 1
  _acq_msb_own_guard_tokens_into _own_guard_tok _own_env

  # Buffer the parsed command stream FIRST, then execute. The exec step calls
  # `msb exec`, which would consume this loop's stdin if we iterated the heredoc
  # directly — dropping every command after the first (same class of bug as the
  # files loop). So collect records, then run them from the array.
  local _lines=() line _command_records
  _command_records=$(kit_spec_commands "$spec") || {
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
  }
  while IFS= read -r line; do
    _lines+=("$line")
  done <<EOF
$_command_records
EOF

  local phase="" user="" argv=() reading=0 _i background="false" _command_failed=0
  for _i in ${_lines[@]+"${!_lines[@]}"}; do
    line="${_lines[$_i]}"
    case "$line" in
      "__CMD__"*)
        # __CMD__<TAB>phase<TAB>user<TAB>background
        phase=$(printf '%s' "$line" | cut -f2)
        user=$(printf '%s' "$line" | cut -f3)
        background=$(printf '%s' "$line" | cut -f4)
        [ -n "$background" ] || background="false"
        argv=()
        reading=1
        ;;
      "__END__")
        reading=0
        if [ "${#_ACQ_MSB_RO_REWRITE_FROM[@]}" -gt 0 ] && [ "${#argv[@]}" -gt 0 ]; then
          local _ai
          for _ai in "${!argv[@]}"; do
            argv[$_ai]=$(_acq_msb_ro_rewrite_token "${argv[$_ai]}")
          done
        fi
        if [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" = 1 ]; then
          _acq_msb_exec_command "$name" "$phase" "$user" "$background" _own_guard_tok \
            ${_kit_env[@]+"${_kit_env[@]}"} -- ${argv[@]+"${argv[@]}"} || _command_failed=1
        else
          _acq_msb_exec_command "$name" "$phase" "$user" "$background" _own_guard_tok \
            ${_kit_env[@]+"${_kit_env[@]}"} -- ${argv[@]+"${argv[@]}"}
        fi
        ;;
      *)
        if [ "$reading" -eq 1 ]; then
          # argv tokens are base64-encoded (one per line) so multi-line block
          # scalars survive as a single token. Decode back to the raw string.
          argv+=("$(printf '%s' "$line" | base64 -d)")
        fi
        ;;
    esac
  done
  [ "$_command_failed" -eq 0 ]
}

# Execute one command record. install-phase commands are gated by a per-command
# marker file so they run once per sandbox even across re-applies.
#
# Args: NAME PHASE USER BACKGROUND [NAME=value ...] -- ARGV...
# The optional NAME=value tokens before the literal `--` are the kit's
# environment[] entries; each is threaded to `msb exec` as `-e NAME=value`.
# kit_spec_env already validated the names, so they are safe to pass here.
#
# BACKGROUND (ADR-0014): when "true" (only meaningful for a startup command), the
# command is DETACHED rather than awaited, so a never-exiting supervisor loop
# does not block provision. We reproduce this with the same pattern the adapter
# already uses to keep non-blocking work from stalling the guest: wrap the argv
# in `nohup sh -c '"$@"' … &` inside a single `msb exec` so the process survives
# the exec returning. (msb 0.6.x has no `exec -d`; nohup+& is the portable
# equivalent, matching how sbx's startup semantics detach a background hook.)
# _acq_msb_split_env_argv KITENV_ARRVAR ARGV_ARRVAR TOKEN... — split the leading
# NAME=value env tokens (up to the `--` sentinel) from the trailing argv, into
# the two named arrays. Uses the codebase's eval-by-name array pattern (see
# common.sh split_noglob) for macOS bash 3.2 compat, storing each token via
# `set --`/`"$@"` so no value is re-split or re-quoted.
_acq_msb_split_env_argv() {
  local _envarr="$1" _argvarr="$2"
  shift 2
  eval "$_envarr=()"
  local _tok
  while [ "$#" -gt 0 ]; do
    _tok="$1"; shift
    if [ "$_tok" = "--" ]; then break; fi
    eval "$_envarr+=(\"\$_tok\")"
  done
  eval "$_argvarr=(\"\$@\")"
}

# The three non-interactive git guard vars the adapter injects onto kit lifecycle
# commands (see _acq_msb_env_tokens_with_guards_into).
ACQ_MSB_GIT_GUARD_NAMES="GIT_TERMINAL_PROMPT GIT_ASKPASS SSH_ASKPASS"
# A permanently-empty array used as the default "this kit declared no guard vars"
# argument, so the by-name guard-token parameter is always a real array even when a
# caller omits it (set -u safe).
_acq_msb_no_guards=()

# _acq_msb_own_guard_tokens_into ARRVAR ENVARR — store, in the array named ARRVAR,
# the guard-named entries of ENVARR (ONE kit spec's own environment[]) as whole
# `NAME=value` tokens. Tokens, not names: see the ownership rule at
# _acq_msb_env_tokens_with_guards_into.
_acq_msb_own_guard_tokens_into() {
  local _arrn="$1" _envarrn="$2" _g _ev
  eval "$_arrn=()"
  eval "set -- \${${_envarrn}[@]+\"\${${_envarrn}[@]}\"}"
  for _ev in "$@"; do
    for _g in $ACQ_MSB_GIT_GUARD_NAMES; do
      case "$_ev" in
        "$_g"=*) eval "$_arrn+=(\"\$_ev\")" ;;
      esac
    done
  done
}

# _acq_msb_env_tokens_with_guards_into ARRVAR ENVARR OWNGUARDARR — store into the
# array named ARRVAR the NAME=value tokens one kit command runs with: the MERGED
# kit env (ENVARR) plus the non-interactive git guards.
#
# GUARD OWNERSHIP (do not widen). A command may only ever receive ITS OWN kit's
# value for a guard name. OWNGUARDARR names THIS kit's own guard tokens. Tracking
# ownership by NAME is not enough: the merge has already collapsed a duplicate
# name to the LAST kit's value, so kit A declaring GIT_TERMINAL_PROMPT=0 and a
# later kit B declaring =1 would leave A's own commands running with B's opt-out,
# and with no ASKPASS guards either. Hence: strip every guard-name token from the
# merged set whoever contributed it, re-add this kit's own, then append acq's
# values unless this kit set GIT_TERMINAL_PROMPT. Closes both collision shapes
# (another kit declaring a guard name this kit does not; another kit declaring the
# same name with a different value) while a kit's own override still stands for
# its own commands. Shared by the exec and staged-script paths, so they cannot
# drift. See ADR-0033.
_acq_msb_env_tokens_with_guards_into() {
  local _arrn="$1" _envarrn="$2" _ownarrn="$3"
  eval "$_arrn=()"
  local _own=() _ev _g _keep
  eval "_own=(\${${_ownarrn}[@]+\"\${${_ownarrn}[@]}\"})"

  # 1) The merged env with EVERY guard-name token removed (any kit's value).
  eval "set -- \${${_envarrn}[@]+\"\${${_envarrn}[@]}\"}"
  for _ev in "$@"; do
    _keep=1
    for _g in $ACQ_MSB_GIT_GUARD_NAMES; do
      case "$_ev" in "$_g"=*) _keep=0 ;; esac
    done
    [ "$_keep" -eq 1 ] && eval "$_arrn+=(\"\$_ev\")"
  done

  # 2) Re-add only THIS kit's own guard tokens (its intentional override).
  for _ev in ${_own[@]+"${_own[@]}"}; do
    eval "$_arrn+=(\"\$_ev\")"
  done

  # 3) acq's guards, unless this kit set GIT_TERMINAL_PROMPT itself. Appended
  #    last, so where this kit declared one of the other two the adapter's value
  #    still wins — the flag order the single-kit path has always emitted.
  for _ev in ${_own[@]+"${_own[@]}"}; do
    case "$_ev" in GIT_TERMINAL_PROMPT=*) return 0 ;; esac
  done
  eval "$_arrn+=(\"GIT_TERMINAL_PROMPT=0\" \"GIT_ASKPASS=/bin/false\" \"SSH_ASKPASS=/bin/false\")"
}

# _acq_msb_exec_flags_into UFLAG_ARRVAR EFLAG_ARRVAR USER KITENV_ARRVAR
# OWNGUARD_ARRVAR — build the `msb exec` -u/-e flag arrays for one kit command.
# Maps the sbx uid contract (1000/agent) onto our by-name agent user and threads
# the env as `-e NAME=value` (merged kit env + git guards, per
# _acq_msb_env_tokens_with_guards_into, which owns the guard rule). OWNGUARD_ARRVAR
# names this kit's own guard tokens. Arrays by name (bash 3.2 compat).
_acq_msb_exec_flags_into() {
  local _uflag="$1" _eflag="$2" _user="$3" _envarr="$4" _ownguards="${5:-_acq_msb_no_guards}"
  eval "$_uflag=()"
  eval "$_eflag=()"

  # The kits express the unprivileged agent as uid "1000" (the sbx agent-template
  # contract). On a plain OCI base override uid 1000 may be a DIFFERENT user (e.g.
  # `node` in node:22-bookworm), so address our provisioned agent by NAME instead,
  # and set HOME=/home/agent so `$HOME`-relative kit logic resolves correctly.
  case "$_user" in
    ""|0|root)
      [ -n "$_user" ] && eval "$_uflag=(-u \"\$_user\")"
      ;;
    1000|agent)
      eval "$_uflag=(-u agent)"
      eval "$_eflag=(-e \"HOME=/home/agent\")"
      # When host ssh-agent forwarding is active, also point the agent user's
      # kit commands at the in-guest bridge socket. The git-ssh-sign kit resolves
      # the signing key via `ssh-add -L` in its initFiles/startup commands, which
      # need SSH_AUTH_SOCK to reach the forwarded agent. This is belt-and-
      # suspenders (git signing itself runs as a child of the attached agent
      # process, which already gets SSH_AUTH_SOCK via attach/run). See ADR-0021.
      if [ "${_ACQ_MSB_SSH_AGENT_FORWARDING:-0}" = "1" ]; then
        eval "$_eflag+=(-e \"SSH_AUTH_SOCK=\$ACQ_MSB_SSH_AGENT_GUEST_SOCK\")"
      fi
      ;;
    *)
      eval "$_uflag=(-u \"\$_user\")"
      ;;
  esac

  # NON-INTERACTIVE ENFORCEMENT. Kit lifecycle commands run before the agent
  # attaches, with no terminal, so they MUST NOT read from a TTY: a kit that
  # prompts (e.g. `git clone` of a private repo with no credential -> "Username
  # for 'https://github.com':") would BLOCK provision forever — observed, the
  # playbook kit hung here. Two defenses: stdin from /dev/null on every kit exec
  # (at the call sites), and the GIT_TERMINAL_PROMPT/ASKPASS guards appended below.
  local _envtok=()
  _acq_msb_env_tokens_with_guards_into _envtok "$_envarr" "$_ownguards"
  local _ev
  for _ev in ${_envtok[@]+"${_envtok[@]}"}; do
    eval "$_eflag+=(-e \"\$_ev\")"
  done
}

# Foreground kit execution only. A fixed waiting shell avoids the measured MSB
# direct-Node startup cost; argv stays positional, never shell source (ADR-0036).
# Keep wrapping here, AFTER install marker hashing and background dispatch.
# Args: NAME [MSB EXEC FLAGS...] -- ARGV... (the delimiter is caller-supplied).
_acq_msb_exec_foreground() {
  local _fg_prefix=(exec)
  while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
    _fg_prefix+=("$1")
    shift
  done
  [ "$1" = "--" ] && shift
  if [ "${1:-}" = node ]; then
    set -- sh -c '"$@"' sh "$@"
  fi
  _acq_msb_cli "${_fg_prefix[@]}" -- "$@" </dev/null
}

# _acq_msb_exec_install NAME USER UFLAG_ARRVAR EFLAG_ARRVAR -- ARGV... — run an
# install-phase command, gated by a per-command marker (hash of argv) so it runs
# once per sandbox even across re-applies. The marker is held in host config, so a
# guest cannot plant it, but it records only that the guest REPORTED a zero exit:
# the host cannot verify what an install command did, and a guest that lies about
# one run could suppress later ones. It is therefore a cache, not an integrity
# fact, and an explicit forced re-apply (ACQ_FORCE_KIT_REAPPLY=1, as set by
# `acq kit update`) bypasses it. Install commands are expected to be idempotent.
_acq_msb_exec_install() {
  local _name="$1" _user="$2" _uflagn="$3" _eflagn="$4"
  shift 4
  [ "$1" = "--" ] && shift
  # Distinct internal names (_uf/_ef) so they cannot collide with a caller array
  # named `uflag`/`eflag` (a `local uflag` would blank the caller's before the
  # eval-by-name read).
  local _uf=() _ef=()
  eval "_uf=(\${${_uflagn}[@]+\"\${${_uflagn}[@]}\"})"
  eval "_ef=(\${${_eflagn}[@]+\"\${${_eflagn}[@]}\"})"

  local marker
  marker="install-$(printf '%s\0' "$@" | cksum | cut -d' ' -f1)"
  if [ "${ACQ_FORCE_KIT_REAPPLY:-0}" != "1" ] && acq_host_config_has msb "$_name" "$marker"; then
    acq_debug "msb cmd[install] already done (marker hit): $*"
    return 0
  fi
  acq_debug "msb cmd[install] START (user=${_user:-0}): $*"
  _acq_msb_exec_foreground "$_name" "${_uf[@]}" ${_ef[@]+"${_ef[@]}"} -- "$@" || {
    acq_debug "msb cmd[install] FAILED: $*"
    echo "acq(msb): warning: install command failed for '$_name'" >&2
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
    return 0
  }
  acq_debug "msb cmd[install] DONE: $*"
  acq_host_config_write msb "$_name" "$marker" 1 || true
}

# _acq_msb_exec_run NAME PHASE USER BACKGROUND UFLAG_ARRVAR EFLAG_ARRVAR -- ARGV...
# — run an initFiles/startup command every apply (they are written idempotent).
# A startup command marked background (ADR-0014) is DETACHED under nohup inside a
# single `msb exec` so a never-exiting supervisor loop does not block provision;
# the argv is passed as positional params to an inner `sh -c '… "$@"'` so no
# token is re-split or re-quoted (the same safety the direct-argv path has).
_acq_msb_exec_run() {
  local _name="$1" _phase="$2" _user="$3" _background="$4" _uflagn="$5" _eflagn="$6"
  shift 6
  [ "$1" = "--" ] && shift
  # Distinct internal names (_uf/_ef): see _acq_msb_exec_install.
  local _uf=() _ef=()
  eval "_uf=(\${${_uflagn}[@]+\"\${${_uflagn}[@]}\"})"
  eval "_ef=(\${${_eflagn}[@]+\"\${${_eflagn}[@]}\"})"

  if [ "$_phase" = "startup" ] && [ "$_background" = "true" ]; then
    acq_debug "msb cmd[startup:background] DETACH (user=${_user:-0}): $*"
    _acq_msb_cli exec "$_name" "${_uf[@]}" ${_ef[@]+"${_ef[@]}"} \
      -- sh -c 'nohup "$@" >/dev/null 2>&1 & exit 0' sh "$@" </dev/null || {
      acq_debug "msb cmd[startup:background] FAILED to launch: $*"
      echo "acq(msb): warning: background startup command failed to launch for '$_name'" >&2
      [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
    }
    acq_debug "msb cmd[startup:background] LAUNCHED: $*"
  else
    acq_debug "msb cmd[${_phase}] START (user=${_user:-0}): $*"
    _acq_msb_exec_foreground "$_name" "${_uf[@]}" ${_ef[@]+"${_ef[@]}"} -- "$@" || {
      acq_debug "msb cmd[${_phase}] FAILED: $*"
      echo "acq(msb): warning: ${_phase} command failed for '$_name'" >&2
      [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
    }
    acq_debug "msb cmd[${_phase}] DONE: $*"
  fi
}

# Args: NAME PHASE USER BACKGROUND OWNGUARD_ARRVAR [NAME=value ...] -- ARGV...
# OWNGUARD_ARRVAR is the NAME of an array holding this kit's own git-guard tokens
# (see _acq_msb_own_guard_tokens_into); it is passed by name, not by value, because
# a guard VALUE can contain spaces and must never be re-split.
_acq_msb_exec_command() {
  local name="$1" phase="$2" user="$3" background="$4" ownguards="$5"
  shift 5

  # Split leading NAME=value env tokens (up to the `--` sentinel) from argv.
  local _kit_env=() _argv=()
  _acq_msb_split_env_argv _kit_env _argv "$@"

  [ "${#_argv[@]}" -gt 0 ] || return 0

  local uflag=() eflag=()
  _acq_msb_exec_flags_into uflag eflag "$user" _kit_env "$ownguards"

  if [ "$phase" = "install" ]; then
    _acq_msb_exec_install "$name" "$user" uflag eflag -- "${_argv[@]}"
  else
    _acq_msb_exec_run "$name" "$phase" "$user" "$background" uflag eflag -- "${_argv[@]}"
  fi
}

# ---------------------------------------------------------------------------
# Create-time startup-script staging (ADR-0017)
# ---------------------------------------------------------------------------
# These helpers GENERATE a single host-side `/bin/sh` script that reproduces the
# semantics the exec path applies to STARTUP-phase kit commands, and stage it as
# a `--script-path acq-startup:<hostpath>` create flag. See the DESIGN NOTE above
# for the boundary: only the `startup` phase is staged here; install and mid-life
# apply stay exec-based. A bare `--script-path` registration is runtime-neutral
# (staged on the guest PATH, not auto-run at boot); the acq `start`/`restart`
# verb re-runs startup via the exec heal.
#
# TRANSLATION from the exec path to an IN-GUEST script:
#   - The exec path picks run-as-user via `msb exec -u agent`/`-u <user>`. Inside
#     the guest the script cannot use `msb exec`, so it runs each command through
#     `su`/`runuser` (whichever exists) for the agent/uid-1000 case, and directly
#     for root. HOME=/home/agent is set for the agent case exactly as the exec
#     path sets `-e HOME=/home/agent`.
#   - The kit environment[] vars and the non-interactive git guards
#     (GIT_TERMINAL_PROMPT=0, GIT_ASKPASS/SSH_ASKPASS=/bin/false unless the kit
#     set GIT_TERMINAL_PROMPT) are emitted as an `env NAME=value …` prefix on the
#     command — the in-guest equivalent of the exec path's `-e` flags. The prefix
#     uses the portable, busybox-safe `env NAME=value … sh -c 'exec "$@"' sh ARGV`
#     form: NO `--` terminator (unsupported by busybox/alpine `env`); see
#     _acq_msb_startup_emit_command for the full rationale.
#   - A `background:true` startup command is detached with the SAME nohup wrapper
#     the exec path uses (`nohup … >/dev/null 2>&1 & exit-through`), so a
#     never-exiting supervisor does not block the script.
#
# SI-10 / ESCAPING: kit-provided argv tokens and env values are NEVER interpolated
# as shell fragments. Each argv token and each env value is single-quote-escaped
# by _acq_msb_sq (embedded single quotes become '\'' ) before it is written to
# the file, so kit bytes are emitted as inert quoted DATA, not executable syntax.
# The body is a FILE read verbatim by `--script-path`; acq never assembles a
# shell string from kit content and hands it to msb.

# _acq_msb_sq STRING — echo STRING single-quote-escaped for safe emission into a
# generated /bin/sh script line. Embedded single quotes become the classic
# '\'' close/escape/reopen sequence.
_acq_msb_sq() {
  local _s="$1" _q="'\\''"
  # Replace every ' with '\'' then wrap the whole thing in single quotes.
  printf "'%s'" "${_s//\'/$_q}"
}

# _acq_msb_startup_env_prefix_into PREFIX_ARRVAR USER KITENV_ARRVAR
# OWNGUARD_ARRVAR — build the in-guest `env NAME=value …` prefix tokens for one
# startup command: HOME for the agent user plus the same env set
# _acq_msb_exec_flags_into threads, as `env` argv rather than `msb exec -e`.
# Tokens are RAW here (NAME=value); the caller single-quote-escapes each before
# writing it to the script.
_acq_msb_startup_env_prefix_into() {
  local _prefixn="$1" _user="$2" _envarrn="$3" _ownguards="${4:-_acq_msb_no_guards}"
  eval "$_prefixn=()"

  case "$_user" in
    1000|agent) eval "$_prefixn+=(\"HOME=/home/agent\")" ;;
  esac

  local _envtok=() _ev
  _acq_msb_env_tokens_with_guards_into _envtok "$_envarrn" "$_ownguards"
  for _ev in ${_envtok[@]+"${_envtok[@]}"}; do
    eval "$_prefixn+=(\"\$_ev\")"
  done
}

# _acq_msb_startup_emit_command USER BACKGROUND PREFIX_ARRVAR ARGV_ARRVAR — echo
# one /bin/sh line that runs one startup command in the guest with the correct
# run-as-user, env prefix, and (if background) nohup detach. Every kit-derived
# token is single-quote-escaped (SI-10); the run-as-user/su/nohup scaffolding is
# adapter-owned fixed text.
_acq_msb_startup_emit_command() {
  local _user="$1" _background="$2" _prefixn="$3" _argvn="$4"

  # PORTABLE ENV PREFIX (busybox/alpine-safe). The exec path threads env via
  # `msb exec -e NAME=value`; the in-guest equivalent is the shell/POSIX `env`
  # utility. We MUST NOT use the `env NAME=value -- argv` form: the `--`
  # end-of-options terminator is a GNU coreutils >= 8.30 extension and is NOT
  # accepted by busybox `env` (alpine) or older coreutils — there
  # `env FOO=bar -- echo hi` fails with `env: '--': No such file or directory`.
  # Since the git non-interactive guards are injected into nearly every command
  # and the adapter supports plain-OCI base images (alpine/node), the emitted
  # body must be portable.
  #
  # Portable construct: `env NAME=value … sh -c 'exec "$@"' sh ARGV…`. Per POSIX,
  # `env` consumes only the leading NAME=value operands and treats the first
  # non-assignment operand (`sh`) as the utility to run; no `--` is needed and
  # none is emitted. Passing the kit argv as positional parameters to
  # `sh -c 'exec "$@"' sh …` (rather than as bare `env` operands) means an env
  # value or an argv token that *looks* like an option is never re-interpreted
  # as one — `exec "$@"` runs argv[0] as the program with the rest as its args,
  # verbatim. Every env token and argv token is single-quote-escaped by
  # _acq_msb_sq (SI-10), so kit bytes stay inert quoted DATA.
  local _payload="" _tok
  eval "set -- \${${_prefixn}[@]+\"\${${_prefixn}[@]}\"}"
  if [ "$#" -gt 0 ]; then
    _payload="env"
    for _tok in "$@"; do
      _payload="$_payload $(_acq_msb_sq "$_tok")"
    done
  fi
  # Argv follows via `sh -c 'exec "$@"' sh ARGV…`: this is the utility `env` runs
  # (or, when there is no env prefix, the command itself). The literal
  # `sh -c 'exec "$@"' sh` is adapter-owned fixed text; only the argv tokens are
  # kit-derived and escaped. `sh` (argv0 for the -c shell, then $0 placeholder)
  # is never a flag, so `env` always has a valid non-assignment utility operand.
  eval "set -- \${${_argvn}[@]+\"\${${_argvn}[@]}\"}"
  [ "$#" -gt 0 ] || return 0
  _payload="$_payload sh -c 'exec \"\$@\"' sh"
  for _tok in "$@"; do
    _payload="$_payload $(_acq_msb_sq "$_tok")"
  done

  # background:true -> detach under nohup so a supervisor loop doesn't block.
  if [ "$_background" = "true" ]; then
    _payload="nohup sh -c $(_acq_msb_sq "$_payload") >/dev/null 2>&1 & :"
  fi

  # Run-as-user: root runs directly; the agent/uid-1000 contract runs via
  # su/runuser (whichever the guest has) as the `agent` user. The inner command
  # is passed to `sh -c` so the env prefix / nohup form is honored.
  case "$_user" in
    ""|0|root)
      printf '%s\n' "$_payload"
      ;;
    1000|agent)
      # Prefer runuser (util-linux) if present, else su. Both invoke the agent
      # user's login-ish shell with our command. The command string is single-
      # quote-escaped so kit content stays inert.
      printf 'if command -v runuser >/dev/null 2>&1; then runuser -u agent -- sh -c %s; else su agent -c %s; fi\n' \
        "$(_acq_msb_sq "$_payload")" "$(_acq_msb_sq "$_payload")"
      ;;
    *)
      # A named non-root user: run via su as that user (name already validated by
      # kit_spec_commands to ^[A-Za-z0-9_-]+$, but escape defensively anyway).
      printf 'su %s -c %s\n' "$(_acq_msb_sq "$_user")" "$(_acq_msb_sq "$_payload")"
      ;;
  esac
}

# _acq_msb_collect_kit_env_into ARRVAR SPEC — read SPEC's environment[] entries
# (via kit_spec_env, same validation as the exec path) and append each as a
# NAME=value element to the array named ARRVAR.
_acq_msb_collect_kit_env_into() {
  local _arrn="$1" _spec="$2" eline ekey eval_v _env_records
  _env_records=$(kit_spec_env "$_spec") || {
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
  }
  while IFS= read -r eline; do
    [ -n "$eline" ] || continue
    ekey=$(printf '%s' "$eline" | cut -f1)
    eval_v=$(printf '%s' "$eline" | cut -f2-)
    [ -n "$ekey" ] || continue
    eval "$_arrn+=(\"\${ekey}=\${eval_v}\")"
  done <<EOF
$_env_records
EOF
}

# _acq_msb_dedupe_env_into ARRVAR TOKEN... — store the NAME=value TOKENs in the
# array named ARRVAR with duplicates collapsed: LAST value for a name wins, FIRST
# appearance fixes the order — the same rule the session replay applies to the
# marker, so a command's env and a session's env agree on which kit's value
# survives. Malformed tokens are dropped; each token stays one array element, so a
# value with spaces or metacharacters is never re-split (SI-10).
_acq_msb_dedupe_env_into() {
  local _arrn="$1"
  shift
  eval "$_arrn=()"
  local _line
  while IFS= read -r _line; do
    [ -n "$_line" ] || continue
    eval "$_arrn+=(\"\$_line\")"
  done <<EOF
$([ "$#" -eq 0 ] || printf '%s\n' "$@" | awk '
  {
    i = index($0, "=")
    if (i < 2) next
    k = substr($0, 1, i - 1)
    # Same NAME charset kit_spec_env enforces, re-checked here so this helper is
    # safe regardless of where its input came from (defense in depth).
    if (k !~ /^[A-Za-z_][A-Za-z0-9_]*$/) next
    v[k] = substr($0, i + 1)
    if (!(k in seen)) { seen[k] = 1; order[++n] = k }
  }
  END { for (j = 1; j <= n; j++) printf "%s=%s\n", order[j], v[order[j]] }
')
EOF
}

# _acq_msb_merge_kit_env_into ARRVAR SPEC... — collect the environment[] entries of
# EVERY given kit spec into the array named ARRVAR as merged NAME=value tokens
# (last kit wins for a duplicate name, in spec order). Kit env is guest-wide
# configuration, so a kit's lifecycle commands — especially a `background: true`
# daemon that launches agents — must see the other kits' vars too, not only their
# own (ADR-0033).
#
# WHY A PRE-PASS, not a per-kit marker read: full-set callers (provision, heal)
# MUST call this over the whole kit set BEFORE applying the first kit. Each kit's
# entries are appended to the marker inside the apply loop, so reading the marker
# per kit would make a daemon kit's env depend on whether the env-declaring kit
# happened to be applied first — correct in one kit order, silently wrong in the
# other. Computing the merge up front removes the ordering dependence entirely.
_acq_msb_merge_kit_env_into() {
  local _arrn="$1"
  shift
  # Distinct internal names (_mkall/_mkspec) so they cannot collide with a caller
  # array passed BY NAME (the eval-by-name hazard _acq_msb_exec_install documents).
  local _mkall=() _mkspec
  for _mkspec in "$@"; do
    if [ ! -f "$_mkspec" ]; then
      [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
      continue
    fi
    # A backend-shortcut kit skips the generic apply, so its env is never
    # persisted for sessions; merging it here would make commands and sessions
    # disagree on the guest env.
    kit_spec_has_shortcut "$_mkspec" msb && continue
    _acq_msb_collect_kit_env_into _mkall "$_mkspec" || return 1
  done
  _acq_msb_dedupe_env_into "$_arrn" ${_mkall[@]+"${_mkall[@]}"}
}

# _acq_msb_startup_body_into BODYVAR SPEC — parse SPEC's __CMD__/base64-argv
# command stream (the same stream _acq_msb_run_commands consumes) and append one
# guest command line per STARTUP-phase record to the variable named BODYVAR.
# Returns 0 iff at least one startup command line was emitted. Non-startup phases
# are ignored here (install/initFiles stay on the exec path — ADR-0017).
_acq_msb_startup_body_into() {
  local _bodyn="$1" _spec="$2" _mergedn="${3:-}"

  # Same env contract as the exec path: the merged kit env when the caller has the
  # full kit set, else this spec's own; guards always from this spec's own tokens.
  local _kit_env=() _own_env=() _own_guard_tok=()
  _acq_msb_collect_kit_env_into _own_env "$_spec"
  if [ -n "$_mergedn" ]; then
    eval "_kit_env=(\${${_mergedn}[@]+\"\${${_mergedn}[@]}\"})"
  else
    _kit_env=(${_own_env[@]+"${_own_env[@]}"})
  fi
  _acq_msb_own_guard_tokens_into _own_guard_tok _own_env

  # The create-time script is assembled before the normal apply path stages the
  # files, so derive the same readonly path rewrite locally.
  local _ro_from=() _ro_to=() _frec _fpath _fsource _freadonly _fslug _fcrc _ro_ok=0
  _acq_msb_ro_mount_version_ok && _acq_msb_ro_mount_platform_ok && _ro_ok=1
  while IFS= read -r _frec; do
    [ -n "$_frec" ] || continue
    # Version below the floor (or an unreviewed platform): leave argv at the declared
    # guest path. The sandbox does not exist yet, so the per-sandbox msb record cannot
    # be read here; the apply step re-checks it and refuses the readonly file when it
    # does not show a read-only mount, so nothing is staged on, or run from, the mount.
    # The registered startup script is inert at boot and is only run through acq's
    # apply/heal path, which performs that check first.
    [ "$_ro_ok" -eq 1 ] || continue
    _freadonly=$(printf '%s' "$_frec" | cut -f5)
    [ "$_freadonly" = "true" ] || continue
    _fpath=$(printf '%s' "$_frec" | cut -f1)
    _fsource=$(printf '%s' "$_frec" | cut -f4)
    [ -n "$_fpath" ] && [ -n "$_fsource" ] || continue
    _fslug=$(printf '%s' "${_fpath#/}" | tr -c 'A-Za-z0-9' '-' | tr -s '-')
    _fslug="${_fslug%-}"
    _fcrc=$(printf '%s' "$_fpath" | cksum 2>/dev/null | cut -d' ' -f1 2>/dev/null || echo 0)
    _ro_from+=("$_fpath")
    _ro_to+=("${ACQ_HOST_CONFIG_GUEST_DIR}/kit-files/${_fslug}.${_fcrc}")
  done <<EOF
$(kit_spec_files "$_spec")
EOF

  # Buffer the command stream first (kit_spec_commands runs its own subshell).
  local _lines=() line
  while IFS= read -r line; do
    _lines+=("$line")
  done <<EOF
$(kit_spec_commands "$_spec")
EOF

  local _emitted=0
  local phase="" user="" argv=() reading=0 _i background="false"
  for _i in ${_lines[@]+"${!_lines[@]}"}; do
    line="${_lines[$_i]}"
    case "$line" in
      "__CMD__"*)
        phase=$(printf '%s' "$line" | cut -f2)
        user=$(printf '%s' "$line" | cut -f3)
        background=$(printf '%s' "$line" | cut -f4)
        [ -n "$background" ] || background="false"
        argv=()
        reading=1
        ;;
      "__END__")
        reading=0
        if [ "$phase" = "startup" ] && [ "${#argv[@]}" -gt 0 ]; then
          if [ "${#_ro_from[@]}" -gt 0 ]; then
            local _ai _aj _atok
            for _ai in "${!argv[@]}"; do
              _atok="${argv[$_ai]}"
              for _aj in "${!_ro_from[@]}"; do
                if [ "$_atok" = "${_ro_from[$_aj]}" ]; then
                  argv[$_ai]="${_ro_to[$_aj]}"
                  break
                fi
              done
            done
          fi
          local _prefix=() _cmdline
          _acq_msb_startup_env_prefix_into _prefix "$user" _kit_env _own_guard_tok
          _cmdline=$(_acq_msb_startup_emit_command "$user" "$background" _prefix argv)
          if [ -n "$_cmdline" ]; then
            # Append "<cmdline>\n" by name; $'\n' is a literal newline (ANSI-C).
            eval "$_bodyn=\${$_bodyn}\$_cmdline\$'\\n'"
            _emitted=1
          fi
        fi
        ;;
      *)
        if [ "$reading" -eq 1 ]; then
          argv+=("$(printf '%s' "$line" | base64 -d)")
        fi
        ;;
    esac
  done

  [ "$_emitted" -eq 1 ]
}

# _acq_msb_generate_startup_script SPEC OUTFILE [MERGEDENV_ARRVAR] — write the
# guest startup script for one kit spec's STARTUP-phase commands into OUTFILE.
# MERGEDENV_ARRVAR, when given, is the merged whole-kit-set env the body should
# carry (ADR-0033). Returns 0 and writes a non-empty script iff the kit HAS at
# least one startup command; returns 1 (and writes nothing) when there are none,
# so the caller registers no empty script.
_acq_msb_generate_startup_script() {
  local _spec="$1" _out="$2" _mergedn="${3:-}" _body=""

  _acq_msb_startup_body_into _body "$_spec" "$_mergedn" || return 1

  # Emit the file: a self-contained /bin/sh with its own shebang (so --script-path
  # reads a complete verbatim body; no --shell shebang derivation dependency).
  {
    printf '#!/bin/sh\n'
    printf '# acq-generated msb startup script (ADR-0017). Reproduces kit startup\n'
    printf '# commands so microsandbox can replay them on a native restart.\n'
    printf '# Generated verbatim into a host file and registered via --script-path;\n'
    printf '# kit argv/env tokens are single-quote-escaped (SI-10), never interpolated.\n'
    printf '%s' "$_body"
  } > "$_out"
  return 0
}

# _acq_msb_stage_startup_script SPEC ARRVAR [MERGEDENV_ARRVAR] — generate the
# startup script for one
# kit SPEC and, if non-empty, append a `--script-path acq-startup:<hostfile>`
# entry into the create-flags array named ARRVAR. The host file is created under
# ACQ_MSB_STARTUP_STAGE_DIR (a private 0700 dir under the acq state tree, so kit
# content is never world-readable) and recorded in _ACQ_MSB_STARTUP_STAGE_FILES
# for cleanup by the caller after create. A kit with no startup commands stages
# nothing (no empty script is registered).
#
# NOTE (single-stake): only the FIRST kit that contributes startup commands stakes
# the fixed `acq-startup` script name; if multiple kits carried startup commands
# they would need a merged/uniquely-named script — but the pinned built-in kits
# put startup commands in a single kit, and multi-kit merging is deferred. Guarded
# here so a second contributing kit does not silently overwrite the first's
# registration; the exec-based apply path still runs EVERY kit's startup after
# create, so nothing is dropped at runtime.
#
# VERIFIED NEUTRALITY ASSUMPTION (ADR-0017): registering a script via
# `--script-path acq-startup:<file>` only STAGES the body on the guest PATH (as
# /.msb/scripts/acq-startup) — it does NOT enroll the script in microsandbox's
# persisted startup, so microsandbox does NOT auto-run it at guest boot. This was
# confirmed against microsandbox source: `crates/cli/lib/commands/start.rs` and
# `restart.rs` re-run a persisted startup command derived from
# runtime.entrypoint/runtime.cmd on `Sandbox::start_detached()`, NOT from
# runtime.scripts. So a bare `--script-path` registration is present but inert at
# boot. Restart durability is therefore provided by the acq `start`/`restart`
# verb + start-if-stopped-on-`acq run`, which re-runs the startup phase via the
# exec heal (the deterministic mechanism). A native `msb start` OUTSIDE acq
# cannot re-run startup on its own — and, more fundamentally, cannot even boot a
# secret-bound sandbox, because `msb start` requires the `--secret` host env vars
# that only acq injects (see acq_backend_start). Native-restart-outside-acq is
# therefore out of scope by construction; go through `acq start`/`acq restart`.
#
# This inertness is load-bearing and unverifiable from this repo, so it MUST be
# re-verified on each msb version bump — if a future msb auto-runs a registered
# `--script-path` at boot, kit startup would double-run (boot replay + acq heal).
# See docs/KNOWN_FAILURE_MODES.md ("msb May Auto-Run a --script-path-Registered
# Script at Boot") for the re-verification procedure and remediation.
ACQ_MSB_STARTUP_SCRIPT_NAME="acq-startup"
_acq_msb_stage_startup_script() {
  local _spec="$1" _arrn="$2" _mergedn="${3:-}"

  # One staged script per sandbox provision. If we already staged one, skip
  # (increment-1 scope; see NOTE above).
  if [ -n "${_ACQ_MSB_STARTUP_STAGED:-}" ]; then
    return 0
  fi

  # Private staging dir (0700) under the acq state tree — not a world-readable
  # /tmp. Mirrors how ssh keys/state are kept under ACQ_STATE_DIR.
  local _dir="${ACQ_MSB_STARTUP_STAGE_DIR:-${ACQ_STATE_DIR:+$ACQ_STATE_DIR/msb-startup}}"
  acq_require_base "startup staging dir" "$_dir" || return 0   # best-effort, like the mktemp failure below
  mkdir -p "$_dir" 2>/dev/null || true
  chmod 700 "$_dir" 2>/dev/null || true

  local _file
  _file=$(mktemp "${_dir}/acq-startup.XXXXXX" 2>/dev/null) || {
    # Staging is best-effort (the script is inert until a later increment
    # invokes it), but a silent no-op would be undiagnosable — warn so the
    # cause is visible rather than a mysteriously missing --script-path.
    echo "acq(msb): warning: could not create startup-script staging file in ${_dir}; skipping --script-path." >&2
    return 0
  }
  chmod 600 "$_file" 2>/dev/null || true

  if _acq_msb_generate_startup_script "$_spec" "$_file" "$_mergedn"; then
    # --script-path names a HOST file native msb reads, so pass the host form
    # (the shell keeps the POSIX _file for cleanup). See ADR-0029.
    local _hostfile="$_file"
    if command -v host_path >/dev/null 2>&1; then
      _hostfile=$(host_path "$_file")
    fi
    eval "$_arrn+=(--script-path \"${ACQ_MSB_STARTUP_SCRIPT_NAME}:\$_hostfile\")"
    _ACQ_MSB_STARTUP_STAGE_FILES+=("$_file")
    _ACQ_MSB_STARTUP_STAGED=1
    acq_debug "msb startup-script staged: --script-path ${ACQ_MSB_STARTUP_SCRIPT_NAME}:${_hostfile}"
  else
    # No startup commands in this kit — remove the empty temp file.
     rm -f "$_file" 2>/dev/null || true
   fi
 }

# ---------------------------------------------------------------------------
# _acq_msb_upstream_ca_flags_into ARRVAR — TLS-intercept upstream CA trust
# ---------------------------------------------------------------------------
# Emit `--tls-upstream-ca-cert <PEM>` create flags (one per resolved PEM) into
# the named array so msb's host-side interception proxy trusts a corporate MITM
# proxy's root on its UPSTREAM leg. See the ACQ_MSB_UPSTREAM_CA_* block near the
# top of this file for the full rationale.
#
# Scope: this helps ONLY the genuinely-terminated-endpoint case (a corporate
# proxy terminates the domain and presents its own leaf). It is defense-in-depth;
# it does not help a broad-egress failure (stale msb state) or USAi split-horizon
# DNS. See docs/KNOWN_FAILURE_MODES.md §30.
#
# Precedence:
#   0. ACQ_MSB_NO_UPSTREAM_CA — suppress entirely (reproduction/testing toggle).
#   1. ACQ_MSB_UPSTREAM_CA_CERT — explicit path(s), colon- or space-separated;
#      each existing, non-empty, readable file is passed through verbatim.
#   2. Auto-detect (macOS only, on unless ACQ_MSB_UPSTREAM_CA_AUTODETECT=0): export
#      the host search-list root CAs to a single PEM and pass THAT one file.
#
# Non-fatal throughout: any failure warns and emits nothing (the sandbox still
# creates; msb falls back to its own native-cert loading, i.e. today's behavior).
_acq_msb_upstream_ca_flags_into() {
  local _arr="$1"
  eval "$_arr=()"

  # (0) Reproduction/testing override: behave as if no upstream CA is available.
  if [ -n "${ACQ_MSB_NO_UPSTREAM_CA:-}" ]; then
    acq_debug "msb upstream-CA: suppressed via ACQ_MSB_NO_UPSTREAM_CA (reproduction mode)"
    return 0
  fi

  # (1) Explicit path(s) win. Split on ':' and whitespace; keep only readable,
  # non-empty files. A configured-but-missing path is a warning, not silent.
  if [ -n "${ACQ_MSB_UPSTREAM_CA_CERT:-}" ]; then
    local _p _added=0 _oldifs="$IFS" _nl
    # Split on ':' plus every whitespace char (space, tab, newline). Build the
    # separator set with printf into a variable so no literal trailing space/tab
    # sits on a source line (the trailing-whitespace pre-commit hook would strip
    # it and silently break the split). $(...) drops trailing newlines, so append
    # the newline separately via a dedicated _nl.
    _nl=$(printf '\n_')   # capture a real newline (the trailing _ survives $(...) )
    _nl=${_nl%_}          # ... then strip the guard char, leaving just "\n"
    IFS=":$(printf ' \t')${_nl}"
    # shellcheck disable=SC2086  # deliberate split of the path list on IFS
    set -- $ACQ_MSB_UPSTREAM_CA_CERT
    IFS="$_oldifs"
    for _p in "$@"; do
      [ -n "$_p" ] || continue
      # A relative entry (including the "C" of a split C:/x.pem) would name a
      # file under the current directory, normally the agent-writable
      # workspace, so it is never trusted (see userdirs.sh).
      if ! acq_path_is_absolute "$_p"; then
        echo "acq(msb): warning: ACQ_MSB_UPSTREAM_CA_CERT path is not absolute, skipping: ${_p}" >&2
        continue
      fi
      if [ -r "$_p" ] && [ -s "$_p" ]; then
        # --tls-upstream-ca-cert names a HOST PEM native msb reads: host form.
        local _phost="$_p"
        if command -v host_path >/dev/null 2>&1; then
          _phost=$(host_path "$_p")
        fi
        eval "$_arr+=(--tls-upstream-ca-cert \"\$_phost\")"
        _added=$((_added + 1))
        acq_debug "msb upstream-CA: trusting explicit PEM ${_p}"
      else
        echo "acq(msb): warning: ACQ_MSB_UPSTREAM_CA_CERT path not readable, skipping: ${_p}" >&2
      fi
    done
    [ "$_added" -gt 0 ] && return 0
    # Fall through to auto-detect if every explicit path was unusable.
  fi

  # (2) Auto-detect the host trust store (macOS only). Exports every root CA on
  # the default keychain search list to one PEM and trusts that on the upstream
  # leg — capturing the corporate root exactly as the host trusts it, whether or
  # not msb's own native-cert loader would have surfaced it. This covers the
  # genuine-interception case only (see docs/KNOWN_FAILURE_MODES.md §30), not a
  # broad-egress or split-horizon-DNS failure. Unprivileged (roots are readable
  # without sudo, which would otherwise trigger a PIV-PIN loop on managed Macs).
  [ -n "${ACQ_MSB_UPSTREAM_CA_AUTODETECT:-}" ] || return 0
  [ "$(uname -s 2>/dev/null)" = "Darwin" ] || return 0
  command -v security >/dev/null 2>&1 || return 0

  local _out="$ACQ_MSB_UPSTREAM_CA_FILE" _dir
  # No resolvable state dir: skip (dirname of "" is ".", the current dir).
  acq_require_base "upstream-CA bundle" "$_out" 2>/dev/null || return 0
  _dir=$(dirname -- "$_out")
  if ! mkdir -p "$_dir" 2>/dev/null; then
    echo "acq(msb): warning: cannot create upstream-CA dir ${_dir}; skipping auto-detect" >&2
    return 0
  fi

  # `security find-certificate -a -p` emits every search-list cert as PEM. Write
  # to a temp file first, then atomically move into place, and only keep it if it
  # actually contains a certificate (an empty/garbled dump must not be trusted).
  local _tmp
  _tmp=$(mktemp "${_out}.XXXXXX" 2>/dev/null) || {
    echo "acq(msb): warning: cannot create temp file for upstream-CA bundle; skipping auto-detect" >&2
    return 0
  }
  if security find-certificate -a -p >"$_tmp" 2>/dev/null && grep -q 'BEGIN CERTIFICATE' "$_tmp"; then
    chmod 0644 "$_tmp" 2>/dev/null || true
    mv -f "$_tmp" "$_out" 2>/dev/null || { rm -f "$_tmp" 2>/dev/null; return 0; }
    # --tls-upstream-ca-cert names a HOST PEM native msb reads: host form.
    local _outhost="$_out"
    if command -v host_path >/dev/null 2>&1; then
      _outhost=$(host_path "$_out")
    fi
    eval "$_arr+=(--tls-upstream-ca-cert \"\$_outhost\")"
    acq_debug "msb upstream-CA: exported host search-list roots to ${_out} and trusting them upstream"
  else
    rm -f "$_tmp" 2>/dev/null
    echo "acq(msb): note: could not export host CAs for the TLS-intercept upstream verifier;" >&2
    echo "acq(msb):   msb will fall back to its own native-cert loading. If egress fails with" >&2
    echo "acq(msb):   a TLS 'unexpected eof' behind a corporate proxy that terminates the" >&2
    echo "acq(msb):   endpoint, set ACQ_MSB_UPSTREAM_CA_CERT to your proxy's root CA PEM." >&2
    echo "acq(msb):   See docs/KNOWN_FAILURE_MODES.md §30." >&2
  fi
  return 0
}

# ---------------------------------------------------------------------------
# Neutral --clone emulation (ADR-0027) — disposable primary on msb
# ---------------------------------------------------------------------------
# sbx's --clone runs the agent on an isolated in-container clone; msb workspaces
# are direct host mounts. Emulate the semantics with a managed host-side scratch
# clone: `git clone --no-hardlinks` the primary into
# ACQ_MSB_CLONES_DIR/<sandbox>/<basename>, mount THAT rw at the ORIGINAL
# workspace path in the guest (verified msb 0.6.15 mounts --volume src:dst with
# src != dst), and register a `sandbox-<name>` remote in the host checkout so
# recovery is sbx-parity: `git fetch sandbox-<name>`. --no-hardlinks is
# load-bearing — a same-filesystem clone hardlinks object files by default, so a
# guest with rw access to the scratch .git could modify inodes shared with the
# real repo's object store. Deliberate divergences from sbx (both git-native and
# documented in the ADR): gitignored/untracked files and uncommitted changes to
# tracked files do NOT enter the clone — commit first, or `acq cp` them in.

# _acq_msb_git_ws DIR ARGS... — run host-side git against the user's workspace
# repository with its config-driven programs disabled. The workspace is mounted
# read-write into sandboxes in normal mode, so its repository config, attributes
# and hooks are treated as untrusted here: no hooks, no fsmonitor, no filter
# drivers, no transports (so no lazy fetch from a promisor remote), no
# submodule recursion, no pager. Callers that need the local file transport
# (the scratch clone) re-allow only that one after the wrapper's defaults.
# Hooks are disabled by pointing core.hooksPath at a directory under acq's own
# state dir that nothing ever creates, rather than /dev/null, which a native
# Windows git (Git Bash) does not resolve to a POSIX null device. The path
# must be absolute: a relative hooksPath resolves against the workspace
# itself, which the guest can write.
# Each call runs in a subshell that first clears the inherited git environment
# (_kit_git_isolate): an inherited GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE or
# similar would point the call at another repository (the clone would copy
# it, `remote add` would write to it), and the user's command-scope config
# (GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT/KEY_n/VALUE_n) is dropped with it,
# so only the wrapper's own settings are on the command scope. That scope
# is read after every config file, so a user value there would otherwise
# override the repository config acq reads to decide what to blank, and
# GIT_CONFIG_PARAMETERS is read after GIT_CONFIG_COUNT, so it would override
# the filter blanking too. GIT_CONFIG_GLOBAL/GIT_CONFIG_SYSTEM stay (the
# user's own files). The one reader of the command scope uses
# _acq_msb_git_ws_cmdscope instead. GIT_ALLOW_PROTOCOL is cleared as well:
# git reads it before protocol.allow, so an exported value would override
# protocol.allow=never.
_acq_msb_git_ws() {
  _acq_msb_git_ws_run isolate "$@"
}

# _acq_msb_git_ws_cmdscope DIR ARGS... — _acq_msb_git_ws for a `git config`
# read that wants the user's command-scope config (the identity read): the
# variables that locate a repository are still cleared, but
# GIT_CONFIG_PARAMETERS and GIT_CONFIG_COUNT/KEY_n/VALUE_n are kept. The filter
# blanking entries are left off, since they would renumber the user's entries
# and a config read starts no filter. Use it for nothing that can run a program.
_acq_msb_git_ws_cmdscope() {
  _acq_msb_git_ws_run keep "$@"
}

# _acq_msb_git_ws_run MODE DIR ARGS... — the body of both wrappers. MODE is
# isolate (clear the whole inherited git environment) or keep (keep the
# command scope).
_acq_msb_git_ws_run() {
  local mode="$1" dir="$2" wsenv=()
  shift 2
  _acq_msb_git_ws_prep "$dir" || return 1
  [ "$mode" = keep ] || wsenv=(${_ACQ_MSB_WS_ENV[@]+"${_ACQ_MSB_WS_ENV[@]}"})
  (
    if [ "$mode" = keep ]; then _kit_git_isolate_repo; else _kit_git_isolate; fi
    # An inherited GIT_ALLOW_PROTOCOL takes precedence over protocol.allow, so
    # it would re-enable the transports the wrapper turns off.
    unset GIT_ALLOW_PROTOCOL
    GIT_NO_LAZY_FETCH=1 GIT_OPTIONAL_LOCKS=0 GIT_TERMINAL_PROMPT=0 \
      env ${wsenv[@]+"${wsenv[@]}"} git --no-pager \
        -c core.fsmonitor=false \
        -c "core.hooksPath=${_ACQ_MSB_WS_HOOKS}" \
        -c core.untrackedCache=false \
        -c protocol.allow=never \
        -c submodule.recurse=false \
        ${_ACQ_MSB_WS_CFG[@]+"${_ACQ_MSB_WS_CFG[@]}"} \
        -C "$dir" "$@"
  )
}

# _acq_msb_git_scratch SCRATCH ARGS... — run git against the scratch clone acq
# has just created (and not yet exposed to the guest) with the inherited git
# environment cleared, as _acq_msb_git_ws does: an inherited GIT_DIR would
# send its config writes to another repository, and GIT_CONFIG to another
# file. Refuses (return 1) when _kit_git_isolate is not loaded.
_acq_msb_git_scratch() {
  local scratch="$1"
  shift
  declare -F _kit_git_isolate >/dev/null 2>&1 || return 1
  (
    _kit_git_isolate
    git --no-pager -C "$scratch" "$@"
  )
}

# _acq_msb_git_ws_prep DIR — compute the wrapper's per-call settings for DIR:
# _ACQ_MSB_WS_HOOKS (the never-created hooks path) and the filter settings
# (_acq_msb_git_ws_filter_cfg). Returns 1, saying why, when either cannot be
# made safe; clone setup calls it once up front, where that message is shown.
# Hooks stay off only while the hooks path does not exist, so an existing file,
# directory or symlink there fails closed rather than becoming a hooks dir.
_acq_msb_git_ws_prep() {
  if ! declare -F _kit_git_isolate >/dev/null 2>&1 ||
    ! declare -F _kit_git_isolate_repo >/dev/null 2>&1; then
    echo "acq(msb): error: --clone: kit-translate.sh is not loaded, so acq cannot clear the" >&2
    echo "acq(msb):   inherited git environment (GIT_DIR and the like); refusing to run git." >&2
    return 1
  fi
  _ACQ_MSB_WS_HOOKS="${ACQ_STATE_DIR}/.git-hooks-disabled"
  case "$_ACQ_MSB_WS_HOOKS" in
    /* | [A-Za-z]:[/\\]*) ;;
    *)
      echo "acq(msb): error: --clone: ACQ_STATE_DIR must be an absolute path: ${ACQ_STATE_DIR}" >&2
      return 1
      ;;
  esac
  if [ -e "$_ACQ_MSB_WS_HOOKS" ] || [ -L "$_ACQ_MSB_WS_HOOKS" ]; then
    echo "acq(msb): error: --clone: $_ACQ_MSB_WS_HOOKS exists. acq disables git hooks by" >&2
    echo "acq(msb):   pointing core.hooksPath at that path and needs it absent. Remove it, then re-run." >&2
    return 1
  fi
  _acq_msb_git_ws_filter_cfg "$1"
}

# _acq_msb_git_ws_filter_cfg DIR — build the settings that blank every filter
# driver DIR's config defines (reading config runs nothing), so the clone
# never starts a clean/smudge/process program it names. Sets the arrays
# _ACQ_MSB_WS_ENV (environment assignments) and _ACQ_MSB_WS_CFG (`-c` options).
# The settings travel as GIT_CONFIG_COUNT/GIT_CONFIG_KEY_<n>/GIT_CONFIG_VALUE_<n>
# (git 2.31+), numbered from 0 because the wrapper drops any the user exports:
# a `-c name=value` splits at the first '=', so it cannot name a driver whose
# name itself contains one. The config is read with the same environment the
# wrapper gives git (_kit_git_isolate), so the list matches what git sees.
# On an older git the `-c` form is the only one, and a driver name
# containing '=' is refused (return 1) because it cannot be blanked.
# A config read that fails (any status but 0, or 1 for "no filter keys") is
# refused too: without the list, a driver could be left live.
_acq_msb_git_ws_filter_cfg() {
  local dir="$1" key val n envok="" keys rc=0
  _ACQ_MSB_WS_ENV=()
  _ACQ_MSB_WS_CFG=()
  keys=$(
    _kit_git_isolate
    git --no-pager -C "$dir" config --name-only --get-regexp '^filter\.' 2>/dev/null
  ) || rc=$?
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then
    echo "acq(msb): error: --clone: could not read the git config for $dir (git exit $rc);" >&2
    echo "acq(msb):   refusing to run git there without knowing its filter drivers." >&2
    return 1
  fi
  n=0
  while IFS= read -r key; do
    case "$key" in
      filter.*.clean | filter.*.smudge | filter.*.process) val="" ;;
      filter.*.required) val=false ;;
      *) continue ;;
    esac
    [ -n "$envok" ] || { _acq_msb_git_version_ge 2 31 && envok=1 || envok=0; }
    if [ "$envok" = 1 ]; then
      _ACQ_MSB_WS_ENV+=("GIT_CONFIG_KEY_${n}=${key}" "GIT_CONFIG_VALUE_${n}=${val}")
      n=$((n + 1))
      continue
    fi
    case "$key" in
      *=*)
        echo "acq(msb): error: --clone: the repository config defines a filter driver whose" >&2
        echo "acq(msb):   name contains '=' ($key). This git cannot disable it; git 2.31 or" >&2
        echo "acq(msb):   later can. Upgrade git, or remove or rename that filter, then re-run." >&2
        return 1
        ;;
    esac
    _ACQ_MSB_WS_CFG+=(-c "${key}=${val}")
  done <<EOF
$keys
EOF
  [ "${#_ACQ_MSB_WS_ENV[@]}" -eq 0 ] || _ACQ_MSB_WS_ENV+=("GIT_CONFIG_COUNT=${n}")
  return 0
}

# _acq_msb_git_version_ge MAJOR MINOR — succeed when the host git is at least
# MAJOR.MINOR (2.31 reads GIT_CONFIG_COUNT; 2.26 has `config --show-scope`).
_acq_msb_git_version_ge() {
  local v maj min
  v=$(git --version 2>/dev/null) || return 1
  v=${v#git version }
  maj=${v%%.*}
  min=${v#*.}
  min=${min%%.*}
  case "$maj" in '' | *[!0-9]*) return 1 ;; esac
  case "$min" in '' | *[!0-9]*) return 1 ;; esac
  [ "$maj" -gt "$1" ] || { [ "$maj" -eq "$1" ] && [ "$min" -ge "$2" ]; }
}

# _acq_msb_clone_setup NAME WSPATH — create the scratch clone + fetch-back
# remote for NAME's primary workspace WSPATH. On success sets
# _ACQ_MSB_CLONE_DIR to the canonicalized scratch path (the mount source).
# Fails (return 1) without touching the backend when WSPATH is not a git
# repository root or a previous scratch is still present. The steps run in
# order and each refusal stops the create: name, wrapper settings, repository
# root, stale scratch, preflight, scratch clone, then the config and remote
# wiring.
_acq_msb_clone_setup() {
  local name="$1" ws="$2" ws_canon dir scratch
  _acq_msb_clone_check_name "$name" || return 1
  # Checked up front so its refusal is shown: the wrapper calls below hide
  # git's stderr, and each one would refuse the same way.
  _acq_msb_git_ws_prep "$ws" || return 1
  ws_canon=$(_acq_msb_clone_repo_root "$ws") || return 1
  acq_require_base "scratch clones dir" "$ACQ_MSB_CLONES_DIR" || return 1
  dir="${ACQ_MSB_CLONES_DIR}/${name}"
  scratch="${dir}/$(basename "$ws_canon")"
  _acq_msb_clone_check_stale "$name" "$dir" || return 1
  _acq_msb_clone_preflight "$ws_canon" || return 1
  _acq_msb_clone_make_scratch "$ws_canon" "$dir" "$scratch" || return 1
  _acq_msb_clone_wire "$name" "$ws_canon" "$dir" "$scratch" || return 1
  _ACQ_MSB_CLONE_DIR=$(canonicalize_path "$scratch")
  return 0
}

# _acq_msb_clone_check_name NAME — refuse a NAME that is not a single safe path
# component. NAME lands verbatim in host paths (mkdir/git clone, and rm -rf at
# cleanup) under the clones root, and in the sandbox-<name> remote — and an
# EXPLICIT --name bypasses slugify, reaching here before msb's own name
# validation ever runs. Failing closed means a traversal-shaped name can never
# build a path outside the clones root.
_acq_msb_clone_check_name() {
  case "$1" in
    ''|.|..|*[!A-Za-z0-9._-]*)
      echo "acq(msb): error: --clone: invalid sandbox name '$1' for the scratch clone" >&2
      echo "acq(msb):   (allowed: letters, digits, '.', '_', '-')." >&2
      return 1
      ;;
  esac
  return 0
}

# _acq_msb_clone_repo_root WSPATH — print WSPATH canonicalized, or refuse
# (return 1) when it is not a git repository or not the repository's root.
_acq_msb_clone_repo_root() {
  local ws="$1" top="" ws_canon top_canon
  if ! top=$(_acq_msb_git_ws "$ws" rev-parse --show-toplevel 2>/dev/null); then
    echo "acq(msb): error: --clone: workspace is not a git repository: $ws" >&2
    echo "acq(msb):   --clone runs the agent on a clone of the primary workspace's repo." >&2
    return 1
  fi
  ws_canon=$(canonicalize_path "$ws")
  top_canon=$(canonicalize_path "$top")
  if [ "$ws_canon" != "$top_canon" ]; then
    echo "acq(msb): error: --clone: workspace must be the repository root: $top_canon" >&2
    return 1
  fi
  printf '%s\n' "$ws_canon"
}

# _acq_msb_clone_check_stale NAME DIR — refuse when NAME's scratch dir DIR is
# still present, with advice that matches whether the sandbox still exists.
_acq_msb_clone_check_stale() {
  local name="$1" dir="$2"
  [ -e "$dir" ] || return 0
  echo "acq(msb): error: --clone: a scratch clone for '$name' already exists: $dir" >&2
  if acq_backend_exists "$name"; then
    # The scratch is the LIVE mount source of an existing sandbox — advising
    # manual deletion here would destroy its workspace and skip the rm-time
    # unfetched-commit warning.
    echo "acq(msb):   sandbox '$name' still exists and mounts it. Remove the sandbox with" >&2
    echo "acq(msb):   'acq rm $name' (it warns about unfetched work and cleans up), then re-run." >&2
  else
    echo "acq(msb):   it may hold unfetched work from an earlier sandbox. Recover it" >&2
    echo "acq(msb):   ('git fetch sandbox-${name}') and remove the directory, then re-run." >&2
  fi
  return 1
}

# _acq_msb_clone_preflight WS — the checks on the canonical workspace WS that
# run before anything is created: refuse an unusual layout, borrowed objects or
# a partial clone; note Git LFS and staged or untracked changes.
_acq_msb_clone_preflight() {
  local ws_canon="$1"
  _acq_msb_clone_check_layout "$ws_canon" || return 1
  # An alternates file makes the object store borrow from other repositories
  # on the host; a scratch clone must carry only this repository's objects.
  if [ -s "${ws_canon}/.git/objects/info/alternates" ]; then
    echo "acq(msb): error: --clone: $ws_canon borrows objects from other repositories" >&2
    echo "acq(msb):   (.git/objects/info/alternates). Run 'git repack -a -d' and remove that" >&2
    echo "acq(msb):   file, or use a regular clone, then re-run." >&2
    return 1
  fi
  _acq_msb_clone_check_partial "$ws_canon" || return 1
  _acq_msb_clone_note_lfs "$ws_canon"
  if _acq_msb_clone_has_left_out_changes "$ws_canon"; then
    echo "acq(msb): note: the workspace has staged or untracked changes that the clone leaves" >&2
    echo "acq(msb):   out; a git clone carries committed state only. Commit first ('git add'" >&2
    echo "acq(msb):   untracked files), or copy files in with 'acq cp'." >&2
  fi
  return 0
}

# _acq_msb_clone_has_left_out_changes WS — true when WS has staged changes
# (the index differs from HEAD) or untracked, not ignored files. Only plumbing
# that never reads a tracked file's content is used, so no filter driver can
# run: `git status` cleans a stat-dirty file through its filter, and the filter
# blanking (_acq_msb_git_ws_filter_cfg) is computed from a config read made
# before the call, which a sandbox sharing the checkout can change in between.
# So unstaged edits to tracked files are not reported (that would need the
# worktree content compared with the index).
_acq_msb_clone_has_left_out_changes() {
  local rc=0 base=HEAD
  _acq_msb_git_ws "$1" rev-parse --verify -q HEAD >/dev/null 2>&1 ||
    base=4b825dc642cb6eb9a060e54bf8d69288fbee4904
  _acq_msb_git_ws "$1" diff-index --cached --quiet "$base" -- >/dev/null 2>&1 || rc=$?
  [ "$rc" -ne 1 ] || return 0
  [ -n "$(_acq_msb_git_ws "$1" ls-files -z --others --exclude-standard 2>/dev/null | tr -d '\0')" ]
}

# _acq_msb_clone_make_scratch WS DIR SCRATCH — create the private scratch dir
# DIR, record WS as its origin, and clone WS into SCRATCH. On failure removes
# DIR and returns 1.
_acq_msb_clone_make_scratch() {
  local ws_canon="$1" dir="$2" scratch="$3"
  # Private (0700): the scratch .git/config carries the source origin URL,
  # which may embed a credential, at a path the user never sees. Check the
  # status explicitly: this runs inside an `if !` condition (the create calls
  # _acq_msb_clone_setup that way), which suppresses errexit for the whole
  # call chain, so a bare `&&` chain would let a failed chmod fall through and
  # clone that config in at the ambient umask.
  if ! (umask 077 && mkdir -p "$dir") || ! chmod 700 "$dir"; then
    echo "acq(msb): error: --clone: could not create a private scratch dir: $dir" >&2
    echo "acq(msb):   Refusing to clone a config that may embed a credential into a" >&2
    echo "acq(msb):   directory other users can read." >&2
    rm -rf "$dir"
    return 1
  fi
  printf '%s\n' "$ws_canon" > "${dir}/.origin"
  # --no-local goes through upload-pack, so only objects reachable from the
  # repository's refs are copied. The wrapper disables the workspace's
  # config-driven programs; only the local file transport is re-allowed.
  if ! _acq_msb_git_ws "$ws_canon" -c protocol.file.allow=always \
      clone --quiet --no-local --no-hardlinks -- "$ws_canon" "$scratch"; then
    echo "acq(msb): error: --clone: git clone of $ws_canon failed" >&2
    rm -rf "$dir"
    return 1
  fi
  return 0
}

# _acq_msb_clone_wire NAME WS DIR SCRATCH — carry the identity and origin
# config into SCRATCH (on failure removes DIR and returns 1), then register
# the sandbox-NAME fetch-back remote in WS and tell the user how to recover.
_acq_msb_clone_wire() {
  local name="$1" ws_canon="$2" dir="$3" scratch="$4"
  if ! _acq_msb_clone_copy_config "$ws_canon" "$scratch"; then
    rm -rf "$dir"
    return 1
  fi
  # Fetch-back remote in the host checkout (replace a stale same-name remote —
  # its scratch dir was just verified absent, so it cannot hold unfetched work).
  _acq_msb_clone_remove_remote "$ws_canon" "sandbox-${name}" >/dev/null 2>&1 || true
  if ! _acq_msb_git_ws "$ws_canon" remote add "sandbox-${name}" "$scratch" >/dev/null 2>&1; then
    echo "acq(msb): warning: could not register the 'sandbox-${name}' remote in $ws_canon;" >&2
    echo "acq(msb):   fetch agent work directly: git fetch $scratch" >&2
  fi
  # acq itself never runs git inside the guest-writable scratch (see the rm-time
  # rule in _acq_msb_clone_warn_unfetched), but the recovery command advertised
  # below does: `git fetch sandbox-<name>` spawns upload-pack in the scratch and
  # reads its config. That is a documented residual risk, not a demonstrated
  # vulnerability — see docs/KNOWN_FAILURE_MODES.md ("Recovering agent work
  # reads the guest-writable scratch").
  echo "acq(msb): agent runs on a disposable clone; the real checkout is untouched." >&2
  echo "acq(msb):   Recover agent branches with: git fetch sandbox-${name}" >&2
  return 0
}

# _acq_msb_clone_check_layout WS — refuse (return 1) unless the canonical
# workspace WS is an ordinary repository whose .git is its own directory. In a
# linked worktree or a submodule checkout (.git is a gitfile, or the git dir
# names a commondir), with a symlink anywhere inside .git, or with git's
# directories resolving elsewhere, git can read objects, refs or config from
# outside WS/.git, where the alternates check and the scratch clone are not
# looking. A pass means that, at the time of the check, git's directories are
# WS/.git and every directory below it except .git/hooks was listed with no
# symlink found. .git/hooks is exempt (pruned before it is read): the wrapper
# never runs hooks. The scan fails closed when find reports any error, such as
# a directory it cannot list (an execute-only .git would otherwise hide a
# link that git can still open by name). It only asks whether any link exists,
# so odd file names cannot confuse it, and it runs from inside .git so the
# workspace path is never parsed as a find pattern.
_acq_msb_clone_check_layout() {
  local ws="$1" want why="" gd="" common="" links=""
  want="${ws}/.git"
  if [ -L "$want" ]; then
    why=".git is a symlink"
  elif [ ! -d "$want" ]; then
    why=".git is a file pointing at another git directory"
  elif [ -e "${want}/commondir" ] || [ -L "${want}/commondir" ]; then
    why=".git/commondir exists"
  elif ! links=$(cd "$want" && find . -path ./hooks -prune -o -type l -print 2>/dev/null); then
    why="could not scan .git (an unreadable directory inside it)"
  elif [ -n "$links" ]; then
    why=".git contains a symlink (outside .git/hooks)"
  else
    want=$(canonicalize_path "$want")
    gd=$(_acq_msb_git_ws "$ws" rev-parse --absolute-git-dir 2>/dev/null) || gd=""
    common=$(_acq_msb_git_ws "$ws" rev-parse --git-common-dir 2>/dev/null) || common=""
    # --git-common-dir may print a path relative to WS (git -C WS).
    case "$common" in '' | /* | [A-Za-z]:*) ;; *) common="${ws}/${common}" ;; esac
    [ -z "$gd" ] || gd=$(canonicalize_path "$gd")
    [ -z "$common" ] || common=$(canonicalize_path "$common")
    if [ "$gd" != "$want" ] || [ "$common" != "$want" ]; then
      why="git resolves its directory to ${gd:-?} (common: ${common:-?})"
    fi
  fi
  [ -n "$why" ] || return 0
  echo "acq(msb): error: --clone: $ws is not an ordinary repository checkout: $why." >&2
  echo "acq(msb):   Clone mode needs .git to be the repository's own directory; 'git worktree'" >&2
  echo "acq(msb):   checkouts and submodule checkouts are not supported. Run it from the main" >&2
  echo "acq(msb):   checkout or a regular clone, then re-run." >&2
  return 1
}

# _acq_msb_clone_check_partial WS — refuse (return 1) a partial clone, up
# front: objects left on the server are missing locally and the wrapper never
# fetches them, so the clone would otherwise fail part-way through. A bare
# `promisor` key is boolean true; anything git would not read as false is
# treated as true (fail closed).
_acq_msb_clone_check_partial() {
  local ws="$1" entry val partial=""
  if _acq_msb_git_ws "$ws" config --get-all extensions.partialClone >/dev/null 2>&1; then
    partial=1
  else
    while IFS= read -r -d '' entry; do
      case "$entry" in
        *$'\n'*) val=${entry#*$'\n'} ;;
        *) val=true ;;
      esac
      case "$val" in
        '' | [Ff][Aa][Ll][Ss][Ee] | [Nn][Oo] | [Oo][Ff][Ff] | 0) ;;
        *) partial=1; break ;;
      esac
    done < <(_acq_msb_git_ws "$ws" config -z --get-regexp '^remote\..*\.promisor$' 2>/dev/null)
  fi
  [ -n "$partial" ] || return 0
  echo "acq(msb): error: --clone: $ws is a partial clone (it has a promisor remote)." >&2
  echo "acq(msb):   Objects left on the server are missing locally and clone mode never" >&2
  echo "acq(msb):   fetches them. Use a full clone of the repository, then re-run." >&2
  return 1
}

# _acq_msb_clone_note_lfs WS — print a notice when WS uses Git LFS. The wrapper
# disables filter drivers, so LFS-tracked files land in the scratch as pointer
# files (the agent can fetch their content in the guest). Advisory.
_acq_msb_clone_note_lfs() {
  local ws="$1" f found=""
  for f in "${ws}/.gitattributes" "${ws}/.git/info/attributes"; do
    if [ -f "$f" ] && [ ! -L "$f" ] && grep -q 'filter=lfs' "$f" 2>/dev/null; then
      found=1
    fi
  done
  [ -d "${ws}/.git/lfs" ] && found=1
  if [ -z "$found" ] &&
    _acq_msb_git_ws "$ws" config --local --no-includes --get-regexp '^lfs\.' >/dev/null 2>&1; then
    found=1
  fi
  [ -n "$found" ] || return 0
  echo "acq(msb): note: this repository uses Git LFS. Clone mode disables filter drivers," >&2
  echo "acq(msb):   so LFS-tracked files are checked out in the scratch as pointer files." >&2
  echo "acq(msb):   If git-lfs is available in the sandbox, fetch their content there with:" >&2
  echo "acq(msb):   git lfs pull" >&2
  return 0
}

# _acq_msb_clone_copy_config SRC SCRATCH — write the few repo-local config
# values a clone drops but the guest needs, from SRC into the scratch (see
# ADR-0027 for what a clone carries and why):
#   - user.name/user.email: SRC's identity. A per-forge identity often lives
#     only in .git/config or behind a gitdir-scoped includeIf in the global
#     config; the guest's synced global tier cannot express a per-repo value,
#     so without this the first in-guest commit fails with "Author identity
#     unknown". See _acq_msb_clone_read_identity for which scopes are read.
#   - remote.origin.url/remote.origin.pushurl: `git clone <host path>` points
#     the scratch's origin at the host checkout path, and the scratch is
#     mounted AT that path in the guest — so origin resolves to the scratch
#     itself (fetch is a no-op, push cannot reach the real remote). Copy the
#     RAW values (`config --get-all`, not `remote get-url`): that is what
#     .git/config holds and what sbx carries, and a host insteadOf rewrite is
#     host policy the guest never receives, in EITHER direction: an https->ssh
#     rewrite would hand the guest a transport it has no key for, and under an
#     ssh->https rewrite (common for token auth) the raw value IS the ssh form,
#     so the guest gets that same unusable transport. Only user.* reaches the
#     guest's global tier, so nothing corrects it there; raw is still the right
#     default because it is what the checkout itself holds. A credential embedded
#     in the URL travels with it, as it does in a direct mount of the checkout.
# Every value of a key is carried, in order: a remote URL is legitimately
# multi-valued (`remote set-url --add`, push-to-two-forges) and git fetches the
# FIRST value while `config --get` returns the LAST, so a single-value copy
# would silently point the scratch at the wrong forge. Values are read
# NUL-delimited (`-z`): git allows a newline inside a value, and a line-oriented
# read would split one URL into two push targets.
# A key absent from SRC is unset in the scratch, so the scratch mirrors SRC for
# these four keys: in particular a source with no origin leaves the scratch with
# none, rather than the host-path origin `git clone` installed (see above), so
# an in-guest push fails loudly instead of landing in the scratch.
# Running git inside the scratch is safe HERE only: acq just created it and it
# is not yet guest-exposed (see the rm-time rule in _acq_msb_clone_warn_unfetched).
# Unlike the global-identity forwarder in common.sh there is no
# control-character filter: the values go through `git config`, which escapes
# on write, never onto a command line.
# Failure policy: a config that cannot be read (any status but 1, "no such
# key") or a value that cannot be written ABORTS the create for the origin
# keys, returning 1 — a scratch whose origin still resolves to itself makes an
# in-guest `git push origin` LOOK successful while reaching no forge, and a
# warning cannot be trusted to prevent that. For the identity keys it only
# warns: a missing identity already fails loudly at the first in-guest commit.
_acq_msb_clone_copy_config() {
  local src="$1" scratch="$2" key rc val first
  for key in user.name user.email; do
    rc=0
    _acq_msb_clone_read_identity "$src" "$key" || rc=$?
    case "$rc" in
      0)
        _acq_msb_git_scratch "$scratch" config --replace-all "$key" "$_ACQ_MSB_IDENT_VAL" >/dev/null 2>&1 ||
          _acq_msb_clone_config_fail set "$key"
        ;;
      1) _acq_msb_clone_unset_key "$scratch" "$key" ;;
      *) _acq_msb_clone_config_fail read "$key" ;;
    esac
  done
  for key in remote.origin.url remote.origin.pushurl; do
    rc=0
    _acq_msb_git_ws "$src" config --no-includes --get-all "$key" >/dev/null 2>&1 || rc=$?
    if [ "$rc" -eq 1 ]; then
      _acq_msb_clone_unset_key "$scratch" "$key" || return 1
      continue
    fi
    if [ "$rc" -ne 0 ]; then
      _acq_msb_clone_config_fail read "$key" || return 1
      continue
    fi
    first=1
    while IFS= read -r -d '' val; do
      if [ -n "$first" ]; then
        _acq_msb_git_scratch "$scratch" config --replace-all "$key" "$val" >/dev/null 2>&1
      else
        _acq_msb_git_scratch "$scratch" config --add "$key" "$val" >/dev/null 2>&1
      fi || { _acq_msb_clone_config_fail set "$key" || return 1; continue 2; }
      first=""
    done < <(_acq_msb_git_ws "$src" config --no-includes -z --get-all "$key" 2>/dev/null)
  done
  return 0
}

# _acq_msb_clone_unset_key SCRATCH KEY — remove KEY from the scratch config
# (the source has no value for it). Failure goes through the policy in
# _acq_msb_clone_config_fail, whose status this returns.
_acq_msb_clone_unset_key() {
  local rc=0
  _acq_msb_git_scratch "$1" config --unset-all "$2" >/dev/null 2>&1 || rc=$?
  # 5: nothing to unset.
  [ "$rc" -eq 0 ] || [ "$rc" -eq 5 ] || _acq_msb_clone_config_fail set "$2"
}

# _acq_msb_clone_read_identity SRC KEY — resolve the identity KEY (user.name or
# user.email) for the checkout SRC into _ACQ_MSB_IDENT_VAL. Returns 0 when set,
# 1 when no scope sets it, 2 when a scope's config cannot be read.
# The scopes are read in git's own order, system -> global -> local ->
# worktree -> command, and the last value wins, as it does for the user's own
# commits. The system and global files are the user's (the guest never writes
# them), so they are read with --includes: a per-forge identity commonly sits
# behind a gitdir-scoped includeIf there. The repository's own config files
# are reachable from the guest in normal mode, so they are read with
# --no-includes and cannot point the host at another file.
#   - system: skipped when GIT_CONFIG_NOSYSTEM is true by git's boolean rules
#     (_acq_msb_git_bool_true), as git does (`config --system` reads it
#     regardless).
#   - worktree (.git/config.worktree): read only when extensions.worktreeConfig
#     is true; otherwise `--worktree` would just re-read the local file.
#   - command (values the user exports via GIT_CONFIG_COUNT or
#     GIT_CONFIG_PARAMETERS): picked out of `config --show-scope`, which needs
#     git 2.26. Known gap: on an older git the command scope is not read.
_acq_msb_clone_read_identity() {
  local src="$1" key="$2" scope rc found=""
  _ACQ_MSB_IDENT_VAL=""
  for scope in system global local worktree command; do
    rc=0
    case "$scope" in
      system)
        _acq_msb_git_bool_true "${GIT_CONFIG_NOSYSTEM:-}" && continue
        _acq_msb_clone_read_scope "$src" "$key" --system --includes || rc=$?
        ;;
      global) _acq_msb_clone_read_scope "$src" "$key" --global --includes || rc=$? ;;
      local) _acq_msb_clone_read_scope "$src" "$key" --local --no-includes || rc=$? ;;
      worktree)
        [ "$(_acq_msb_git_ws "$src" config --local --no-includes --bool \
          --get extensions.worktreeConfig 2>/dev/null)" = true ] || continue
        _acq_msb_clone_read_scope "$src" "$key" --worktree --no-includes || rc=$?
        ;;
      command) _acq_msb_clone_read_command_scope "$src" "$key" || rc=$? ;;
    esac
    case "$rc" in
      0) found=1 ;;
      1) ;;
      *) return 2 ;;
    esac
  done
  [ -n "$found" ] || return 1
  return 0
}

# _acq_msb_git_bool_true VALUE — succeed when git's boolean parsing reads VALUE
# as true: true/yes/on in any case, or an integer (optional sign and k/m/g
# suffix) that is not zero, so `00` is false. Empty and false/no/off are false.
# git refuses anything else outright; that is treated as true here.
_acq_msb_git_bool_true() {
  local d="$1"
  case "$d" in
    '' | [Ff][Aa][Ll][Ss][Ee] | [Nn][Oo] | [Oo][Ff][Ff]) return 1 ;;
    [Tt][Rr][Uu][Ee] | [Yy][Ee][Ss] | [Oo][Nn]) return 0 ;;
  esac
  d=${d#[+-]}
  d=${d%[kKmMgG]}
  case "$d" in
    '' | *[!0-9]*) return 0 ;;
    *[!0]*) return 0 ;;
  esac
  return 1
}

# _acq_msb_clone_read_scope SRC KEY FLAGS... — read KEY from SRC's config with
# the scope FLAGS; on success put its last value in _ACQ_MSB_IDENT_VAL. Returns
# 0 when set, 1 when absent, 2 when the config cannot be read.
_acq_msb_clone_read_scope() {
  local src="$1" key="$2" rc=0 val
  shift 2
  _acq_msb_git_ws "$src" config "$@" --get-all "$key" >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 1 ] && return 1
  [ "$rc" -eq 0 ] || return 2
  while IFS= read -r -d '' val; do
    _ACQ_MSB_IDENT_VAL="$val"
  done < <(_acq_msb_git_ws "$src" config "$@" -z --get-all "$key" 2>/dev/null)
  return 0
}

# _acq_msb_clone_read_command_scope SRC KEY — like _acq_msb_clone_read_scope,
# for the command scope. `config --show-scope -z` prints scope/value pairs,
# NUL-delimited; includes stay off, so only values from the environment and
# the wrapper's own settings (which never set user.*) are command-scoped here.
# It is the one call that keeps the user's exported command-scope config
# (_acq_msb_git_ws_cmdscope); every other host-side git call drops it.
_acq_msb_clone_read_command_scope() {
  local src="$1" key="$2" rc=0 scope val found=""
  _acq_msb_git_version_ge 2 26 || return 1
  _acq_msb_git_ws_cmdscope "$src" config --no-includes --show-scope --get-all "$key" \
    >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 1 ] && return 1
  [ "$rc" -eq 0 ] || return 2
  while IFS= read -r -d '' scope && IFS= read -r -d '' val; do
    [ "$scope" = command ] || continue
    _ACQ_MSB_IDENT_VAL="$val"
    found=1
  done < <(_acq_msb_git_ws_cmdscope "$src" config --no-includes --show-scope -z \
    --get-all "$key" 2>/dev/null)
  [ -n "$found" ] || return 1
  return 0
}

# _acq_msb_clone_config_fail VERB KEY — report a failed read/set of KEY for
# _acq_msb_clone_copy_config. Returns 1 (abort) for the origin keys, 0 (warn and
# carry on) for the identity keys; see the failure policy above.
_acq_msb_clone_config_fail() {
  local where="the scratch clone"
  [ "$1" = read ] && where="the source checkout's config"
  case "$2" in
    remote.origin.*)
      echo "acq(msb): error: --clone: could not $1 $2 in $where." >&2
      echo "acq(msb):   Refusing a scratch whose origin may still resolve to itself: an in-guest" >&2
      echo "acq(msb):   'git push origin' would then look successful while reaching no forge." >&2
      return 1 ;;
  esac
  echo "acq(msb): warning: --clone: could not $1 $2 in $where; the guest may need 'git config $2'." >&2
  return 0
}

# _acq_msb_clone_warn_unfetched NAME — warn (sbx-parity, never blocks) when
# NAME's scratch clone holds commits absent from the origin checkout's object
# store. Branch tips are checked with cat-file -e; a fetch transfers exactly
# those objects, so tip-present == nothing to lose. When the wrapper refuses to
# run git against the origin checkout, its reason is shown and the check is
# reported as skipped, rather than every tip looking unfetched.
_acq_msb_clone_warn_unfetched() {
  # NOTE: `local a="$1" b="…${a}"` is a trap — the whole statement's words
  # expand BEFORE `local` assigns, so ${a} is unbound under set -u. Split them.
  local name="$1" origin="" scratch="" d t
  [ -n "$ACQ_MSB_CLONES_DIR" ] || return 0   # no clones dir: nothing to inspect
  local dir="${ACQ_MSB_CLONES_DIR}/${name}"
  [ -d "$dir" ] || return 0
  origin=$(cat "${dir}/.origin" 2>/dev/null) || origin=""
  [ -n "$origin" ] && [ -d "$origin" ] || return 0
  if ! _acq_msb_git_ws_prep "$origin"; then
    echo "acq(msb): warning: could not check sandbox '$name''s scratch clone for unfetched" >&2
    echo "acq(msb):   commits (see above); any it holds are discarded with it." >&2
    return 0
  fi
  for d in "$dir"/*/; do [ -d "${d}.git" ] && scratch="${d%/}"; done
  [ -n "$scratch" ] || return 0
  # Branch tips are read straight from the ref files (loose + packed). The
  # scratch is guest-writable, so the host must NEVER execute git inside it —
  # repo-local config (core.fsmonitor, pagers, ...) would let the guest run
  # commands on the host at rm time. A running guest can also replace any of
  # these files at any moment, so they are read without following a link and
  # without blocking (_acq_msb_clone_read_refs). Linked .git, refs, heads or
  # packed-refs paths cannot be verified, so the warning is shown.
  local tips="" unfetched=""
  if [ -L "${scratch}/.git" ] || [ -L "${scratch}/.git/refs" ] ||
      [ -L "${scratch}/.git/refs/heads" ] || [ -L "${scratch}/.git/packed-refs" ]; then
    unfetched=1
  else
    tips=$(_acq_msb_clone_read_refs "${scratch}/.git")
  fi
  while [ -z "$unfetched" ] && IFS= read -r t; do
    [ -n "$t" ] || continue
    # Skip non-SHA lines (e.g. a symbolic "ref: ..." loose ref) rather than
    # letting cat-file fail on them and warn spuriously.
    case "$t" in *[!0-9a-f]*) continue ;; esac
    _acq_msb_git_ws "$origin" cat-file -e "$t" 2>/dev/null || unfetched=1
  done <<EOF
$tips
EOF
  if [ -n "$unfetched" ]; then
    echo "acq(msb): warning: discarding unfetched commits in sandbox '$name''s scratch clone" >&2
    echo "acq(msb):   (they were recoverable with: git fetch sandbox-${name})." >&2
  fi
  return 0
}

# _acq_msb_clone_plain_file PATH — true when PATH is a regular file and not a
# symbolic link.
_acq_msb_clone_plain_file() {
  [ -f "$1" ] && [ ! -L "$1" ]
}

# _acq_msb_clone_read_refs GITDIR — print the lines of GITDIR's loose branch
# refs (refs/heads/**) and the object names of the branches in its
# packed-refs. GITDIR is in a scratch clone a running guest can change while
# this reads, so nothing here may follow a link or block:
#  - find (which never follows links) lists the loose refs, and each one is
#    skipped unless it is a plain file when it is about to be read;
#  - it can still be swapped for a FIFO between that check and the open, so
#    each file is opened read-write (<>), which returns at once even for a FIFO,
#    and read with a one-second timeout (read -t), and at most 256 bytes of a
#    loose ref or 64 MiB of packed-refs are read, so a device swapped in ends
#    the read too. A confirmed read-only regular file is opened read-only.
# Bash 3.2 and macOS have no portable O_NONBLOCK or O_NOFOLLOW open, and
# timeout(1) is not on macOS, hence the read-write open.
_acq_msb_clone_read_refs() {
  local gitdir="$1" f t
  if [ -d "${gitdir}/refs/heads" ] && [ ! -L "${gitdir}/refs/heads" ]; then
    while IFS= read -r -d '' f; do
      _acq_msb_clone_plain_file "$f" || continue
      t=""
      if [ ! -w "$f" ]; then
        { IFS= read -r -t 1 -n 256 t; } 2>/dev/null <"$f" || true
      else
        { IFS= read -r -t 1 -n 256 t; } 2>/dev/null <>"$f" || true
      fi
      printf '%s\n' "$t"
    done < <(find "${gitdir}/refs/heads" -type f -print0 2>/dev/null)
  fi
  f="${gitdir}/packed-refs"
  _acq_msb_clone_plain_file "$f" || return 0
  if [ ! -w "$f" ]; then
    _acq_msb_clone_read_packed_refs 2>/dev/null <"$f"
  else
    _acq_msb_clone_read_packed_refs 2>/dev/null <>"$f"
  fi |
    awk '$1 ~ /^[0-9a-f]+$/ && $2 ~ /^refs\/heads\//{print $1}' 2>/dev/null || true
}

# Bound every read, including after a FIFO supplies its first line. -n also
# bounds an unterminated line (Bash 3.2 has no read -N).
_acq_msb_clone_read_packed_refs() {
  local t lines=0 bytes=0 rc
  while [ "$lines" -lt 1000000 ] && [ "$bytes" -lt 67108864 ]; do
    t="" rc=0
    IFS= read -r -t 1 -n 4096 t || rc=$?
    [ -z "$t" ] || printf '%s\n' "$t"
    [ "$rc" -eq 0 ] || break
    lines=$((lines + 1))
    bytes=$((bytes + ${#t} + 1))
  done
}

# Older Git remote-remove ref transactions can lose the command-scope hooksPath
# override. Direct update-ref honors it; no-deref preserves local branch targets
# when a remote-tracking ref is symbolic.
# Only this literal ref namespace and the local remote section are removed;
# branch upstream settings and custom fetch destinations are preserved.
_acq_msb_clone_remove_remote() {
  local ws="$1" remote="$2" refs ref commands rc=0
  refs=$(_acq_msb_git_ws "$ws" for-each-ref --format='%(refname)' "refs/remotes/${remote}/") || return 1
  if [ -n "$refs" ]; then
    commands=""
    while IFS= read -r ref; do
      case "$ref" in "refs/remotes/${remote}/"*) ;; *) return 1 ;; esac
      case "$ref" in *[[:space:]]*) return 1 ;; esac
      commands="${commands}delete ${ref}"$'\n'
    done <<< "$refs"
    printf '%s' "$commands" | _acq_msb_git_ws "$ws" update-ref --no-deref --stdin || return 1
  fi
  # --get-regexp returns 1 for an absent section; every other error is a refusal.
  _acq_msb_git_ws "$ws" config --local --name-only --get-regexp "^remote\\.${remote//./\\.}\\." >/dev/null 2>&1 || rc=$?
  [ "$rc" -ne 1 ] || return 0
  [ "$rc" -eq 0 ] || return 1
  _acq_msb_git_ws "$ws" config --local --remove-section "remote.${remote}"
}

# _acq_msb_clone_cleanup NAME — delete NAME's scratch clone and drop the
# fetch-back remote from the origin checkout. Best-effort: returns 0, except
# that it refuses (returns 1) when the clones dir is unresolved, so it can never
# remove a path built from an empty base. A sandbox created without --clone has
# no dir: quiet no-op. When the wrapper
# refuses to run git against the origin checkout, its reason is shown along
# with the command that removes the remote by hand.
_acq_msb_clone_cleanup() {
  acq_require_base "scratch clones dir" "$ACQ_MSB_CLONES_DIR" || return 1   # never rm -rf "/$name"
  local name="$1" origin=""
  local dir="${ACQ_MSB_CLONES_DIR}/${name}"
  [ -d "$dir" ] || return 0
  origin=$(cat "${dir}/.origin" 2>/dev/null) || origin=""
  if [ -n "$origin" ] && [ -d "$origin" ]; then
    if ! _acq_msb_clone_remove_remote "$origin" "sandbox-${name}"; then
      echo "acq(msb): warning: left the 'sandbox-${name}' remote in $origin (see above)." >&2
      echo "acq(msb):   Remove it with: git -C $origin remote remove sandbox-${name}" >&2
    fi
  fi
  rm -rf "$dir"
  return 0
}

# ---------------------------------------------------------------------------
# acq_backend_provision — create a sandbox and apply the kits
# ---------------------------------------------------------------------------
# msb create takes an IMAGE + flags. acq derives the sandbox name at the acq
# layer and passes it here; the caller's create-arg list (agent, paths, mounts)
# is translated to msb's --volume mounts. Network allow-lists and the zscaler
# --trust-host-cas shortcut are collected across all kits and applied at create.

_acq_backend_provision_unlocked() {
  local name="$1"
  shift

  # The AGENT token is the FIRST positional (e.g. `opencode`); the workspace path
  # follows. Unlike sbx (whose template bakes the agent in), msb must install the
  # agent itself after create — capture the token now so we know what to install
  # and, later, what to launch on attach. Defaults to `shell` (no agent binary).
  local agent
  agent=$(first_positional "$@")
  [ -n "$agent" ] || agent="shell"
  if acq_backend_exists "$name"; then
    echo "acq(msb): error: sandbox '$name' already exists; refusing to alter its provider inputs." >&2
    return 1
  fi
  if ! _acq_msb_confirm_absent "$name"; then
    echo "acq(msb): error: could not confirm sandbox '$name' is absent; preserving provider inputs." >&2
    return 1
  fi

  # Collect create-time flags: net rules (union of all kit caps), --trust-host-cas
  # (if any kit declares the msb zscaler shortcut), volume mounts (from paths),
  # and the USAi secret binding.
  local create_flags=()
  local trust_host_cas=0
  local kitdirs=()
  local _volrecs=""
  local _portrecs=""

  # Resolve the OCI image ONCE per provision (ADR-0022): explicit ACQ_MSB_IMAGE
  # wins over the neutral --image/ACQ_IMAGE, which wins over an agent-derived
  # sandbox-template image, which wins over the built-in shell fallback. Use this
  # local everywhere below instead of $ACQ_MSB_IMAGE so the neutral knob and the
  # one-time precedence notice are honored consistently.
  _acq_msb_resolve_image "$agent"
  local _msb_image="$_ACQ_MSB_RESOLVED_IMAGE"
  local _msb_image_source="$_ACQ_MSB_RESOLVED_IMAGE_SOURCE"
  if [ "$_msb_image_source" = "generic-opencode-default" ]; then
    ACQ_REQUIRED_AGENT_KIT="opencode"
    ACQ_DEFAULT_OPENCODE_GENERIC=1
  else
    ACQ_REQUIRED_AGENT_KIT=""
    ACQ_DEFAULT_OPENCODE_GENERIC=""
  fi

  # Optional pull policy (ACQ_MSB_PULL): forwarded to `msb create --pull`.
  # `msb create` reads an image REF and by default pulls if-missing from a
  # registry — it does NOT read a locally-built image unless that image has been
  # imported into msb's cache with `msb image load` first. When a caller has
  # pre-loaded a local image (e.g. a locally-built tag like `localhost/…` that
  # has no registry behind it), they set ACQ_MSB_PULL=never so msb uses the cache
  # instead of attempting to pull the un-pullable ref. Accepted values match
  # msb's own: always | if-missing | never. An unset var keeps msb's default.
  case "${ACQ_MSB_PULL:-}" in
    "") : ;;  # unset — leave msb's default (if-missing)
    always|if-missing|never) create_flags+=(--pull "$ACQ_MSB_PULL") ;;
    *)
      echo "acq(msb): ignoring invalid ACQ_MSB_PULL='$ACQ_MSB_PULL'" \
           "(expected: always | if-missing | never)" >&2
      ;;
  esac

  # Create-time startup-script staging (ADR-0017, increment 1). Reset the
  # per-provision guard + staged-file list so a prior provision in the same
  # process does not leak into this one; the files are cleaned up after create.
  _ACQ_MSB_STARTUP_STAGED=""
  _ACQ_MSB_STARTUP_STAGE_FILES=()

  # Reset the host ssh-agent forwarding flag for this provision; it is set later
  # by _acq_msb_vsock_flags_into when an ssh-agent forward is emitted. See ADR-0021.
  _ACQ_MSB_SSH_AGENT_FORWARDING=0

  # Fetch each selected kit and gather its create-time contributions.
  # Zscaler CA trust FIRST so later network-fetching kits (playbook clone, USAi
  # validation) succeed behind a TLS-intercepting proxy (e.g. Zscaler).
  local kitref kitdir
  _acq_msb_select_kits "$agent" || return 1
  local kits=()
  for kitref in ${KITS[@]+"${KITS[@]}"}; do kits+=("$kitref"); done
  local _generic_opencode_kit=""
  if [ "$_msb_image_source" = "generic-opencode-default" ]; then
    _generic_opencode_kit=$(_acq_agent_builtin_kit_ref opencode) || return 1
  fi

  for kitref in ${kits[@]+"${kits[@]}"}; do
    kitdir=$(_acq_msb_fetch_kit "$kitref") || {
      echo "acq(msb): error: could not fetch kit: $(kit_ref_display "$kitref")" >&2
      exit 1
    }
    kitdirs+=("$kitdir")
    local spec="${kitdir}/spec.yaml"
    [ -f "$spec" ] || continue

    # zscaler shortcut → --trust-host-cas at create.
    if kit_spec_has_shortcut "$spec" msb; then
      if [ "$(kit_spec_shortcut_val "$spec" msb trust_host_cas)" = "true" ]; then
        trust_host_cas=1
      fi
    fi

    # Network allow-list → --net-rule flags.
    local nr=()
    _acq_msb_net_rules_into nr "$spec"
    [ "${#nr[@]}" -gt 0 ] && create_flags+=("${nr[@]}")

    # Published ports (ADR-0014): ACCUMULATE this kit's validated records. They
    # are unioned across all kits (last wins by guest port) and mapped to
    # create-time `-p HOST:GUEST` flags AFTER the loop — emitting per kit here
    # would produce a duplicate `-p` for a guest port two kits both publish, and
    # would leave no single place for a CLI host-port override to compose
    # (ADR-0034). Records are `guest<TAB>proto<TAB>name<TAB>host`.
    _portrecs="${_portrecs}
$(kit_spec_published_ports "$spec")"

    # Volumes (ADR-0023): ACCUMULATE this kit's validated records; they are
    # unioned across all kits (last wins by path, matching sbx's own
    # composition rule) and emitted as create flags AFTER the loop — emitting
    # per kit here would produce conflicting --mount-named flags when two kits
    # declare the same path.
    _volrecs="${_volrecs}
$(kit_spec_volumes "$spec")"
  done

  # Prepare the complete selected-provider set before the host config directory is
  # mounted. It stays unpublished until this create succeeds; the guest receives
  # the exact immutable generation rather than the mutable current symlink.
  local _provider_generation
  local _provider_python
  _provider_python=$(_acq_provider_input_path_python) || return 2
  if ! _provider_generation=$(acq_provider_input_prepare msb "$name" "$_provider_python"); then
    echo "acq(msb): error: provider input projection failed for '$name'." >&2
    return 1
  fi
  _ACQ_MSB_ATTEMPT_NAME="$name"
  _ACQ_MSB_ATTEMPT_GENERATION="$_provider_generation"
  _ACQ_MSB_ATTEMPT_PYTHON="$_provider_python"
  _ACQ_MSB_ATTEMPT_ACTIVE=1
  # msb binds secrets only at create (--secret ENV@HOST), so a provider
  # credential must resolve now. USAi keeps its own pre-create gate; this covers
  # every other provider selected from the credential-bindings registry, using
  # the facts of the generation prepared above.
  if ! acq_provider_credentials_gate msb "$name" "$_provider_generation"; then
    echo "acq(msb): error: provider credentials are not ready for '$name'." >&2
    return 1
  fi

  # Merged kit env, computed ONCE now that every kit is fetched and BEFORE any kit
  # is applied — see _acq_msb_merge_kit_env_into for why it must be a pre-pass.
  # Consumed by the apply loop below and by the staged startup-script body.
  local _merged_kit_env=() _pspecs=() _kd
  for _kd in ${kitdirs[@]+"${kitdirs[@]}"}; do
    _pspecs+=("${_kd}/spec.yaml")
  done
  _acq_msb_merge_kit_env_into _merged_kit_env ${_pspecs[@]+"${_pspecs[@]}"}

  # Startup-phase commands → a create-time `--script-path acq-startup:<file>`
  # (ADR-0017). The script is REGISTERED at create; a bare registration is
  # runtime-neutral (staged on the guest PATH, not auto-run at start). Restart
  # durability is delivered by the acq `start`/`restart` verb re-running startup
  # via the exec heal. install + mid-life apply stay exec-based (see the DESIGN
  # NOTE and _acq_msb_apply_kit_dir). Only the first kit with startup commands
  # stakes the fixed script name (see _acq_msb_stage_startup_script).
  #
  # Runs AFTER the fetch loop, not inside it, so the body can carry the merged kit
  # env; the same list in the same order keeps the first-kit-stakes rule.
  for _kd in ${kitdirs[@]+"${kitdirs[@]}"}; do
    [ -f "${_kd}/spec.yaml" ] || continue
    _acq_msb_stage_startup_script "${_kd}/spec.yaml" create_flags _merged_kit_env
  done

  # CLI host-port overrides (`acq run/create --publish HOST:GUEST`, ADR-0034) are
  # appended AFTER every kit's records, so the guest-keyed last-wins dedupe below
  # makes them win: the user's launch-time choice outranks the kit's declaration
  # (and outranks the free port acq would otherwise pick). Values are validated at
  # the acq layer (_acq_validate_publish_pair) before reaching this argv.
  # A caller that needs no ports (the throwaway key-check sandbox, see
  # check_fresh_sandbox_key) drops them all, CLI overrides included.
  [ "${_ACQ_PROVISION_WITHOUT_PORTS:-0}" = "1" ] && _portrecs=""
  local _pub
  for _pub in ${ACQ_PUBLISH_FLAGS[@]+"${ACQ_PUBLISH_FLAGS[@]}"}; do
    [ "${_ACQ_PROVISION_WITHOUT_PORTS:-0}" = "1" ] && break
    case "
$_portrecs" in
      *"
${_pub#*:}	"*) : ;;   # some kit publishes this guest port — plain override
      *)
        # No kit declared it. Publish anyway (an explicit request is honored) but
        # say so: a mistyped guest port would otherwise map a port with nothing
        # behind it, and look like a working publish.
        echo "acq(msb): note: --publish ${_pub}: no applied kit declares guest port" \
             "${_pub#*:}; publishing it anyway." >&2
        ;;
    esac
    _portrecs="${_portrecs}
$(printf '%s\t\t\t%s' "${_pub#*:}" "${_pub%%:*}")"
  done

  # Published ports (ADR-0014, ADR-0034) → create-time `-p HOST:GUEST` flags,
  # from the union of every kit's records (last wins by guest port). A record
  # whose host column is EMPTY gets a FREE loopback host port chosen per sandbox
  # (so parallel sandboxes from one kit do not collide); an explicit host port
  # that is already taken FAILS the create rather than being silently moved.
  local pf=()
  if ! _acq_msb_port_flags_from_records pf <<EOF
$(printf '%s\n' "$_portrecs" | _acq_msb_port_records_dedupe)
EOF
  then
    echo "acq(msb): aborting create for '${name}': a published port could not be mapped." >&2
    exit 1
  fi
  [ "${#pf[@]}" -gt 0 ] && create_flags+=("${pf[@]}")

  # Volumes (ADR-0023) → create-time storage flags, from the union of every
  # kit's records (last wins by path): a block entry becomes a derived named
  # disk volume (--mount-named acq-<name>-<pathslug>-<crc>:<path>:kind=disk,
  # size=<size>, removed again in acq_backend_terminate), a tmpfs entry becomes
  # --tmpfs <path>:<size>. Mounts land at boot, before any exec is possible
  # (the same no-race guarantee as sbx kit volumes). Absence is a silent no-op.
  local vf=()
  _acq_msb_volume_flags_from_records vf "$name" <<EOF
$(printf '%s\n' "$_volrecs" | _acq_msb_volume_records_dedupe)
EOF
  [ "${#vf[@]}" -gt 0 ] && create_flags+=("${vf[@]}")

  [ "$trust_host_cas" -eq 1 ] && create_flags+=(--trust-host-cas)

  # Balanced egress baseline (ADR-0018): mirror the sbx "balanced" host set so an
  # msb sandbox reaches the same dev hosts. msb defaults egress to none, so we
  # make the restriction explicit and deterministic. The NEUTRAL network tier
  # (ACQ_NETWORK_TIER; strict|balanced|open, default balanced — see the module
  # header and agentic-coding-patterns ADR-0002) selects how much egress the
  # sandbox gets, all deny-by-default except `open`:
  #   balanced -> `--net-default-egress deny` + the curated baseline
  #               (`allow@<host>:tcp:<port>` per vendored entry + gateway DNS via
  #               the `allow@dns` macro) UNIONED with the kit/npm/secret
  #               `allow@…` rules under first-match-wins.
  #   strict   -> `--net-default-egress deny` + gateway DNS, but NO baseline:
  #               egress is the kits' own `allow@…` hosts ONLY. Same deny-default
  #               posture as balanced, smaller allowlist.
  #   open     -> NO deny-default emitted; kit/npm/secret allows ride msb's own
  #               (permissive) egress default. Gated behind an explicit confirm
  #               token; validated below before we reach here.
  # The baseline rules are emitted BEFORE the npm-host rule so all allow rules sit
  # together after the deny-default.
  #
  # EGRESS-ONLY, DELIBERATELY (ADR-0019): we emit `--net-default-egress deny`, NOT
  # the symmetric `--net-default deny`. msb's `--net-default` sets BOTH directions
  # (verified in msb 0.6.8 `--help`: "Sets egress and ingress symmetrically") and
  # there is NO implicit ingress-allow for a published port — every inbound
  # connection is evaluated against the ingress default, so a symmetric deny RSTs
  # inbound traffic to a create-time `-p HOST:GUEST` port (the connection completes
  # the handshake via msb's host proxy, then resets on data → ERR_CONNECTION_RESET
  # on the host). Restricting only egress leaves the ingress default at msb's
  # baseline `allow`, so published ports stay reachable with no per-port ingress
  # rule. A future "strict" ingress profile can layer ingress deny-default + explicit
  # per-port `allow:ingress@…` rules; the tiers here intentionally set egress only.
  # Requires msb >= 0.6.8 (the `--net-default-egress`/`--net-default-ingress`
  # split); MIN_MSB_VERSION is 0.6.9, so acq_backend_prepare has already failed
  # closed on anything older before we reach here — this flag is always known.
  #
  # `open` is a privileged, audited escape hatch (never a default, never for GFE):
  # it requires ACQ_NETWORK_TIER_CONFIRM_OPEN=1 or acq fails closed here, warns on
  # every use, and is recorded via acq_debug.
  if [ "$ACQ_NETWORK_TIER" = open ]; then
    if [ "$ACQ_NETWORK_TIER_CONFIRM_OPEN" != 1 ]; then
      echo "acq(msb): error: ACQ_NETWORK_TIER=open disables deny-by-default egress and is refused" >&2
      echo "acq(msb):   without explicit confirmation. Set ACQ_NETWORK_TIER_CONFIRM_OPEN=1 to proceed" >&2
      echo "acq(msb):   (testing only; never for GFE). Prefer ACQ_NETWORK_TIER=strict or balanced." >&2
      return 1
    fi
    echo "acq(msb): WARNING: ACQ_NETWORK_TIER=open — egress is UNRESTRICTED (no deny-default)." >&2
    echo "acq(msb):   This sandbox can reach any host. Do not use for GFE or production agents." >&2
    acq_debug "msb network tier: open (deny-default NOT emitted; confirmed via ACQ_NETWORK_TIER_CONFIRM_OPEN)"
  fi
  # Track the hosts the balanced block allow-listed so the npm block below can
  # de-dupe against them (space-delimited, space-padded for whole-token match).
  local _balanced_hosts=" "
  if [ "$ACQ_NETWORK_TIER" = strict ] || [ "$ACQ_NETWORK_TIER" = balanced ]; then
    local _balanced=()
    if [ "$ACQ_NETWORK_TIER" = balanced ]; then
      # balanced: deny-default + curated baseline (+ gateway DNS from the emitter).
      _acq_msb_balanced_rules_into _balanced
    else
      # strict: deny-default + gateway DNS ONLY, no baseline hosts. Emit the same
      # gateway-DNS rule the baseline emitter prepends (the high-level DNS
      # auto-grant does not fire under a rule-only deny-default), so kit `allow@…`
      # hosts remain resolvable. Uses msb's `allow@dns` macro, safe because acq
      # requires msb >= 0.6.9 (the upstream parser fix). NOTHING else is added.
      _balanced=(--net-rule "allow@dns")
    fi
    if [ "${#_balanced[@]}" -gt 0 ]; then
      create_flags+=(--net-default-egress deny)
      create_flags+=("${_balanced[@]}")
      acq_debug "msb network tier=${ACQ_NETWORK_TIER}: added ${#_balanced[@]} --net-rule token(s) + --net-default-egress deny"
      # Record the bare host of each emitted rule (strip the `allow@` prefix and
      # any `:proto:port` suffix) for the npm de-dupe below.
      local _tok _bh
      for _tok in "${_balanced[@]}"; do
        case "$_tok" in
          allow@*)
            _bh=${_tok#allow@}; _bh=${_bh%%:*}
            _balanced_hosts="${_balanced_hosts}${_bh} "
            ;;
        esac
      done
    fi
  fi

  # TLS interception is REQUIRED for secret substitution: msb only swaps a
  # placeholder for the real value on a connection it can see into (the security
  # docs: "a secret requires intercepted TLS"). Without --tls-intercept the USAi
  # placeholder would be sent literally and rejected. The interception CA is
  # auto-trusted in the guest, so no extra CA install is needed (verified: plain
  # HTTPS to an intercepted host returns 200). Toggle off only if a deployment
  # cannot use interception (secrets then won't substitute).
  #
  # On msb 0.7.3+ that toggle costs more than secret substitution. Upstream turned
  # `--net-strict` on by default there: a HOSTNAME allow rule is only honored when
  # msb can inspect the request authority, so non-intercepted HTTPS fails closed
  # when only a hostname rule permits it. Every rule acq emits for the balanced and
  # strict tiers is hostname-based, so disabling interception on 0.7.3+ makes those
  # hosts unreachable outright rather than merely unsubstituted. Left as the user's
  # call (the knob exists for deployments that cannot intercept), but the escape is
  # msb's own `--net-strict=false`, not anything acq can decide for them. See
  # docs/BACKEND_GUIDE.md (balanced egress).
  if [ -z "${ACQ_MSB_NO_TLS_INTERCEPT:-}" ]; then
    create_flags+=(--tls-intercept)

    # When interception is on and a corporate proxy genuinely terminates an
    # endpoint, msb's host-side proxy must trust the corporate root on its
    # UPSTREAM leg (defense-in-depth; see _acq_msb_upstream_ca_flags_into and
    # docs/KNOWN_FAILURE_MODES.md §30). Emitted only alongside --tls-intercept:
    # with interception off there is no upstream leg to verify.
    local _upstream_ca=()
    _acq_msb_upstream_ca_flags_into _upstream_ca
    [ "${#_upstream_ca[@]}" -gt 0 ] && create_flags+=("${_upstream_ca[@]}")
  fi

  # Guest DNS: host resolvers unless overridden; rebind protection off on ZPA
  # hosts (auto), or as forced. Create-time only: an existing sandbox keeps its
  # DNS config until recreated. See the ACQ_MSB_DNS_* notes.
  if [ -n "$ACQ_MSB_DNS_NAMESERVER" ]; then
    create_flags+=(--dns-nameserver "$ACQ_MSB_DNS_NAMESERVER")
  fi
  case "$ACQ_MSB_DNS_REBIND_PROTECTION" in
    1) ;;
    0) create_flags+=(--no-dns-rebind-protection) ;;
    *)
      if _acq_msb_host_resolvers_in_cgnat; then
        echo "acq(msb): host resolvers are in 100.64/10 (ZPA); disabling guest DNS rebind protection so split-horizon names resolve" >&2
        create_flags+=(--no-dns-rebind-protection)
      fi ;;
  esac

  # Guest RAM / vCPU. msb defaults to 512 MiB / 1 vCPU — too small for a Node.js
  # agent TUI (opencode), which the guest OOM-kills on launch (prints "Killed";
  # the microVM has no swap). Pass a generous default (tunable via ACQ_MSB_MEMORY
  # / ACQ_MSB_CPUS; empty = omit and use msb's own default). The memory value is
  # validated to msb's SIZE grammar (digits with optional single-char G/M/g/m
  # suffix) so a stray value can't smuggle another flag; cpus must be a positive
  # integer.
  if [ -n "$ACQ_MSB_MEMORY" ]; then
    case "$ACQ_MSB_MEMORY" in
      *[!0-9GMgm.]*|"")
        echo "acq(msb): warning: ignoring invalid ACQ_MSB_MEMORY='$ACQ_MSB_MEMORY'" \
             "(expected e.g. 4G, 4096, 512M)." >&2
        ;;
      *)
        create_flags+=(--memory "$ACQ_MSB_MEMORY")
        ;;
    esac
  fi
  if [ -n "$ACQ_MSB_CPUS" ]; then
    case "$ACQ_MSB_CPUS" in
      *[!0-9]*|0|"")
        echo "acq(msb): warning: ignoring invalid ACQ_MSB_CPUS='$ACQ_MSB_CPUS'" \
             "(expected a positive integer)." >&2
        ;;
      *)
        create_flags+=(--cpus "$ACQ_MSB_CPUS")
        ;;
    esac
  fi

  # Translate the caller's workspace path(s) into --volume mounts.
  #
  # CONTRACT (matches sbx semantics — see docs/CONCEPTS.md "Multiple
  # Workspaces"): every workspace positional after the agent is mounted at its
  # SAME absolute path inside the guest (all workspaces appear inside the
  # sandbox at their absolute host paths). A trailing `:ro` marks that mount
  # read-only. `acq run opencode ~/app ~/lib:ro` therefore mounts ~/app rw and
  # ~/lib ro, each at its own host path.
  #
  # STARTING DIRECTORY (ACQ_MSB_GUEST_WORKSPACE, consumed by attach): the FIRST
  # workspace positional is the "primary" — the agent starts there — regardless
  # of how many mounts are given (docs/CONCEPTS.md: the primary workspace is the
  # first path and the agent starts there). ACQ_MSB_WORKSPACE overrides it.
  #
  # Why mount at the host path (not remapped under /home/agent): `msb create`
  # performs the mount at create time, BEFORE acq can create the `agent` user and
  # /home/agent (that happens post-create, once the guest is exec-ready). A plain
  # base override (e.g. node:22-bookworm) has no /home/agent, so mounting into it
  # failed with
  # "mount ...: Not a directory (os error 20)". Mounting at the host's own
  # absolute path sidesteps the ordering problem and matches sbx. NOTE: msb also
  # cannot mount a SYMLINKED host path (e.g. macOS $TMPDIR under /var ->
  # /private/var); each path is canonicalized below before the mount.
  local _ws_recs=() wline
  while IFS= read -r wline; do
    [ -n "$wline" ] && _ws_recs+=("$wline")
  done <<EOF
$(workspace_paths "$@")
EOF

  # Neutral --clone (ADR-0027): the PRIMARY workspace mounts a managed scratch
  # clone instead of the real checkout (see _acq_msb_clone_setup above).
  # Secondaries are untouched. Fail before any backend call: a create that
  # cannot honor --clone must not produce a sandbox with the real path rw.
  local _clone_src=""
  if [ "${ACQ_CLONE:-0}" = "1" ]; then
    if [ "${#_ws_recs[@]}" -eq 0 ]; then
      echo "acq(msb): error: --clone requires a workspace path (the repo to clone)." >&2
      return 1
    fi
    local _primary="${_ws_recs[0]}"
    case "$_primary" in *:ro)
      echo "acq(msb): error: --clone requires a writable primary workspace; '${_primary}' is read-only." >&2
      echo "acq(msb):   Drop ':ro' — the agent works on a disposable clone; the real checkout is untouched." >&2
      return 1 ;;
    esac
    # Validate EVERY workspace path before creating the scratch clone: a
    # failure past this point would leak the scratch + remote, and the
    # corrected re-run would then be refused as possibly holding unfetched work.
    local _wchk
    for _wchk in "${_ws_recs[@]}"; do
      _wchk="${_wchk%:ro}"
      if [ ! -d "$_wchk" ]; then
        echo "acq(msb): error: workspace path does not exist on the host: $_wchk" >&2
        echo "acq(msb):   msb cannot mount a nonexistent host path. Create it first." >&2
        return 1
      fi
    done
    if ! _acq_msb_clone_setup "$name" "$_primary"; then
      return 1
    fi
    _clone_src="$_ACQ_MSB_CLONE_DIR"
    _ACQ_MSB_ATTEMPT_CLONE="$_clone_src"
  fi

  ACQ_MSB_GUEST_WORKSPACE=""
  local _wi _wspec _wpath _wro _wsrc _whost _first_record _first_guest="" _first_host="" _fwd_ws=""
  for _wi in ${_ws_recs[@]+"${!_ws_recs[@]}"}; do
    _wspec="${_ws_recs[$_wi]}"
    # Split an optional trailing ":ro" (read-only) marker from the path.
    _wro=""
    case "$_wspec" in
      *:ro) _wpath="${_wspec%:ro}"; _wro=":ro" ;;
      *)    _wpath="$_wspec" ;;
    esac
    if [ ! -d "$_wpath" ]; then
      echo "acq(msb): error: workspace path does not exist on the host: $_wpath" >&2
      echo "acq(msb):   msb cannot mount a nonexistent host path. Create it first." >&2
      return 1
    fi
    # Canonicalize to the real, symlink-free path before mounting. msb cannot
    # mount a symlinked host path (verified on 0.6.6: a macOS $TMPDIR path under
    # the /var -> /private/var symlink fails to start with
    # "mount ...: Not a directory (os error 20)", even mapped to a shallow guest
    # target). Resolving to /private/var/... lets the mount succeed. Falls back
    # to the original path if it cannot be resolved.
    if command -v canonicalize_path >/dev/null 2>&1; then
      _wpath=$(canonicalize_path "$_wpath")
    fi
    # Mount at the same absolute path in the guest (sbx-parity), preserving :ro.
    # Under --clone, the PRIMARY's mount SOURCE is the scratch clone while the
    # guest path stays the original — the agent's cwd, kits, and docs behave
    # exactly as in a non-clone run (verified msb 0.6.15 mounts src != dst).
    #
    # The spec is HOST:GUEST with the two sides in DIFFERENT forms (ADR-0029):
    # the host side is what native msb resolves on this machine (host_path →
    # drive form under MSYS), the guest side is the POSIX path the Linux microVM
    # uses (canonicalize_path). A single value for both is the bug this fixes.
    _wsrc="$_wpath"
    if command -v host_path >/dev/null 2>&1; then
      _first_record=$(host_path "$_wpath")
    else
      _first_record="$_wpath"
    fi
    if [ -z "$_first_guest" ]; then
      _first_guest="$_wpath"
      _first_host="$_first_record"
    fi
    [ -n "$_clone_src" ] && [ "$_wi" -eq 0 ] && _wsrc="$_clone_src"
    if command -v host_path >/dev/null 2>&1; then
      _whost=$(host_path "$_wsrc")
    else
      _whost="$_wsrc"
    fi
    create_flags+=(--volume "${_whost}:${_wpath}${_wro}")
    # Writable mounts, for the forwarded-socket check (ADR-0021): the guest path
    # and, under --clone, the scratch source actually mounted.
    if [ -z "$_wro" ]; then
      _fwd_ws="${_fwd_ws}${_wpath}
"
      [ "$_wsrc" = "$_wpath" ] || _fwd_ws="${_fwd_ws}${_wsrc}
"
    fi
    acq_debug "msb volume: ${_whost} (host) -> ${_wpath}${_wro} (guest)"
  done

  # Decide the agent's starting directory (recorded for attach). Explicit
  # override wins; otherwise the FIRST (primary) workspace, matching sbx. The
  # override arrives in whatever vocabulary the operator's shell uses, so it
  # must be canonicalized to the POSIX guest form exactly like a mounted
  # workspace (ADR-0029); recording a raw `C:/Users/me/proj` would put a
  # drive-form path in the marker and later in `-w`.
  if [ -n "${ACQ_MSB_WORKSPACE:-}" ]; then
    if command -v canonicalize_path >/dev/null 2>&1; then
      ACQ_MSB_GUEST_WORKSPACE=$(canonicalize_path "$ACQ_MSB_WORKSPACE")
    else
      ACQ_MSB_GUEST_WORKSPACE="$ACQ_MSB_WORKSPACE"
    fi
  elif [ -n "$_first_guest" ]; then
    ACQ_MSB_GUEST_WORKSPACE="$_first_guest"
  fi

  # Guest-visible workspace markers identify the primary path and clone status.
  # ACQ_WORKSPACE names the primary's guest path; ACQ_CLONE=1 marks it as the
  # disposable clone. A kit that must write into the clone and never the real
  # checkout keys on these instead of a mount-type heuristic (which the
  # emulation above defeats by design: the scratch mounts exactly like a
  # passthrough). `msb create --env` reaches every exec/attach session and
  # survives a native restart (verified msb 0.6.17), so no kit-env plumbing.
  # --env is used unconditionally: it predates the 0.6.9 floor (`-e, --env` in
  # the CLI's shared sandbox options at that tag), so no version gate is needed.
  if [ -n "$_first_guest" ]; then
    create_flags+=(--env "ACQ_WORKSPACE=${_first_guest}")
    [ -n "$_clone_src" ] && create_flags+=(--env ACQ_CLONE=1)
  fi

  # Host ssh-agent / socket forwarding (ADR-0021). Translate the neutral
  # host-socket forwards into msb `--vsock HOST:PORT/KIND` create flags. Gated on
  # msb >= 0.6.9; a lower version warns once and skips (forwarding is opt-in
  # convenience, never a hard failure). A socket inside a writable workspace
  # mount is refused (_fwd_ws, collected in the mount loop above).
  local _vsock_flags=()
  _acq_msb_vsock_flags_into _vsock_flags "$name" "$_fwd_ws" "${create_flags[@]}" || return 1
  [ "${#_vsock_flags[@]}" -gt 0 ] && create_flags+=("${_vsock_flags[@]}")

  # Preserve the existing trusted host-config mount used by read-only startup
  # kit files and host-authoritative lifecycle state.
  local _hcfg_dir _hcfg_host
  _hcfg_dir=$(acq_host_config_dir msb "$name") || return 1
  mkdir -p "$_hcfg_dir" || return 1
  chmod 711 "$_hcfg_dir" || return 1
  # Canonicalize to the real, symlink-free path before mounting. msb cannot
  # mount a symlinked host path (same constraint as the workspace mount above,
  # diagnosed at lines 3574-3579). On macOS the config dir sits under
  # $HOME/.local/state/acq/..., which on some installs resolves through the
  # /var -> /private/var alias (e.g. when $HOME or XDG_STATE_HOME itself lies
  # under /var/folders/...); passing the un-resolved path causes msb to fail
  # with "mount ...: Not a directory (os error 20)". Resolving to the canonical
  # /private/... form fixes it. Require the trusted provider-input canonicalizer
  # and fail closed if it is unavailable; do not follow arbitrary user symlinks.
  command -v _acq_provider_input_canonical_path >/dev/null 2>&1 || {
    echo "acq(msb): error: trusted host-path canonicalizer is unavailable." >&2
    return 1
  }
  _hcfg_dir=$(_acq_provider_input_canonical_path "$_hcfg_dir") || return 1
  if command -v host_path >/dev/null 2>&1; then
    _hcfg_host=$(host_path "$_hcfg_dir") || return 1
  else
    _hcfg_host="$_hcfg_dir"
  fi
  create_flags+=(--volume "${_hcfg_host}:${ACQ_HOST_CONFIG_GUEST_DIR}:ro")

  # Provider metadata has its own guest mount. It must never expose the shared
  # host config directory, which contains workspace, SSH, and kit state.
  local _provider_mount
  _provider_mount=$(acq_provider_input_msb_mount "$name" "$_provider_generation") || {
    _acq_msb_cleanup_uncreated_attempt
    return 1
  }
  create_flags+=(--volume "$_provider_mount")
  create_flags+=(--env "ACQ_PROVIDER_INPUT_ROOT=$(acq_provider_input_guest_root msb "$name" "$_provider_generation")")

  # Credentials: read from the acq-owned secret store (keychain/file), scoped to
  # this sandbox first, then global. The real value is read into a TRANSIENT env
  # var (never argv, never the kit spec) and bound with `msb --secret ENV@HOST`,
  # which puts a PLACEHOLDER ($MSB_<env>) in the guest and swaps in the real value
  # on the wire to the allowed host (requires --tls-intercept, set above). The
  # real value never enters the guest.
  #
  # SCOPE:
  #   - USAi: bind USAI_API_KEY@api.gsa.usai.gov ONLY. The USAi provider sends the
  #     key as an `Authorization: Bearer` header, which msb substitutes correctly.
  #   - GitHub: bind GITHUB_TOKEN@github.com,api.github.com,codeload.github.com.
  #     msb substitutes the token on the wire for both REST API calls and HTTPS
  #     git transport, so private tarball fetches, clones, and pushes can
  #     authenticate without the real token entering the guest.
  #
  # The resolve+export+flag-collect is shared with the resume path
  # (acq_backend_start) via _acq_msb_bind_secrets_into so create and start always
  # bind the identical set. It exports each real value into a TRANSIENT env var
  # (recorded in _secret_env_names) and appends the matching `--secret ENV@HOST`
  # flags to create_flags; we unset the env vars right after `msb create` reads
  # them.
  local _secret_env_names=()   # env vars we set transiently, cleared after create
  if ! _acq_msb_bind_secrets_into create_flags _secret_env_names "$name"; then
    local _failed_name
    for _failed_name in ${_secret_env_names[@]+"${_secret_env_names[@]}"}; do unset "$_failed_name"; done
    echo 'acq(msb): cannot resolve safe credential bindings; sandbox not created.' >&2
    return 1
  fi

  # Create the sandbox (detached; msb create boots in the background).
  # NOTE: acq runs under `set -euo pipefail`, so capture the status with
  # `|| _create_rc=$?` — a bare `msb create; local rc=$?` would abort the
  # function on failure BEFORE the error block and the transient-secret scrub
  # below ever run.
  acq_debug "msb create --name $name ${create_flags[*]} $_msb_image"
  local _create_rc=0 _create_pid
  local _create_output="" _create_output_file
  acq_debug "msb create: invoking (this returns fast; guest boots in background)"
  acq_spin_start "Creating sandbox '$name'"
  _ACQ_MSB_CREATE_STARTED=1
  _create_output_file=$(mktemp "$(acq_tmp_dir)/acq-msb-create.XXXXXX") || return 1
  # Inline the env assignment so the fork exec-optimizes into the actual msb binary
  # (or test-stub script), making $! the backend executable's own PID.  An extra
  # shell wrapper (_acq_msb_cli) would interpose another fork level, leaving the
  # real binary as an unreachable grandchild that survives TERM to the wrapper.
  acq_backend_check_version
  MSYS2_ARG_CONV_EXCL='*' msb create --name "$name" "${create_flags[@]}" "$_msb_image" >"$_create_output_file" 2>&1 &
  _create_pid=$!
  _acq_provider_input_guardian_register_if_active "$_create_pid" || { kill "$_create_pid" 2>/dev/null || true; wait "$_create_pid" 2>/dev/null || true; rm -f -- "$_create_output_file"; return 1; }
  wait "$_create_pid" || _create_rc=$?
  _create_output=$(cat "$_create_output_file"); rm -f -- "$_create_output_file"
  acq_spin_stop "Creating sandbox '$name'"
  [ -z "$_create_output" ] || printf '%s\n' "$_create_output" >&2
  if [ "$_create_rc" -ne 0 ] && [ "$_msb_image_source" = "agent-default" ] \
     && _acq_msb_image_not_found_error "$_create_output" \
     && _acq_msb_confirm_absent "$name"; then
    echo "acq(msb): agent-specific image '$_msb_image' was not found;" >&2
    echo "acq(msb):   falling back to '$_ACQ_MSB_DEFAULT_IMAGE'." >&2
    _msb_image="$_ACQ_MSB_DEFAULT_IMAGE"
    _msb_image_source="builtin-default"
    _create_rc=0
    _create_output=""
    acq_debug "msb create --name $name ${create_flags[*]} $_msb_image"
    acq_spin_start "Creating sandbox '$name'"
    _create_output_file=$(mktemp "$(acq_tmp_dir)/acq-msb-create.XXXXXX") || return 1
    # Same inline-env pattern as above: expose the msb executable PID directly.
    acq_backend_check_version
    MSYS2_ARG_CONV_EXCL='*' msb create --name "$name" "${create_flags[@]}" "$_msb_image" >"$_create_output_file" 2>&1 &
    _create_pid=$!
    _acq_provider_input_guardian_register_if_active "$_create_pid" || { kill "$_create_pid" 2>/dev/null || true; wait "$_create_pid" 2>/dev/null || true; rm -f -- "$_create_output_file"; return 1; }
    wait "$_create_pid" || _create_rc=$?
    _create_output=$(cat "$_create_output_file"); rm -f -- "$_create_output_file"
    acq_spin_stop "Creating sandbox '$name'"
    [ -z "$_create_output" ] || printf '%s\n' "$_create_output" >&2
  fi
  acq_debug "msb create: returned rc=${_create_rc}"
  # Clear the transient secret env vars immediately after create reads them
  # (runs on both success and failure so the exported key never lingers).
  local _ev
  for _ev in ${_secret_env_names[@]+"${_secret_env_names[@]}"}; do
    unset "$_ev"
  done
  # Remove the staged startup-script host file(s) now that `msb create` has read
  # the --script-path body (ADR-0017). Runs on success and failure so kit content
  # never lingers in the private staging dir. The registration lives in the
  # sandbox; the host copy is transient (mirrors the transient-secret scrub).
  # ACQ_MSB_KEEP_STARTUP_STAGE=1 preserves the file (used by the offline test
  # harness to inspect the generated body; never set in normal operation).
  local _sf
  for _sf in ${_ACQ_MSB_STARTUP_STAGE_FILES[@]+"${_ACQ_MSB_STARTUP_STAGE_FILES[@]}"}; do
    [ -n "${ACQ_MSB_KEEP_STARTUP_STAGE:-}" ] || rm -f "$_sf" 2>/dev/null || true
  done
  [ -n "${ACQ_MSB_KEEP_STARTUP_STAGE:-}" ] || _ACQ_MSB_STARTUP_STAGE_FILES=()
  if [ "$_create_rc" -ne 0 ]; then
    _acq_msb_ssh_agent_link_remove "$name"
    echo "acq(msb): error: 'msb create' failed for '$name'." >&2
    echo "acq(msb):   flags: ${create_flags[*]}" >&2
    echo "acq(msb):   image: $_msb_image" >&2
    # Targeted registry-auth / local-import hint for the SPECIFIC image host
    # (registry-agnostic — not limited to a few hardcoded hosts). The raw msb
    # stderr above is printed by msb itself; this adds the acq remediation.
    if command -v acq_registry_auth_hint >/dev/null 2>&1; then
      acq_registry_auth_hint msb "$_msb_image"
    fi
    echo "acq(msb):   (re-run with ACQ_DEBUG=1 for the full command trace)" >&2
    if _acq_msb_confirm_absent "$name"; then
      # A confirmed absence proves this attempt never created a sandbox. Only
      # then is it safe to remove this attempt's scratch clone and generation.
      _acq_msb_cleanup_uncreated_attempt
    fi
    return 1
  fi

  # msb create returned success. Its async readiness can still fail, but the
  # backend may own a live or inspectable sandbox, so preserve this attempt.
  _ACQ_MSB_ATTEMPT_ACTIVE=""

  # A same-named sandbox removed outside acq can leave host state behind. Clear
  # instance-scoped values as soon as this create is known to have produced a
  # fresh instance, so a stale ro-host-config record cannot survive a boot that
  # never becomes exec-ready; replacement values are recorded further below.
  acq_host_config_clear_instance_state msb "$name"

  # CRITICAL: `msb create` returns 0 even when the sandbox later FAILS TO START
  # (e.g. a bad mount): the boot is asynchronous. So a zero rc from create does
  # NOT mean the sandbox is usable. The ONLY reliable readiness signal is that
  # `msb exec` works. Treat a non-ready sandbox as a HARD provision failure —
  # otherwise kit application (and every downstream check) runs against a
  # sandbox that isn't really up, which looks like success but silently isn't.
  acq_debug "msb provision: waiting for exec-ready ($name)"
  acq_spin_start "Waiting for the sandbox to finish booting"
  if ! _acq_msb_wait_for_exec_ready "$name"; then
    acq_spin_stop "Waiting for the sandbox to finish booting"
    echo "acq(msb): error: sandbox '$name' did not become exec-ready within" >&2
    echo "acq(msb):   ${ACQ_MSB_EXEC_READY_TIMEOUT}s. 'msb create' returns 0 even when the" >&2
    echo "acq(msb):   sandbox VM fails to START (async boot) — a bad mount, image, or host" >&2
    echo "acq(msb):   virtualization issue. Diagnose with:" >&2
    echo "acq(msb):     msb logs --source system $name" >&2
    echo "acq(msb):     msb list          # is it running?" >&2
    echo "acq(msb):   (re-run with ACQ_DEBUG=1 for the create command trace.)" >&2
    # Leave the sandbox in place for inspection; caller decides whether to rm.
    return 1
  fi
  acq_spin_stop "Waiting for the sandbox to finish booting"
  acq_debug "msb provision: exec-ready OK ($name)"

  if ! _acq_provider_input_publish "$(acq_provider_input_root msb "$name")" "$_provider_generation" "$_provider_python"; then
    echo "acq(msb): error: sandbox '$name' was created but provider inputs could not be published." >&2
    return 1
  fi

  # Host-recorded create fact for ADR-0035 Mechanism 2: the create passed the
  # host-config :ro volume flag and the sandbox became exec-ready. This does not
  # prove the guest mount works. Written only here so a failed create records
  # nothing; heal consults this key instead of a guest probe. A write failure
  # leaves it absent (the safe legacy path).
  acq_host_config_write msb "$name" ro-host-config 1 || \
    echo "acq(msb): warning: could not record the read-only host-config mount for '$name'; readonly kit files will use the guest-copy compatibility path." >&2

  # Verify the kits' runtime prerequisites are present in the base image
  # (node/git/curl/update-ca-certificates). We do NOT install them: the kit
  # net-rules lock egress to the kits' own hosts, so a package mirror is
  # unreachable during provision. Missing tools => a clear, actionable warning.
  acq_debug "msb provision: checking prereqs ($name)"
  _acq_msb_check_prereqs "$name"
  acq_debug "msb provision: prereqs checked ($name)"

  # Ensure the `agent` user with HOME=/home/agent exists AND that /home/agent is
  # writable by it. The pinned kits stage files under /home/agent and run startup
  # commands as that user (the sbx agent template guarantees this user, and so
  # does the default image). A plain OCI base override (e.g. node:22-bookworm) has
  # no `agent` user — and uid 1000 is already taken there — so acq creates `agent`
  # (any uid) and chowns its home. On the default image `agent` already exists, so
  # the ensure step short-circuits. A failure here is FATAL: a root-owned
  # /home/agent silently breaks every agent-user kit (playbook fetch, usai merge),
  # which is exactly how the playbook stopped fetching. Abort provision rather
  # than degrade silently.
  acq_debug "msb provision: ensuring agent user ($name)"
  acq_spin_start "Preparing the agent user"
  if ! _acq_msb_ensure_agent_user "$name"; then
    acq_spin_stop
    echo "acq(msb): error: agent-user setup failed for '$name'; aborting provision." >&2
    return 1
  fi
  acq_spin_stop "Preparing the agent user"
  acq_debug "msb provision: agent user ready ($name)"

  # Record which agent this sandbox runs, so acq_backend_attach (which only gets
  # the sandbox name) knows what to launch — the sbx equivalent is that
  # `sbx run --name` re-launches the agent baked in at create. Store the value on
  # the host so a passwordless-sudo guest cannot change which binary acq launches.
  case "$agent" in
    *[!a-z-]*) : ;;  # defensive: never record an odd token
    *) acq_host_config_write msb "$name" agent "$agent" || true ;;
  esac

  # Record the guest workspace path too. attach only gets the sandbox NAME, so it
  # cannot recompute the host→guest mapping (which now mirrors the host path);
  # persist it so a name-only re-attach cds into the right place. The path was
  # validated as an existing host dir above; guard the charset before it enters a
  # host config key.
  if [ -n "$ACQ_MSB_GUEST_WORKSPACE" ]; then
    case "$ACQ_MSB_GUEST_WORKSPACE" in
      # Guest-side paths are POSIX (canonicalize_path, ADR-0029), so the
      # conservative charset holds; only a literal ' would break the quoting.
      *[!A-Za-z0-9._/-]*)
        acq_debug "msb: not recording unsafe guest workspace path: $ACQ_MSB_GUEST_WORKSPACE" ;;
      *)
        acq_host_config_write msb "$name" workspace "$ACQ_MSB_GUEST_WORKSPACE" || true ;;
    esac
  fi

  # Apply each kit's files + commands. Best-effort per kit: a single kit that
  # fails to fully apply (e.g. a transient `msb copy` verify failure) must NOT
  # abort provision under `set -e` and leave an already-created, agent-installed
  # sandbox half-configured with no diagnostic. Warn and continue — the kits are
  # individually non-fatal (the playbook kit already self-heals on next start),
  # matching acq_backend_ensure_kits_applied's best-effort heal loop. Each kit's
  # commands get the merged env from the pre-pass above.
  local kd _kit_index _generic_opencode_kit_applied=0
  acq_spin_start "Applying configuration kits"
  _acq_msb_reset_kit_env "$name"
  for _kit_index in "${!kitdirs[@]}"; do
    kd="${kitdirs[$_kit_index]}"
    kitref="${kits[$_kit_index]}"
    acq_debug "msb provision: applying kit dir $kd ($name)"
    if _acq_msb_apply_kit_dir "$name" "$kd" _merged_kit_env; then
      acq_debug "msb provision: applied kit dir $kd ($name)"
      if [ "$kitref" = "$_generic_opencode_kit" ]; then
        _generic_opencode_kit_applied=1
      fi
    else
      if [ "$kitref" = "$_generic_opencode_kit" ]; then
        acq_spin_stop "Applying configuration kits"
        echo "acq(msb): error: required OpenCode kit did not fully apply for '$name'." >&2
        echo "          Removing the new sandbox because its generic image has no OpenCode binary." >&2
        _acq_backend_terminate_unlocked "$name" >/dev/null 2>&1 || \
          echo "acq(msb): warning: could not remove '$name'; run 'acq rm $name' before retrying." >&2
        return 1
      fi
      echo "acq(msb): warning: kit did not fully apply: $kd" >&2
      echo "acq(msb):   the sandbox is up; re-run 'acq run' to re-apply, or inspect with ACQ_DEBUG=1." >&2
    fi
  done
  acq_spin_stop "Applying configuration kits"
  if [ "$_msb_image_source" = "generic-opencode-default" ] \
      && { [ "$_generic_opencode_kit_applied" != 1 ] \
        || ! acq_host_config_write msb "$name" generic-opencode generic-opencode; }; then
    echo "acq(msb): error: could not record completed generic OpenCode state for '$name'." >&2
    echo "          Removing the new sandbox to avoid an unpinned postinstall fallback." >&2
    _acq_backend_terminate_unlocked "$name" >/dev/null 2>&1 || \
      echo "acq(msb): warning: could not remove '$name'; run 'acq rm $name' before retrying." >&2
    return 1
  fi
  acq_debug "msb provision: all kits applied; provision complete ($name)"

  # Start the in-guest socat bridge for the host ssh-agent forward (ADR-0021).
  # The --vsock route only exposes the host socket at guest AF_VSOCK CID 2:PORT;
  # git/ssh speak a unix socket path, so socat bridges the two. Only starts when
  # forwarding is active AND socat is present in the guest (checked first so a
  # missing socat is a clear warning, not a broken bridge). Fail-soft.
  _acq_msb_check_socat "$name" && _acq_msb_start_ssh_agent_bridge "$name"

  # Record host-side bundle provenance now the built-in bundle is applied.
  # Best-effort: a provenance write failure never affects the
  # sandbox. Reached only when provision did not abort earlier under set -e.
  acq_provenance_write msb "$name" "$agent" || true
  acq_workspace_record_write msb "$name" "$_first_host" || true

  # Persist the CLI (`--kit`) and extra (ACQ_EXTRA_KITS) kit refs so a later
  # `acq start`/`acq restart` can reload them and re-run their startup services
  # (see acq_cli_kits_write). Without this, a resume heals only the built-ins +
  # whatever ACQ_EXTRA_KITS the resume shell happens to export, leaving a
  # `--kit` kit's supervised daemon dead (ports mapped, nothing listening).
  # Best-effort; never affects the sandbox.
  acq_cli_kits_write msb "$name" || true
}

# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# _acq_msb_ensure_agent_user NAME — satisfy the sbx/Docker base-image contract
# ---------------------------------------------------------------------------
# sbx's agent templates are built on `docker/sandbox-templates:shell-docker`
# (which acq also uses as the default ACQ_MSB_IMAGE), whose PUBLISHED base-image
# requirements are (Docker kit-reference, "Base image requirements"):
#   - a non-root `agent` user at UID 1000 with PASSWORDLESS SUDO
#   - a /home/agent home directory owned by `agent`
#   - HTTP proxy env (HTTP_PROXY/HTTPS_PROXY/NO_PROXY) PRESERVED ACROSS SUDO
#   - the agent binary (baked in, or installed via commands.install)
# The default image satisfies the first three already, so this step is a
# no-op there (`id agent` succeeds, and the sudoers block merely re-asserts
# NOPASSWD, which is harmless). A plain OCI base
# override (e.g. node:22-bookworm, which ships `node` at uid 1000 and no `agent`,
# and no sudoers rule) meets NONE of the first three. The msb adapter therefore
# synthesizes them here so both the kits (which run as `-u 1000`) and the agent
# behave as they do on sbx. Idempotent and re-run on every call; runs fully offline
# (useradd/adduser/sudoers edits need no network). The uid defaults to 1000; if
# 1000 is taken (e.g. by `node` on a plain base), `agent` is created at the next
# free uid and the kits' `-u 1000` commands still map to it by NAME (see
# _acq_msb_exec_command) with HOME exported.
acq_backend_provision() {
  ( local lock rc
    _acq_provider_input_guardian_start || exit 1
    lock=$(acq_provider_input_lock_acquire msb "$1" "$_ACQ_PROVIDER_INPUT_GUARDIAN_PID") || { _acq_provider_input_guardian_stop; exit 1; }
    # Only this shell runs the cleanup, never a child that inherited the traps.
    acq_trap_owner_mark
    trap 'rc=$?; acq_trap_owner_is_self || exit "$rc"; _acq_msb_cleanup_uncreated_attempt; acq_provider_input_lock_release "${lock:-}" || true; _acq_provider_input_guardian_stop; exit "$rc"' EXIT
    trap '_acq_provider_input_signal_exit 129' HUP
    trap '_acq_provider_input_signal_exit 130' INT
    trap '_acq_provider_input_signal_exit 143' TERM
    _acq_backend_provision_unlocked "$@"; rc=$?; exit "$rc" )
}

_acq_msb_ensure_agent_user() {
  local name="$1"
  # Not gated on any recorded marker: the setup below is idempotent and cheap, and
  # a "done" record could only ever say the guest reported a zero exit, which a
  # guest could fake once and so suppress the check forever. Re-running it on every
  # provision and heal keeps the base-image contract verified rather than
  # remembered. No agent-user-ready key is written any more.

  acq_debug "msb: ensuring agent user + /home/agent + passwordless sudo + proxy-preserve in $name"
  # Idempotent, distro-agnostic. If an `agent` user already exists, reuse it
  # (the default image already ships one, so this is the common path).
  # Otherwise create it. NOTE: we do NOT pin uid 1000 — on a plain OCI base
  # override (node:22-bookworm) uid 1000 is already taken by a pre-existing user
  # (`node`), so requesting -u 1000 fails and, worse, can leave /home/agent
  # half-created or root-owned. The kits address the agent BY NAME (our exec
  # translation maps user 1000/agent → `-u agent`), so the uid is irrelevant.
  # What MUST hold is that /home/agent exists and is OWNED BY agent — otherwise
  # every kit command that runs as the agent user (playbook fetch, usai merge)
  # fails with Permission denied. So home creation + ownership is deterministic
  # and its failure is FATAL (previously it was best-effort `|| true`, which
  # silently degraded into a root-owned home and a playbook that never fetched).
  _acq_msb_cli exec "$name" -u 0 -- sh -c '
    set -e
    _acq_created_agent=0
    if id agent >/dev/null 2>&1; then
      :
    elif command -v useradd >/dev/null 2>&1; then
      # Debian/Ubuntu/RHEL. Do NOT request a fixed uid (1000 may be taken); let
      # the tool pick a free uid. -M: do not auto-create home here; we create and
      # chown it explicitly below so ownership is unconditional.
      useradd -M -d /home/agent -s /bin/sh agent
      _acq_created_agent=1
    elif command -v adduser >/dev/null 2>&1; then
      # Alpine/BusyBox.
      adduser -h /home/agent -s /bin/sh -D -H agent
      _acq_created_agent=1
    else
      echo "acq(msb): no useradd/adduser in base image; cannot create agent user" >&2
      exit 1
    fi
    # Home MUST exist and be owned by agent. Not best-effort: a root-owned home
    # breaks every agent-user kit. `id -gn agent` resolves the primary group so
    # chown works whether or not an `agent` group exists. The RECURSIVE chown is
    # reserved for a user acq just created (a plain base can leave a half-created
    # or root-owned home): when the image shipped the agent user it also baked
    # the home ownership, and a write-crawl over a dense baked home (single-user
    # Nix state is thousands of tiny files) grinds the guest disk journal for
    # minutes. The top-level chown and the writability check below still run on
    # every path; they cover the home directory itself, not a root-owned subtree
    # a custom image baked beneath it, which the base-image contract forbids.
    mkdir -p /home/agent
    _agrp=$(id -gn agent 2>/dev/null || echo agent)
    chown "agent:${_agrp}" /home/agent
    if [ "$_acq_created_agent" = 1 ]; then chown -R "agent:${_agrp}" /home/agent; fi
    # Verify writability as the agent user (catches an exotic base where chown
    # "succeeds" but the mount is read-only, etc.). Fatal on failure.
    su agent -s /bin/sh -c "test -w /home/agent" 2>/dev/null \
      || { echo "acq(msb): /home/agent is not writable by the agent user" >&2; exit 1; }

    # Passwordless sudo for agent (base-image requirement). Only if sudo exists;
    # a base without sudo still works for our purposes (kit/agent commands that
    # need root are run by acq as -u 0 directly), so a missing sudo is non-fatal.
    if command -v sudo >/dev/null 2>&1; then
      mkdir -p /etc/sudoers.d
      printf "agent ALL=(ALL) NOPASSWD:ALL\n" > /etc/sudoers.d/90-acq-agent
      chmod 0440 /etc/sudoers.d/90-acq-agent
      # Preserve HTTP proxy env across sudo (base-image requirement). msb sets
      # HTTP_PROXY/HTTPS_PROXY/NO_PROXY for the TLS-intercepting proxy; without
      # env_keep they are stripped on sudo, breaking egress from elevated cmds.
      printf "Defaults env_keep += \"HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy\"\n" \
        > /etc/sudoers.d/91-acq-proxy-env
      chmod 0440 /etc/sudoers.d/91-acq-proxy-env
    fi
  ' || {
    echo "acq(msb): error: could not establish a writable agent home in '$name'." >&2
    echo "acq(msb):   /home/agent must exist and be owned by the 'agent' user — kit" >&2
    echo "acq(msb):   commands that run as agent (playbook fetch, usai merge) fail" >&2
    echo "acq(msb):   otherwise. The default image" >&2
    echo "acq(msb):   (docker/sandbox-templates:shell-docker) provides the agent user +" >&2
    echo "acq(msb):   sudo; if you overrode ACQ_MSB_IMAGE, ensure your image ships them or" >&2
    echo "acq(msb):   a base with useradd/adduser. Re-run with ACQ_DEBUG=1 for details." >&2
    return 1
  }
  _acq_msb_ensure_agent_shell "$name"
}

# _acq_msb_ensure_agent_shell NAME — align the agent's login shell with what
# the image provides. Passwd-driven, the convention sshd / `machinectl
# shell` / toolbox follow: the account database declares the shell, the
# session paths honor it (_acq_msb_agent_passwd_shell). Kits wire the
# interactive environment into ~/.bashrc (rc.d drop-in loops, prompt init),
# which dash never reads, so prefer bash when the image ships it and keep
# /bin/sh otherwise — a stock bash-less image keeps working exactly as today.
# Also writes a Debian-skel-style ~/.profile bridge: a LOGIN bash reads only
# ~/.profile, so without the bridge even `bash -l` skips ~/.bashrc on images
# whose baked home ships no ~/.profile. The bridge also sources kit-owned
# ~/.rc.d/*.sh snippets for bash in deterministic lexical order. The bare
# `export SHELL=/bin/sh` line earlier acq versions appended is removed wherever
# it appears (it stopped a login bash cold); a ~/.profile with any other content
# is left alone (image/user-owned — Debian's own skel already bridges).
# Idempotent and re-run on every provision AND heal, which is what upgrades
# sandboxes created before this setup.
# Fail-soft: a sync failure leaves sessions on the /bin/sh fallback, never blocks
# the run.
_acq_msb_ensure_agent_shell() {
  local name="$1" shell
  # Probe for bash host-side so the target is decided once and threaded to the
  # guest script as a positional arg (never interpolated into the sh -c
  # string). Charset-guard the probe result before it reaches usermod/chsh.
  shell=$({ _acq_msb_cli exec "$name" -u 0 -- sh -c 'command -v bash 2>/dev/null' </dev/null 2>/dev/null || true; } | tr -d '\r\n')
  shell=$(_acq_msb_safe_shell_or_sh "$shell")
  acq_debug "msb: syncing agent login shell to $shell in $name"
  # NOTE: single-quoted `sh -c` string — no single quotes inside (they would
  # close the outer quote). The rc.d-sourcing block IS single-quote-bearing, but
  # it is passed as a positional arg ($2), never interpolated into this string,
  # so its quoting is inert here. `echo`/`printf` write the profile lines.
  #
  # The bridge exports the shell passwd ACTUALLY holds after the sync attempt
  # (re-read into `current`), not the requested target: an image with bash but
  # neither usermod nor chsh keeps /bin/sh in passwd, and SHELL must not lie
  # about the shell sessions really run.
  #
  # The rewrite is bounded to a file acq owns outright: missing/empty, or the
  # marker present AND still just the bridge (the header lines + shared rc-block
  # line count, computed host-side). Lines other tools append below the bridge
  # (rustup et al) must survive the heal, so a marker-plus-appended file is left
  # untouched.
  # The rc.d-sourcing block is the ONE shared bridge text from common.sh
  # (acq_login_profile_rc_block); it is threaded to the guest as $2 so the sbx
  # and msb bridges cannot silently drift (ADR-0030). The guest writes the 3
  # fixed header lines + the shared block via a single here-doc-free `printf`,
  # then re-owns the file to the agent. `_acq_rc_block` is captured host-side so
  # the guest receives it as inert data (never re-expanded on the host).
  local _acq_rc_block
  _acq_rc_block=$(acq_login_profile_rc_block)
  # Rewrite bound: 3 fixed header lines + the shared block's line count. Counted
  # host-side so the "still just the bridge acq owns" heal guard stays exact if
  # the shared block grows (rather than a hard-coded literal that would silently
  # go stale). Appended lines below the bridge (rustup et al) push the total
  # past this bound and are left untouched.
  local _acq_bridge_lines
  _acq_bridge_lines=$(( 3 + $(printf '%s\n' "$_acq_rc_block" | wc -l) ))
  _acq_msb_cli exec "$name" -u 0 -- sh -c '
    set -e
    target="$1"
    rc_block="$2"
    max_lines="$3"
    current=$({ getent passwd agent 2>/dev/null || grep "^agent:" /etc/passwd 2>/dev/null; } | head -n1 | cut -d: -f7)
    if [ "$current" != "$target" ]; then
      if command -v usermod >/dev/null 2>&1; then
        usermod -s "$target" agent
      elif command -v chsh >/dev/null 2>&1; then
        chsh -s "$target" agent
      fi
      current=$({ getent passwd agent 2>/dev/null || grep "^agent:" /etc/passwd 2>/dev/null; } | head -n1 | cut -d: -f7)
    fi
    [ -n "$current" ] || current=/bin/sh
    profile=/home/agent/.profile
    if [ -f "$profile" ]; then
      sed -i "\|^export SHELL=/bin/sh\$|d" "$profile" 2>/dev/null || true
    fi
    if [ ! -s "$profile" ] || { grep -qs acq-login-profile "$profile" && [ "$(wc -l < "$profile")" -le "$max_lines" ]; }; then
      {
        echo "# acq-login-profile: written by acq (rewritten on heal; do not edit this block)."
        echo "export SHELL=$current"
        echo "if [ -n \"\$BASH_VERSION\" ] && [ -f \"\$HOME/.bashrc\" ]; then . \"\$HOME/.bashrc\"; fi"
        printf "%s\n" "$rc_block"
      } > "$profile"
      _agrp=$(id -gn agent 2>/dev/null || echo agent)
      chown "agent:${_agrp}" "$profile"
    fi
  ' sh "$shell" "$_acq_rc_block" "$_acq_bridge_lines" </dev/null >/dev/null 2>&1 || {
    echo "acq(msb): warning: could not sync the agent login shell in '$name';" >&2
    echo "acq(msb):   interactive sessions fall back to /bin/sh." >&2
    return 0
  }
}

# ---------------------------------------------------------------------------
# _acq_msb_check_prereqs NAME — verify kit prerequisites are in the base image
# ---------------------------------------------------------------------------
# The pinned kits assume node/git/curl/update-ca-certificates exist in the guest.
# The default ACQ_MSB_IMAGE (docker/sandbox-templates:shell-docker) provides all
# four. If a custom ACQ_MSB_IMAGE lacks one, warn clearly rather than fail silently later — we do
# NOT apt-install (egress is locked to kit hosts). Skip with
# ACQ_MSB_SKIP_PREREQ_CHECK=1.
_acq_msb_check_prereqs() {
  local name="$1"
  [ -z "$ACQ_MSB_SKIP_PREREQ_CHECK" ] || return 0

  local missing
  missing=$(_acq_msb_cli exec "$name" -- sh -c '
    m=""
    for t in node git curl update-ca-certificates; do
      command -v "$t" >/dev/null 2>&1 || m="$m $t"
    done
    printf "%s" "$m"
  ' 2>/dev/null | tr -d '\r')

  if [ -n "$missing" ]; then
    echo "acq(msb): warning: base image is missing kit prerequisite(s):${missing}." >&2
    echo "acq(msb):   The pinned kits need node, git, curl, update-ca-certificates." >&2
    echo "acq(msb):   The default image (docker/sandbox-templates:shell-docker) provides" >&2
    echo "acq(msb):   them; a custom" >&2
    echo "acq(msb):   ACQ_MSB_IMAGE must too (these are NOT installed at runtime because" >&2
    echo "acq(msb):   kit net-rules lock egress to the kits' hosts). Affected kits may" >&2
    echo "acq(msb):   not fully apply. Set ACQ_MSB_SKIP_PREREQ_CHECK=1 to silence." >&2
  else
    acq_debug "msb prereqs present (node/git/curl/update-ca-certificates) in $name"
  fi
}

# ---------------------------------------------------------------------------
# Host ssh-agent / socket forwarding over msb --vsock (ADR-0021)
# ---------------------------------------------------------------------------

# _acq_msb_vsock_flags_into ARRVAR [NAME] — translate the neutral host-socket
# forwards (common.sh acq_host_socket_forwards) into msb `--vsock HOST:PORT/KIND`
# create flags appended to the named array. Gated on msb >= 0.6.9 (the first
# release with --vsock): a lower version WARNS ONCE and emits nothing, because
# forwarding is opt-in convenience and must never turn a create into a hard
# failure. Sets _ACQ_MSB_SSH_AGENT_FORWARDING=1 when an ssh-agent forward is
# emitted, so provision knows to start the in-guest socat bridge and record the
# persistence marker.
#
# When NAME (the sandbox being created) is given, the automatic ssh-agent route
# is emitted as the per-sandbox MANAGED LINK path rather than the canonical
# agent socket: the link is staged here, pointing at the current agent, and
# re-pointed on every bridge (re)start, so the route survives a host reboot.
# Custom ACQ_FORWARD_HOST_SOCKETS entries keep their canonical path. Without a
# NAME, or when the link cannot be staged, the raw path is used as before.
# WORKSPACES (optional, one path per line) are the writable workspace mounts: a
# forward whose resolved socket lies inside one is refused.
# See ADR-0021.
_acq_msb_vsock_flags_into() {
  local _arr="$1" _name="${2:-}" _fwd_ws="${3:-}" _line _path _port _kind _label _current _ws
  # Collect the forwards first so the version gate only warns when one is asked.
  local _forwards=()
  while IFS= read -r _line; do
    [ -n "$_line" ] && _forwards+=("$_line")
  done <<EOF
$(acq_host_socket_forwards)
EOF
  [ "${#_forwards[@]}" -gt 0 ] || return 0

  _current=$(_acq_msb_version)
  if [ "$(_acq_msb_version_ge "$_current" "$MIN_MSB_VSOCK_VERSION")" -ne 0 ]; then
    echo "acq(msb): host ssh-agent/socket forwarding needs msb >= ${MIN_MSB_VSOCK_VERSION}" \
         "(found ${_current}); skipping. Upgrade msb to forward the host ssh-agent" \
         "into the guest." >&2
    return 0
  fi

  # Validate the whole port set before staging a managed link.
  local _used=' ' _arg _next=0
  if [ "$#" -gt 3 ]; then
    shift 3
    for _arg in "$@"; do
      if [ "$_next" = 1 ]; then
        _port=${_arg##*:}; _port=${_port%%/*}
        while [ "${_port#0}" != "$_port" ] && [ -n "${_port#0}" ]; do _port=${_port#0}; done
        [ -z "$_port" ] || _used="$_used$_port "
      fi
      _next=0
      case "$_arg" in -p|--publish|--port) _next=1 ;; esac
    done
  fi
  for _line in "${_forwards[@]}"; do
    _port=$(printf '%s' "$_line" | cut -f2)
    # Decimal normalization also catches 03552 versus 3552 on bash 3.2.
    while [ "${_port#0}" != "$_port" ]; do _port=${_port#0}; done
    case "$_used" in *" $_port "*)
      echo "acq(msb): forwarded vsock port $_port collides with a published port or another host-socket forward" >&2
      return 1 ;;
    esac
    _used="$_used$_port "
  done

  local _f
  for _f in "${_forwards[@]}"; do
    # Each line is "HOST_PATH<TAB>PORT<TAB>KIND<TAB>LABEL" (see common.sh).
    _path=$(printf '%s' "$_f" | cut -f1)
    _port=$(printf '%s' "$_f" | cut -f2)
    _kind=$(printf '%s' "$_f" | cut -f3)
    _label=$(printf '%s' "$_f" | cut -f4)
    if _ws=$(_acq_msb_fwd_workspace_holding "$_path" "$_fwd_ws"); then
      _acq_msb_fwd_refuse_inside "$_path" "$_label" "$_ws"
      continue
    fi
    if [ "$_label" = "ssh-agent" ] && [ -n "$_name" ]; then
      _path=$(_acq_msb_ssh_agent_route_path "$_name" "$_path")
    fi
    # --vsock names a HOST unix socket, so hand msb the host form (ADR-0029).
    if command -v host_path >/dev/null 2>&1; then
      _path=$(host_path "$_path")
    fi
    eval "$_arr+=(--vsock \"\${_path}:\${_port}/\${_kind}\")"
    if [ "$_label" = "ssh-agent" ]; then
      _ACQ_MSB_SSH_AGENT_FORWARDING=1
      # Make the implicit opt-in a CONSCIOUS choice (ADR-0021 trust-boundary): a
      # user who always exports SSH_AUTH_SOCK (tmux/profile) would otherwise
      # forward their agent into untrusted guest code silently. Print a one-time
      # notice naming the opt-out and the ssh-add -c mitigation (module flag, so
      # it prints once per process even if this helper runs more than once).
      if [ "${_ACQ_MSB_SSH_AGENT_NOTICE_SHOWN:-0}" != "1" ]; then
        _ACQ_MSB_SSH_AGENT_NOTICE_SHOWN=1
        echo "acq(msb): forwarding your host ssh-agent into the guest because SSH_AUTH_SOCK" \
             "is set. Guest code can use every key the agent holds while the sandbox runs;" \
             "unset SSH_AUTH_SOCK to opt out (an existing sandbox is disconnected at its next start or run)," \
             "or run 'ssh-add -c' to confirm each use. See ADR-0021." >&2
      fi
    fi
  done
}

# _acq_msb_fwd_workspace_holding PATH WORKSPACES — print the workspace (one of
# the newline-separated WORKSPACES) that the resolved PATH lies in, and return
# 0; return 1 when it lies in none. Both sides are compared in their physical,
# case-folded form (the workspace checks' helpers in common.sh). A forwarded
# socket must not be a file the sandbox can create or replace through its
# workspace mount.
_acq_msb_fwd_workspace_holding() {
  local _p="$1" _list="$2" _w _fp _fw
  [ -n "$_list" ] || return 1
  _acq_path_case_fold "$(_acq_path_physical "$_p")"; _fp="$_ACQ_PATH_FOLDED"
  while IFS= read -r _w; do
    [ -n "$_w" ] || continue
    _acq_path_case_fold "$(_acq_path_physical "$_w")"; _fw="$_ACQ_PATH_FOLDED"
    if _acq_path_within "$_fp" "$_fw"; then
      printf '%s\n' "$_w"
      return 0
    fi
  done <<EOF
$_list
EOF
  return 1
}

# _acq_msb_fwd_refuse_inside PATH LABEL WORKSPACE — refuse a forwarded socket
# inside a writable workspace, naming where it came from.
_acq_msb_fwd_refuse_inside() {
  local _src="ACQ_FORWARD_HOST_SOCKETS"
  [ "$2" = "ssh-agent" ] && _src="SSH_AUTH_SOCK"
  echo "acq(msb): refusing to forward the socket '$1' ($_src): it is inside the workspace '$3'," \
       "which the sandbox can write." >&2
}

# _acq_msb_recorded_workspace NAME — the sandbox's recorded host workspace (the
# one the refresh checks a forwarded socket against), or nothing.
_acq_msb_recorded_workspace() {
  local _w
  _w=$(acq_workspace_record_read msb "$1" 2>/dev/null | tr -d '\r\n')
  [ -n "$_w" ] || return 0
  if command -v canonicalize_path >/dev/null 2>&1; then
    _w=$(canonicalize_path "$_w")
  fi
  printf '%s\n' "$_w"
}

# _acq_msb_ssh_agent_route_path NAME AGENT_PATH — echo the host path to emit as
# the automatic ssh-agent --vsock route for sandbox NAME: the managed link (NOT
# canonicalized — the link path itself is what must reach msb), staged here to
# point at AGENT_PATH. When no link can be staged, fall back to AGENT_PATH —
# today's route — and say why on stderr (the name cannot carry a link, or the
# link itself could not be created), because that route goes stale when the host
# agent moves and the user should know a recreate will not self-heal.
_acq_msb_ssh_agent_route_path() {
  local _name="$1" _agent="$2" _link _why
  if _link=$(_acq_msb_ssh_agent_link_path "$_name"); then
    if _acq_msb_ssh_agent_link_point "$_link" "$_agent"; then
      printf '%s\n' "$_link"
      return 0
    fi
    _why="the link '$_link' could not be created (is its directory writable, and is nothing else at that path?)"
  else
    _why="the name must use only letters, digits, '_' and '-', not start with '-', and the link path must fit a unix socket address"
  fi
  echo "acq(msb): warning: cannot manage the ssh-agent route for sandbox '$_name':" \
       "$_why. Routing the raw agent socket path, which goes stale when the host" \
       "agent moves (e.g. after a reboot). See ADR-0021." >&2
  printf '%s\n' "$_agent"
}

# _acq_msb_ssh_agent_link_path NAME — echo the managed ssh-agent route link for
# sandbox NAME, or fail (empty, non-zero) when no safe, connectable path exists.
# The name interpolates into a host path handed to `ln`/`rm -f`, so refuse
# anything outside the sandbox-name charset acq itself produces (same rule as
# _acq_msb_ports_pidfile). msb connect()s to the path, so when
# "<dir>/<name>.sock" would overflow sun_path, use a short cksum-derived
# basename instead; if even that does not fit, there is no usable link.
_acq_msb_ssh_agent_link_path() {
  local name="$1" _p _sum
  case "$name" in
    ""|*[!A-Za-z0-9_-]*|-*) return 1 ;;
  esac
  [ -n "$ACQ_MSB_SSH_AGENT_LINK_DIR" ] || return 1   # no state dir: no managed link
  _p="${ACQ_MSB_SSH_AGENT_LINK_DIR}/${name}.sock"
  if [ "$(printf '%s' "$_p" | wc -c | tr -d ' ')" -gt "$ACQ_MSB_SUN_PATH_MAX" ]; then
    _sum=$(printf '%s' "$name" | cksum | cut -d' ' -f1)
    _p="${ACQ_MSB_SSH_AGENT_LINK_DIR}/h${_sum}.sock"
    [ "$(printf '%s' "$_p" | wc -c | tr -d ' ')" -le "$ACQ_MSB_SUN_PATH_MAX" ] || return 1
  fi
  printf '%s\n' "$_p"
}

# _acq_msb_ssh_agent_link_point LINK TARGET — make LINK a symlink to TARGET (an
# existing host unix socket). Atomic: a fresh link is minted beside LINK and
# rename(2)d over it, so a concurrent acq invocation (or msb dialing the route
# mid-swap) never observes a missing link. Refuses to clobber anything at LINK
# that is not a symlink. Returns non-zero when LINK does not end up at TARGET.
_acq_msb_ssh_agent_link_point() {
  local link="$1" target="$2" tmp
  [ -S "$target" ] || return 1
  if [ -e "$link" ] && [ ! -L "$link" ]; then return 1; fi
  _acq_msb_ssh_agent_link_dir_ok "$(dirname "$link")" || return 1
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$target" ]; then return 0; fi
  # A link that currently resolves to a directory would make `mv` descend into
  # it; drop it first (pathological, never produced by acq).
  [ -L "$link" ] && [ -d "$link" ] && _acq_msb_ssh_agent_link_unlink "$link"
  tmp="${link}.tmp.$$"
  _acq_msb_ssh_agent_link_unlink "$tmp" 2>/dev/null
  # `[ -L "$tmp" ]` guards hosts whose `ln -s` copies instead of linking (MSYS
  # without native symlinks): a copied socket would be a dead route.
  if ln -s "$target" "$tmp" 2>/dev/null && [ -L "$tmp" ] && mv -f "$tmp" "$link" 2>/dev/null; then
    return 0
  fi
  _acq_msb_ssh_agent_link_unlink "$tmp" 2>/dev/null
  return 1
}

# _acq_msb_ssh_agent_link_dir_ok DIR — create the link directory DIR as 0700, or
# accept it only as this user's own real directory (checked without following a
# symlink at DIR). Returns non-zero when DIR cannot be used.
_acq_msb_ssh_agent_link_dir_ok() {
  local dir="$1" parent
  parent=$(dirname "$dir")
  mkdir -p "$parent" 2>/dev/null || return 1
  [ -d "$parent" ] && [ ! -L "$parent" ] && [ -O "$parent" ] || return 1
  if [ ! -e "$dir" ] && [ ! -L "$dir" ]; then
    mkdir -m 700 "$dir" 2>/dev/null || [ -d "$dir" ] || return 1
  fi
  [ -d "$dir" ] && [ ! -L "$dir" ] && [ -O "$dir" ] || return 1
  chmod 700 "$dir" 2>/dev/null || return 1
  return 0
}

# Read-only guard for every managed-link mutation. Missing directories are
# harmless (creation checks them separately); existing ones must be trusted.
_acq_msb_ssh_agent_link_dirs_trusted() {
  local dir="$1" d
  _ACQ_MSB_SSH_AGENT_UNSAFE_DIR=""
  for d in "$(dirname "$dir")" "$dir"; do
    if [ ! -e "$d" ] && [ ! -L "$d" ]; then continue; fi
    if [ ! -d "$d" ] || [ -L "$d" ] || [ ! -O "$d" ]; then
      _ACQ_MSB_SSH_AGENT_UNSAFE_DIR="$d"
      return 1
    fi
  done
  return 0
}

_acq_msb_ssh_agent_link_access_ok() {
  _acq_msb_ssh_agent_link_dirs_trusted "$(dirname "$1")" && return 0
  echo "acq(msb): warning: unsafe ssh-agent route directory '$_ACQ_MSB_SSH_AGENT_UNSAFE_DIR';" \
       "leaving the link untouched and skipping the bridge. Fix or remove '$_ACQ_MSB_SSH_AGENT_UNSAFE_DIR'." >&2
  return 1
}

_acq_msb_ssh_agent_link_unlink() {
  _acq_msb_ssh_agent_link_dirs_trusted "$(dirname "$1")" || return 1
  rm -f "$1"
}

# _acq_msb_ssh_agent_link_refresh NAME [RELINK] — re-point sandbox NAME's managed
# route link at the CURRENT host SSH_AUTH_SOCK. Runs before every bridge
# (re)start (provision, acq_backend_start, running re-attach), which is what
# heals the route after a host reboot. A no-op when the sandbox has no managed
# link (created before this mechanism; its route is the raw path and only a
# recreate can change it), unless RELINK=1 says its route names the link, which
# is then made again.
# When the link cannot be re-pointed (SSH_AUTH_SOCK not a socket, a socket
# inside the recorded workspace, a link that cannot be replaced), check the
# link's current target: unless it is itself (lstat) a socket owned by this
# user outside the workspace, remove the link and set
# _ACQ_MSB_SSH_AGENT_LINK_REMOVED=1, so the caller starts no bridge.
# An untrusted route directory instead leaves the link untouched and sets
# _ACQ_MSB_SSH_AGENT_LINK_BLOCKED=1, also skipping the bridge.
# Records why the link was left alone, remedy included, in
# _ACQ_MSB_SSH_AGENT_LINK_SKIPPED (empty when it now points at the live agent) so
# the unreachable warning tells the truth about what was and was not re-pointed.
# Never fails the caller.
_ACQ_MSB_SSH_AGENT_LINK_SKIPPED=""
_ACQ_MSB_SSH_AGENT_LINK_REMOVED=0
_ACQ_MSB_SSH_AGENT_LINK_BLOCKED=0
_acq_msb_ssh_agent_link_refresh() {
  local name="$1" relink="${2:-0}" link target ws="" _cur
  _ACQ_MSB_SSH_AGENT_LINK_SKIPPED=""
  _ACQ_MSB_SSH_AGENT_LINK_REMOVED=0
  _ACQ_MSB_SSH_AGENT_LINK_BLOCKED=0
  link=$(_acq_msb_ssh_agent_link_path "$name") || return 0
  if ! _acq_msb_ssh_agent_link_access_ok "$link"; then
    _ACQ_MSB_SSH_AGENT_LINK_BLOCKED=1
    return 0
  fi
  [ -L "$link" ] || [ "$relink" = "1" ] || return 0
  local _wslist
  _wslist=$(_acq_msb_recorded_workspace "$name")
  local _inspect
  if [ "${_ACQ_MSB_ROUTE_NAME:-}" = "$name" ]; then
    _inspect=$_ACQ_MSB_ROUTE_JSON
  else
    _inspect=$(_acq_msb_cli inspect "$name" --format json 2>/dev/null) || _inspect='{}'
  fi
  _wslist="$_wslist
$(printf '%s' "$_inspect" | _acq_msb_agent_json mounts || true)"
  target="${SSH_AUTH_SOCK:-}"
  if [ -z "$target" ] || [ ! -S "$target" ]; then
    _ACQ_MSB_SSH_AGENT_LINK_SKIPPED="SSH_AUTH_SOCK is unset or not a socket in this shell. Re-run 'acq start $name' or 'acq run $name' from a shell where SSH_AUTH_SOCK names your live agent (e.g. after 'eval \"\$(ssh-agent -s)\"; ssh-add')."
  else
    if command -v canonicalize_path >/dev/null 2>&1; then
      target=$(canonicalize_path "$target")
    fi
    if ws=$(_acq_msb_fwd_workspace_holding "$target" "$_wslist"); then
      _acq_msb_fwd_refuse_inside "$target" ssh-agent "$ws"
      _ACQ_MSB_SSH_AGENT_LINK_SKIPPED="SSH_AUTH_SOCK names a socket inside the workspace '$ws'. Re-run 'acq start $name' or 'acq run $name' from a shell whose SSH_AUTH_SOCK is outside it."
    elif _acq_msb_ssh_agent_link_point "$link" "$target"; then
      acq_debug "msb: ssh-agent route link for $name -> $target"
      # The same owner check create makes: warn, never refuse.
      [ -O "$target" ] || printf 'acq: warning: SSH_AUTH_SOCK names a socket owned by another user; forwarding it anyway\n' >&2
      return 0
    else
      _ACQ_MSB_SSH_AGENT_LINK_SKIPPED="the link could not be replaced. Fix or remove '$link' (is its directory writable, and is it still a symlink?), then re-run 'acq start $name' or 'acq run $name'."
      echo "acq(msb): warning: could not re-point the ssh-agent route link '$link' at" \
           "'$target'; the forwarded agent may be unreachable in '$name'." >&2
    fi
  fi
  if [ -L "$link" ] && ! _acq_msb_ssh_agent_link_target_ok "$link" "$_wslist"; then
    _cur=$(readlink "$link" 2>/dev/null)
    _acq_msb_ssh_agent_link_unlink "$link" 2>/dev/null
    _ACQ_MSB_SSH_AGENT_LINK_REMOVED=1
    echo "acq(msb): removed the ssh-agent route link '$link' and did not start the bridge in '$name':" \
         "its target '$_cur' is not a socket owned by you outside the workspace." >&2
  fi
  return 0
}

# _acq_msb_ssh_agent_link_target_ok LINK WORKSPACES — 0 iff LINK's current target
# is itself (not through another symlink) a socket owned by the effective user
# and lies outside the newline-separated WORKSPACES.
_acq_msb_ssh_agent_link_target_ok() {
  local link="$1" t _dir _parent
  _dir=$(dirname "$link"); _parent=$(dirname "$_dir")
  [ -d "$_dir" ] && [ ! -L "$_dir" ] && [ -O "$_dir" ] || return 1
  [ -d "$_parent" ] && [ ! -L "$_parent" ] && [ -O "$_parent" ] || return 1
  t=$(readlink "$link" 2>/dev/null) || return 1
  [ -n "$t" ] || return 1
  case "$t" in /*) ;; *) t="$(dirname "$link")/$t" ;; esac
  [ -S "$t" ] && [ ! -L "$t" ] && [ -O "$t" ] || return 1
  # Its directory must be this user's own real directory too, so nobody else
  # can swap the socket for another between checks.
  local d
  d=$(dirname "$t")
  [ -d "$d" ] && [ ! -L "$d" ] && [ -O "$d" ] || return 1
  ! _acq_msb_fwd_workspace_holding "$t" "$2" >/dev/null
}

# _acq_msb_ssh_agent_opt_out NAME — SSH_AUTH_SOCK is unset in this shell:
# disconnect the forward (ADR-0021 opt-out). The managed link goes, so the route
# reaches nothing; the recorded guest socket goes, so no session gets
# SSH_AUTH_SOCK; no bridge is started. Setting SSH_AUTH_SOCK and re-running
# `acq start` or `acq run` reconnects. Never fails the caller.
# A sandbox whose route names the raw agent socket (no managed link: an older
# sandbox, a link path too long for a socket address, or a link directory that
# failed its check) cannot be disconnected this way: the route still reaches
# that socket, and guest code can dial it over vsock itself. That is said
# plainly, with the remedy (remove and recreate the sandbox).
_acq_msb_ssh_agent_opt_out() {
  local name="$1" link _had_link=0 _had_key=0
  _ACQ_MSB_SSH_AGENT_FORWARDING=0
  if link=$(_acq_msb_ssh_agent_link_path "$name"); then
    _acq_msb_ssh_agent_link_access_ok "$link" || return 0
    if [ -L "$link" ]; then
      _acq_msb_ssh_agent_link_unlink "$link" 2>/dev/null
      _had_link=1
    fi
  fi
  if [ -n "$(_acq_msb_ssh_auth_sock_for "$name")" ]; then
    acq_host_config_clear msb "$name" ssh-auth-sock
    _had_key=1
  fi
  [ "$_had_link" = "1" ] || [ "$_had_key" = "1" ] || return 0
  if [ "$_had_link" = "0" ]; then
    # No link here: ask msb whether the route names the managed link at all.
    _ACQ_MSB_ROUTE_JSON=""
    _ACQ_MSB_ROUTE_NAME=""
    _acq_msb_has_ssh_agent_vsock_route "$name" >/dev/null 2>&1 || true
    _acq_msb_route_names_link "$name" && _had_link=1
  fi
  if [ "$_had_link" = "1" ]; then
    echo "acq(msb): SSH_AUTH_SOCK is unset, so the forwarded ssh-agent was disconnected from '$name';" \
         "set it and re-run 'acq start $name' or 'acq run $name' to reconnect." >&2
    return 0
  fi
  echo "acq(msb): SSH_AUTH_SOCK is unset, so sessions in '$name' no longer get SSH_AUTH_SOCK, but this" \
       "sandbox's --vsock route names the raw agent socket path, not acq's managed link, so the guest" \
       "can still reach that agent while the sandbox exists. Remove it with 'acq rm $name' and create" \
       "it again to disconnect it." >&2
  return 0
}

# _acq_msb_ssh_agent_link_managed NAME — 0 iff sandbox NAME routes its ssh-agent
# forward through a managed link (the link exists on this host).
_acq_msb_ssh_agent_link_managed() {
  local link
  link=$(_acq_msb_ssh_agent_link_path "$1") || return 1
  [ -L "$link" ]
}

# _acq_msb_ssh_agent_link_remove NAME — drop sandbox NAME's managed route link
# (the link only; never the agent socket it points at). No-op when absent.
_acq_msb_ssh_agent_link_remove() {
  local link
  link=$(_acq_msb_ssh_agent_link_path "$1") || return 0
  _acq_msb_ssh_agent_link_access_ok "$link" || return 0
  [ -L "$link" ] && _acq_msb_ssh_agent_link_unlink "$link"
  return 0
}

# _acq_msb_check_socat NAME — return 0 iff socat is present in the guest, else
# warn and return non-zero. Only meaningful when host ssh-agent forwarding is
# active (the socat bridge translates the --vsock route back to a unix socket).
# We warn rather than install: egress is locked to the kits' hosts, so a package
# mirror is unreachable during provision. See ADR-0021.
_acq_msb_check_socat() {
  local name="$1"
  [ "${_ACQ_MSB_SSH_AGENT_FORWARDING:-0}" = "1" ] || return 1
  if _acq_msb_cli exec "$name" -- sh -c 'command -v socat >/dev/null 2>&1' </dev/null >/dev/null 2>&1; then
    return 0
  fi
  echo "acq(msb): warning: socat not found in the guest; host ssh-agent forwarding" \
       "needs socat to bridge the vsock route to a unix socket. Bake socat into" \
       "ACQ_MSB_IMAGE. git signing will fail until then." >&2
  return 1
}

# _acq_msb_start_ssh_agent_bridge NAME — (re)start the in-guest socat bridge that
# exposes the forwarded host ssh-agent as a unix socket at
# ACQ_MSB_SSH_AGENT_GUEST_SOCK. The --vsock route persists across msb stop/start,
# but the socat process dies on stop, so this runs on provision AND on
# acq_backend_start. Fail-soft: warns, never aborts. Works from EITHER the
# in-provision flag OR the persisted host key (start
# has no provision flag set), so the guest sock path is resolved from whichever
# source is authoritative for the call. With SSH_AUTH_SOCK unset on that path
# the forward is disconnected instead (_acq_msb_ssh_agent_opt_out). RELINK=1
# lets the refresh make a removed managed link again (the route names it).
# See ADR-0021.
_acq_msb_start_ssh_agent_bridge() {
  local name="$1" _relink="${2:-0}" _sock="" _port="$ACQ_MSB_SSH_AGENT_VSOCK_PORT"
  if [ "${_ACQ_MSB_SSH_AGENT_FORWARDING:-0}" = "1" ]; then
    _sock="$ACQ_MSB_SSH_AGENT_GUEST_SOCK"
  else
    if [ -z "${SSH_AUTH_SOCK:-}" ]; then
      _acq_msb_ssh_agent_opt_out "$name"
      return 0
    fi
    # No provision ran this path (e.g. acq_backend_start): read the persisted
    # key recorded at provision. Empty key => forwarding not configured.
    _sock=$(_acq_msb_ssh_auth_sock_for "$name")
    [ -n "$_sock" ] || return 0
  fi

  # Heal the HOST end of the route first (re-point the managed link at the
  # current agent socket); no-op for a raw-path route. See ADR-0021 amendment.
  # A link the refresh removed (its target is not this user's socket) means
  # there is nothing safe to bridge to.
  _acq_msb_ssh_agent_link_refresh "$name" "$_relink"
  [ "$_ACQ_MSB_SSH_AGENT_LINK_REMOVED" = "1" ] && return 0
  [ "$_ACQ_MSB_SSH_AGENT_LINK_BLOCKED" = "1" ] && return 0

  # The guest sock path and port are acq's own constants (word-safe charset), so
  # there is no injection risk; still keep them as fixed literals in the sh -c.
  # A SINGLE socat under nohup (detached): the --vsock route reconnects lazily,
  # and the bridge is re-launched fresh on each provision/start, so no supervisor
  # loop is needed. Stop the exact previous listener before unlinking its socket.
  _acq_msb_cli exec "$name" -u agent -- sh -c "
    mkdir -p \"\$(dirname '$_sock')\" 2>/dev/null || true
    pkill -f -x 'socat UNIX-LISTEN:${_sock//./\\.},fork,reuseaddr VSOCK-CONNECT:2:$_port' 2>/dev/null || true
    umask 077
    rm -f '$_sock' 2>/dev/null || true
    nohup socat UNIX-LISTEN:'$_sock',fork,reuseaddr VSOCK-CONNECT:2:'$_port' >/dev/null 2>&1 &
  " </dev/null >/dev/null 2>&1 || {
    echo "acq(msb): warning: failed to start the ssh-agent bridge in '$name'." >&2
    return 0
  }

  # Keep the guest sock path host-side so attach/exec/start cannot be redirected
  # by a passwordless-sudo guest. Only written when forwarding is active.
  acq_host_config_write msb "$name" ssh-auth-sock "$_sock" || true
  acq_debug "msb: ssh-agent bridge started at $_sock (vsock port $_port) in $name"

  # Liveness probe (ADR-0021): the bridge + marker are in place, but the route's
  # HOST endpoint can still be dead (a raw-path route stale after a host reboot;
  # a managed link whose agent is down or was not re-pointed), leaving a silent
  # dead bridge behind a present marker. Probe once and surface the matching
  # remedy (repo no-silent-failure rule). `|| true`: this is the last statement
  # of acq_backend_start, called bare under `set -euo pipefail`, so the warn-
  # return must never abort the verb. See docs/KNOWN_FAILURE_MODES.md §35.
  _acq_msb_warn_if_agent_unreachable "$name" "$_sock" || true
}

# _acq_msb_warn_if_agent_unreachable NAME SOCK — probe the forwarded agent from
# inside the guest and, if it is unreachable, print an actionable warning naming
# the likely cause and remedy: a one-time recreate for a legacy raw-path route
# (stale after a host reboot), or the host agent / bridge for a managed-link
# route. Returns 0 when the agent is reachable (or the probe cannot run),
# non-zero when it warned, so tests can distinguish; every PRODUCTION caller
# MUST `|| true` this so the warn-return can never abort a verb under `set -e`.
#
# The authoritative probe is `ssh-add -l` over the guest sock. Its exit code
# alone is NOT enough to classify the reboot case: when the socat listener socket
# EXISTS (the bridge is running) but its vsock backend is dead, ssh-add connects,
# the agent protocol then fails, and ssh-add exits **1** with
# "error fetching identities: communication with agent failed" — the SAME exit
# code as a healthy-but-empty agent ("The agent has no identities."). Exit 2 is
# only produced when the socket path itself cannot be opened, which is not this
# scenario (the bridge socket is present). So we classify on the MESSAGE:
#   - exit 0                                  -> reachable, has keys        (quiet)
#   - "no identities" / "has no identities"   -> reachable, empty keyring   (quiet)
#   - anything else on failure (incl. the
#     "communication with agent failed" text
#     and a bare exit 2)                      -> dead bridge/route          (WARN)
# A path-compare against the create-time host_socket is deliberately NOT used:
# the host agent socket path is platform-dependent (launchd may keep it stable;
# a plain ssh-agent rotates it), so only a live connect is authoritative. See
# ADR-0021.
_acq_msb_warn_if_agent_unreachable() {
  local name="$1" _sock="$2"
  # Need ssh-add in the guest to probe; if it is absent, skip silently (the
  # forward may still be fine — we simply cannot assert it here).
  _acq_msb_cli exec "$name" -u agent -- sh -c 'command -v ssh-add >/dev/null 2>&1' \
    </dev/null >/dev/null 2>&1 || return 0
  # Capture combined output AND exit status. Give the freshly-started socat a
  # brief moment to establish its listener before probing (a fresh create can
  # race the probe); a short bounded wait, not a fixed 1s tax on the common
  # already-running reattach where the listener is already up.
  local _out="" _rc=0
  _out=$(_acq_msb_cli exec "$name" -u agent -- sh -c \
    "for _i in 1 2 3; do SSH_AUTH_SOCK='$_sock' ssh-add -l 2>&1 && exit 0; sleep 0.3; done; SSH_AUTH_SOCK='$_sock' ssh-add -l 2>&1" \
    </dev/null 2>/dev/null) || _rc=$?
  # Reachable with keys => quiet.
  [ "$_rc" = "0" ] && return 0
  # Reachable but empty keyring (exit 1 with the "no identities" message) => quiet.
  case "$_out" in
    *"no identities"*) return 0 ;;
  esac
  # Otherwise: cannot talk to the agent (dead bridge/route — "communication with
  # agent failed", exit 1; or a bare "cannot open a connection" exit 2). Warn
  # with the remedy that matches how this sandbox's route was created.
  if _acq_msb_ssh_agent_link_managed "$name"; then
    _acq_msb_warn_managed_route_unreachable "$name"
  else
    _acq_msb_warn_raw_route_unreachable "$name"
  fi
  return 1
}

# _acq_msb_warn_managed_route_unreachable NAME — the unreachable warning for a
# sandbox whose route is the managed link. Tells the truth about the link: if
# the refresh re-pointed it, the host agent or the in-guest bridge is at fault;
# if the refresh left it alone, _ACQ_MSB_SSH_AGENT_LINK_SKIPPED carries the
# reason and its remedy (no SSH_AUTH_SOCK in this shell, or a link that could not
# be replaced), so the user is never sent to chase a healthy agent.
_acq_msb_warn_managed_route_unreachable() {
  local name="$1" _link _state
  _link=$(_acq_msb_ssh_agent_link_path "$name")
  if [ -n "$_ACQ_MSB_SSH_AGENT_LINK_SKIPPED" ]; then
    _state="was NOT re-pointed because $_ACQ_MSB_SSH_AGENT_LINK_SKIPPED"
  else
    _state="was just re-pointed at the current SSH_AUTH_SOCK, so the host agent itself"
    _state="$_state is probably not answering (check 'ssh-add -l' on the host) or the in-guest"
    _state="$_state socat bridge failed. Fix the host agent, then re-run 'acq start $name' or 'acq run $name'."
  fi
  echo "acq(msb): warning: the forwarded host ssh-agent is UNREACHABLE from the guest" \
       "in '$name'. Its --vsock route follows acq's managed link '$_link' ->" \
       "'$(readlink "$_link" 2>/dev/null)', which $_state" \
       "See ADR-0021 / docs/KNOWN_FAILURE_MODES.md §35." >&2
}

# _acq_msb_warn_raw_route_unreachable NAME — the unreachable warning for a
# sandbox whose route pins the raw agent path (created before the managed link,
# or with a name acq cannot turn into a link). The route is create-time only, so
# only a recreate can change it; promise self-healing only when the name allows
# a managed link.
_acq_msb_warn_raw_route_unreachable() {
  local name="$1" _after
  if _acq_msb_ssh_agent_link_path "$name" >/dev/null 2>&1; then
    _after="The recreated sandbox routes through a link acq re-points on every start, so this is a one-time recreate: you only do it once."
  else
    _after="This sandbox cannot carry acq's managed route link (the name must use only letters, digits, '_' and '-', not start with '-', and the link path under ACQ_STATE_DIR must fit a unix socket address); recreate under a name and state dir that allow it to get a route that survives reboots."
  fi
  echo "acq(msb): warning: the forwarded host ssh-agent is UNREACHABLE from the guest" \
       "in '$name' (the create-time --vsock route's host endpoint is stale — most" \
       "commonly after a HOST REBOOT, which gives the host ssh-agent a new socket" \
       "path while the sandbox keeps the old one). SSH_AUTH_SOCK is set but git" \
       "signing will fail. This sandbox routes the raw agent path, which is" \
       "create-time only, so recreate it: 'acq rm $name' then re-run your" \
       "'acq run …' (with SSH_AUTH_SOCK set). $_after" \
       "See ADR-0021 / docs/KNOWN_FAILURE_MODES.md §35." >&2
}

# _acq_msb_ssh_auth_sock_for NAME — echo the recorded guest ssh-agent sock path
# (the SSH_AUTH_SOCK value git/ssh should use in the guest), or empty when
# forwarding was never configured for this sandbox. Read from host config so
# run/attach on a name-only re-entry still find it. See ADR-0021.
_acq_msb_ssh_auth_sock_for() {
  local name="$1"
  acq_host_config_read msb "$name" ssh-auth-sock | tr -d '[:space:]'
}

_acq_msb_git_identity_env_flags_into() {
  local _arrn="$1" _line _flag_e _flag_val
  eval "$_arrn=()"
  command -v acq_host_git_identity_env >/dev/null 2>&1 || return 0
  while IFS= read -r _line; do
    [ -n "$_line" ] || continue
    _flag_e="-e"
    _flag_val="$_line"
    eval "$_arrn+=(\"\$_flag_e\" \"\$_flag_val\")"
  done <<EOF
$(acq_host_git_identity_env)
EOF
}

_acq_msb_apply_host_git_global_config() {
  local name="$1" _flags=() _line _flag_e _flag_val
  command -v acq_host_git_global_config_env >/dev/null 2>&1 || return 0
  while IFS= read -r _line; do
    [ -n "$_line" ] || continue
    _flag_e="-e"
    _flag_val="$_line"
    eval "_flags+=(\"\$_flag_e\" \"\$_flag_val\")"
  done <<EOF
$(acq_host_git_global_config_env)
EOF
  [ "${#_flags[@]}" -gt 0 ] || return 0
  _acq_msb_cli exec -u agent -e HOME=/home/agent ${_flags[@]+"${_flags[@]}"} "$name" -- sh -c '
    [ -n "${ACQ_GIT_USER_NAME:-}" ] && git config --global user.name "$ACQ_GIT_USER_NAME" 2>/dev/null || true
    [ -n "${ACQ_GIT_USER_EMAIL:-}" ] && git config --global user.email "$ACQ_GIT_USER_EMAIL" 2>/dev/null || true
  ' </dev/null >/dev/null 2>&1 || true
}

# _acq_msb_persisted_kit_env_into ARRVAR NAME — read the kit environment[] entries
# persisted in the host config store by _acq_msb_apply_kit_dir into the array named
# ARRVAR as NAME=value tokens (see ADR-0011). Empty array when the marker is
# absent or no kit declared environment[]. Array passed by name (bash 3.2 compat).
#
# Values remain kit-derived, so re-validate each NAME (same
# ^[A-Za-z_][A-Za-z0-9_]*$ charset kit_spec_env enforces) and keep the LAST value
# for duplicates (kits append in application order, so a later kit overrides).
_acq_msb_persisted_kit_env_into() {
  local _arrn="$1" _name="$2"
  eval "$_arrn=()"
  # An absent key (pre-kit-env sandbox, or no kit declared environment[]) yields
  # an empty result, not a failed session verb.
  local _kvs
  _kvs=$(acq_host_config_read msb "$_name" kit-env)
  [ -n "$_kvs" ] || return 0
  local _line
  while IFS= read -r _line; do
    [ -n "$_line" ] || continue
    eval "$_arrn+=(\"\$_line\")"
  done <<EOF
$(printf '%s\n' "$_kvs" | awk '
  {
    i = index($0, "=")
    if (i < 2) next
    k = substr($0, 1, i - 1)
    if (k !~ /^[A-Za-z_][A-Za-z0-9_]*$/) next
    v[k] = substr($0, i + 1)
    if (!(k in seen)) { seen[k] = 1; order[++n] = k }
  }
  END { for (j = 1; j <= n; j++) printf "%s=%s\n", order[j], v[order[j]] }
')
EOF
}

# _acq_msb_kit_env_flags_into ARRVAR NAME — build the `-e NAME=value` flag array
# for the persisted kit environment[] entries, so every session path
# (run/attach/shell) sees the env the kits declared for agent runtime (see
# ADR-0011). Thin `-e` wrapper over _acq_msb_persisted_kit_env_into (which owns
# the marker read, the tampered-name re-validation, and last-value-wins).
_acq_msb_kit_env_flags_into() {
  local _arrn="$1" _name="$2"
  eval "$_arrn=()"
  local _tok=() _ev
  _acq_msb_persisted_kit_env_into _tok "$_name"
  for _ev in ${_tok[@]+"${_tok[@]}"}; do
    eval "$_arrn+=(-e \"\$_ev\")"
  done
}

# _acq_msb_ensure_ssh_agent_forward NAME — (re)establish the host ssh-agent
# forward on a RUNNING sandbox that acq is re-attaching to. See ADR-0021.
#
# WHY THIS EXISTS: the provision path wires the forward (emit --vsock, start the
# socat bridge, write the host-authoritative ssh-auth-sock key), and the
# stopped→resume path (acq_backend_start) restarts the bridge from that marker.
# But re-attaching to an ALREADY-RUNNING sandbox goes through neither: the heal
# loop skips acq_backend_start (the sandbox is already running), so nothing
# re-drives forwarding. That left two live gaps where the guest process env got
# NO `SSH_AUTH_SOCK` on re-attach (attach/exec/kit only inject it when the marker
# is non-empty):
#   1. the marker had never been written (sandbox created before forwarding was
#      configured, or provision skipped the bridge), yet the host agent is now
#      available and the create-time --vsock route is present; and
#   2. the bridge process had died in-flight on a long-lived running sandbox.
# Re-driving here, keyed off the SAME opt-in signal as provision (a host
# SSH_AUTH_SOCK that yields a forward), closes both.
#
# Gated so it is a cheap no-op in the common case:
#   - host forward requested? (acq_host_socket_forwards emits an ssh-agent line)
#   - guest actually has the create-time --vsock route? (the route is create-time
#     only — it cannot be added to a running sandbox, so if it is absent, a bridge
#     would be inert and we must NOT write a misleading marker)
# When both hold, flip the module forwarding flag (so _acq_msb_check_socat and
# the bridge starter resolve the guest sock from the constant, not a possibly
# empty marker), verify socat, then start the bridge + write the marker — exactly
# the provision sequence. Fail-soft throughout: this is convenience, never fatal.
_acq_msb_ensure_ssh_agent_forward() {
  local name="$1"
  # SSH_AUTH_SOCK unset in this shell is the opt-out: disconnect the forward
  # (remove the link and the recorded guest socket) rather than leave it wired.
  if [ -z "${SSH_AUTH_SOCK:-}" ]; then
    _acq_msb_ssh_agent_opt_out "$name"
    return 0
  fi
  # Cheap no-op: no host forward requested => nothing to do. Reuse the neutral
  # emitter's decision so this tracks the SSH_AUTH_SOCK opt-in exactly (a set,
  # existing host socket on a supported port). Suppress the emitter's advisory
  # stderr here; provision/attach already surface the trust-boundary notice.
  local _fwd
  _fwd=$(acq_host_socket_forwards 2>/dev/null)
  # Each emitted line is TAB-separated "PATH<TAB>PORT<TAB>KIND<TAB>LABEL"; the
  # ssh-agent forward is the line whose LABEL is exactly "ssh-agent". Match the
  # tab+label token so a custom forward alone (LABEL=custom) does not trigger it.
  case "$_fwd" in
    *"	ssh-agent"*) : ;;             # an ssh-agent forward line was emitted
    *) return 0 ;;                     # no ssh-agent forward requested
  esac

  # The --vsock route is create-time only. If this sandbox was created WITHOUT
  # it, a socat bridge would be inert and the marker would falsely advertise a
  # working agent, so require the route to actually be present before wiring.
  # Do not fail silently, though: a valid host SSH_AUTH_SOCK means the user opted
  # into signing support, and a missing route is the exact shape produced by a
  # same-name sandbox recreated outside this create path (or after wiping msb
  # state but keeping acq's expectations around the name). Recreate through acq
  # with SSH_AUTH_SOCK set so the create-time route is recorded.
  # rc 2 means inspect failed, which says nothing about whether the route exists.
  local _route_rc=0
  _acq_msb_has_ssh_agent_vsock_route "$name" || _route_rc=$?
  if [ "$_route_rc" -eq 2 ]; then
    echo "acq(msb): warning: could not verify the ssh-agent --vsock route for '$name'" \
         "(msb inspect failed: ${_ACQ_MSB_ROUTE_PROBE_ERR:-no output});" \
         "continuing without ssh-agent forwarding for this run." >&2
    return 0
  fi
  if [ "$_route_rc" -ne 0 ]; then
    echo "acq(msb): warning: host SSH_AUTH_SOCK is set, but existing sandbox '$name'" \
         "has no ssh-agent --vsock route. The route is create-time only, so" \
         "SSH_AUTH_SOCK will not be set in the guest and git signing will fail." >&2
    echo "acq(msb):   If this sandbox was recreated with the same name after wiping" \
         "msb state, remove it with 'acq rm $name' and re-run 'acq run …' with" \
         "SSH_AUTH_SOCK set so acq can create the route. See ADR-0021." >&2
    return 0
  fi

  # From here, treat forwarding as active: point the bridge starter at the guest
  # sock constant (not the possibly-empty marker) and gate on socat as provision
  # does. Set the module flag so _acq_msb_check_socat / the bridge starter both
  # resolve from the constant. It is process-scoped and already reset per run.
  _ACQ_MSB_SSH_AGENT_FORWARDING=1
  local _relink=0
  _acq_msb_route_names_link "$name" && _relink=1
  _acq_msb_check_socat "$name" && _acq_msb_start_ssh_agent_bridge "$name" "$_relink"
}

# _acq_msb_has_ssh_agent_vsock_route NAME — return 0 iff the sandbox's persisted
# config carries the ssh-agent --vsock route (guest AF_VSOCK CID 2:PORT for the
# ssh-agent port). The route is create-time only, so its presence is the
# authoritative signal that this sandbox CAN carry a forward. Read from
# `msb inspect NAME --format json`; never hard-fails. Returns 1 when the route is
# missing and 2 when inspect fails or prints nothing twice in a row (could not
# check), leaving inspect's stderr in _ACQ_MSB_ROUTE_PROBE_ERR. See ADR-0021.
_acq_msb_has_ssh_agent_vsock_route() {
  local name="$1" json _port="$ACQ_MSB_SSH_AGENT_VSOCK_PORT" _errf _rc _try
  _ACQ_MSB_ROUTE_PROBE_ERR=""
  _ACQ_MSB_ROUTE_NAME=""
  _ACQ_MSB_ROUTE_JSON=""
  # stderr goes to a file, not into $json: a warning mentioning vsock would
  # otherwise flatten into a false route match.
  _errf=$(mktemp "$(acq_tmp_dir)/acq-msb-inspect.XXXXXX" 2>/dev/null) || _errf=/dev/null
  for _try in 1 2; do
    _rc=0
    json=$(_acq_msb_cli inspect "$name" --format json 2>"$_errf") || _rc=$?
    [ "$_rc" -eq 0 ] && [ -n "$json" ] && break
  done
  if [ "$_errf" != /dev/null ]; then
    _ACQ_MSB_ROUTE_PROBE_ERR=$(tr '\n' ' ' <"$_errf" 2>/dev/null)
    rm -f "$_errf" 2>/dev/null
  fi
  [ "$_rc" -eq 0 ] && [ -n "$json" ] || return 2
  _ACQ_MSB_ROUTE_JSON="$json"
  _ACQ_MSB_ROUTE_NAME="$name"
  printf '%s' "$json" | _acq_msb_agent_json route "$_port"
}

# Parse actual route fields; never split JSON string values on punctuation.
_ACQ_MSB_ROUTE_JSON=""
_acq_msb_agent_json() {
  local _python
  _python=$(_acq_msb_ro_python) || return 2
  "$_python" -I -c '
import json, sys
try:
    doc = json.load(sys.stdin)
    config = doc.get("active_config", doc.get("config", doc))
    if not isinstance(config, dict):
        sys.exit(2)
    mode = sys.argv[1]
    if mode == "mounts":
        for m in config.get("mounts", []):
            if isinstance(m, dict) and not (isinstance(m.get("options"), dict) and m["options"].get("readonly") is True):
                host = m.get("host")
                if isinstance(host, str):
                    print(host)
        sys.exit(0)
    vsock = config.get("vsock") or {}
    routes = vsock.get("routes", [])
    found = any(isinstance(r, dict) and str(r.get("port")) == sys.argv[2]
                and (mode == "route" or r.get("host_socket") == sys.argv[3])
                for r in routes)
    sys.exit(0 if found else 1)
except (ValueError, TypeError, AttributeError):
    sys.exit(2)
' "$@"
}

_acq_msb_route_names_link() {
  local link
  # Only trust the cached inspect document when it was fetched for this sandbox.
  [ "${_ACQ_MSB_ROUTE_NAME:-}" = "$1" ] || return 1
  link=$(_acq_msb_ssh_agent_link_path "$1") || return 1
  printf '%s' "$_ACQ_MSB_ROUTE_JSON" | _acq_msb_agent_json link "$ACQ_MSB_SSH_AGENT_VSOCK_PORT" "$link"
}

# ---------------------------------------------------------------------------
# Session context shared by exec/attach/shell
# ---------------------------------------------------------------------------
# sbx is a full session transport, so cwd, terminal identity, and the login
# shell come free; msb exposes only raw `msb exec`, so every session path here
# must synthesize each piece itself or the session silently drops it.

# Per-process cache for acq_backend_run's workspace resolution (see the cache
# note there). Module scope so the first run primes it for every later run.
_ACQ_MSB_RUN_WS_NAME=""
_ACQ_MSB_RUN_WS=""

acq_backend_recorded_agent() {
  local name="$1" agent
  agent=$(acq_host_config_read msb "$name" agent | tr -d '[:space:]')
  if [ -z "$agent" ]; then
    agent=$(acq_provenance_field msb "$name" agent)
  fi
  if [ -n "$agent" ] && acq_agent_safe_token "$agent"; then
    printf '%s\n' "$agent"
  fi
}

# _acq_msb_workspace_for NAME — the guest workspace a session starts in (-w).
# Prefer an explicit ACQ_MSB_WORKSPACE override; otherwise the guest path
# recorded at provision in the host config store (it mirrors the host mount path,
# so it cannot be recomputed from NAME alone). A pre-ADR-0035 sandbox lacks that
# key; use its trusted host provenance record before falling back to the agent
# home. Never import the guest marker because a sudo-capable guest can forge it.
_acq_msb_workspace_for() {
  local name="$1" ws=""
  if [ -n "${ACQ_MSB_WORKSPACE:-}" ]; then
    # An operator override is host-vocabulary input; `-w` needs the POSIX guest
    # form, so canonicalize it (a raw drive-form value here was the original
    # single-form bug via the override path). See ADR-0029.
    if command -v canonicalize_path >/dev/null 2>&1; then
      ws=$(canonicalize_path "$ACQ_MSB_WORKSPACE")
    else
      ws="$ACQ_MSB_WORKSPACE"
    fi
  else
    ws=$(acq_host_config_read msb "$name" workspace | tr -d '\r\n')
    if [ -z "$ws" ]; then
      ws=$(acq_workspace_record_read msb "$name" | tr -d '\r\n')
      if [ -n "$ws" ] && command -v canonicalize_path >/dev/null 2>&1; then
        ws=$(canonicalize_path "$ws")
      fi
    fi
  fi
  [ -n "$ws" ] || ws="/home/agent"
  printf '%s\n' "$ws"
}

acq_backend_workspace_for() {
  _acq_msb_workspace_for "$1"
}

# _acq_msb_term_flags_into ARRVAR — `-e` flags forwarding the host's terminal
# identity (TERM, COLORTERM) into an interactive (-t) session. msb does not
# propagate the caller's terminal env into the guest PTY, so sessions see
# TERM=linux and no COLORTERM, and TUI agents drop to a 16-color palette (sbx
# forwards both itself). Only values the host actually has are forwarded —
# unset stays unset, nothing is invented — and only the interactive paths use
# this (non-interactive exec and kit commands have no terminal to describe).
_acq_msb_term_flags_into() {
  local _arrn="$1"
  eval "$_arrn=()"
  [ -n "${TERM:-}" ] && eval "$_arrn+=(-e \"TERM=\$TERM\")"
  [ -n "${COLORTERM:-}" ] && eval "$_arrn+=(-e \"COLORTERM=\$COLORTERM\")"
  return 0
}

# _acq_msb_agent_passwd_shell NAME — the agent user's passwd shell, the shell
# an interactive session execs (and exports as SHELL). Passwd-driven like
# sshd / `machinectl shell` / toolbox: the account database declares the
# shell (set by _acq_msb_ensure_agent_shell), the transport honors it. The
# value comes from a guest file, so charset-guard it to a word-safe absolute
# path; anything unexpected — including an image with no getent and no agent
# entry — falls back to /bin/sh.
_acq_msb_agent_passwd_shell() {
  local name="$1" shell
  shell=$({ _acq_msb_cli exec "$name" -u 0 -- sh -c '{ getent passwd agent 2>/dev/null || grep "^agent:" /etc/passwd 2>/dev/null; } | head -n1 | cut -d: -f7' </dev/null 2>/dev/null || true; } | tr -d '\r\n')
  _acq_msb_safe_shell_or_sh "$shell"
}

# _acq_msb_safe_shell_or_sh VALUE — echo VALUE when it is a word-safe absolute
# path, /bin/sh otherwise. The shared guard for every shell path read from the
# guest (passwd read, bash probe) before it reaches argv or usermod/chsh.
_acq_msb_safe_shell_or_sh() {
  local shell="$1"
  case "$shell" in
    /*) : ;;
    *)  shell="/bin/sh" ;;
  esac
  case "$shell" in
    *[!A-Za-z0-9._/-]*) shell="/bin/sh" ;;
  esac
  printf '%s\n' "$shell"
}

# ---------------------------------------------------------------------------
# acq_backend_run — run a command inside a sandbox; return its exit status
# ---------------------------------------------------------------------------
# acq passes `-- CMD...`; msb exec uses the same `-- CMD...` separator.
#
# Run as the unprivileged `agent` user with HOME=/home/agent by default — never
# root. A bare `msb exec NAME -- CMD` runs as root with HOME unset (or /root),
# which broke `$HOME` / `~`-relative probes (e.g. the openchamber verify script's
# `~/.local/bin/opencode` check missed the files staged into /home/agent). This
# aligns `acq exec` with every other msb path: attach uses `-u agent` (see
# _acq_msb_attach) and kit commands map user->`-u agent -e HOME=/home/agent`
# (see _acq_msb_exec_flags_into). Flags precede NAME; the `-- CMD...` passthrough
# in "$@" follows NAME unchanged (matches the attach path's `msb exec … NAME -- CMD`).
acq_backend_run() {
  local name="$1"
  shift
  # If the host ssh-agent is forwarded, git/ssh in the guest must see
  # SSH_AUTH_SOCK pointing at the in-guest bridge socket. See ADR-0021.
  # Kit-declared environment[] entries persisted at provision are replayed the
  # same way, mirroring the flag order the provisioning execs use (HOME, sock,
  # then kit env — see _acq_msb_exec_flags_into).
  local _sock _sockflag=() _gitident=() _kitenv=() ws
  _sock=$(_acq_msb_ssh_auth_sock_for "$name")
  [ -n "$_sock" ] && _sockflag=(-e "SSH_AUTH_SOCK=$_sock")
  _acq_msb_apply_host_git_global_config "$name"
  _acq_msb_git_identity_env_flags_into _gitident
  _acq_msb_kit_env_flags_into _kitenv "$name"
  # Start in the primary workspace (-w), like attach/shell and like sbx's exec:
  # without it the command runs in msb's default cwd and every
  # workspace-relative invocation (direnv allow, git status) misfires.
  # The marker read costs a guest exec, and callers drive this in probe loops
  # (the verify/heal paths in common.sh), so cache the resolved path per NAME
  # for the life of the process. Cached HERE, not inside the helper — the
  # helper is always called through a command substitution, whose subshell
  # would discard any cache write (the _ACQ_MSB_PORT_SEQ_FILE lesson). The
  # ACQ_MSB_WORKSPACE override branch inside the helper still wins: an
  # override never reaches the marker read, and it cannot change mid-process
  # in a way the cache would mask (same env for every call).
  if [ "${_ACQ_MSB_RUN_WS_NAME:-}" = "$name" ]; then
    ws="$_ACQ_MSB_RUN_WS"
  else
    ws=$(_acq_msb_workspace_for "$name")
    _ACQ_MSB_RUN_WS_NAME="$name"
    _ACQ_MSB_RUN_WS="$ws"
  fi
  if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
      && command -v acq_session_is_user >/dev/null 2>&1 && acq_session_is_user \
      && command -v acq_guest_exec_script >/dev/null 2>&1 && [ "${1:-}" = "--" ]; then
    shift
    _acq_msb_cli exec -u agent -e HOME=/home/agent -w "$ws" ${_sockflag[@]+"${_sockflag[@]}"} \
      ${_gitident[@]+"${_gitident[@]}"} ${_kitenv[@]+"${_kitenv[@]}"} \
      -e "ACQ_WORKSPACE=$ws" "$name" -- sh -c "$(acq_guest_exec_script)" sh "$@"
  else
    _acq_msb_cli exec -u agent -e HOME=/home/agent -w "$ws" ${_sockflag[@]+"${_sockflag[@]}"} \
      ${_gitident[@]+"${_gitident[@]}"} ${_kitenv[@]+"${_kitenv[@]}"} "$name" "$@"
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_attach — interactive attach (TTY) via `msb exec -t`
# ---------------------------------------------------------------------------
# sbx's `sbx run --name NAME` re-launches the agent baked into the sandbox at
# create. On msb we reproduce that with `msb exec`, which (unlike `msb ssh`)
# gives us everything we need in one non-interactive-safe primitive:
#   -t/--tty     allocate a PTY so a full-screen agent TUI (opencode) renders
#                (msb ssh has NO tty flag and runs -- CMD without a PTY, which
#                hung the TUI; a bare `msb ssh` tries to grab the CLIENT tty and
#                fails on piped stdin);
#   -u agent     run as the unprivileged agent user directly (no `su -` dance,
#                no landing as root);
#   -w WS        start in the workspace;
#   -e SHELL     give the session a sane $SHELL (msb's interactive default is the
#                base image's Node REPL, and the passwd shell isn't exported).
#
# A bare `acq run <sandbox>` re-attach (no agent token) reads the agent recorded
# at provision from the host-authoritative agent key; `shell` (or a missing/failed agent binary)
# falls back to an interactive `/bin/sh -l` as `agent` — never a root shell, never
# msb's Node-REPL default. Post-`--` args are forwarded to the agent.
acq_backend_attach() {
  local name="$1"
  shift

  # Explicit `-- CMD…` after the sandbox name: run exactly that (advanced/escape
  # hatch), still as the agent user in the workspace with a PTY.
  if [ "$#" -gt 0 ] && [ "$1" = "--" ]; then
    shift
    _acq_msb_attach "$name" "$@"
    return $?
  fi
  _acq_msb_attach "$name"
}

# _acq_msb_attach NAME [AGENT_ARGS...] — attach as `agent` with a PTY, cd to the
# workspace, and launch the recorded agent (or a shell). AGENT_ARGS are appended
# to the agent invocation.
_acq_msb_attach() {
  local name="$1"
  shift

  # Determine the workspace to cd into (-w); the marker reads below are
  # failure-guarded so an absent marker takes the documented fallback instead
  # of killing the attach (see _acq_msb_ssh_auth_sock_for).
  local ws
  ws=$(_acq_msb_workspace_for "$name")

  # Read the agent recorded at provision. Default to `shell` if unset. Prefer
  # host provenance for pre-ADR-0035 sandboxes, then the host-authoritative config
  # store; never import the guest marker.
  # Keep the charset guard before it enters the `sh -c "command -v '$agent'"`
  # below; fall back to a plain shell on anything unexpected.
  local agent
  agent=$(acq_backend_recorded_agent "$name" | tr -d '[:space:]')
  if [ -z "$agent" ] || ! _acq_msb_safe_agent_token "$agent"; then
    agent="shell"
  fi

  # Common flags for the interactive attach: PTY, agent user, workspace cwd,
  # the host terminal identity, and $SHELL set to the agent's passwd shell
  # (msb's default interactive shell is the base image's Node REPL, and it
  # exports neither the passwd shell nor the caller's TERM).
  # exec so acq hands the terminal straight to msb (no wrapper between TTY & PTY).
  #
  # When the host ssh-agent is forwarded, also point the session at the in-guest
  # bridge socket so git signing (and any ssh) reaches the agent. Held in an
  # optional array so the flag is simply absent when forwarding is inactive; the
  # ${arr[@]+…} guard keeps it bash 3.2 + set -u safe. See ADR-0021.
  local _sock _sockflag=()
  _sock=$(_acq_msb_ssh_auth_sock_for "$name")
  [ -n "$_sock" ] && _sockflag=(-e "SSH_AUTH_SOCK=$_sock")

  # Replay the host git identity and kit environment[] so git commits and
  # agent-runtime config (OPENCODE_CONFIG-style vars, see ADR-0011) reach the session.
  local _gitident=() _kitenv=()
  _acq_msb_apply_host_git_global_config "$name"
  _acq_msb_git_identity_env_flags_into _gitident
  _acq_msb_kit_env_flags_into _kitenv "$name"

  local _term=()
  _acq_msb_term_flags_into _term

  if [ "$agent" = "shell" ]; then
    _acq_msb_shell_exec "$name" "$ws"
  fi

  # Pre-check the agent binary AS the agent user; fall back to a shell (with a
  # notice) rather than launching into a broken/blank session if it's missing.
  if ! _acq_msb_cli exec -u agent "$name" -- sh -c "command -v '$agent'" </dev/null >/dev/null 2>&1; then
    echo "acq(msb): '$agent' not found in sandbox '$name'; opening a shell instead." >&2
    _acq_msb_shell_exec "$name" "$ws"
  fi

  local shell
  shell=$(_acq_msb_agent_passwd_shell "$name")
  if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
      && command -v acq_guest_exec_script >/dev/null 2>&1; then
    MSYS2_ARG_CONV_EXCL='*' exec msb exec -t -u agent -w "$ws" ${_term[@]+"${_term[@]}"} -e "SHELL=$shell" \
      ${_sockflag[@]+"${_sockflag[@]}"} ${_gitident[@]+"${_gitident[@]}"} \
      ${_kitenv[@]+"${_kitenv[@]}"} -e "ACQ_WORKSPACE=$ws" "$name" -- sh -c \
      "$(acq_guest_exec_script)" sh "$agent" "$@"
  else
    MSYS2_ARG_CONV_EXCL='*' exec msb exec -t -u agent -w "$ws" ${_term[@]+"${_term[@]}"} -e "SHELL=$shell" \
      ${_sockflag[@]+"${_sockflag[@]}"} ${_gitident[@]+"${_gitident[@]}"} \
      ${_kitenv[@]+"${_kitenv[@]}"} "$name" -- "$agent" "$@"
  fi
}

# _acq_msb_shell_exec NAME [WS] — exec into an interactive login shell as the
# agent user: PTY, workspace cwd, the agent's passwd shell with SHELL set to
# match and login semantics (so bash reads ~/.profile → ~/.bashrc via the
# acq-login-profile bridge), the host terminal identity, and SSH_AUTH_SOCK
# when the host ssh-agent is forwarded (a raw `msb exec` shell gets none of
# that). Shared by _acq_msb_attach's shell paths and the neutral `acq shell`
# verb. WS skips the workspace lookup when the caller already resolved it.
_acq_msb_shell_exec() {
  local name="$1" ws="${2:-}"
  [ -n "$ws" ] || ws=$(_acq_msb_workspace_for "$name")
  local shell
  shell=$(_acq_msb_agent_passwd_shell "$name")
  local _sock _sockflag=() _gitident=() _kitenv=() _term=()
  _sock=$(_acq_msb_ssh_auth_sock_for "$name")
  [ -n "$_sock" ] && _sockflag=(-e "SSH_AUTH_SOCK=$_sock")
  _acq_msb_apply_host_git_global_config "$name"
  _acq_msb_git_identity_env_flags_into _gitident
  _acq_msb_kit_env_flags_into _kitenv "$name"
  _acq_msb_term_flags_into _term
  if [ "${ACQ_ACTIVATE_PROJECT_ENV:-0}" = "1" ] \
      && command -v acq_guest_shell_script >/dev/null 2>&1; then
    MSYS2_ARG_CONV_EXCL='*' exec msb exec -t -u agent -w "$ws" ${_term[@]+"${_term[@]}"} -e "SHELL=$shell" \
      ${_sockflag[@]+"${_sockflag[@]}"} ${_gitident[@]+"${_gitident[@]}"} \
      ${_kitenv[@]+"${_kitenv[@]}"} -e "ACQ_WORKSPACE=$ws" "$name" -- sh -c \
      "$(acq_guest_shell_script)" sh "$shell"
  else
    MSYS2_ARG_CONV_EXCL='*' exec msb exec -t -u agent -w "$ws" ${_term[@]+"${_term[@]}"} -e "SHELL=$shell" \
      ${_sockflag[@]+"${_sockflag[@]}"} ${_gitident[@]+"${_gitident[@]}"} \
      ${_kitenv[@]+"${_kitenv[@]}"} "$name" -- "$shell" -l
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_shell — interactive human shell (the neutral `acq shell` verb;
# `acq run` relaunches the recorded agent, `acq exec` is non-interactive)
# ---------------------------------------------------------------------------
acq_backend_shell() {
  _acq_msb_shell_exec "$1"
}

# ---------------------------------------------------------------------------
# acq_backend_stop / terminate / list / cp / ports
# ---------------------------------------------------------------------------

acq_backend_stop() {
  # Tear down any post-hoc published-port tunnels first (ADR-0015): a stopped
  # sandbox can no longer serve them, and the serve/ssh process pair would
  # otherwise linger. Defensive — no recorded ports is a no-op.
  _acq_msb_ports_teardown "$1"
  _acq_msb_cli stop "$1"
}

_acq_backend_terminate_unlocked() {
  # Tear down any post-hoc published-port tunnels (serve + ssh PIDs, state file)
  # before removing the sandbox (ADR-0015). Killing a dead PID / missing state
  # file is a no-op.
  _acq_msb_ports_teardown "$1"
  # Clean up derived volumes (ADR-0023) whenever the sandbox is GONE after the
  # remove attempt — not merely when remove succeeded. A failed remove of a
  # still-existing sandbox must not touch volumes that may be in use, but a
  # failed remove of an already-gone sandbox (removed via `msb rm` directly, or
  # a half-failed create that never registered) must still reach the cleanup,
  # or the volumes orphan forever under ~/.microsandbox/volumes/.
  # --clone (ADR-0027): surface unfetched agent commits BEFORE anything is deleted
  # (sbx-parity warning; rm proceeds — the scratch is disposable by contract).
  _acq_msb_clone_warn_unfetched "$1"
  local _rc=0 _remove_pid
  # Inline env assignment: $! is the msb binary's own PID (exec-optimized fork),
  # so the guardian can terminate and wait for the actual backend process.
  acq_backend_check_version
  MSYS2_ARG_CONV_EXCL='*' msb remove --force "$1" & _remove_pid=$!
  _acq_provider_input_guardian_register_if_active "$_remove_pid" || { kill "$_remove_pid" 2>/dev/null || true; wait "$_remove_pid" 2>/dev/null || true; return 1; }
  wait "$_remove_pid" || _rc=$?
  if [ "$_rc" -ne 0 ]; then
    if acq_backend_exists "$1" || ! _acq_msb_confirm_absent "$1"; then
      return "$_rc"
    fi
  fi
  _acq_msb_remove_derived_volumes "$1"
  # Same GONE-after-remove-attempt rule as the volumes above: delete the scratch
  # clone and drop the fetch-back remote only once the sandbox is really gone.
  _acq_msb_clone_cleanup "$1"
  # The managed ssh-agent route link (ADR-0021) is per sandbox; drop it too.
  _acq_msb_ssh_agent_link_remove "$1"
  # Remove host-authoritative config only after the sandbox is confirmed gone;
  # otherwise a failed removal could discard state still mounted by a live guest.
  acq_host_config_remove msb "$1" || true
  acq_provider_input_remove msb "$1" || true
  return "$_rc"
}

acq_backend_terminate() {
  ( local lock rc
    _acq_provider_input_guardian_start || exit 1
    lock=$(acq_provider_input_lock_acquire msb "$1" "$_ACQ_PROVIDER_INPUT_GUARDIAN_PID") || { _acq_provider_input_guardian_stop; exit 1; }
    # Only this shell runs the cleanup, never a child that inherited the traps.
    acq_trap_owner_mark
    trap 'rc=$?; acq_trap_owner_is_self || exit "$rc"; acq_provider_input_lock_release "${lock:-}" || true; _acq_provider_input_guardian_stop; exit "$rc"' EXIT
    trap '_acq_provider_input_signal_exit 129' HUP
    trap '_acq_provider_input_signal_exit 130' INT
    trap '_acq_provider_input_signal_exit 143' TERM
    _acq_backend_terminate_unlocked "$@"; rc=$?; exit "$rc" )
}

acq_backend_list() {
  _acq_msb_cli list "$@"
}

acq_backend_cp() {
  # Deliberately NOT routed through _acq_msb_cli (ADR-0029): `msb copy` takes
  # one host path and one `NAME:/guest/path` ref, and MSYS rewriting is already
  # useful here — it converts the bare host path to drive form while leaving the
  # `NAME:`-prefixed guest ref verbatim. Disabling it would require acq to parse
  # which side is the sandbox ref (a `NAME:` prefix is ambiguous with a drive
  # letter), so let msb's own `NAME:` heuristic do the split.
  acq_backend_check_version
  msb copy "$1" "$2"
}

acq_backend_ports() {
  local name="$1"
  shift

  # Two modes on msb:
  #   * `acq ports <name>` (NO args)          -> LIST published ports (query).
  #   * `acq ports <name> --publish H:G`       -> post-hoc publish (ADR-0015).
  # Only --publish H:G is supported for the publish action. Parse it out.
  local mapping=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --publish=*) mapping="${1#--publish=}"; shift ;;
      --publish)   mapping="${2:-}"; shift 2 ;;
      *)
        echo "acq(msb): ports: unsupported argument '$1' (only --publish H:G)." >&2
        return 1
        ;;
    esac
  done

  # No --publish -> LIST mode. Surface create-time `-p` NAT mappings (ADR-0014)
  # plus acq's recorded post-hoc ssh -L tunnels (ADR-0015). An empty list is not
  # an error (exit 0); this is a query, matching sbx's `sbx ports <name>`.
  if [ -z "$mapping" ]; then
    _acq_msb_ports_list "$name"
    return 0
  fi

  # SI-10: validate HOST:GUEST (both ints 1..65535) BEFORE either reaches an
  # `ssh -L` argv or a listener bind. Fail closed on anything else.
  local hport gport
  hport="${mapping%%:*}"
  gport="${mapping#*:}"
  if ! _acq_msb_valid_publish "$mapping" "$hport" "$gport"; then
    return 1
  fi

  # 1) Ensure the acq-managed key exists and is authorized (idempotent).
  _acq_msb_ssh_key_ensure || return 1
  _acq_msb_ssh_authorize || return 1

  # 2) Start `msb ssh serve` on an ephemeral loopback port. The helper confirms
  #    the listener is actually alive before returning (dead serve => non-zero),
  #    and publishes the live PID via _ACQ_MSB_LAST_BG_PID ($! is clobbered by the
  #    helper's own liveness probe).
  local sport serve_pid
  sport=$(_acq_msb_pick_ephemeral_port)
  _acq_msb_serve_start "$name" "$sport" || return 1
  serve_pid="$_ACQ_MSB_LAST_BG_PID"

  # 3) Open the backgrounded `ssh -L` tunnel: host H -> guest (sandbox) G. The
  #    helper confirms the forward established (dead ssh => non-zero); tear the
  #    serve listener down if it did not.
  local ssh_pid
  _acq_msb_forward_start "$sport" "$hport" "$gport" || {
    kill "$serve_pid" 2>/dev/null || true
    return 1
  }
  ssh_pid="$_ACQ_MSB_LAST_BG_PID"

  # 4) Record the serve+ssh PIDs (and the mapping) so teardown can clean up.
  _acq_msb_ports_record "$name" "$serve_pid" "$ssh_pid" "$sport" "$mapping"

  echo "acq(msb): published host 127.0.0.1:${hport} -> sandbox ${name} 127.0.0.1:${gport}" >&2
  echo "acq(msb):   via 'msb ssh serve' on 127.0.0.1:${sport} + ssh -L (ADR-0015)." >&2
  echo "acq(msb):   tear down with 'acq rm ${name}' (or 'acq stop ${name}')." >&2
}

# _acq_msb_valid_publish MAPPING HPORT GPORT — 0 if H:G is two ints 1..65535.
# SI-10 gate: unvalidated input must never reach `ssh -L` argv or a bind.
_acq_msb_valid_publish() {
  local mapping="$1" h="$2" g="$3" p
  case "$mapping" in
    *:*) ;;
    *) echo "acq(msb): ports: --publish must be HOST:GUEST, got '$mapping'." >&2; return 1 ;;
  esac
  for p in "$h" "$g"; do
    case "$p" in
      ""|*[!0-9]*)
        echo "acq(msb): ports: invalid port '$p' in '$mapping' (want integer 1..65535)." >&2
        return 1
        ;;
    esac
    if [ "$p" -lt 1 ] || [ "$p" -gt 65535 ]; then
      echo "acq(msb): ports: port '$p' out of range in '$mapping' (want 1..65535)." >&2
      return 1
    fi
  done
  return 0
}

# _acq_msb_ssh_key_ensure — create the acq-managed ed25519 key on first use.
# 0700 dir, 0600 key, under acq state (NOT the user's ~/.ssh). Idempotent.
_acq_msb_ssh_key_ensure() {
  acq_require_base "acq-managed ssh key dir" "$ACQ_MSB_SSH_DIR" || return 1
  acq_require_base "acq-managed ssh key" "$ACQ_MSB_SSH_KEY" || return 1
  if [ -f "$ACQ_MSB_SSH_KEY" ]; then
    return 0
  fi
  mkdir -p "$ACQ_MSB_SSH_DIR" || {
    echo "acq(msb): ports: cannot create key dir '$ACQ_MSB_SSH_DIR'." >&2; return 1
  }
  chmod 0700 "$ACQ_MSB_SSH_DIR" 2>/dev/null || true
  if ! command -v ssh-keygen >/dev/null 2>&1; then
    echo "acq(msb): ports: ssh-keygen not found on PATH (needed for the tunnel key)." >&2
    return 1
  fi
  # -N "" = no passphrase (non-interactive). We never print the key material.
  if ! ssh-keygen -t ed25519 -N "" -f "$ACQ_MSB_SSH_KEY" >/dev/null 2>&1; then
    echo "acq(msb): ports: ssh-keygen failed to create the acq tunnel key." >&2
    return 1
  fi
  chmod 0600 "$ACQ_MSB_SSH_KEY" 2>/dev/null || true
  acq_debug "msb ports: generated acq-managed ssh key (${ACQ_MSB_SSH_KEY})"
  return 0
}

# _acq_msb_ssh_authorize — seat the acq public key via `msb ssh authorize`.
#
# Do this on every post-hoc publish instead of trusting a private marker file:
# msb's host-scoped authorized_keys can disappear independently of acq state
# (e.g. msb data reset/reinstall), and `msb ssh serve` then fails immediately.
# Authorizing an already-present key is harmless and keeps the path self-healing.
_acq_msb_ssh_authorize() {
  # `--file` is a HOST key native msb reads: pass the host form (ADR-0029).
  local _pubhost="${ACQ_MSB_SSH_KEY}.pub"
  if command -v host_path >/dev/null 2>&1; then
    _pubhost=$(host_path "$_pubhost")
  fi
  if ! _acq_msb_cli ssh authorize --file "$_pubhost" >/dev/null 2>&1; then
    echo "acq(msb): ports: 'msb ssh authorize' failed for the acq tunnel key." >&2
    return 1
  fi
  acq_debug "msb ports: authorized acq tunnel public key"
  return 0
}

# _acq_msb_pick_ephemeral_port — echo a loopback port for the serve listener.
#
# Robustness: the previous scheme was `20000 + ($$ % 40000)`, derived
# ONLY from the shell PID. That returned the SAME value for every call in one
# process, so a second `--publish` for the same sandbox collided with the first,
# and rapid test subshells with nearby PIDs raced. The listener binds loopback
# only, so a real collision just fails serve-start — but under the stubbed test
# harness (no real listener) it produced nondeterministic pass/fail.
#
# The port is now DISTINCT per call within a process and stays in a sane high,
# loopback-only range (20000..59999):
#   * a fixed per-process random base (_ACQ_MSB_PORT_BASE, evaluated once at
#     source time from $$/$RANDOM/seconds) spreads processes across the range, and
#   * a file-backed monotonic counter adds a per-call delta. The call site uses
#     command substitution ($(...)), which runs in a subshell, so an in-memory
#     variable would not survive back to the caller — the counter is persisted in
#     _ACQ_MSB_PORT_SEQ_FILE so base+1, base+2, … never collide within a process.
#
# Test seam: if ACQ_MSB_FORCE_SERVE_PORT is set to a valid 1..65535 integer, it
# is echoed verbatim (the counter is still advanced for real callers). scripts/
# test-acq pins this so it can assert the EXACT `msb ssh serve … --port` / `ssh
# -p` argv without racing the base/counter value. Real use leaves it unset and
# gets the distinct-per-call behavior above.
_acq_msb_pick_ephemeral_port() {
  local seq
  # Read-modify-write the persisted counter (subshell-safe, see header). A
  # missing/garbage file resets to 0; failures fall back to 0 (fail-open to a
  # valid port — a same-value collision only re-fails a real serve bind, never
  # corrupts state).
  # With no ports dir the counter is simply not persisted (never written to "/").
  seq=""
  [ -n "$_ACQ_MSB_PORT_SEQ_FILE" ] && seq=$(cat "$_ACQ_MSB_PORT_SEQ_FILE" 2>/dev/null)
  case "$seq" in ""|*[!0-9]*) seq=0 ;; esac
  seq=$(( seq + 1 ))
  if [ -n "$ACQ_MSB_PORTS_DIR" ] && [ -n "$_ACQ_MSB_PORT_SEQ_FILE" ]; then
    mkdir -p "$ACQ_MSB_PORTS_DIR" 2>/dev/null || true
    printf '%s\n' "$seq" >"$_ACQ_MSB_PORT_SEQ_FILE" 2>/dev/null || true
  fi

  # Deterministic test seam: pin the serve port for exact-shape assertions.
  case "${ACQ_MSB_FORCE_SERVE_PORT:-}" in
    "") ;;
    *[!0-9]*) ;;  # non-integer -> ignore the seam, fall through to selection
    *)
      if [ "$ACQ_MSB_FORCE_SERVE_PORT" -ge 1 ] && [ "$ACQ_MSB_FORCE_SERVE_PORT" -le 65535 ]; then
        echo "$ACQ_MSB_FORCE_SERVE_PORT"
        return 0
      fi
      ;;
  esac

  # base + counter, wrapped into a 40000-wide window at 20000. The counter is the
  # only term that varies between two calls in one process, so consecutive calls
  # are guaranteed distinct until it wraps (40000 calls — far beyond any publish
  # burst). Loopback-only listener, valid 20000..59999 range.
  echo $(( 20000 + ( (_ACQ_MSB_PORT_BASE + seq) % 40000 ) ))
}

# _acq_msb_serve_start NAME SPORT — background `msb ssh serve` on 127.0.0.1:SPORT.
# Publishes the live serve PID in _ACQ_MSB_LAST_BG_PID for the caller to capture
# ($! is not reliably the helper's background job across a function boundary, so
# the caller cannot read its own $!). Returns non-zero if the backgrounded serve
# dies within the settle window (e.g. cannot bind the loopback port), so a dead
# listener is never reported as a successful publish (was: unconditional return
# 0, which made the caller's `|| return 1` guard dead for async failures). NOTE:
# this is a best-effort liveness probe, not a durable health guarantee — a serve
# that dies just AFTER the settle window will still be recorded (teardown then
# kills an already-dead pid, which is harmless).
_acq_msb_serve_start() {
  local name="$1" sport="$2"
  acq_debug "msb ssh serve $name --host 127.0.0.1 --port $sport (backgrounded)"
  # NOT through _acq_msb_cli: wrapping a command in a shell function makes bash
  # fork a subshell for the background job, so $! is that subshell — not `msb`.
  # Teardown/failure then kill the wrapper and orphan the still-listening
  # `msb ssh serve` (its loopback port stays bound). A bare env-prefixed simple
  # command is exec-optimized into the real process, so $! IS `msb` and the kill
  # reaches it. The env prefix therefore stays inline here; ADR-0029 lists the
  # three sites that must inline it (this one plus the two `exec msb exec`).
  acq_backend_check_version
  MSYS2_ARG_CONV_EXCL='*' msb ssh serve "$name" --host 127.0.0.1 --port "$sport" >/dev/null 2>&1 &
  local pid=$!
  # Give the listener a beat to fail fast (bind error, bad sandbox), then confirm
  # it is still alive. kill -0 probes liveness without signalling. `command sleep`
  # bypasses any shell-function `sleep` override so the settle window is real.
  command sleep "${ACQ_MSB_SERVE_SETTLE:-1}" 2>/dev/null || sleep "${ACQ_MSB_SERVE_SETTLE:-1}"
  if ! kill -0 "$pid" 2>/dev/null; then
    wait "$pid" 2>/dev/null || true
    echo "acq(msb): ports: 'msb ssh serve' on 127.0.0.1:${sport} exited immediately (could not start listener)." >&2
    return 1
  fi
  # Publish the pid explicitly: the caller cannot read its own $! for a job this
  # function backgrounded, so hand it over by name.
  _ACQ_MSB_LAST_BG_PID="$pid"
  return 0
}

# _acq_msb_forward_start SPORT HPORT GPORT — background OpenSSH -L local forward.
# Binds host 127.0.0.1:HPORT to the SANDBOX's 127.0.0.1:GPORT (the -L destination
# resolves INSIDE the guest, per ADR-0015). Uses the acq key + a dedicated
# known_hosts under acq state (accept-new against the ephemeral loopback listener).
# Publishes the live ssh PID in _ACQ_MSB_LAST_BG_PID. Returns non-zero if the
# forward dies within the settle window (ExitOnForwardFailure makes ssh exit fast
# when the local bind/forward fails), or if the requested host listener is not
# reachable after startup. This avoids recording a dead/non-listening tunnel.
_acq_msb_forward_start() {
  local sport="$1" hport="$2" gport="$3"
  if ! command -v ssh >/dev/null 2>&1; then
    echo "acq(msb): ports: ssh not found on PATH (needed for -L forwarding)." >&2
    return 1
  fi
  acq_debug "ssh -p $sport -N -L 127.0.0.1:${hport}:127.0.0.1:${gport} ${ACQ_MSB_SSH_USER}@127.0.0.1"
  # -o IdentitiesOnly=yes: use ONLY the acq -i key, so a loaded agent/other keys
  #   can't burn MaxAuthTries before it. -F none: ignore the user's ~/.ssh/config
  #   so the loopback tunnel is hermetic and cannot be altered out from under acq.
  # -n / BatchMode / NumberOfPasswordPrompts=0: fail closed instead of hanging or
  #   staying alive while waiting for interactive auth on a backgrounded tunnel.
  ssh -p "$sport" -N -n \
    -F none \
    -i "$ACQ_MSB_SSH_KEY" \
    -o IdentitiesOnly=yes \
    -o BatchMode=yes \
    -o NumberOfPasswordPrompts=0 \
    -o StrictHostKeyChecking=accept-new \
    -o "UserKnownHostsFile=${ACQ_MSB_SSH_KNOWN_HOSTS}" \
    -o ExitOnForwardFailure=yes \
    -L "127.0.0.1:${hport}:127.0.0.1:${gport}" \
    "${ACQ_MSB_SSH_USER}@127.0.0.1" >/dev/null 2>&1 &
  local pid=$!
  command sleep "${ACQ_MSB_FORWARD_SETTLE:-1}" 2>/dev/null || sleep "${ACQ_MSB_FORWARD_SETTLE:-1}"
  if ! kill -0 "$pid" 2>/dev/null; then
    wait "$pid" 2>/dev/null || true
    echo "acq(msb): ports: ssh -L 127.0.0.1:${hport} -> 127.0.0.1:${gport} failed to establish (forward rejected, auth failed, or bind in use)." >&2
    return 1
  fi
  if ! _acq_msb_forward_listener_ready "$hport"; then
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    echo "acq(msb): ports: ssh -L did not open host listener 127.0.0.1:${hport}." >&2
    return 1
  fi
  _ACQ_MSB_LAST_BG_PID="$pid"
  return 0
}

_acq_msb_forward_listener_ready() {
  local port="$1" attempts="${ACQ_MSB_FORWARD_PROBE_ATTEMPTS:-20}" delay="${ACQ_MSB_FORWARD_PROBE_DELAY:-0.1}" i=0
  while [ "$i" -lt "$attempts" ]; do
    # shellcheck disable=SC3025
    if ( : >"/dev/tcp/127.0.0.1/${port}" ) >/dev/null 2>&1; then
      return 0
    fi
    i=$(( i + 1 ))
    command sleep "$delay" 2>/dev/null || sleep "$delay"
  done
  return 1
}

# _acq_msb_ports_pidfile NAME — echo the per-sandbox PID state file path, but ONLY
# for a safe sandbox name. The name interpolates into a filesystem path used by
# `rm -f` (teardown) and `>>` (record); a name with a slash or a leading '..'
# would escape ACQ_MSB_PORTS_DIR. Fail closed (empty output, non-zero) on anything
# outside the sandbox-name charset acq itself produces (slugify -> [a-z0-9-]).
_acq_msb_ports_pidfile() {
  local name="$1"
  case "$name" in
    ""|*[!A-Za-z0-9_-]*|-*)
      echo "acq(msb): ports: refusing unsafe sandbox name '$name' for state path." >&2
      return 1
      ;;
  esac
  acq_require_base "ports state dir" "$ACQ_MSB_PORTS_DIR" || return 1
  printf '%s/%s.pids' "$ACQ_MSB_PORTS_DIR" "$name"
}

# _acq_msb_ports_record NAME SERVE_PID SSH_PID SPORT MAPPING — append a tracking
# record so teardown can find and kill the pair. One line per publish:
#   <serve_pid> <ssh_pid> <sport> <mapping>
_acq_msb_ports_record() {
  local name="$1" serve_pid="$2" ssh_pid="$3" sport="$4" mapping="$5" pidfile
  pidfile=$(_acq_msb_ports_pidfile "$name") || return 0
  mkdir -p "$ACQ_MSB_PORTS_DIR" 2>/dev/null || true
  printf '%s %s %s %s\n' "$serve_pid" "$ssh_pid" "$sport" "$mapping" \
    >>"$pidfile" 2>/dev/null || true
}

# _acq_msb_ports_teardown NAME — kill any recorded serve/ssh PIDs for NAME and
# remove its state file. Defensive: killing a dead PID is a no-op; a missing
# state file is fine (a sandbox with no published port has nothing to clean up).
_acq_msb_ports_teardown() {
  local name="$1" pidfile
  pidfile=$(_acq_msb_ports_pidfile "$name") || return 0
  [ -f "$pidfile" ] || return 0
  local serve_pid ssh_pid _rest
  while read -r serve_pid ssh_pid _rest; do
    [ -n "$serve_pid" ] && kill "$serve_pid" 2>/dev/null || true
    [ -n "$ssh_pid" ] && kill "$ssh_pid" 2>/dev/null || true
  done <"$pidfile"
  rm -f "$pidfile" 2>/dev/null || true
  acq_debug "msb ports: tore down published-port tunnels for $name"
  return 0
}

# _acq_msb_ports_list NAME — print NAME's published port mappings to stdout, one
# per line, each line CONTAINING the port digits so a `grep -q <port>` matches
# (openchamber verify relies on this). Two sources, both DEFENSIVE (a query must
# never hard-fail): (a) create-time `-p HOST:GUEST` NAT mappings known to msb,
# read from `msb inspect <name> --format json`; (b) acq's recorded post-hoc
# ssh -L tunnels from the ADR-0015 state file. Empty list -> just exit 0.
_acq_msb_ports_list() {
  local name="$1" pidfile _sport _map _serve _ssh
  # (a) create-time NAT mappings (best-effort; absent field/tool is not an error).
  _acq_msb_ports_from_inspect "$name"
  # (b) recorded post-hoc ssh -L tunnels: `<serve_pid> <ssh_pid> <sport> <H:G>`.
  pidfile=$(_acq_msb_ports_pidfile "$name") || return 0
  [ -f "$pidfile" ] || return 0
  while read -r _serve _ssh _sport _map; do
    [ -n "$_map" ] || continue
    printf 'sandbox %s -> host 127.0.0.1:%s (post-hoc ssh -L)\n' \
      "${_map#*:}" "${_map%%:*}"
  done <"$pidfile"
  return 0
}

# _acq_msb_ports_from_inspect NAME — extract create-time host/guest port mappings
# from `msb inspect NAME --format json` and print one per line as
# `guest <G> -> host <H> (create-time -p)`.
#
# Canonical JSON shape (do NOT re-guess this — it is defined in the microsandbox
# source, not just observed): `msb inspect --format json` emits the sandbox's
# active config under `.active_config` (with the requested config mirrored under
# `.config`), and published ports live at `<config>.network.ports[]`. Each entry
# is a `PublishedPort` struct serialized as:
#     { "host_port": <u16>, "guest_port": <u16>,
#       "protocol": "tcp"|"udp", "host_bind": "<ip>" }
# See microsandbox `crates/network/lib/config.rs` (`struct PublishedPort`) and
# `crates/cli/lib/commands/inspect.rs` (the `--format json` assembly) — pinned to
# msb 0.6.7. `host_bind` defaults to loopback (127.0.0.1).
#
# Prefer `jq`; else a dependency-free `host_port`/`guest_port` scan (which
# deliberately ignores `host_bind`, whose dotted IP would otherwise be mistaken
# for port digits). Missing tool/field or no output are silent no-ops (return 0)
# — a query must never hard-fail.
_acq_msb_ports_from_inspect() {
  local name="$1" json line h g
  json=$(_acq_msb_cli inspect "$name" --format json 2>/dev/null) || return 0
  [ -n "$json" ] || return 0
  local lines=""
  if command -v jq >/dev/null 2>&1; then
    # msb 0.6.7 shape first; fall back to a few plausible legacy field names.
    # `?//empty` keeps a missing path from erroring; each port -> "H:G".
    # `|| true`: acq runs under `set -euo pipefail`; a jq that emits nothing (no
    # ports) can still exit non-zero and would otherwise abort this query.
    # `tr -d '\r'`: a native Windows jq (used from Git Bash) ends each line with
    # CRLF; a trailing CR would fail the digit guard below and drop the port.
    lines=$(printf '%s' "$json" | jq -r '
      [ ((.active_config.network.ports?) // (.config.network.ports?)
          // .ports? // .portMappings? // .publishedPorts? // [])[]?
        | if type=="string" then .
          elif type=="object" then
            (((.host_port // .hostPort // .host)|tostring) + ":" +
             ((.guest_port // .guestPort // .guest // .container)|tostring))
          else empty end ]
      | .[]?' 2>/dev/null | tr -d '\r') || true
  fi
  if [ -z "$lines" ]; then
    # jq absent/failed: dependency-free. Read the ports array as flat key:value
    # tokens and pull explicit host_port/guest_port pairs. We match ONLY the
    # *_port keys so `host_bind: "127.0.0.1"` can't leak dotted-IP digits.
    # `|| true`: with no ports the `grep` matches nothing and exits 1, which under
    # `set -euo pipefail` would abort this LIST query (a query must never hard-
    # fail); swallow it so an empty result stays a clean rc=0.
    lines=$(printf '%s' "$json" \
      | tr -d '" ' \
      | tr ',{}[]' '\n\n\n\n\n' \
      | grep -E '^(host_port|guest_port):[0-9]{1,5}$' 2>/dev/null \
      | _acq_msb_pair_lines) || true
  fi
  [ -n "$lines" ] || return 0
  printf '%s\n' "$lines" | while IFS= read -r line; do
    [ -n "$line" ] || continue
    h="${line%%:*}"; g="${line#*:}"
    case "$h" in ""|*[!0-9]*) continue ;; esac
    case "$g" in ""|*[!0-9]*) continue ;; esac
    printf 'sandbox %s -> host 127.0.0.1:%s (create-time -p)\n' "$g" "$h"
  done
  return 0
}

# _acq_msb_pair_lines — read a flat stream of `<key>:<value>` port tokens on
# stdin (host_port:N, guest_port:N, …, in msb's array order) and emit "H:G" per
# host/guest pair, keyed by name so ordering variations still pair correctly.
# Dependency-free helper for the jq-absent fallback in
# _acq_msb_ports_from_inspect. A dangling host without a following guest (or
# vice versa) is dropped. bash-3.2 safe.
_acq_msb_pair_lines() {
  local h="" g="" tok k v
  while read -r tok; do
    k="${tok%%:*}"; v="${tok#*:}"
    case "$k" in
      host_port)  h="$v" ;;
      guest_port) g="$v" ;;
      *) continue ;;
    esac
    if [ -n "$h" ] && [ -n "$g" ]; then
      printf '%s:%s\n' "$h" "$g"; h=""; g=""
    fi
  done
}
# ---------------------------------------------------------------------------
# acq_backend_apply_kit — apply a kit into an existing sandbox mid-life
# ---------------------------------------------------------------------------
# msb has no native "kit add"; translate the kit → msb exec command sequence.

acq_backend_apply_kit() {
  local name="$1" kitref="$2"
  local kitdir
  kitdir=$(_acq_msb_fetch_kit "$kitref") || {
    echo "acq(msb): error: could not fetch kit: $(kit_ref_display "$kitref")" >&2
    return 1
  }
  # Volumes are creation-time only (ADR-0023): a mid-life apply cannot attach
  # them, so say so instead of leaving the kit's storage requirement silently
  # unmet. (Provision-time applies do not pass here — their volumes were
  # mounted at create.)
  if [ -n "$(kit_spec_volumes "${kitdir}/spec.yaml" 2>/dev/null)" ]; then
    echo "acq(msb): note: this kit declares volumes:, which apply at CREATE time only —" >&2
    echo "acq(msb):   this apply skips them. Recreate the sandbox (acq rm && acq run) to mount them." >&2
  fi
  # No merged-env array on purpose: a mid-life apply knows only THIS kit, so
  # _acq_msb_apply_kit_dir uses its persisted-marker fallback (see its step 3).
  _acq_msb_apply_kit_dir "$name" "$kitdir"
}

# _acq_msb_heal_kit_set NAME BUILTIN_COUNT KITREF... — the heal's kit loop: fetch
# every ref, merge their environment[] in a pre-pass (see
# _acq_msb_merge_kit_env_into for why fetch and apply must be separate loops),
# reset the marker, then apply each kit with that merged env. Returns 1 if any of
# the first BUILTIN_COUNT refs failed to fetch or apply (the caller's provenance
# verdict), 0 otherwise. Explicit secret recovery instead requires ALL selected
# refs to succeed. _builtin mirrors _dirs so a built-in's apply failure stays
# attributable across the two loops.
_acq_msb_heal_kit_set() {
  local name="$1" builtin_count="$2"
  shift 2
  local kitref kitdir i=0 ok=1
  local _dirs=() _builtin=()
  for kitref in "$@"; do
    if kitdir=$(_acq_msb_fetch_kit "$kitref"); then
      _dirs+=("$kitdir")
      if [ "$i" -lt "$builtin_count" ]; then _builtin+=(1); else _builtin+=(0); fi
    else
      echo "acq(msb): warning: could not fetch kit for healing: $(kit_ref_display "$kitref")" >&2
      # A built-in kit that can't even be fetched means we cannot claim the
      # bundle is current. Secret recovery also requires every extra kit.
      if [ "$i" -lt "$builtin_count" ] || [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" = 1 ]; then ok=0; fi
    fi
    i=$((i + 1))
  done
  local _merged=() _specs=()
  for kitdir in ${_dirs[@]+"${_dirs[@]}"}; do
    _specs+=("${kitdir}/spec.yaml")
  done
  _acq_msb_merge_kit_env_into _merged ${_specs[@]+"${_specs[@]}"} || {
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
  }
  _acq_msb_reset_kit_env "$name" || {
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
  }
  local _ki
  for _ki in ${_dirs[@]+"${!_dirs[@]}"}; do
    if ! _acq_msb_apply_kit_dir "$name" "${_dirs[$_ki]}" _merged; then
      if [ "${_builtin[$_ki]}" -eq 1 ] || [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" = 1 ]; then ok=0; fi
    fi
  done
  [ "$ok" -eq 1 ]
}

# ---------------------------------------------------------------------------
# acq_backend_ensure_kits_applied — best-effort heal of a sandbox missing kits
# ---------------------------------------------------------------------------
# msb sandboxes are recreated cheaply and msb has no in-place kit-add that
# preserves state guarantees the way sbx 0.35.0 does. Rather than silently
# destroy state, re-apply the neutral kits idempotently (files are overwritten,
# commands are idempotent / install-marker-gated unless a forced re-apply is
# requested). If a caller needs a clean
# rebuild, they can `acq rm && acq run`.

acq_backend_ensure_kits_applied() {
  local name="$1"
  # A kit ref refused at input (latched by _build_kit_list) stops the heal, as
  # the Python acq does; the caller warns and attaches anyway.
  if command -v _acq_require_kit_refs >/dev/null 2>&1 && ! _acq_require_kit_refs; then
    echo "acq: the kits of sandbox '$name' were not re-applied (see above)." >&2
    return 1
  fi
  if command -v acq_provider_selection_load >/dev/null 2>&1; then
    acq_provider_selection_load msb "$name" || return 1
  fi
  # START-IF-STOPPED (ADR-0017). This heal loop drives `msb exec` against
  # the guest for every kit (feature-probe, file drops, startup re-run). Those
  # exec calls FAIL against a STOPPED guest, so a stopped sandbox must be started
  # BEFORE any healing. This is also what makes `acq run <stopped-sandbox>` work
  # end-to-end: the dispatcher's `run` path (and the `start`/`restart` verb) call
  # ensure_kits_applied BEFORE acq_backend_attach, and attach's own `msb exec`
  # would likewise fail on a stopped guest — so starting here, at the TOP of the
  # heal, covers both the heal and the subsequent attach with a single guarded
  # start. Idempotent: an already-running sandbox is a harmless no-op (guarded by
  # _acq_msb_is_running). acq_backend_start itself BLOCKS on exec-readiness before
  # returning (see its definition — the S1 readiness fix), so we do not repeat the
  # exec-ready wait here: the guest is booted and exec-ready by the time the resume
  # returns. Starting is best-effort — a start/readiness failure emits a warning
  # but does not abort the heal. We do NOT suppress acq_backend_start's stderr:
  # `msb start` diagnoses the real cause (e.g. a missing bound secret) on its own
  # stderr, and masking it with only a generic warning would hide the root cause
  # (repo Failure-Handling rule: report and diagnose, don't mask).
  if ! _acq_msb_is_running "$name"; then
    acq_debug "msb ensure_kits_applied: $name is stopped; starting before heal"
    acq_backend_start "$name" >/dev/null || {
      echo "acq(msb): warning: 'msb start $name' failed (see the error above); healing may not apply." >&2
      [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
    }
  fi
  # Re-establish the host ssh-agent forward on THIS re-attach (ADR-0021). The
  # provision path wires it and acq_backend_start restarts the bridge on a
  # stopped→resume; but a re-attach to an ALREADY-RUNNING sandbox reaches neither
  # (the start-if-stopped block above is a no-op), so nothing would (re)start the
  # bridge or write the SSH_AUTH_SOCK marker that attach/exec/kit injection keys
  # off. Without this, re-attaching to a running sandbox left the guest process
  # env with no SSH_AUTH_SOCK even though the create-time --vsock route was
  # present — the reported "have to export SSH_AUTH_SOCK by hand" symptom. Cheap
  # no-op when no host forward is requested or the sandbox has no vsock route.
  _acq_msb_ensure_ssh_agent_forward "$name"
  # Re-run the agent-user setup. It is idempotent and not gated on any recorded
  # marker (a guest-reported success is not trusted to skip it), and it includes
  # the login-shell sync that heals a sandbox whose agent user was created with
  # /bin/sh before the passwd-shell setup existed. Best-effort like the rest of
  # the heal.
  _acq_msb_ensure_agent_user "$name" || {
    echo "acq(msb): warning: agent-user heal failed for '$name'." >&2
    [ "${_ACQ_MSB_STRICT_SECRET_RESTORE:-0}" != 1 ] || return 1
  }
  # Rebuild after any persisted refs were loaded by the dispatcher. CLI-supplied
  # `--kit <ref>` refs must be healed too, exactly as the provision path folds
  # them in, so resumed kit services come back with their startup re-run.
  local agent
  agent=$(acq_backend_recorded_agent "$name")
  _acq_msb_select_kits "$agent" || return 1
  local kits=()
  for kitref in ${KITS[@]+"${KITS[@]}"}; do kits+=("$kitref"); done
  local builtin_count="${ACQ_BUILTIN_KIT_COUNT:-4}"
  local kitref kitdir i=0 ok=1
  acq_spin_start "Refreshing configuration kits"
  _acq_msb_heal_kit_set "$name" "$builtin_count" ${kits[@]+"${kits[@]}"} || ok=0
  acq_spin_stop "Refreshing configuration kits"
  # Record host-side bundle provenance ONLY when every built-in kit applied.
  # msb re-applies all built-in kits idempotently, so on full
  # success the sandbox carries the currently pinned bundle. Best-effort write.
  if [ "$ok" -eq 1 ]; then
    acq_provenance_write msb "$name" "$agent" || true
    return 0
  fi
  return 1
}

# ---------------------------------------------------------------------------
# acq_backend_secret_set — store in the acq secret store (msb reads it at create)
# ---------------------------------------------------------------------------
# Credentials are owned by acq's backend-neutral store
# (acq.backends/secret-store.sh). `acq secret set` on the msb backend writes the
# value into the same acq store the sbx path uses, keyed acq.<service> or
# acq.<sandbox>.<service>. At provision, acq_backend_provision reads it back and
# binds it with `msb --secret ENV@HOST` (value in a transient env var, never
# argv, never the sandbox config). No separate msb secret store is written.
#
# Usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]

# _acq_msb_parse_secret_scope SERVICE_OUT SCOPE_OUT ARG... — parse the leading
# `-g/--global | SANDBOX | <service>` scope token shared by secret set/rm.
# Writes the resolved service name to the var named by SERVICE_OUT, the scope
# (sandbox name, empty for global/default) to SCOPE_OUT, and the number of
# positional args the scope+service consumed to the global
# _ACQ_MSB_SCOPE_CONSUMED so the caller can `shift` past them. (A count is passed
# via a global rather than stdout because writing the by-name out-vars must happen
# in the caller's shell, not a `$(...)` subshell.) Mirrors the sbx wrapper:
# -g/--global -> global; a leading bare token before the service -> sandbox name;
# a leading -flag or a lone token -> service itself.
_acq_msb_parse_secret_scope() {
  local _svc_out="$1" _scope_out="$2"
  shift 2
  local _service="${1:-}" _scope="" _consumed=1
  case "$_service" in
    -g|--global)
      _service="${2:-}"; _consumed=2
      ;;
    -*)
      ;;
    *)
      local _next="${2:-}"
      case "$_next" in
        ""|-*) ;;
        *) _scope="$_service"; _service="$_next"; _consumed=2 ;;
      esac
      ;;
  esac
  # Clamp to the args actually present: for `secret set` (0 args) or `secret set
  # -g` (1 arg) the scope+service is incomplete, but the caller still `shift`s
  # this count under `set -euo pipefail` — an over-shift would abort BEFORE the
  # "missing service name" usage message (the OLD code used `shift || true`).
  [ "$_consumed" -gt "$#" ] && _consumed="$#"
  eval "$_svc_out=\$_service"
  eval "$_scope_out=\$_scope"
  _ACQ_MSB_SCOPE_CONSUMED="$_consumed"
}

# _acq_msb_parse_host_env HOST_OUT ENV_OUT ARG... — parse optional --host/--env
# (a custom endpoint's mapping) from the trailing args into the named vars.
# Accepts both `--host H`/`--env E` and `--host=H`/`--env=E` forms. Built-ins
# (usai, github) need no flags — their mapping is compiled in.
_acq_msb_parse_host_env() {
  local _host_out="$1" _env_out="$2"
  shift 2
  local _host="" _env_var="" _arg _value
  while [ "$#" -gt 0 ]; do
    _arg="$1"; shift
    case "$_arg" in
      --restart) _ACQ_MSB_SECRET_RESTART=1; continue ;;
      --host|--env)
        _value="${1:-}"
        case "$_value" in ''|-*) echo "acq(msb): $_arg requires a value." >&2; return 1 ;; esac
        shift ;;
      --host=*|--env=*)
        _value="${_arg#*=}"
        case "$_value" in ''|-*) echo "acq(msb): ${_arg%%=*} requires a value." >&2; return 1 ;; esac ;;
      *) echo 'acq(msb): unsupported secret set option.' >&2; return 1 ;;
    esac
    case "$_arg" in --host*) _host="$_value" ;; --env*) _env_var="$_value" ;; esac
  done
  eval "$_host_out=\$_host"
  eval "$_env_out=\$_env_var"
}

# _acq_msb_env_name_ok NAME — a user-chosen credential env name is exported
# dynamically, so it must never be able to alias this adapter's own variables or
# the process/loader/shell control variables. Same shape provisioning enforces
# (upper-case identifier), minus a reserved set and the acq/msb/shell namespaces.
_acq_msb_env_name_ok() {
  case "$1" in
    ''|*[!A-Z0-9_]*|[!A-Z]*) return 1 ;;
    PATH|IFS|HOME|SHELL|ENV|USER|LOGNAME|PWD|OLDPWD|SHLVL|TMPDIR|CDPATH|GLOBIGNORE|PROMPT_COMMAND|PS1|PS2|PS4|TERM|LANG|SSH_*|BASH|BASH_*|BASHOPTS|BASHPID|LD_*|DYLD_*|ACQ_*|MSB_*|MICROSANDBOX_*|LC_*|FUNCNEST|SHELLOPTS|POSIXLY_CORRECT|MAIL|MAILPATH|MAILCHECK|TZ|HISTFILE) return 1 ;;
  esac
  return 0
}

# Every export/fallback uses this guard, not merely the requested-service path.
_acq_msb_binding_ok() {
  _acq_msb_env_name_ok "$1" || return 1
  [ -n "$2" ] || return 1
  case "$2" in ,*|*,|*,,*) return 1 ;; esac
  _acq_provider_fact_safe_host "$2" || return 1
  return 0
}

_acq_msb_binding_error() {
  local service
  service=$(printf '%s' "$1" | tr -c 'A-Za-z0-9_-' '_')
  echo "acq(msb): cannot resolve safe credential binding for service '$service'." >&2
  echo '     Repair its --host/--env mapping with acq secret set; use an upper-case, non-reserved env name and a valid host.' >&2
}

# _acq_msb_validate_endpoint_mapping HOST ENV — an accepted mapping is either
# absent (both empty) or a complete, well-formed HOST/ENV pair. Checked before the
# credential is read or stored, so a half-specified or malformed mapping can never
# reach the store (whose metadata helper treats an incomplete pair as a no-op) and
# silently leave an old/default mapping in force for the new value.
_acq_msb_validate_endpoint_mapping() {
  local _host="$1" _env="$2"
  [ -n "$_host" ] || [ -n "$_env" ] || return 0
  if [ -z "$_host" ] || [ -z "$_env" ]; then
    echo 'acq(msb): --host and --env must be given together.' >&2
    return 1
  fi
  if ! _acq_msb_binding_ok "$_env" "$_host"; then
    if ! _acq_msb_env_name_ok "$_env"; then
      echo 'acq(msb): invalid --env name (use an upper-case name matching [A-Z][A-Z0-9_]*' >&2
      echo '     that is not a shell, loader, acq or msb control variable).' >&2
    else
      echo 'acq(msb): invalid --host (use DNS names, optionally with ports, comma-separated; no wildcards).' >&2
    fi
    return 1
  fi
  return 0
}

# _acq_msb_has_own_value SERVICE SANDBOX — 0 when SANDBOX holds its own
# (sandbox-scoped) value for SERVICE, readable or not. The sandbox scope takes
# precedence over the global one, so a global set or rm must leave such a
# sandbox's credential bound (a per-sandbox, narrowed GitHub token is the usual
# case). Never prints a value.
_acq_msb_has_own_value() {
  local service="$1" sandbox="${2:-}" key v
  [ -n "$sandbox" ] || return 1
  key=$(_acq_secret_key "$service" "$sandbox" 2>/dev/null) || return 1
  if v=$(acq_secret_get "$key" 2>/dev/null) && [ -n "$v" ]; then
    v=""
    return 0
  fi
  v=""
  command -v _acq_secret_value_present_unreadable >/dev/null 2>&1 || return 1
  _acq_secret_value_present_unreadable "$key"
}

# _acq_msb_provider_delivered SERVICE SANDBOX — 0 when delivered, 1 for an
# intentional exclusion, 2 when the recorded selection cannot be evaluated.
# Create binds a provider only when the sandbox's selection delivers it (`--no-provider-kits`
# or an external-only selection leaves the default provider out), so a later
# `secret set` or key rotation must not push the key into that sandbox either.
# The selection is loaded in a subshell so the caller's globals are untouched.
# A record that exists but cannot be read, or holds an unknown selection mode,
# fails closed with an error: reading it as empty would look like a legacy
# record and deliver the default provider to a `--no-provider-kits` sandbox.
_acq_msb_provider_delivered() {
  local service="$1" sandbox="$2" key_env ids
  command -v acq_provider_selection_load >/dev/null 2>&1 || return 0
  command -v acq_provider_delivery_ids >/dev/null 2>&1 || return 0
  case "$service" in github) return 0 ;; esac
  key_env=$(acq_provider_credential_key_env "$service" 2>/dev/null) || key_env=""
  [ -n "$key_env" ] || return 0
  if ! acq_provenance_readable msb "$sandbox"; then
    _acq_msb_provider_selection_error "$service" "$sandbox"
    return 2
  fi
  if ! ids=$(acq_provider_selection_load msb "$sandbox" && acq_provider_delivery_ids "$sandbox" msb) 2>/dev/null; then
    _acq_msb_provider_selection_error "$service" "$sandbox"
    return 2
  fi
  case "
$ids
" in
    *"
$service
"*) return 0 ;;
  esac
  return 1
}

_acq_msb_provider_selection_error() {
  local service sandbox
  service=$(printf '%s' "$1" | tr -c 'A-Za-z0-9_-' '_')
  sandbox=$(printf '%s' "$2" | tr -c 'A-Za-z0-9_-' '_')
  echo "acq(msb): cannot evaluate provider selection for service '$service' on sandbox '$sandbox': its recorded selection is unreadable or invalid; no credential was delivered to this target." >&2
  echo '     Repair the saved provider selection, then rerun the update or recovery command.' >&2
}

# _acq_msb_refeed_eligible SERVICE SANDBOX SCOPE — 0 when a change to SERVICE
# in SCOPE (empty = global) should reach SANDBOX: a global change skips a
# sandbox with its own value, and any change skips a sandbox whose provider
# selection excludes the service. Returns 1 for those intentional skips, and
# 2 for selection-read/validation errors; callers must not discard the latter.
_acq_msb_refeed_eligible() {
  local service="$1" sandbox="$2" scope_name="${3:-}" rc=0
  if [ -z "$scope_name" ] && _acq_msb_has_own_value "$service" "$sandbox"; then
    acq_debug "msb modify: '$sandbox' keeps its own '$service' value"
    return 1
  fi
  _acq_msb_provider_delivered "$service" "$sandbox" || rc=$?
  if [ "$rc" -eq 1 ]; then
    acq_debug "msb modify: '$sandbox' provider selection excludes '$service'"
    return 1
  fi
  return "$rc"
}

# _acq_msb_refeed_one SANDBOX ENV HOST [OLD_ENV OLD_HOST] [--restart] — bind ENV@HOST in one
# sandbox (the value is already exported under ENV by the caller). A binding is
# never left behind under a stale name: when the service's previous binding
# differs (its env var was renamed, or its host changed), the old name is
# removed first with its own `--secret-rm`, so the old variable stops receiving
# the credential.
_acq_msb_refeed_one() {
  local sb="$1" _env="$2" _host="$3" _old_env="${4:-}" _old_host="${5:-}"
  local restart=()
  [ "${6:-}" != --restart ] || restart=(--restart)
  if [ -n "$_old_env" ] && { [ "$_old_env" != "$_env" ] || [ "$_old_host" != "$_host" ]; }; then
    if ! _acq_msb_cli modify "$sb" --secret-rm "$_old_env" </dev/null >/dev/null 2>&1; then
      echo "acq(msb): warning: could not unbind the previous binding $_old_env from sandbox '$sb'." >&2
      return 1
    fi
  fi
  if _acq_msb_cli modify "$sb" --secret "${_env}@${_host}" ${restart[@]+"${restart[@]}"} </dev/null >/dev/null 2>&1; then
    return 0
  fi
  # msb binds a secret on a stopped sandbox and replaces a bound one live, but
  # cannot add a new one to a running VM; the stored value is kept either way.
  echo "acq(msb): could not apply the credential to sandbox '$sb'. If it is running, msb cannot add a new secret to a running sandbox: run 'acq stop $sb', then re-run this 'acq secret set' (or start it with ACQ_IMPL=python, whose start binds stored credentials before boot)." >&2
  return 1
}

# _acq_msb_secret_refeed SERVICE SCOPE [OLD_ENV OLD_HOST] — bind or
# rotate a secret across sandboxes via `msb modify --secret ENV@HOST` (stopped
# sandboxes accept new bindings; running ones rotate existing bindings live,
# while adding a new binding to a running sandbox requires a stop first). A
# named SCOPE targets that sandbox; empty SCOPE sweeps all sandboxes, except
# those _acq_msb_refeed_eligible leaves alone. OLD_ENV/OLD_HOST name the
# service's binding before this change, unbound first when it differs. Echoes
# the count of sandboxes re-fed.
# Resolve each target's endpoint and credential independently, and fail when
# any eligible target cannot apply the change or restore after explicit restart.
#
# SECRET NEVER ON ARGV: the value is placed in the environment via a dynamic
# `export "$ENV=$val"` (an env ENTRY, invisible to `ps`/`/proc/<pid>/cmdline`),
# NOT via `env NAME=VAL msb …` — there NAME=VAL is an OPERAND on env(1)'s argv and
# would leak the token to any `ps -ww` for the life of the child. The var is
# unset immediately after the sweep.
_acq_msb_secret_refeed() {
  local service="$1" scope_name="$2" _old_env="${3:-}" _old_host="${4:-}"
  local applied=0 failed=0 sb targets rc previous
  # OPT-OUT of the live-refeed sweep. A GLOBAL `acq secret set -g <svc>` normally
  # re-feeds EVERY running sandbox so a rotated key takes effect without recreate.
  # That is correct for an operator, but destructive for an out-of-band caller
  # (notably scripts/verify-backends) that seeds a throwaway global key while the
  # user has their OWN live sandbox running: the sweep rebinds — and the paired
  # `secret rm -g` UNBINDS — the user's sandbox, breaking its USAi injection.
  # ACQ_SECRET_NO_LIVE_REFEED=1 makes set/rm store-only (no `msb modify` against
  # running VMs). The verifier sets it; interactive users never do.
  if [ -n "${ACQ_SECRET_NO_LIVE_REFEED:-}" ]; then
    acq_debug "msb modify: live refeed suppressed (ACQ_SECRET_NO_LIVE_REFEED)"
    printf '0\n'; return 0
  fi
  if [ -n "$scope_name" ]; then
    if ! acq_backend_exists "$scope_name"; then
      if _acq_msb_confirm_absent "$scope_name"; then
        echo "acq(msb): sandbox '$scope_name' not found; secret stored only." >&2
        printf '0\n'; return 0
      fi
      echo "acq(msb): cannot inspect sandbox '$scope_name'; secret stored only." >&2
      return 1
    fi
    targets="$scope_name"
  else
    targets=$(_acq_msb_cli list -q 2>/dev/null) || { echo 'acq(msb): cannot list sandboxes; secret stored only.' >&2; return 1; }
  fi
  while IFS= read -r sb; do
    sb="${sb%$'\r'}"
    [ -n "$sb" ] || continue
    rc=0
    _acq_msb_refeed_eligible "$service" "$sb" "$scope_name" </dev/null || rc=$?
    if [ "$rc" -ne 0 ]; then
      if [ "$rc" -ne 1 ]; then
        failed=$((failed + 1))
        echo 'acq(msb): secret stored, but provider selection could not be evaluated; the stored value is retained.' >&2
      fi
      continue
    fi
    if [ -z "$scope_name" ] && [ "${_ACQ_MSB_PREVIOUS_CAPTURED:-0}" = 1 ]; then
      previous=$(_acq_msb_secret_previous_target "$sb")
      _old_env=$(printf '%s' "$previous" | cut -f1)
      _old_host=$(printf '%s' "$previous" | cut -f2)
    fi
    rc=0
    _acq_msb_secret_apply_one "$service" "$sb" "$_old_env" "$_old_host" </dev/null || rc=$?
    if [ "$rc" -eq 0 ]; then
      applied=$((applied + 1))
      # This runs in a command substitution, so a rotation that must know WHICH
      # sandboxes took the key (to offer their restart) is handed a file to
      # append to; nothing else sets it.
      if [ -n "${_ACQ_MSB_REFED_FILE:-}" ]; then printf '%s\n' "$sb" >>"$_ACQ_MSB_REFED_FILE"; fi
    elif [ "$rc" -eq 2 ]; then
      acq_debug "msb modify: no endpoint mapping for $service on $sb; skipped"
    else
      failed=$((failed + 1))
      echo "acq(msb): secret stored, but failed to apply '$service' to '$sb'." >&2
      echo "     If MSB requires a restart, use Bash-only recovery: ACQ_IMPL=bash acq --backend msb secret set $sb $service --restart" >&2
      echo '     Restart interrupts running processes; no sandbox is recreated.' >&2
    fi
  done <<EOF
$targets
EOF
  if [ "$applied" -gt 0 ]; then acq_debug "msb modify: re-fed $service to $applied sandbox(es)"; fi
  printf '%s\n' "$applied"
  [ "$failed" -eq 0 ]
}

_acq_msb_secret_previous_target() {
  local i
  for ((i=0; i<${#_ACQ_MSB_PREVIOUS_TARGETS[@]}; i++)); do
    [ "${_ACQ_MSB_PREVIOUS_TARGETS[$i]}" = "$1" ] || continue
    printf '%s' "${_ACQ_MSB_PREVIOUS_BINDINGS[$i]}"
    return 0
  done
  return 0
}

# Resolve each sandbox separately: a global rotation must not overwrite a
# sandbox-scoped credential or endpoint. Subshell keeps transient exports local.
# Returns 2 (not applicable) when the target has no endpoint mapping for SERVICE.
_acq_msb_secret_apply_one() (
  local service="$1" sb="$2" old_env="${3:-}" old_host="${4:-}" binding env_name host val
  if [ "${_ACQ_MSB_SECRET_RESTART:-0}" = 1 ]; then
    acq_provider_selection_load msb "$sb" || return 1
  fi
  binding=$(_acq_msb_service_binding "$service" "$sb") || { _acq_msb_binding_error "$service"; return 1; }
  env_name=$(printf '%s' "$binding" | cut -f1)
  host=$(printf '%s' "$binding" | cut -f2)
  [ -n "$env_name" ] && [ -n "$host" ] || return 2
  _acq_msb_binding_ok "$env_name" "$host" || return 1
  val=$(acq_secret_resolve "$service" "$sb") && [ -n "$val" ] || return 1
  local flags=() names=() restart=()
  if [ "${_ACQ_MSB_SECRET_RESTART:-0}" = 1 ]; then
    _acq_msb_bind_secrets_into flags names "$sb" || return 1
    restart=(--restart)
  fi
  # shellcheck disable=SC2163
  export "$env_name=$val"
  # Backend output is not trusted to redact values. Report safe context upstream.
  _acq_msb_refeed_one "$sb" "$env_name" "$host" "$old_env" "$old_host" ${restart[@]+"${restart[@]}"} || return 1
  local secret_name
  for secret_name in ${names[@]+"${names[@]}"}; do unset "$secret_name"; done
  unset "$env_name"
  val=""
  if [ "${_ACQ_MSB_SECRET_RESTART:-0}" = 1 ]; then
    _acq_msb_secret_restore_startup "$sb" || return 1
  fi
)

_acq_msb_secret_restore_startup() {
  local sb="$1" _ACQ_MSB_STRICT_SECRET_RESTORE=1
  # modify --restart persists bindings but does not boot a stopped target.
  # Match normal kit healing: use the credential-aware start before readiness.
  if { ! _acq_msb_is_running "$sb" && ! acq_backend_start "$sb" >/dev/null 2>&1; } \
    || ! _acq_msb_wait_for_exec_ready "$sb" >/dev/null 2>&1 \
    || ! _acq_msb_start_ssh_agent_bridge "$sb" \
    || ! acq_cli_kits_load msb "$sb" >/dev/null 2>&1 \
    || ! acq_backend_ensure_kits_applied "$sb" >/dev/null 2>&1; then
    echo "acq(msb): modification succeeded, but startup restoration failed for '$sb'." >&2
    return 1
  fi
}

# _acq_msb_applied_notice COUNT NOUN — the post-refeed confirmation. msb swaps
# the value for NEW connections only, so a process that already holds an open
# connection (an agent harness keeps its HTTPS connection alive) keeps sending the
# old value until that connection ends; a sandbox restart is what ends it.
_acq_msb_applied_notice() {
  echo "      Applied to $1 $2(es); no recreate needed." >&2
  # Key rotation prints its own, sandbox-specific version of the next lines.
  [ -z "${_ACQ_MSB_ROTATING:-}" ] || return 0
  echo "      Processes that already have a connection open keep the previous value until" >&2
  echo "      they reconnect; restart the sandbox ('acq restart NAME') to be sure." >&2
}

# _acq_msb_secret_set_guidance SERVICE ENV HOST APPLIED — print a concise
# post-set confirmation. Storage/injection mechanics (bindings, on-the-wire
# substitution) are documented in the README and docs; the CLI only confirms
# what happened. An unmapped custom endpoint still needs the actionable
# --host/--env hint so the user can make it bindable.
_acq_msb_secret_set_guidance() {
  local service="$1" _env="$2" _host="$3" applied="$4"
  # NOTE: every `[ "$applied" -gt 0 ] && echo …` below is written as a full
  # if/then, NOT a bare `test && echo`. Under `set -e` a trailing bare `test`
  # that evaluates false makes this function return non-zero, which then
  # propagates through the caller (acq_backend_secret_set) BEFORE its `return 0`
  # — so `acq secret set` exits 1 even though the key was stored (this silently
  # broke both `acq secret set` under a strict shell and the verify-backends
  # seed). The if/then form always leaves a zero status on the false branch.
  case "$service" in
    usai|github)
      echo "acq: stored '$service' in the acq secret store." >&2
      if [ "$applied" -gt 0 ]; then
        _acq_msb_applied_notice "$applied" sandbox
      fi
      ;;
    *)
      if [ -n "$_env" ] && [ -n "$_host" ]; then
        echo "acq: stored '$service' in the acq secret store (bound as ${_env}@${_host})." >&2
        if [ "$applied" -gt 0 ]; then
          _acq_msb_applied_notice "$applied" sandbox
        fi
      elif [ "$applied" -gt 0 ]; then
        echo "acq: stored '$service' in the acq secret store." >&2
        _acq_msb_applied_notice "$applied" "running sandbox"
      else
        echo "acq: stored '$service' in the acq secret store, but it has no endpoint" >&2
        echo "      mapping, so it cannot be bound. Provide --host HOST --env ENV, e.g.:" >&2
        echo "      acq secret set -g $service --host api.example.com --env API_KEY" >&2
      fi
      ;;
  esac
  return 0
}

acq_backend_secret_set() {
  local service scope_name
  _acq_msb_parse_secret_scope service scope_name "$@"
  shift "$_ACQ_MSB_SCOPE_CONSUMED"

  if [ -z "$service" ]; then
    echo "acq(msb): secret set: missing service name" >&2
    echo "     usage: acq secret set [-g | SANDBOX] <service> [--host HOST --env ENV]" >&2
    return 1
  fi

  # Parse optional --host/--env (a CUSTOM endpoint's mapping). These are recorded
  # as a non-secret sidecar so the provision path can bind the service generically
  # via `msb --secret ENV@HOST`. Built-ins (usai, github) need no
  # flags — their mapping is compiled in.
  local host env_var _ACQ_MSB_SECRET_RESTART=0
  _acq_msb_parse_host_env host env_var "$@" || return 1
  _acq_msb_validate_endpoint_mapping "$host" "$env_var" || return 1
  if [ "$_ACQ_MSB_SECRET_RESTART" = 1 ] && [ -z "$scope_name" ]; then
    echo 'acq(msb): --restart requires a named sandbox; refusing a global restart.' >&2
    return 1
  fi

  if ! command -v acq_secret_set_interactive >/dev/null 2>&1; then
    echo "acq(msb): internal error: secret store not loaded" >&2
    return 1
  fi

  # The binding BEFORE this set: a new --host/--env sidecar can rename the env
  # var or move the host, and running sandboxes still hold the old binding.
  local _old_binding _old_env _old_host _old_rc=0
  _old_binding=$(_acq_msb_secret_previous_binding "$service" "$scope_name" "$host" "$env_var") || _old_rc=$?
  [ "$_old_rc" -ne 1 ] || return 1
  _old_env=$(printf '%s' "$_old_binding" | cut -f1)
  _old_host=$(printf '%s' "$_old_binding" | cut -f2)
  local _ACQ_MSB_PREVIOUS_TARGETS=() _ACQ_MSB_PREVIOUS_BINDINGS=() _ACQ_MSB_PREVIOUS_CAPTURED=0
  if [ -z "$scope_name" ] && [ -z "${ACQ_SECRET_NO_LIVE_REFEED:-}" ] && [ "$_old_rc" != 2 ]; then
    _acq_msb_secret_capture_previous "$service" || return 1
  fi

  # Store into the acq-owned store (keychain/file); value read from TTY/stdin.
  # host/env (when supplied) are persisted as a non-secret endpoint sidecar.
  acq_secret_set_interactive "$service" "$scope_name" "$host" "$env_var" || return 1
  # The store helper suppresses a failed mapping write. The value is already
  # stored at this point, so confirm the requested mapping actually resolved and
  # refuse to apply through stale metadata if it did not.
  if [ -n "$host" ] && [ -n "$env_var" ]; then
    local _stored
    _stored=$(acq_secret_meta_resolve_exact "$service" "$scope_name" 2>/dev/null) || _stored=""
    if [ "$_stored" != "$(printf '%s\t%s' "$host" "$env_var")" ]; then
      echo "acq(msb): '$service' value was stored, but its endpoint mapping could not be saved;" >&2
      echo '     no sandbox was modified. Fix the secret store and rerun the same command.' >&2
      return 1
    fi
  fi

  if [ "$_old_rc" = 2 ]; then
    _acq_msb_secret_repair_targets "$scope_name" || return 1
  fi

  # Live rotation: new bindings require a restart; report failures per sandbox.
  # Driven off the single binding table so every bound service (usai, github, ...) rotates in place — not just usai.
  local _env _host _binding applied
  # Guidance is not a global gate: target resolution below owns the verdict,
  # including scoped-only mappings and invalid per-sandbox metadata.
  _binding=$(_acq_msb_service_binding "$service" "$scope_name") || _binding=""
  _env=$(printf '%s' "$_binding" | cut -f1)
  _host=$(printf '%s' "$_binding" | cut -f2)
  applied=$(_acq_msb_secret_refeed "$service" "$scope_name" "$_old_env" "$_old_host") || return 1

  _acq_msb_secret_set_guidance "$service" "$_env" "$_host" "$applied"
  return 0
}

# Snapshot effective target endpoints before a global metadata write. A scoped
# endpoint can inherit the global value without inheriting the global endpoint.
_acq_msb_secret_capture_previous() {
  local targets sb binding rc
  targets=$(_acq_msb_cli list -q 2>/dev/null) || {
    echo 'acq(msb): cannot list sandboxes before rotation; no credential was stored.' >&2
    return 1
  }
  while IFS= read -r sb; do
    sb="${sb%$'\r'}"; [ -n "$sb" ] || continue
    rc=0
    _acq_msb_refeed_eligible "$1" "$sb" '' </dev/null || rc=$?
    if [ "$rc" -ne 0 ]; then
      [ "$rc" -ne 1 ] || continue
      echo 'acq(msb): cannot snapshot provider selection before rotation; no credential was stored.' >&2
      return 1
    fi
    binding=$(_acq_msb_service_binding "$1" "$sb") || {
      echo "acq(msb): cannot resolve the previous endpoint for '$1' on '$sb'; repair its --host/--env mapping before rotation." >&2
      return 1
    }
    _ACQ_MSB_PREVIOUS_TARGETS+=("$sb")
    _ACQ_MSB_PREVIOUS_BINDINGS+=("$binding")
  done <<EOF
$targets
EOF
  _ACQ_MSB_PREVIOUS_CAPTURED=1
}

# Explicit replacement can repair invalid metadata; without it do not read a
# credential or let errexit silently abort. An unknown old binding cannot be
# safely removed. Return 2 to distinguish metadata repair from VM repair.
_acq_msb_secret_previous_binding() {
  local binding
  if binding=$(_acq_msb_service_binding "$1" "$2"); then
    printf '%s' "$binding"
    return 0
  fi
  if [ -n "$3" ] && [ -n "$4" ]; then
    echo 'acq(msb): replacing an unresolved endpoint mapping; the previous binding cannot be identified.' >&2
    return 2
  fi
  echo 'acq(msb): cannot resolve the existing endpoint mapping; no credential was read or stored.' >&2
  echo '     Repair it with secret set and a valid --host and --env pair, then retry rotation if needed.' >&2
  return 1
}

_acq_msb_secret_repair_targets() {
  local targets
  if [ -n "$1" ]; then
    targets="$1"
  else
    targets=$(_acq_msb_cli list -q 2>/dev/null) || {
      echo 'acq(msb): mapping repaired, but sandbox discovery failed; no sandbox was modified.' >&2
      return 1
    }
  fi
  [ -n "$targets" ] || return 0
  echo 'acq(msb): value and mapping stored, but the previous sandbox binding is unknown; no sandbox was modified.' >&2
  echo '     Inspect the persisted MSB bindings and remove the old one with msb modify SANDBOX --secret-rm OLD_ENV,' >&2
  echo '     then rerun secret set (with --restart if needed). If the old binding cannot be identified, recreate the sandbox.' >&2
  return 1
}

acq_backend_secret_propagate() {
  local service scope_name
  _acq_msb_parse_secret_scope service scope_name "$@"
  shift "$_ACQ_MSB_SCOPE_CONSUMED"

  if [ -z "$service" ]; then
    echo "acq(msb): secret propagate: missing service name" >&2
    return 1
  fi
  local targets
  targets=$(_acq_msb_cli list -q 2>/dev/null) || {
    echo "acq(msb): cannot list sandboxes to propagate '$service'." >&2
    return 1
  }
  if [ -n "$scope_name" ]; then
    printf '%s\n' "$targets" | grep -Fxq -- "$scope_name" || return 0
  elif [ -z "$targets" ]; then return 0; fi

  local _env _host _binding applied eligible=0 _probe_val sb rc
  [ -z "${ACQ_SECRET_NO_LIVE_REFEED:-}" ] || return 0
  # Eligible = targets that have an endpoint mapping. Each is resolved on its
  # own so a scoped-only mapping is not hidden by an absent global one.
  while IFS= read -r sb; do
    sb="${sb%$'\r'}"
    [ -n "$sb" ] || continue
    if [ -n "$scope_name" ] && [ "$sb" != "$scope_name" ]; then continue; fi
    rc=0
    _acq_msb_refeed_eligible "$service" "$sb" "$scope_name" </dev/null || rc=$?
    if [ "$rc" -ne 0 ]; then
      [ "$rc" -ne 1 ] || continue
      echo 'acq(msb): cannot propagate; stored credentials are unchanged because provider selection could not be evaluated.' >&2
      return 1
    fi
    if ! _binding=$(_acq_msb_service_binding "$service" "$sb"); then
      # Count failed resolution as eligible so the application sweep reports a
      # target failure instead of quietly treating corrupt metadata as absence.
      eligible=$((eligible + 1))
      continue
    fi
    _env=$(printf '%s' "$_binding" | cut -f1)
    _host=$(printf '%s' "$_binding" | cut -f2)
    if [ -n "$_env" ] && [ -n "$_host" ]; then eligible=$((eligible + 1)); fi
  done <<EOF
$targets
EOF
  [ "$eligible" -gt 0 ] || return 0
  if ! _probe_val=$(acq_secret_resolve "$service" "$scope_name" 2>/dev/null) || [ -z "$_probe_val" ]; then
    echo "acq(msb): cannot propagate '$service'; no value is present in the acq secret store." >&2
    return 1
  fi
  _probe_val=""
  applied=$(_acq_msb_secret_refeed "$service" "$scope_name") || return 1
  if [ "$applied" -gt 0 ]; then
    echo "acq(msb): applied '$service' to $applied sandbox(es)." >&2
    echo "     A session that is already open keeps the previous value until it reconnects;" >&2
    echo "     restart a sandbox ('acq --backend msb restart NAME') to be sure." >&2
  elif [ "$eligible" -gt 0 ]; then
    echo "acq(msb): failed to apply '$service' to existing sandbox(es)." >&2
    return 1
  fi
}

# ---------------------------------------------------------------------------
# acq_backend_secret_rm [-g | SANDBOX] SERVICE  (msb backend)
# ---------------------------------------------------------------------------
# Remove a secret from the acq store AND live-unbind it from running sandboxes.
# msb binds a secret at create via `--secret ENV@HOST`; `msb modify --secret-rm
# ENV` removes that binding from a running VM (verified: msb 0.6.7 modify has
# --secret-rm <NAME>). So on rm we (1) delete the acq-store value (source of
# truth for future creates) and (2) `msb modify --secret-rm ENV` the sandbox(es)
# so the injected value stops flowing immediately — a named scope targets that
# sandbox; a global rm sweeps all running sandboxes. Idempotent (absent secret /
# absent binding are both success). Scope parsing mirrors acq_backend_secret_set.
# _acq_msb_secret_keep_own SERVICE SANDBOX GLOBAL_ENV — a global rm reaching a
# sandbox that holds its own value: that credential takes precedence and stays
# bound. When the sandbox's own binding uses the same env var, its own value is
# re-asserted (`msb modify --secret` replaces the injected value), which also
# repairs a sandbox whose own binding an older acq overwrote with the global
# value. When its own binding uses another name, only the global name is
# removed. The value travels in the environment, never on argv.
_acq_msb_secret_keep_own() {
  local service="$1" sb="$2" global_env="$3" _b _oenv _ohost _oval
  if ! _b=$(_acq_msb_service_binding "$service" "$sb"); then
    _acq_msb_unresolved_binding_warning "$service" "$sb"
    return 0
  fi
  _oenv=$(printf '%s' "$_b" | cut -f1)
  _ohost=$(printf '%s' "$_b" | cut -f2)
  if [ "$_oenv" != "$global_env" ]; then
    _acq_msb_cli modify "$sb" --secret-rm "$global_env" </dev/null >/dev/null 2>&1 || true
    return 0
  fi
  [ -n "$_oenv" ] && [ -n "$_ohost" ] || return 0
  # The sandbox-scoped key only: a fallback to a global value must never be
  # re-bound as the sandbox's own.
  local _okey
  _okey=$(_acq_secret_key "$service" "$sb" 2>/dev/null) || _okey=""
  if [ -z "$_okey" ] || ! _oval=$(acq_secret_get "$_okey" 2>/dev/null) || [ -z "$_oval" ]; then
    _oval=""
    echo "acq(msb): warning: sandbox '$sb' has its own '$service' value, but it cannot be read; it may still be injected with the removed global value. Re-run 'acq secret set $sb $service', or recreate the sandbox." >&2
    return 0
  fi
  local _rc=0
  # shellcheck disable=SC2163  # dynamic export of the resolved binding env var
  export "$_oenv=$_oval"
  _acq_msb_cli modify "$sb" --secret "${_oenv}@${_ohost}" </dev/null >/dev/null 2>&1 || _rc=$?
  unset "$_oenv"
  _oval=""
  if [ "$_rc" -ne 0 ]; then
    echo "acq(msb): warning: could not re-bind sandbox '$sb''s own '$service' value; it may still be injected with the removed global value. Re-run 'acq secret set $sb $service', or recreate the sandbox." >&2
    return 0
  fi
  acq_debug "msb modify: '$sb' keeps its own '$service' value"
  return 0
}

# _acq_msb_secret_unbind SCOPE ENV [SERVICE] — live-unbind a secret from running
# sandboxes via `msb modify --secret-rm ENV`, for services the adapter actually
# binds. A named SCOPE targets that sandbox; empty SCOPE sweeps every running
# sandbox, except that a sandbox holding its own SERVICE value keeps it (see
# _acq_msb_secret_keep_own). Best-effort per sandbox; echoes the count unbound.
# Empty ENV => nothing to do.
_acq_msb_secret_unbind() {
  local scope_name="$1" env_name="$2" service="${3:-}" unbound=0 sb
  [ -n "$env_name" ] || { printf '0\n'; return 0; }
  # Symmetric opt-out with _acq_msb_secret_refeed: when live refeed is suppressed
  # (ACQ_SECRET_NO_LIVE_REFEED=1, e.g. scripts/verify-backends), do NOT reach into
  # running VMs with `msb modify --secret-rm`. Otherwise a throwaway global
  # `secret rm -g` would unbind the secret from the user's OWN live sandbox.
  if [ -n "${ACQ_SECRET_NO_LIVE_REFEED:-}" ]; then
    acq_debug "msb modify --secret-rm: live unbind suppressed (ACQ_SECRET_NO_LIVE_REFEED)"
    printf '0\n'; return 0
  fi
  if [ -n "$scope_name" ]; then
    if acq_backend_exists "$scope_name"; then
      _acq_msb_cli modify "$scope_name" --secret-rm "$env_name" >/dev/null 2>&1 \
        && unbound=$((unbound + 1))
    fi
  else
    # NOTE: redirect each `msb modify` stdin from /dev/null. Without it, the
    # command inside the loop consumes the heredoc that feeds `while read`, so
    # only the FIRST sandbox is processed (a real `msb` drains stdin). This is
    # the same stdin-consumption trap the test stub deliberately reproduces.
    while IFS= read -r sb; do
      sb="${sb%$'\r'}"
      [ -n "$sb" ] || continue
      if [ -n "$service" ] && _acq_msb_has_own_value "$service" "$sb" </dev/null; then
        _acq_msb_secret_keep_own "$service" "$sb" "$env_name"
        continue
      fi
      _acq_msb_cli modify "$sb" --secret-rm "$env_name" </dev/null >/dev/null 2>&1 \
        && unbound=$((unbound + 1))
    done <<EOF
$(_acq_msb_cli list -q 2>/dev/null)
EOF
  fi
  [ "$unbound" -gt 0 ] && acq_debug "msb modify --secret-rm $env_name: unbound from $unbound sandbox(es)"
  printf '%s\n' "$unbound"
}

acq_backend_secret_rm() {
  local service scope_name
  _acq_msb_parse_secret_scope service scope_name "$@"
  shift "$_ACQ_MSB_SCOPE_CONSUMED"

  if [ -z "$service" ]; then
    echo "acq(msb): secret rm: missing service name" >&2
    echo "     usage: acq secret rm [-g | SANDBOX] <service>" >&2
    return 1
  fi

  if ! command -v acq_secret_delete >/dev/null 2>&1; then
    echo "acq(msb): internal error: secret store not loaded" >&2
    return 1
  fi

  # 1) Delete the acq-store value (idempotent). Resolve the binding's env var
  #    FIRST (for a custom endpoint it comes from the non-secret sidecar, which
  #    step 3 removes), so the live-unbind below still knows what to unbind.
  local key removed=0
  local env_name
  if ! env_name=$(_acq_msb_service_binding "$service" "$scope_name" | cut -f1); then
    env_name=''
    _acq_msb_unresolved_binding_warning "$service" "$scope_name"
  fi
  # _acq_secret_key fails closed on an ambiguous (dotted) name;
  # such a name could never have been stored, so treat rm as a no-op success
  # (the `|| key=""` keeps `set -e` from aborting the rm path).
  key=$(_acq_secret_key "$service" "$scope_name") || key=""
  [ -n "$key" ] && acq_secret_delete "$key" && removed=1

  # 2) Live-unbind from running sandboxes via `msb modify --secret-rm ENV`, for
  #    services the adapter actually binds (built-ins + any custom endpoint with
  #    a recorded env). A named scope targets that sandbox; a global rm sweeps
  #    every running sandbox.
  local unbound
  unbound=$(_acq_msb_secret_unbind "$scope_name" "$env_name" "$service")

  # 3) Drop the non-secret endpoint sidecar for this service/scope (idempotent),
  #    so a re-set does not resurrect a stale host/env mapping. Done AFTER the
  #    unbind above, which needed the env name it records.
  command -v acq_secret_meta_delete >/dev/null 2>&1 && \
    acq_secret_meta_delete "$service" "$scope_name" || true

  local where="global"
  [ -n "$scope_name" ] && where="sandbox '$scope_name'"
  if [ "$removed" -eq 1 ]; then
    echo "acq(msb): removed '$service' secret (${where}) from the acq store." >&2
  else
    echo "acq(msb): no '$service' secret found in the acq store (${where})." >&2
  fi
  if [ "$unbound" -gt 0 ]; then
    echo "      Confirmed it unbound from $unbound sandbox(es) (msb modify --secret-rm)." >&2
  fi
  return 0
}

# ---------------------------------------------------------------------------
# acq_backend_secret_ls [-g | SANDBOX] — list acq-managed secrets for msb.
# ---------------------------------------------------------------------------
# Prints one row per acq-managed secret: SCOPE, SERVICE, whether a VALUE is
# present, and the binding ENV@HOST the msb adapter would use at provision.
# NEVER prints a secret value. With no scope, lists everything acq holds; with a
# scope (-g or SANDBOX) it filters to that scope. It never writes secret values;
# the sole write it can trigger is the one-time keychain-windows legacy->DPAPI
# migration when it probes a legacy key (ADR-0028).
#
# Sources: the value store (acq_secret_list_keys → decode scope/service). The
# ENV@HOST column comes from _acq_msb_service_binding, so it shows exactly what
# would be bound (built-in host for usai/github, or the custom-endpoint sidecar).
acq_backend_secret_ls() {
  local want_scope=""
  case "${1:-}" in
    -g|--global) want_scope="-g" ;;
    "") want_scope="" ;;
    -*) echo "acq(msb): secret ls: unknown flag '$1'" >&2; return 1 ;;
    *)  want_scope="$1" ;;
  esac
  if ! command -v acq_secret_list_keys >/dev/null 2>&1; then
    echo "acq(msb): internal error: secret store not loaded" >&2
    return 1
  fi
  printf 'SCOPE\tSERVICE\tVALUE\tBINDING\n'
  _acq_msb_secret_ls_rows "$want_scope" | LC_ALL=C sort -u
}

# _acq_msb_secret_ls_rows WANT_SCOPE — emit unsorted "scope\tservice\tvalue\tbinding"
# rows (no header). Kept separate so acq_backend_secret_ls stays <=50 lines and
# the sort/header live in one place.
_acq_msb_secret_ls_rows() {
  local want_scope="$1" key scope svc dec val binding
  while IFS= read -r key; do
    [ -n "$key" ] || continue
    dec=$(_acq_secret_decode_key "$key") || continue
    scope=$(printf '%s' "$dec" | cut -f1)
    svc=$(printf '%s' "$dec" | cut -f2)
    [ -n "$svc" ] || continue
    case "$want_scope" in "") ;; *) [ "$scope" = "$want_scope" ] || continue ;; esac
    if [ "$scope" = "-g" ]; then
      val=$(_acq_msb_secret_ls_value "$svc" "")
      binding=$(_acq_msb_secret_ls_binding "$svc" "")
    else
      val=$(_acq_msb_secret_ls_value "$svc" "$scope")
      binding=$(_acq_msb_secret_ls_binding "$svc" "$scope")
    fi
    printf '%s\t%s\t%s\t%s\n' "$scope" "$svc" "$val" "$binding"
  done <<EOF
$(acq_secret_list_keys)
EOF
}

# _acq_msb_secret_ls_value SERVICE SANDBOX -> yes | no | unreadable.
# "unreadable" means a value is stored but this user/host cannot read it (e.g. a
# DPAPI envelope written under another profile); reporting "no" there would show
# a stored secret as absent. Reuses the store's own predicates.
_acq_msb_secret_ls_value() {
  local svc="$1" sandbox="${2:-}"
  if acq_secret_has "$svc" "$sandbox"; then
    printf 'yes\n'; return 0
  fi
  if acq_secret_unreadable "$svc" "$sandbox"; then
    printf 'unreadable\n'; return 0
  fi
  printf 'no\n'
}

# _acq_msb_secret_ls_binding SERVICE SANDBOX -> "ENV@HOST" or "(unmapped)".
# Reuses the adapter's real binding resolver so the listing matches what would
# actually be bound. Never prints a value.
_acq_msb_secret_ls_binding() {
  local svc="$1" sandbox="${2:-}" b env host
  if ! b=$(_acq_msb_service_binding "$svc" "$sandbox"); then
    _acq_msb_unresolved_binding_warning "$svc" "$sandbox"
    printf '(unresolved)\n'; return 0
  fi
  env=$(printf '%s' "$b" | cut -f1)
  host=$(printf '%s' "$b" | cut -f2)
  if [ -n "$env" ] && [ -n "$host" ]; then
    printf '%s@%s\n' "$env" "$host"
  else
    printf '(unmapped)\n'
  fi
}

# Diagnostics contain only sanitized service/scope context, never metadata or values.
_acq_msb_unresolved_binding_warning() {
  local service sandbox
  service=$(printf '%s' "$1" | tr -c 'A-Za-z0-9_-' '_')
  sandbox=$(printf '%s' "${2:-global}" | tr -c 'A-Za-z0-9_-' '_')
  echo "acq(msb): warning: live binding could not be identified for '$service' ($sandbox)." >&2
  echo '     Inspect persisted MSB bindings; remove a stale binding with msb modify SANDBOX --secret-rm OLD_ENV.' >&2
  echo '     Repair the endpoint with acq secret set and a valid --host/--env pair before applying it again.' >&2
}

# ---------------------------------------------------------------------------
# acq_backend_rotate_key — rotate the global USAi key (per ADR-0012)
# ---------------------------------------------------------------------------
# msb has no proxy-placeholder concept: the acq-owned secret store is the source
# of truth, and msb binds it at provision via `--secret ENV@HOST` and re-feeds
# running sandboxes with `msb modify --secret`. Rotation therefore = store the
# new key in the acq store + re-feed running sandboxes (exactly the `acq secret
# set -g usai` path) + validate. Never places the value on argv. Returns
# non-zero on failure.
# Restarting is offered, not assumed: msb swaps the rotated value in for NEW
# connections only, so a process that already holds an open connection (an agent
# harness keeps its HTTPS connection alive) keeps sending the previous key until
# the connection ends, and a sandbox restart is what ends it. The restart is the
# full `acq restart` (stop, start, kit startup re-run) so a kit daemon is never
# left dead. Only the sandboxes this rotation re-fed (and that are still running)
# are offered. MODE: `ask` (default; prompts at a terminal), `restart`
# (--restart: no prompt), or `hint` (a partial rotation: name them, never prompt
# or restart). With no terminal (or ACQ_NO_PROMPT) nothing is restarted and the
# exact commands are printed instead.
#
# _acq_msb_restart_cmd_name NAME — NAME as it should appear in a pasteable
# `acq restart NAME`: bare when it is plainly safe, else quoted.
_acq_msb_restart_cmd_name() {
  case "$1" in
    ''|-*|*[!A-Za-z0-9._-]*) acq_quote_value "$1" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

_acq_msb_rotate_restart() {
  local reffile="$1" mode="${2:-ask}" sb listed=() shown=() confirmed=0 running="" unknown=0
  if ! running=$(_acq_msb_cli list --running -q 2>/dev/null); then
    unknown=1
  fi
  # The re-feed also binds stopped sandboxes (they pick the key up when they
  # start), and `acq restart` would START one, so only running ones are offered.
  # If the running state cannot be read, say so and offer every re-fed name.
  while IFS= read -r sb; do
    [ -n "$sb" ] || continue
    if [ "$unknown" = 1 ] || _acq_list_has_line "$sb" "$running"; then listed+=("$sb"); fi
  done <"$reffile"
  [ "${#listed[@]}" -gt 0 ] || return 0
  for sb in "${listed[@]}"; do shown+=("$(acq_printable "$sb")"); done

  echo "acq(msb): the new key is live for new connections in: ${shown[*]}" >&2
  echo "     Running sessions in them (an agent that is already open) keep the previous key" >&2
  echo "     until their connection ends, and will fail authentication until then." >&2
  [ "$unknown" = 0 ] || echo "     (acq could not list which sandboxes are running, so every re-fed one is named.)" >&2
  if [ "$mode" = restart ]; then
    confirmed=1
  elif [ "$mode" = ask ] && _acq_prompt_interactive && [ -n "${ACQ_RESOLVED_PATH:-}" ]; then
    echo "     Restarting ends any session running in them (nothing is recreated)." >&2
    if acq_prompt_confirm "Restart ${#listed[@]} sandbox(es) now?" yes; then confirmed=1; fi
  fi
  if [ "$confirmed" != 1 ] || [ -z "${ACQ_RESOLVED_PATH:-}" ]; then
    echo "     To pick the key up, restart them:" >&2
    for sb in "${listed[@]}"; do echo "       acq restart $(_acq_msb_restart_cmd_name "$sb")" >&2; done
    return 0
  fi
  local failed=0
  for sb in "${listed[@]}"; do
    case "$sb" in
      -*|*[[:cntrl:]]*)
        # Not safe to hand to `acq restart` as an argument; leave it to the user.
        failed=$((failed + 1))
        echo "acq(msb): not restarting '$(acq_printable "$sb")' automatically; run: acq restart $(_acq_msb_restart_cmd_name "$sb")" >&2
        continue ;;
    esac
    echo "acq(msb): restarting '$sb'..." >&2
    if ! "$ACQ_RESOLVED_PATH" --backend msb restart "$sb" </dev/null; then
      failed=$((failed + 1))
      echo "acq(msb): could not restart '$sb'; run 'acq restart $(_acq_msb_restart_cmd_name "$sb")' to pick up the new key." >&2
    fi
  done
  [ "$failed" -eq 0 ]
}

acq_backend_rotate_key() {
  local restart_mode=ask arg
  for arg in "$@"; do
    case "$arg" in
      --restart) restart_mode=restart ;;
      *) echo "acq(msb): usai-rotate-api-key: unsupported option '$arg'" >&2
         echo "     usage: acq usai-rotate-api-key [--restart]" >&2
         return 1 ;;
    esac
  done
  if ! command -v acq_secret_set_interactive >/dev/null 2>&1; then
    echo "acq(msb): internal error: secret store not loaded" >&2
    return 1
  fi

  echo "Rotating the USAi key in the acq secret store (msb backend)." >&2

  # Store the new key (TTY/stdin; never argv) and re-feed running sandboxes.
  # acq_backend_secret_set already stores usai + runs `msb modify --secret` for
  # every running sandbox, so reuse it rather than duplicating that logic. The
  # re-fed names are collected in a file (the re-feed runs in a command
  # substitution, so a variable would not survive it). The file holds sandbox
  # names only, never a value.
  local reffile rc=0
  reffile=$(mktemp "$(acq_tmp_dir)/acq-rotate-refed.XXXXXX") || {
    echo "acq(msb): could not create a temporary file for the rotation." >&2
    return 1
  }
  _ACQ_MSB_REFED_FILE="$reffile" _ACQ_MSB_ROTATING=1 acq_backend_secret_set -g usai || rc=$?
  if [ "$rc" -ne 0 ]; then
    # A partial re-feed: the sandboxes that DID take the key still hold open
    # sessions on the old one, so name them (no prompt, no restart) before failing.
    [ ! -s "$reffile" ] || _acq_msb_rotate_restart "$reffile" hint || true
    rm -f "$reffile"
    echo "acq(msb): USAi key rotation did not complete; see the storage/application diagnostic above." >&2
    return 1
  fi

  # The throwaway-sandbox probe is gone with the USAi-specific key subsystem: the
  # authoritative verdict is the generic `ensure_valid_provider_keys` check on
  # next attach (it probes the provider's own facts.modelsUrl in the REAL
  # sandbox), and that probe opens a NEW connection, so it cannot tell whether a
  # session that was already open has the new key. The restart offer covers that.
  echo "Key stored. It is checked against a sandbox the next time you attach to it." >&2
  # The restart is deferred to acq_backend_rotate_finish: the dispatcher still has
  # to propagate the key to the other backend, and ending running sessions before
  # it knows the whole rotation succeeded would be premature.
  _ACQ_MSB_ROTATE_REFED_FILE="$reffile"
  _ACQ_MSB_ROTATE_RESTART_MODE="$restart_mode"
  return 0
}

# acq_backend_rotate_finish PROPAGATION_RC — the dispatcher's last step, after the
# key has been propagated to the other backend. Only a rotation that completed
# everywhere may restart (or prompt to restart) running sessions; after a partial
# failure the re-fed sandboxes are named (hint) and nothing is stopped. A failed
# restart does not undo the rotation; it is reported through
# _ACQ_ROTATE_RESTART_FAILED, which the dispatcher turns into the exit status.
acq_backend_rotate_finish() {
  local prop_rc="${1:-0}" reffile="${_ACQ_MSB_ROTATE_REFED_FILE:-}" mode="${_ACQ_MSB_ROTATE_RESTART_MODE:-ask}"
  _ACQ_MSB_ROTATE_REFED_FILE="" _ACQ_MSB_ROTATE_RESTART_MODE=""
  [ -n "$reffile" ] || return 0
  [ "$prop_rc" -eq 0 ] || mode=hint
  _acq_msb_rotate_restart "$reffile" "$mode" || _ACQ_ROTATE_RESTART_FAILED=1
  rm -f "$reffile"
  return 0
}

# ---------------------------------------------------------------------------
# acq_backend_version / acq_backend_doctor
# ---------------------------------------------------------------------------

acq_backend_version() {
  _acq_msb_cli --version 2>/dev/null || echo "(msb version unknown)"
}

acq_backend_doctor() {
  local ver
  ver=$(_acq_msb_version)
  [ -n "$ver" ] || ver="?"
  printf '[msb: installed %s]\n' "$ver"
}

acq_backend_doctor_sandbox() {
  local name="$1"
  acq_backend_check_version
  msb exec -u agent -e HOME=/home/agent "$name" -- sh -c "$(acq_image_contract_doctor_script)"
}

# ---------------------------------------------------------------------------
# is_known_agent — used by the acq run dispatch
# ---------------------------------------------------------------------------

is_known_agent() {
  acq_is_known_agent "$1"
}
