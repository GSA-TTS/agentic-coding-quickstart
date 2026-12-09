#!/bin/bash
# One persistent source registry in config.yaml kit_sources (ADR-0078).
# Records are whitespace-separated remote:ENTRY or local:ENCODED_PATH tokens.
# Local paths encode '%' and spaces; all record delimiters are validated first.

_acq_source_registry_raw() {
  local raw
  raw=$(_acq_config_read_field kit_sources)
  printf '%s\n' "${raw:-remote:$(_acq_kit_source_default_entry)}"
}

_acq_source_local_encode() {
  local path="$1"
  path="${path//%/%25}"
  printf 'local:%s\n' "${path// /%20}"
}

_acq_source_local_decode() {
  local path="${1#local:}" check
  check="${path//%20/}"; check="${check//%25/}"
  case "$check" in *%*|*'|'*|*[[:cntrl:]]*) echo 'acq: invalid encoded local source.' >&2; return 1 ;; esac
  path="${path//%20/ }"; path="${path//%25/%}"
  case "$path" in /*) ;; *) echo 'acq: registered local source must be absolute.' >&2; return 1 ;; esac
  printf '%s\n' "$path"
}

_acq_source_registry_locals() {
  local raw tokens=() token path
  raw=$(_acq_source_registry_raw) || return 1
  split_noglob tokens "$raw"
  for token in ${tokens[@]+"${tokens[@]}"}; do
    case "$token" in
      local:*) path=$(_acq_source_local_decode "$token") || return 1; printf '%s\n' "$path" ;;
    esac
  done
}

_acq_source_registry_save() {
  _acq_config_write_field kit_sources "${1:-none}" || {
    echo 'acq: could not save kit source registry.' >&2; return 1;
  }
}
