#!/bin/bash
# Local opt-in catalog shared by configure and create (ADR-0049).
# Sourced by common.sh; discovery reads directory entries, never kit commands.

ACQ_LOCAL_KITS=()

_acq_warn_obsolete_local_kit_dirs() {
  [ -n "$(_acq_config_read_field local_kit_dirs)" ] || return 0
  echo 'acq: local_kit_dirs is obsolete and ignored; re-register each collection with acq kit source add PATH. Existing sandbox records are preserved.' >&2
}

# shellcheck disable=SC2120 # proposed paths supplied by local-kit-sources.sh before registration
_acq_local_kit_dirs() {
  local raw root collection previous duplicate seen="|"
  if [ "$#" -gt 0 ]; then raw="$1"; else raw=$(_acq_source_registry_locals) || return 1; fi
  ACQ_LOCAL_KIT_DIRS=()
  # Custom collections extend the default; neither source replaces the other.
  root="${XDG_CONFIG_HOME:-${HOME}/.config}/acq/kits"
  raw="$root${raw:+
$raw}"
  while IFS= read -r root; do
    case "$root" in ''|*:*|*[[:cntrl:]]*) echo 'acq: invalid local collection path.' >&2; return 1 ;; esac
    while [ "${root%/}" != "$root" ]; do root="${root%/}"; done
    case "$root" in
      /*) ;;
      *) echo 'acq: registered local collections must be absolute directory paths.' >&2; return 1 ;;
    esac
    duplicate=""
    for previous in ${ACQ_LOCAL_KIT_DIRS[@]+"${ACQ_LOCAL_KIT_DIRS[@]}"}; do
      [ "$previous" != "$root" ] || duplicate=1
    done
    [ -z "$duplicate" ] || continue
    collection="${root##*/}"
    _acq_local_kit_name_ok "$collection" || {
      echo 'acq: local kit collection names must use letters, digits, dots, underscores or hyphens.' >&2
      return 1
    }
    case "$seen" in
      *"|$collection|"*) echo "acq: duplicate local kit collection name '$collection'." >&2; return 1 ;;
    esac
    seen="$seen$collection|"
    ACQ_LOCAL_KIT_DIRS+=("$root")
  done <<EOF
$raw
EOF
}

_acq_local_kit_name_ok() {
  case "${1:-}" in
    ''|[!a-zA-Z0-9]*|*[!a-zA-Z0-9._-]*) return 1 ;;
  esac
}

# Include missing saved selections so they can be toggled off in configure.
_acq_extra_kit_catalog() {
  ACQ_PICKER_KIT_NAMES=("${ACQ_OPTIN_KIT_NAMES[@]}")
  ACQ_PICKER_KIT_DESCS=("${ACQ_OPTIN_KIT_DESCS[@]}")
  local root path name token found k
  local LC_ALL=C
  _acq_local_kit_dirs || return 1
  for root in "${ACQ_LOCAL_KIT_DIRS[@]}"; do
    for path in "$root"/*; do
      [ -d "$path" ] && [ -r "$path/spec.yaml" ] && [ -f "$path/spec.yaml" ] || continue
      name="${path##*/}"
      if ! _acq_local_kit_name_ok "$name"; then
        echo 'acq: skipping local kit with an unsupported directory name.' >&2
        continue
      fi
      ACQ_PICKER_KIT_NAMES+=("local/${root##*/}/$name")
      ACQ_PICKER_KIT_DESCS+=("Local kit: $path")
    done
  done
  _acq_source_catalog || return 1
  local saved=()
  split_noglob saved "$(_acq_config_read_field extra_kits)"
  for token in ${saved[@]+"${saved[@]}"}; do
    case "$token" in local/*|source/*) ;; *) continue ;; esac
    found=""
    for k in "${ACQ_PICKER_KIT_NAMES[@]}"; do
      [ "$k" != "$token" ] || found=1
    done
    [ -z "$found" ] || continue
    ACQ_PICKER_KIT_NAMES+=("$token")
    case "$token" in
      source/*) ACQ_PICKER_KIT_DESCS+=("Unavailable remote kit; deselect or restore source trust") ;;
      *) ACQ_PICKER_KIT_DESCS+=("Unavailable local kit; deselect or restore its collection") ;;
    esac
  done
}

_acq_local_kit_ref() {
  local key="${1#local/}" name collection root resolved
  collection="${key%%/*}"
  name="${key#*/}"
  if [ "$key" = "$name" ] || ! _acq_local_kit_name_ok "$name" || ! _acq_local_kit_name_ok "$collection"; then
    echo 'acq: invalid local kit name.' >&2; return 1;
  fi
  _acq_local_kit_dirs || return 1
  for root in "${ACQ_LOCAL_KIT_DIRS[@]}"; do
    [ "${root##*/}" = "$collection" ] || continue
    if [ -d "$root/$name" ] && [ -f "$root/$name/spec.yaml" ] && [ -r "$root/$name/spec.yaml" ]; then
      # Preserve trailing newlines until validation; command substitution alone
      # would silently strip them and persist a different path.
      resolved=$(cd -- "$root/$name" && pwd -P && printf '.') || return 1
      resolved=${resolved%.}
      resolved=${resolved%$'\n'}
      case "$resolved" in *[[:cntrl:]]*)
        echo 'acq: resolved local kit path contains control characters.' >&2
        return 1 ;;
      esac
      printf '%s\n' "$resolved"
      return 0
    fi
  done
  echo "acq: selected local kit '$1' is unavailable." >&2
  echo "     Restore it, register its collection with 'acq kit source add PATH', or deselect it with 'acq configure'." >&2
  return 1
}

# Resolve atomically: a bad selection must not leave partially applied extras.
_acq_set_extra_kit_selection() {
  local names=() locals=() sources=() token ref known k out=""
  split_noglob names "$1"
  for token in ${names[@]+"${names[@]}"}; do
    case "$token" in
      source/*)
        _acq_source_select "$token" || return 1
        sources+=("$_ACQ_SOURCE_RECORD")
        out="${out:+$out }$_ACQ_SOURCE_REF"
        ;;
      local/*)
        ref=$(_acq_local_kit_ref "$token") || return 1
        locals+=("$ref")
        ;;
      *)
        known=""
        for k in "${ACQ_OPTIN_KIT_NAMES[@]}"; do
          [ "$k" != "$token" ] || known=1
        done
        if [ -z "$known" ]; then
          echo "acq: config extra_kits contains unknown kit '${token}'" >&2
          return 1
        fi
        ref=$(_acq_optin_kit_ref "$token")
        out="${out:+$out }$ref"
        ;;
    esac
  done
  # shellcheck disable=SC2034  # consumed by common.sh kit assembly and persistence
  ACQ_EXTRA_KITS="$out"
  # shellcheck disable=SC2034  # consumed by common.sh kit assembly and persistence
  ACQ_LOCAL_KITS=(${locals[@]+"${locals[@]}"})
  # shellcheck disable=SC2034 # consumed by source snapshot persistence
  ACQ_SOURCE_KITS=(${sources[@]+"${sources[@]}"})
}
