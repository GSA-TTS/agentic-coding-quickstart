#!/bin/bash
# Read-only bundled skill inspection; never run kit or skill commands.

_acq_kit_skills_usage() {
  printf '%s\n' 'acq kit skills list [SANDBOX] (alias: ls)' \
    'acq kit skills show KIT/SKILL [--sandbox SANDBOX] [--hashes]' \
    'Inspect bundled skills; use the qualified identity from list on collisions.'
}

# Capture the producer status before consuming results. NUL framing preserves
# filenames until callers validate their display and identity representations.
_acq_skills_scan() {
  local root="$1" mode="$2" listing file rc=0
  ACQ_SKILL_SCAN=()
  listing=$(mktemp "$(acq_tmp_dir)/acq-skill-scan.XXXXXX") || return 1
  if [ "$mode" = skills ]; then
    _kit_discovery_run "$root" find -H "$root" -type f -name SKILL.md -print0 > "$listing" || rc=$?
  else
    _kit_discovery_run "$root" find -H "$root" -type f -print0 > "$listing" || rc=$?
  fi
  if [ "$rc" -ne 0 ]; then
    rm -f -- "$listing" || return 1
    echo 'acq: skill scan incomplete; inventory cannot be reported.' >&2
    return 1
  fi
  while IFS= read -r -d '' file; do
    if [ "${#ACQ_SKILL_SCAN[@]}" -ge 4096 ]; then
      rm -f -- "$listing"
      echo 'acq: skill scan exceeds the 4096-file limit.' >&2; return 1
    fi
    ACQ_SKILL_SCAN+=("$file")
  done < "$listing"
  local bytes
  for file in ${ACQ_SKILL_SCAN[@]+"${ACQ_SKILL_SCAN[@]}"}; do
    if [ -n "${_ACQ_INSPECTION_DEADLINE:-}" ] && [ "$SECONDS" -ge "$_ACQ_INSPECTION_DEADLINE" ]; then
      rm -f -- "$listing"
      echo 'acq: inspection exceeded its total time budget.' >&2; return 1
    fi
    bytes=$(wc -c < "$file") || { rm -f -- "$listing"; return 1; }
    _ACQ_INSPECTION_BYTES=$((${_ACQ_INSPECTION_BYTES:-0} + bytes))
    if [ "$_ACQ_INSPECTION_BYTES" -gt 134217728 ]; then
      rm -f -- "$listing"
      echo 'acq: skill inputs exceed the aggregate 128 MiB inspection budget.' >&2
      return 1
    fi
  done
  rm -f -- "$listing" || return 1
}

_acq_skills_collect_root() {
  local id="$1" root="$2" ref="$3" file rel skill
  case "$id$root$ref" in *'|'*|*[[:cntrl:]]*) echo 'acq: unsupported skill inventory path.' >&2; return 1 ;; esac
  [ ! -L "$root/spec.yaml" ] || { echo 'acq: symlink kit manifests cannot be inspected.' >&2; return 1; }
  _acq_skills_scan "$root" skills || return 1
  for file in ${ACQ_SKILL_SCAN[@]+"${ACQ_SKILL_SCAN[@]}"}; do
    rel="${file#"$root"/}"
    case "$rel" in *'|'*|*[[:cntrl:]]*) echo 'acq: invalid bundled skill path.' >&2; return 1 ;; esac
    kit_source_within "$root" "$rel" || return 1
    skill="${file%/SKILL.md}"; skill="${skill##*/}"
    _acq_local_kit_name_ok "$skill" || continue
    ACQ_SKILL_ROWS+=("$id/$skill|$root|$rel|$ref")
  done
}

_acq_skills_catalog() {
  local root kit entries repo ref dir
  _acq_local_kit_dirs || return 1
  [ "${#ACQ_LOCAL_KIT_DIRS[@]}" -le 64 ] || { echo 'acq: inspection exceeds the 64-source limit.' >&2; return 1; }
  for root in "${ACQ_LOCAL_KIT_DIRS[@]}"; do
    for kit in "$root"/*; do
      [ -d "$kit" ] || continue
      _acq_local_kit_name_ok "${kit##*/}" || continue
      _acq_skills_collect_root "local/${root##*/}/${kit##*/}" "$kit" "$kit" || return 1
    done
  done
  entries=$(acq_kit_sources_entries) || return 1
  _kit_inspection_sources_ok "$entries" || return 1
  while IFS='|' read -r repo ref dir; do
    [ -n "$repo" ] || continue
    ref=$(_acq_source_use_ref "$repo" "$ref") || return 1
    if ! _acq_source_hex_ref "$ref"; then ref=$(_acq_source_commit "$repo" "$ref") || return 1; fi
    root=$(_acq_source_catalog_root "$repo" "$ref" "$dir") || return 1
    _kit_inspection_payload "$root" || return 1
    for kit in "$root"/*; do
      _acq_source_kit_root_ok "$root" "$kit" || continue
      _acq_local_kit_name_ok "${kit##*/}" || continue
      _acq_skills_collect_root "source/$repo/${kit##*/}" "$kit" \
        "$(_acq_kit_source_kit_ref "$repo" "$ref" "$dir" "${kit##*/}")" || return 1
    done
  done <<EOF
$entries
EOF
}

# Parse fragment fields by name, as kit_translate_fetch does. Fragment ordering
# is not part of the kit-ref contract. Shape validation rejects duplicates.
_acq_skills_remote_identity() {
  local ref="$1" rest field revision='' directory='' repo key
  kit_ref_shape_check "$ref" || return 1
  rest="${ref#*#}"
  while :; do
    field="${rest%%&*}"
    case "$field" in ref=*) revision="${field#ref=}" ;; dir=*) directory="${field#dir=}" ;; esac
    [ "$rest" != "$field" ] || break
    rest="${rest#*&}"
  done
  _acq_source_hex_ref "$revision" || {
    echo 'acq: recorded remote ref is not pinned; cannot inspect its historical contents.' >&2; return 1;
  }
  case "$directory" in ''|/*|*..*) echo 'acq: invalid recorded kit directory.' >&2; return 1 ;; esac
  while [ "${directory%/}" != "$directory" ]; do directory="${directory%/}"; done
  repo="${ref#git+https://}"; repo="${repo%%#*}"; repo="${repo%.git}"
  key=$(printf '%s' "$ref" | git hash-object --stdin) || return 1
  printf 'source/%s/%s/%s\n' "$repo" "$key" "${directory##*/}"
}

_acq_skills_sandbox() {
  local name="$1" backend="${ACQ_RESOLVED_BACKEND:-}" file refs line ref root cache key id
  [ -n "$backend" ] || { echo 'acq: sandbox skill inspection needs an installed backend.' >&2; return 1; }
  acq_name_form_check 'kit skills' "$name" || return 1
  acq_backend_exists "$name" || { echo "acq: no such sandbox '$name'." >&2; return 1; }
  file=$(_acq_cli_kits_file "$backend" "$name") || return 1
  [ -f "$file" ] || { echo 'acq: sandbox extra-kit inventory is unknown (no record).' >&2; return 1; }
  refs=$(cat "$file") || return 1
  cache=$(acq_xdg_dir XDG_CACHE_HOME .cache) || return 1
  while IFS= read -r line; do
    case "$line" in kit=*|extra=*|local=*) ref="${line#*=}" ;; *) continue ;; esac
    kit_ref_shape_check "$ref" || return 1
    id="${ref##*/}"
    case "$ref" in
      git+https://*)
        id=$(_acq_skills_remote_identity "$ref") || return 1 ;;
      /*)
        key=$(printf '%s' "$ref" | git hash-object --stdin) || return 1
        id="local-path/$key/${ref##*/}" ;;
      *) echo 'acq: recorded kit path must be absolute.' >&2; return 1 ;;
    esac
    key=$(printf '%s' "$ref" | git hash-object --stdin) || return 1
    root=$(_kit_discovery_run "$cache/acq/skill-inspection/$key" kit_translate_fetch "$ref" "$cache/acq/skill-inspection/$key") || return 1
    _acq_skills_collect_root "$id" "$root" "$ref" || return 1
  done <<EOF
$refs
EOF
  echo 'acq: sandbox scope inspects recorded extra/CLI/local kits; built-in and dynamically downloaded skills are not inventoried.' >&2
}

_acq_skills_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum < "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 < "$1" | cut -d' ' -f1
  else
    echo 'acq: skill hashes require sha256sum or shasum.' >&2; return 1
  fi
}

_acq_skills_hashes() {
  local root="$1" rel="$2" file relative hash directory
  directory="${rel%/*}"; [ "$directory" != "$rel" ] || directory=.
  _acq_skills_scan "$root/$directory" resources || return 1
  for file in ${ACQ_SKILL_SCAN[@]+"${ACQ_SKILL_SCAN[@]}"}; do
    relative="${file#"$root"/}"; relative="${relative#./}"
    case "$relative" in *[[:cntrl:]]*) echo 'acq: unsupported resource filename.' >&2; return 1 ;; esac
    kit_source_within "$root" "$relative" || return 1
    hash=$(_kit_discovery_run "$root" _acq_skills_sha256 "$file") || return 1
    printf '%s  %s\n' "$hash" "$relative"
  done
}

_acq_skills_show() {
  local wanted="$1" sandbox="$2" hashes="${3:-}" row id short found='' count=0 root rel ref
  for row in ${ACQ_SKILL_ROWS[@]+"${ACQ_SKILL_ROWS[@]}"}; do
    id="${row%%|*}"; short="${id%/*}"; short="${short##*/}/${id##*/}"
    if [ "$wanted" = "$id" ] || [ "$wanted" = "$short" ]; then found="$row"; count=$((count+1)); fi
  done
  [ "$count" -eq 1 ] || { echo "acq: skill lookup matched $count entries; use a qualified identity from list." >&2; return 1; }
  IFS='|' read -r id root rel ref <<EOF
$found
EOF
  if [ "$hashes" = yes ]; then
    echo 'acq: SHA-256 of inspected source bytes, not guest files or session-loaded content.' >&2
    _acq_skills_hashes "$root" "$rel"; return $?
  fi
  printf 'Skill: %s\nParent kit: %s\nSource/ref: %s\n' "$id" "${id%/*}" "$(kit_ref_display "$ref")"
  case "$ref" in /*) printf 'Revision: mutable local content\n' ;; esac
  [ -z "$sandbox" ] || printf 'Sandbox: %s\nDelivery: kit recorded; file presence unverified\n' "$sandbox"
  printf 'Harness discovery: unknown\nLoaded in session: unknown\nDeclared destinations:\n'
  kit_spec_files "$root/spec.yaml" | awk -F '\t' -v src="$rel" '$4==src {print "  " $1; found=1} END {if (!found) print "  unknown (no explicit files[] mapping)"}'
  if [ -f "$root/spec.yaml" ]; then printf 'Evidence: kit manifest present\n'
  else printf 'Evidence: inferred from files; no kit manifest\n'; fi
  printf '\nSource SHA-256 hashes and resources (not session-loaded hashes):\n'
  _acq_skills_hashes "$root" "$rel" || return 1
  printf '\n--- SKILL.md (includes metadata; displayed, not executed) ---\n'
  head -c 262144 "$root/$rel" | LC_ALL=C tr -d '\000-\010\013-\037\177'
  printf '\n--- end (maximum 256 KiB displayed) ---\n'
}

acq_kit_skills() {
  local action="${1:-}" wanted='' sandbox='' hashes='' row
  local _ACQ_INSPECTION_DEADLINE _ACQ_INSPECTION_BYTES=0 _ACQ_INSPECTION_KIB=0
  _ACQ_INSPECTION_DEADLINE=$(_kit_inspection_deadline) || return 1
  [ "$#" -eq 0 ] || shift
  case "$action" in
    list|ls) [ "$#" -le 1 ] || { _acq_kit_skills_usage >&2; return 2; }; sandbox="${1:-}" ;;
    show)
      [ "$#" -ge 1 ] || { _acq_kit_skills_usage >&2; return 2; }
      wanted="$1"; shift
      while [ "$#" -gt 0 ]; do
        case "$1" in
          --hashes) hashes=yes; shift ;;
          --sandbox)
            [ "$#" -ge 2 ] && [ -n "$2" ] || { _acq_kit_skills_usage >&2; return 2; }
            sandbox="$2"; shift 2 ;;
          *) _acq_kit_skills_usage >&2; return 2 ;;
        esac
      done ;;
    *) _acq_kit_skills_usage >&2; return 2 ;;
  esac
  ACQ_SKILL_ROWS=()
  if [ -n "$sandbox" ]; then _acq_skills_sandbox "$sandbox" || return 1
  else _acq_skills_catalog || return 1; fi
  if [ "$action" = show ]; then _acq_skills_show "$wanted" "$sandbox" "$hashes"; return $?; fi
  printf 'Bundled skill identities (no installation commands executed):\n'
  for row in ${ACQ_SKILL_ROWS[@]+"${ACQ_SKILL_ROWS[@]}"}; do printf '  %s\n' "${row%%|*}"; done
  printf 'Harness discovery/session load: unknown. Only bundled SKILL.md files are included.\n'
}
