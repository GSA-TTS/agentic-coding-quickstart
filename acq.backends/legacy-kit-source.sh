#!/bin/bash
# Removable CLI alias: normalize only command-position tokens, never operands.
# Called after global options are parsed. No registry or backend logic here.
# shellcheck disable=SC2034 # ACQ_CANONICAL_ARGS is consumed by the acq dispatcher
_acq_legacy_kit_source_args() {
  ACQ_CANONICAL_ARGS=("$@")
  local legacy=''
  case "${1:-}" in
    kit-source) shift; ACQ_CANONICAL_ARGS=(kit source "$@"); legacy=1 ;;
    help)
      if [ "${2:-}" = kit-source ]; then
        shift 2; ACQ_CANONICAL_ARGS=(help kit source "$@")
        legacy=1
      fi ;;
  esac
  if [ -n "$legacy" ]; then
    echo "acq: warning: 'kit-source' is deprecated; use 'acq kit source' instead." >&2
  fi
}
