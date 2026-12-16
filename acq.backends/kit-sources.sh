#!/bin/bash
# Remote picker selections and floating-source snapshots (ADR-0078).
# Sourced by common.sh. Discovery never executes kit contents.
ACQ_SOURCE_KITS=()

_acq_source_default_dir() {
  if _acq_kit_source_is_control_plane "$1"; then
    printf '%s\n' "$ACQ_KIT_SOURCE_DEFAULT_DIR"
  else
    printf '.\n'
  fi
}

_acq_source_ref_valid() {
  local ref="${1#\~}"
  [ -n "$ref" ] || return 1
  case "$ref" in -*|/*|*/|*..*|*//*|*[!A-Za-z0-9._/-]*) return 1 ;; esac
  git check-ref-format "refs/heads/$ref" >/dev/null 2>&1
}

_acq_source_managed_ref() {
  local record ref
  for record in ${ACQ_SOURCE_KITS[@]+"${ACQ_SOURCE_KITS[@]}"}; do
    ref=$(_acq_source_record_ref "$record") || return 1
    [ "$ref" != "$1" ] || return 0
  done
  return 1
}

# Short hexadecimal strings can be branch/tag names. Only full commit IDs
# qualify as pins; the fetcher verifies their equality to the fetched commit.
_acq_source_hex_ref() {
  [[ "$1" =~ ^[a-fA-F0-9]{40}$ ]]
}

_acq_source_registration_ref() {
  local repo="$1" ref="$2" allow="$3"
  if [ -n "$allow" ]; then
    if _acq_kit_source_is_control_plane "$repo"; then
      echo 'acq: the shipped control-plane source cannot be unpinned.' >&2; return 1
    fi
    printf '~%s\n' "${ref:-HEAD}"
  elif [ -z "$ref" ]; then
    if _acq_kit_source_is_control_plane "$repo"; then
      printf '%s\n' "$ACQ_KIT_SOURCE_DEFAULT_REF"
    else
      echo "acq: resolving current default-branch commit for '$repo'..." >&2
      _acq_source_commit "$repo" HEAD || {
        echo 'acq: could not resolve current commit; source registration was not saved.' >&2
        return 1
      }
    fi
  elif ! _acq_source_hex_ref "$ref"; then
    echo 'acq: pinned sources require a full 40-character commit hash; branches/tags require --allow-unpinned.' >&2
    return 1
  else
    _acq_ascii_lower "$ref"
  fi
}

_acq_source_use_ref() {
  local repo="$1" ref="$2"
  if _acq_kit_source_is_control_plane "$repo"; then
    printf '%s\n' "$ACQ_KIT_SOURCE_DEFAULT_REF"
  elif [[ "$ref" == '~'* ]]; then
    _acq_source_ref_valid "$ref" || return 1
    echo "acq: warning: unpinned kit source '$repo' (${ref#\~}) may change; use a commit ref for reproducibility." >&2
    printf '%s\n' "${ref#\~}"
  elif _acq_source_hex_ref "$ref"; then
    _acq_ascii_lower "$ref"
  else
    echo "acq: kit source '$repo' has no pinned ref or explicit floating consent." >&2
    echo '     Use --ref <full-40-character-sha>, or --allow-unpinned (ACQ_KIT_SOURCES: repo@~branch).' >&2
    return 1
  fi
}

# Resolve through the same isolated Git transport as payload fetching, then use
# only the immutable commit in downstream backend operations.
_acq_source_commit() (
  local repo="$1" ref="$2" root commit
  root=$(mktemp -d "$(_kit_tmp_dir)/acq-source.XXXXXX") || return 1
  trap 'rm -rf -- "$root"' EXIT
  _kit_git_isolate
  _kit_discovery_run "$root" _acq_source_commit_fetch "$root/source" "$repo" "$ref" || return 1
  commit=$(git -C "$root/source" rev-parse HEAD) || return 1
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || return 1
  printf '%s\n' "$commit"
)

_acq_source_commit_fetch() {
  local destination="$1" repo="$2" ref="$3"
  _kit_fetch_source "$_ACQ_DISCOVERY_STAGE_ROOT/source" "https://$repo.git" "$ref" . || return 1
  _kit_discovery_size_ok "$_ACQ_DISCOVERY_STAGE_ROOT" || return 1
  mv -- "$_ACQ_DISCOVERY_STAGE_ROOT/source" "$destination"
}

_acq_source_catalog_root() {
  local repo="$1" ref="$2" dir="$3" cache key
  ref=$(_acq_source_use_ref "$repo" "$ref") || return 1
  cache=$(acq_xdg_dir XDG_CACHE_HOME .cache) || return 1
  key=$(printf '%s\n' "$repo|$ref|$dir" | git hash-object --stdin) || return 1
  cache="$cache/acq/kit-sources/picker-v1"
  [ ! -L "$cache" ] || return 1
  _kit_discovery_run "$cache/$key" kit_translate_fetch "git+https://$repo.git#ref=$ref&dir=$dir" "$cache/$key"
}

# Remote kit roots cannot redirect inspection into an unrelated host directory.
_acq_source_kit_root_ok() {
  local collection candidate
  [ -d "$2" ] && [ ! -L "$2" ] || return 1
  collection=$(_kit_resolve_path "$1") || return 1
  candidate=$(_kit_resolve_path "$2") || return 1
  case "$candidate" in "$collection"/*) return 0 ;; *) return 1 ;; esac
}

# Listing includes providers as available content, without changing selection.
acq_remote_kits_list() {
  local entries repo ref dir root spec kit found
  local _ACQ_INSPECTION_DEADLINE _ACQ_INSPECTION_KIB=0
  _ACQ_INSPECTION_DEADLINE=$(_kit_inspection_deadline) || return 1
  entries=$(acq_kit_sources_entries) || return 1
  _kit_inspection_sources_ok "$entries" || return 1
  while IFS='|' read -r repo ref dir; do
    [ -n "$repo" ] || continue
    _acq_kit_source_is_control_plane "$repo" && continue
    printf '\nAvailable remote kits: %s (ref=%s, dir=%s)\n' "$repo" "$ref" "$dir"
    if ! root=$(_acq_source_catalog_root "$repo" "$ref" "$dir"); then
      printf '  (unavailable: source discovery failed)\n'
      echo "acq: warning: kit source '$repo' unavailable for discovery." >&2
      continue
    fi
    _kit_inspection_payload "$root" || return 1
    found=0
    for spec in "$root"/*/spec.yaml; do
      _acq_source_kit_root_ok "$root" "${spec%/spec.yaml}" || continue
      [ -f "$spec" ] && [ -r "$spec" ] && [ ! -L "$spec" ] || continue
      kit="${spec%/spec.yaml}"; kit="${kit##*/}"
      _acq_local_kit_name_ok "$kit" || continue
      found=1
      printf '  - source/%s/%s' "$repo" "$kit"
      [ ! -f "$root/$kit/provider-input.json" ] || printf ' (provider)'
      printf '\n'
    done
    [ "$found" -eq 1 ] || printf '  (no kits discovered)\n'
  done <<EOF
$entries
EOF
}

_acq_source_catalog() {
  local entries repo ref dir root spec kit
  entries=$(acq_kit_sources_entries) || return 1
  while IFS='|' read -r repo ref dir; do
    [ -n "$repo" ] || continue
    # The shipped catalog already supplies its supported optional kits.
    _acq_kit_source_is_control_plane "$repo" && continue
    if ! root=$(_acq_source_catalog_root "$repo" "$ref" "$dir"); then
      echo "acq: warning: kit source '$repo' unavailable for discovery." >&2
      continue
    fi
    for spec in "$root"/*/spec.yaml; do
      _acq_source_kit_root_ok "$root" "${spec%/spec.yaml}" || continue
      [ -f "$spec" ] && [ -r "$spec" ] && [ ! -L "$spec" ] || continue
      kit="${spec%/spec.yaml}"; kit="${kit##*/}"
      _acq_local_kit_name_ok "$kit" || continue
      [ ! -f "$root/$kit/provider-input.json" ] || continue
      ACQ_PICKER_KIT_NAMES+=("source/$repo/$kit")
      ACQ_PICKER_KIT_DESCS+=("Remote kit: $repo ($ref)")
    done
  done <<EOF
$entries
EOF
}

# Return values in globals so callers can atomically assemble the selected set.
_acq_source_select() {
  local token="$1" key repo kit entry ref dir commit used
  key="${token#*/}"; repo="${key%/*}"; kit="${key##*/}"
  _acq_kit_source_repo_ok "$repo" && _acq_local_kit_name_ok "$kit" || return 1
  entry=$(_acq_kit_source_entry_for_repo "$repo") || {
    echo "acq: selected remote kit '$token' is unavailable; supply ACQ_KIT_SOURCES or register its source." >&2
    return 1
  }
  IFS='|' read -r repo ref dir <<EOF
$entry
EOF
  used=$(_acq_source_use_ref "$repo" "$ref") || return 1
  commit="$used"
  if [[ "$ref" == '~'* ]]; then
    commit=$(_acq_source_commit "$repo" "$used") || return 1
    echo "acq: resolved '$token' to $commit." >&2
  fi
  _ACQ_SOURCE_REF=$(_acq_kit_source_kit_ref "$repo" "$commit" "$dir" "$kit")
  _ACQ_SOURCE_RECORD="$token|$ref|$dir|$commit"
}

_acq_source_record_ref() {
  local token ref dir commit key
  IFS='|' read -r token ref dir commit <<EOF
$1
EOF
  case "$token" in source/*|provider/*) ;; *) return 1 ;; esac
  key="${token#*/}"
  _acq_kit_source_repo_ok "${key%/*}" && _acq_local_kit_name_ok "${key##*/}" || return 1
  case "$ref" in
    '~'*) _acq_source_ref_valid "$ref" || return 1 ;;
    *) _acq_source_hex_ref "$ref" || return 1 ;;
  esac
  _acq_source_hex_ref "$commit" || return 1
  commit=$(_acq_ascii_lower "$commit")
  case "$dir" in ''|/*|*..*|*[!A-Za-z0-9._/-]*) return 1 ;; esac
  _acq_kit_source_kit_ref "${key%/*}" "$commit" "$dir" "${key##*/}"
}

_acq_source_records_write() {
  local record
  for record in ${ACQ_SOURCE_KITS[@]+"${ACQ_SOURCE_KITS[@]}"}; do
    _acq_source_record_ref "$record" >/dev/null || return 1
    printf 'source=%s\n' "$record"
  done
}

# Named providers share registry consent but keep their distinct provider role.
# Freeze only at fresh creation; management commands never create snapshots.
_acq_source_freeze_provider() {
  [ -z "${ACQ_PROVIDER_KITS_FROM_ENV:-}${ACQ_PROVIDER_KITS_FROM_CLI:-}" ] || return 0
  local value body repo entry ref dir kit
  value=$(_acq_config_read_field provider_kit)
  # Literal refs are explicitly supplied content, outside registry resolution.
  case "$value" in git+*|/*|./*|../*) return 0 ;; esac
  value=$(acq_provider_kit_ref) || {
    echo 'acq: the configured provider kit could not be resolved (see above).' >&2
    return 1
  }
  case "$value" in git+https://*) ;; *) return 0 ;; esac
  body="${value#git+https://}"; repo="${body%%.git#*}"
  _acq_kit_source_is_control_plane "$repo" && return 0
  entry=$(_acq_kit_source_entry_for_repo "$repo") || return 1
  IFS='|' read -r repo ref dir <<EOF
$entry
EOF
  kit="${value##*&dir=}"; kit="${kit##*/}"
  _acq_source_select "provider/$repo/$kit" || return 1
  ACQ_SOURCE_KITS+=("$_ACQ_SOURCE_RECORD")
  ACQ_PROVIDER_KITS="$_ACQ_SOURCE_REF"
  ACQ_PROVIDER_KITS_FROM_CLI=1
}

_acq_source_record_load() {
  local record="$1" token ref dir commit
  _acq_source_record_ref "$record" >/dev/null || {
    echo 'acq: invalid recorded remote kit selection.' >&2; return 1;
  }
  IFS='|' read -r token ref dir commit <<EOF
$record
EOF
  ACQ_SOURCE_KITS+=("$record")
  if [[ "$ref" == '~'* ]]; then
    echo "acq: warning: unpinned kit source for '$token'; using recorded commit $commit until kit update." >&2
  fi
}

_acq_source_has_floating() {
  local file
  file=$(_acq_cli_kits_file "$1" "$2") || return 1
  [ -f "$file" ] && grep -q '^source=[^|]*|~' "$file"
}

# Prepare all candidates before touching the guest or the applied record.
_acq_source_update_select() {
  local record="$1" token ref dir old key repo kit entry current_ref used commit
  _acq_source_record_ref "$record" >/dev/null || return 1
  IFS='|' read -r token ref dir old <<EOF
$record
EOF
  key="${token#*/}"; repo="${key%/*}"; kit="${key##*/}"
  entry=$(_acq_kit_source_registered_entry "$repo") || {
    echo "acq: source '$repo' is not trusted; supply ACQ_KIT_SOURCES or register it before updating." >&2
    return 1
  }
  current_ref="${entry#*|}"; current_ref="${current_ref%%|*}"
  if [[ "$current_ref" != '~'* ]] || ! _acq_source_ref_valid "$current_ref"; then
    echo "acq: source '$repo' requires current explicit floating consent (--allow-unpinned or repo@~branch)." >&2
    return 1
  fi
  used=$(_acq_source_use_ref "$repo" "$ref") || return 1
  commit=$(_acq_source_commit "$repo" "$used") || return 1
  echo "acq: updating recorded selector '$token' (ref=$used, dir=$dir)." >&2
  _ACQ_SOURCE_REF=$(_acq_kit_source_kit_ref "$repo" "$commit" "$dir" "$kit")
  _ACQ_SOURCE_RECORD="$token|$ref|$dir|$commit"
}

_acq_source_update_prepare() {
  local backend="$1" name="$2" record token ref dir old new old_ref new_ref item out
  acq_cli_kits_load "$backend" "$name" || return 1
  acq_provider_selection_load "$backend" "$name" || return 1
  _ACQ_SOURCE_UPDATES=()
  local source_records=() extras=()
  split_noglob extras "$ACQ_EXTRA_KITS"
  for record in ${ACQ_SOURCE_KITS[@]+"${ACQ_SOURCE_KITS[@]}"}; do
    IFS='|' read -r token ref dir old <<EOF
$record
EOF
    if [[ "$ref" != '~'* ]]; then source_records+=("$record"); continue; fi
    _acq_source_update_select "$record" || return 1
    new="${_ACQ_SOURCE_RECORD##*|}"
    old_ref=$(_acq_source_record_ref "$record") || return 1
    new_ref="$_ACQ_SOURCE_REF"
    if [ "$old_ref" != "$new_ref" ]; then
      echo "acq: warning: floating kit '$token' changed: $old -> $new." >&2
      _ACQ_SOURCE_UPDATES+=("$new_ref")
    fi
    case "$token" in
      provider/*)
        ACQ_PROVIDER_KITS="$new_ref"
        ACQ_PROVIDER_KITS_FROM_CLI=1
        source_records+=("$_ACQ_SOURCE_RECORD")
        continue ;;
    esac
    out=''
    for item in ${extras[@]+"${extras[@]}"}; do
      [ "$item" != "$old_ref" ] || item="$new_ref"
      out="${out:+$out }$item"
    done
    split_noglob extras "$out"
    source_records+=("$_ACQ_SOURCE_RECORD")
  done
  ACQ_SOURCE_KITS=(${source_records[@]+"${source_records[@]}"})
  ACQ_EXTRA_KITS="${out:-$ACQ_EXTRA_KITS}"
}

_acq_source_update_apply() {
  local backend="$1" name="$2" ref
  _acq_source_provider_update_check "$backend" "$name" || return 1
  for ref in ${_ACQ_SOURCE_UPDATES[@]+"${_ACQ_SOURCE_UPDATES[@]}"}; do
    if ! ACQ_FORCE_KIT_REAPPLY=1 acq_backend_apply_kit "$name" "$ref"; then
      echo 'acq: remote kit update failed; previous applied-commit record retained. Guest changes may be partial.' >&2
      return 1
    fi
  done
  acq_cli_kits_write "$backend" "$name" || {
    echo 'acq: could not record updated kit commits; retry kit update.' >&2; return 1;
  }
}

# The snapshot record is authoritative for floating providers, too. Keeping the
# provider snapshot with extras makes publication of a successful update atomic.
_acq_source_provider_load() {
  local file content line ref
  file=$(_acq_cli_kits_file "$1" "$2") || return 1
  # Strict restart restoration owns unreadable-record recovery diagnostics.
  # Do not open an unreadable record early or expose raw filesystem errors.
  _acq_cli_kits_path_searchable "$file" || return 0
  [ -f "$file" ] && [ -r "$file" ] || return 0
  content=$(cat -- "$file" 2>/dev/null) || return 0
  while IFS= read -r line; do
    case "$line" in
      source=provider/*)
        ref=$(_acq_source_record_ref "${line#source=}") || return 1
        # shellcheck disable=SC2034 # shared provider-selection state
        ACQ_PROVIDER_KITS="$ref"
        ACQ_PROVIDER_KITS_FROM_CLI=1
        ACQ_PROVIDER_KITS_FROM_ENV=''
        ;;
    esac
  done <<< "$content"
}

# Provider generations are mounted read-only at creation. Validate new inputs,
# then permit an in-place code update only when projected inputs are identical.
_acq_source_provider_update_check() {
  local backend="$1" name="$2" record candidate root current python changed=0 ref
  for record in ${ACQ_SOURCE_KITS[@]+"${ACQ_SOURCE_KITS[@]}"}; do
    case "$record" in provider/*) ;; *) continue ;; esac
    ref=$(_acq_source_record_ref "$record") || return 1
    for candidate in ${_ACQ_SOURCE_UPDATES[@]+"${_ACQ_SOURCE_UPDATES[@]}"}; do
      [ "$candidate" != "$ref" ] || changed=1
    done
  done
  [ "$changed" -eq 1 ] || return 0
  root=$(acq_provider_input_root "$backend" "$name") || return 1
  current=$(_acq_provider_input_current_generation "$root") || {
    echo 'acq: provider update requires recreation: recorded provider inputs are unavailable.' >&2
    return 1
  }
  python=$(_acq_provider_input_path_python) || return 1
  # Input preparation consumes KITS, not ACQ_PROVIDER_KITS. Rebuild the candidate
  # list after selecting the new snapshot, before any validation or guest apply.
  _build_kit_list || return 1
  _acq_require_provider_selection || return 1
  candidate=$(acq_provider_input_prepare "$backend" "$name" "$python") || return 1
  local result=0
  if ! diff -qr "$current/models" "$candidate/models" >/dev/null; then
    echo 'acq: provider inputs changed; recreate the sandbox to update its mounts and credential bindings.' >&2
    result=1
  fi
  acq_provider_input_discard "$backend" "$name" "$candidate" "$python" || return 1
  return "$result"
}
