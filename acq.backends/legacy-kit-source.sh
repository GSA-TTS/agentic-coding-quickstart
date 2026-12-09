#!/bin/bash
# Removable CLI alias: normalize only command-position tokens, never operands.
# Called after global options are parsed. No registry or backend logic here.
# shellcheck disable=SC2034 # ACQ_CANONICAL_ARGS is consumed by the acq dispatcher
_acq_legacy_kit_source_args() {
  ACQ_CANONICAL_ARGS=("$@")
  case "${1:-}" in
    kit-source) shift; ACQ_CANONICAL_ARGS=(kit source "$@") ;;
    help)
      if [ "${2:-}" = kit-source ]; then
        shift 2; ACQ_CANONICAL_ARGS=(help kit source "$@")
      fi ;;
  esac
}
