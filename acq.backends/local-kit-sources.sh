#!/bin/bash
# Local collection management for the shared kit-source interface (ADR-0078).

_acq_source_is_local() {
  case "${1:-}" in
    /*|./*|../*|.|..) return 0 ;;
    *://*) return 1 ;;
  esac
  [ -d "${1:-}" ]
}

# Preserve symlink collection names, but refuse .. at a symlink: lexical parent
# removal would change the selected filesystem location. Missing registrations
# remain removable using their recorded absolute spelling.
_acq_local_source_path() {
  local path="$1" part result='' parts=()
  case "$path" in
    ''|*:*|*'|'*|*[[:cntrl:]]*) echo 'acq: local source paths cannot be empty or contain colons, pipes or control characters.' >&2; return 1 ;;
    /*) ;;
    *) path="$PWD/$path" ;;
  esac
  while [ -n "$path" ]; do
    part="${path%%/*}"
    case "$path" in */*) path="${path#*/}" ;; *) path='' ;; esac
    case "$part" in
      ''|.) ;;
      ..)
        result=''
        local component
        for component in ${parts[@]+"${parts[@]}"}; do result="$result/$component"; done
        if [ -L "$result" ]; then
          echo 'acq: parent traversal across a symlink is ambiguous; use the target directory path without .. .' >&2
          return 1
        fi
        [ "${#parts[@]}" -eq 0 ] || unset 'parts[${#parts[@]}-1]' ;;
      *) parts+=("$part") ;;
    esac
  done
  result=''
  for part in ${parts[@]+"${parts[@]}"}; do result="$result/$part"; done
  [ -n "$result" ] && _acq_local_kit_name_ok "${result##*/}" || {
    echo 'acq: local collection needs a name using letters, digits, dots, underscores or hyphens.' >&2
    return 1
  }
  printf '%s\n' "$result"
}

_acq_local_source_change() {
  local action="$1" arg="$2" root default raw token normalized out='' found=0 collection locals=''
  root=$(_acq_local_source_path "$arg") || return 1
  if [ "$action" = add ]; then
    case "$root" in *%*) echo 'acq: percent escapes are not allowed in local kit paths; source was not saved.' >&2; return 1 ;; esac
  fi
  default=$(_acq_local_source_path "${XDG_CONFIG_HOME:-${HOME}/.config}/acq/kits") || return 1
  if [ "$root" = "$default" ]; then
    if [ "$action" = rm ]; then
      echo 'acq: the built-in local collection cannot be removed; deselect its kits with acq configure.' >&2
      return 1
    fi
    echo "acq: local source '$root' is already available (built-in local)." >&2; return 0
  fi
  if [ "$action" = add ] && { [ ! -d "$root" ] || [ ! -r "$root" ] || [ ! -x "$root" ]; }; then
    echo 'acq: local source must be an existing readable collection directory.' >&2; return 1
  fi
  raw=$(_acq_source_registry_raw) || return 1
  local tokens=()
  split_noglob tokens "$raw"
  for token in ${tokens[@]+"${tokens[@]}"}; do
    case "$token" in
      none) continue ;;
      local:*)
        normalized=$(_acq_source_local_decode "$token") || return 1
        normalized=$(_acq_local_source_path "$normalized") || return 1
        if [ "$normalized" = "$root" ]; then found=1; continue; fi
        locals="${locals:+$locals
}$normalized" ;;
    esac
    out="${out:+$out }$token"
  done
  if [ "$action" = rm ] && [ "$found" -eq 0 ]; then
    echo "acq: local source '$root' is not registered." >&2; return 1
  fi
  if [ "$action" = add ]; then
    out="${out:+$out }$(_acq_source_local_encode "$root")"
    locals="${locals:+$locals
}$root"
  fi
  # Validate the combined catalog before writing; no partial registration.
  _acq_local_kit_dirs "$locals" || return 1
  _acq_source_registry_save "$out" || return 1
  collection="${root##*/}"
  echo "acq: local source $action: $root (local/$collection/*)." >&2
}

_acq_local_sources_ls() {
  local root kind default status
  _acq_local_kit_dirs || return 1
  default="${ACQ_LOCAL_KIT_DIRS[0]}"
  printf 'Local collections (mutable filesystem content):\n'
  printf '%-18s %-16s %s\n' TYPE COLLECTION PATH
  for root in "${ACQ_LOCAL_KIT_DIRS[@]}"; do
    kind=local; status=''
    [ "$root" != "$default" ] || kind='built-in local'
    [ -d "$root" ] || status=' (missing)'
    printf '%-18s %-16s %s%s\n' "$kind" "${root##*/}" "$root" "$status"
  done
  printf '\nRemote repositories:\n'
}
