#!/bin/bash
#
# acq.backends/agents.sh — shared agent catalog for acq backends
#
# This is the single source of truth for agent tokens accepted by acq dispatch.
# Keep backend-specific behavior (installation recipes, attach mechanics) in the
# adapters, but keep the token list and template naming convention here so sbx
# and msb cannot drift.

# Space-padded for simple shell membership checks.
# shellcheck disable=SC2034
ACQ_KNOWN_AGENTS=" claude codex copilot cursor docker-agent droid gemini kiro opencode shell "

# acq's two base images. Both are agent-less and cover Linux amd64 and arm64.
# Keep them equal to py-acq's commands/common.py; tests compare the pairs.
#
# The default: small, with what the built-in kits need.
# PENDING: the all-zero digest stands in until slim-shell:1.0.0 is published.
ACQ_DEFAULT_BASE_IMAGE="ghcr.io/gsa-tts/agentic-coding-patterns/slim-shell@sha256:0000000000000000000000000000000000000000000000000000000000000000"
# Opt in with `--image devenv`: adds Nix, devenv, direnv, a Docker engine, Go,
# Java and compilers. Derived from devenv-shell:2.1.0 on 2026-10-30.
ACQ_DEVENV_IMAGE="ghcr.io/gsa-tts/agentic-coding-patterns/devenv-shell@sha256:0b5f4cc95c8fa7dd7f3ffd02b56e63d0caf9b151421ff6ea3cb34b2139e3966c"

# acq_expand_image_name REF — the short name `devenv` becomes its pinned image;
# any other reference is returned unchanged.
acq_expand_image_name() {
  case "$1" in
    devenv) printf '%s\n' "$ACQ_DEVENV_IMAGE" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

# acq_is_base_image REF — 0 when REF is one of acq's own pinned base images, so
# the pinned agent kit applies to it the same way as to the default.
acq_is_base_image() {
  case "$1" in
    "$ACQ_DEFAULT_BASE_IMAGE"|"$ACQ_DEVENV_IMAGE") return 0 ;;
    *) return 1 ;;
  esac
}

acq_known_agents() {
  printf '%s\n' claude codex copilot cursor docker-agent droid gemini kiro opencode shell
}

acq_is_known_agent() {
  case "$ACQ_KNOWN_AGENTS" in
    *" $1 "*) return 0 ;;
    *) return 1 ;;
  esac
}

acq_agent_safe_token() {
  case "$1" in
    ""|*[!a-z-]*) return 1 ;;
    *) return 0 ;;
  esac
}

# Docker's sandbox-templates tags are `<agent>-docker` for most agents, but two
# use a longer product name than the short acq token: `claude` ships as
# `claude-code-docker` and `cursor` ships as `cursor-agent-docker`. Map the acq
# token to the template stem here; anything not listed uses the token verbatim.
# Verified live against the Docker Hub tag API: claude-docker/cursor-docker 404,
# claude-code-docker/cursor-agent-docker 200.
acq_agent_template_stem() {
  case "$1" in
    claude) printf '%s\n' "claude-code" ;;
    cursor) printf '%s\n' "cursor-agent" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

acq_agent_template_image() {
  local agent="${1:-shell}"
  case "$agent" in
    shell) printf '%s\n' "docker.io/docker/sandbox-templates:shell-docker" ;;
    *)
      acq_is_known_agent "$agent" || return 1
      acq_agent_safe_token "$agent" || return 1
      printf 'docker.io/docker/sandbox-templates:%s-docker\n' "$(acq_agent_template_stem "$agent")"
      ;;
  esac
}

# Agent-specific built-in kit metadata. Only the built-in bundle participates in
# implicit selection; team/personal kits supplied through ACQ_EXTRA_KITS or --kit
# are never matched by agent name.
acq_agent_builtin_kit_name() {
  case "$1" in
    opencode) printf '%s\n' opencode ;;
    shell|"") return 1 ;;
    *) return 1 ;;
  esac
}

acq_agent_kit_entrypoint() {
  case "$1" in
    opencode) printf '%s\n' opencode ;;
    shell|"") return 1 ;;
    *) return 1 ;;
  esac
}

acq_agent_kit_install_owner() {
  case "$1" in
    opencode) printf '%s\n' kit ;;
    shell|"") return 1 ;;
    *) return 1 ;;
  esac
}

acq_agent_kit_start_owner() {
  case "$1" in
    opencode) printf '%s\n' kit ;;
    shell|"") return 1 ;;
    *) return 1 ;;
  esac
}

acq_agent_builtin_kit_enabled() {
  case "$1" in
    opencode) return 0 ;;
    shell|"") return 1 ;;
    *) return 1 ;;
  esac
}
