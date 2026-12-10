#!/bin/bash
# Preview uses per-file hashes, not top-level directory ownership. Keep modified
# and unlisted files, including those nested inside the managed runtime.
# shellcheck disable=SC2154

uninstall_preview_path() {
  local rel="$1" part rest="$1"
  case "$rel" in ''|/*|*[!A-Za-z0-9_./+-]*) return 1 ;; esac
  while [ -n "$rest" ]; do
    part="${rest%%/*}"
    case "$part" in ''|.|..) return 1 ;; esac
    [ "$rest" != "$part" ] || break
    rest="${rest#*/}"
  done
  uninstall_owned_name "${rel%%/*}"
}

uninstall_preview_line() {
  local line="$1"
  uninstall_preview_digest="${line%% *}"
  uninstall_preview_rel="${line#* }"
  uninstall_preview_target=""
  if [ "$uninstall_preview_digest" = - ]; then
    case "$uninstall_preview_rel" in @link:py-acq/runtime/*@*) ;; *) return 1 ;; esac
    uninstall_preview_rel="${uninstall_preview_rel#@link:}"
    uninstall_preview_target="${uninstall_preview_rel#*@}"
    uninstall_preview_rel="${uninstall_preview_rel%%@*}"
    case "$uninstall_preview_target" in ''|/*|*[!A-Za-z0-9_./+-]*) return 1 ;; esac
  else
    [ "${#uninstall_preview_digest}" = 64 ] || return 1
    case "$uninstall_preview_digest" in *[!0-9a-f]*) return 1 ;; esac
  fi
  uninstall_preview_path "$uninstall_preview_rel"
}

uninstall_preview_inventory() {
  local receipt files line entry rel slash=/
  uninstall_preview_present=0
  [ -e "$uninstall_preview_root" ] || [ -L "$uninstall_preview_root" ] || return 0
  uninstall_validate_root "$uninstall_preview_root" acq-python-preview || return 1
  receipt="$uninstall_preview_root/.acq-python-preview-receipt"
  files="$uninstall_preview_root/.acq-python-preview-files"
  uninstall_validate_root "$receipt" .acq-python-preview-receipt || return 1
  uninstall_validate_root "$files" .acq-python-preview-files || return 1
  [ -f "$receipt" ] && [ -f "$files" ] || { uninstall_error 'Preview ownership receipt or inventory missing.'; return 1; }
  # Receipt/inventory share the user's trust level. They guard stale claims,
  # modified and unlisted files, not a same-user attacker editing the inventory.
  grep -Fxq 'channel=python' "$receipt" || {
    uninstall_error 'Preview receipt channel mismatch; expected python. No files removed.'; return 1; }
  grep -Fxq "root=$uninstall_preview_root" "$receipt" || {
    uninstall_error 'Preview receipt root mismatch; review the preview installation manually. No files removed.'; return 1; }
  grep -Fxq "command=$uninstall_bin/acq-python" "$receipt" || {
    uninstall_error 'Preview receipt command mismatch; expected the preview launcher. No files removed.'; return 1; }
  while IFS= read -r line || [ -n "$line" ]; do
    uninstall_preview_line "$line" || { uninstall_error 'Invalid preview file inventory.'; return 1; }
    # Validate ancestors but permit the inventoried leaf to be a runtime alias.
    rel="$uninstall_preview_rel"
    uninstall_validate_root "$(dirname "$uninstall_preview_root/$rel")" "$(basename "$(dirname "$rel")")/acq-python-preview" || return 1
  done < "$files"
  entry="$uninstall_preview_root/.acq-uninstall-pending"
  if [ -e "$entry" ] || [ -L "$entry" ]; then
    uninstall_validate_root "$entry" .acq-uninstall-pending || return 1
    [ -d "$entry" ] || { uninstall_error 'Preview pending path must be a directory; no files removed.'; return 1; }
    for entry in "$entry"/* "$entry"/.[!.]* "$entry"/..?*; do
      [ -e "$entry" ] || [ -L "$entry" ] || continue
      rel="${entry##*/}"; rel="${rel//:/$slash}"
      uninstall_preview_path "$rel" || { uninstall_error 'Invalid preview pending entry name; no files removed.'; return 1; }
      [ -L "$entry" ] || uninstall_validate_root "$entry" "${entry##*/}" || return 1
      [ -L "$entry" ] || [ -f "$entry" ] || { [ -d "$entry" ] && [ -z "$(ls -A "$entry")" ]; } || {
        uninstall_error 'Unsupported preview pending payload; no files removed.'; return 1; }
    done
  fi
  uninstall_preview_present=1
}

uninstall_preview_hash() {
  local sum
  if command -v sha256sum >/dev/null 2>&1; then sum=$(sha256sum "$1") || return 1
  else sum=$(shasum -a 256 "$1") || return 1; fi
  printf '%s\n' "${sum%% *}"
}

uninstall_preview_manifest_drop() {
  local tmp
  tmp=$(mktemp "$uninstall_preview_root/.acq-uninstall-manifest.XXXXXX") || return 1
  awk -v removed="$1" '$0 != removed' "$uninstall_preview_root/.acq-python-preview-files" > "$tmp" || return 1
  mv -f -- "$tmp" "$uninstall_preview_root/.acq-python-preview-files" || return 1
}

uninstall_preview_pending_check() {
  local pending="$1" file="$2" line="$3" digest matched=0
  # Empty directories record absent/relinquished names, never file payloads.
  [ ! -d "$pending" ] || [ -L "$pending" ] || return 0
  if [ "$uninstall_preview_digest" = - ]; then
    if [ -L "$pending" ] && [ "$(readlink "$pending")" = "$uninstall_preview_target" ]; then matched=1; fi
  elif [ -f "$pending" ] && [ ! -L "$pending" ]; then
    digest=$(uninstall_preview_hash "$pending") || return 1
    [ "$digest" != "$uninstall_preview_digest" ] || matched=1
  fi
  [ "$matched" = 0 ] || return 0
  # Restore without overwriting a name recreated since the move. If restoration
  # cannot finish, leave the payload/claim intact so the next run fails closed.
  [ ! -e "$file" ] && [ ! -L "$file" ] || {
    uninstall_error "Preview file changed; pending payload retained for manual recovery: $pending"; return 1; }
  mv -n -- "$pending" "$file" || return 1
  [ ! -e "$pending" ] && [ ! -L "$pending" ] || {
    uninstall_error 'Preview restoration did not complete; pending payload retained for manual recovery.'; return 1; }
  mkdir "$pending" || return 1
  uninstall_preview_manifest_drop "$line" || return 1
  uninstall_error "Preview file changed; restored and preserved: $file"
}

uninstall_preview_remove() {
  local line rel file pending entry
  [ "${uninstall_preview_present:-0}" = 1 ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    uninstall_preview_line "$line" || { uninstall_error 'Invalid preview file inventory during removal.'; return 1; }
    rel="$uninstall_preview_rel"; file="$uninstall_preview_root/$rel"
    pending="$uninstall_preview_root/.acq-uninstall-pending/${rel//\//:}"
    if [ ! -e "$pending" ] && [ ! -L "$pending" ]; then
      mkdir -p "$uninstall_preview_root/.acq-uninstall-pending" || return 1
      # Rename first, then validate the pending payload, including after a crash.
      # A same-user writer can still replace pending payloads/ancestors between
      # validation and unlink or restoration. This guards accidents/stale claims,
      # not a hostile process that can already delete this user's preview tree.
      if [ -f "$file" ] || [ -L "$file" ]; then mv -- "$file" "$pending" || return 1
      else mkdir "$pending" || return 1; fi
    fi
    uninstall_preview_pending_check "$pending" "$file" "$line" || return 1
    # Even absent/modified names are relinquished durably before dropping claims.
    uninstall_preview_manifest_drop "$line" || return 1
    if [ -d "$pending" ] && [ ! -L "$pending" ]; then rmdir "$pending" || return 1
    else rm -f -- "$pending" || return 1; fi
  done < "$uninstall_preview_root/.acq-python-preview-files"
  for entry in "$uninstall_preview_root/.acq-uninstall-pending"/*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    if [ -d "$entry" ] && [ ! -L "$entry" ]; then rmdir "$entry" || return 1
    else rm -f -- "$entry" || return 1; fi
  done
  [ ! -d "$uninstall_preview_root/.acq-uninstall-pending" ] || rmdir "$uninstall_preview_root/.acq-uninstall-pending" || return 1
  printf 'Retained preview receipts and unowned files in %s for safe retries.\n' "$uninstall_preview_root"
}
