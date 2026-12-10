#!/usr/bin/env bats
# Offline controls for acceptance observations, not native qualification (ADR-0048).
# shellcheck shell=bats

load 'helper'

setup() { SCRATCH=$(mktemp -d "${BATS_TMPDIR:-/tmp}/acq-167-review.XXXXXX"); }
teardown() { [ -z "${SCRATCH:-}" ] || rm -rf "$SCRATCH"; }

run_prefix_case() {
  mkdir -p "$SCRATCH/original prefix/bin"
  cat > "$SCRATCH/original prefix/bin/brew" <<'BREW'
#!/bin/sh
case "$1" in
  --prefix)
    if [ -e "$HOME/drift" ] && case "$PATH" in *brew-tools*) true ;; *) false ;; esac; then
      echo /different/prefix
    else dirname "$(dirname "$0")"; fi ;;
  list) [ ! -e "$HOME/installed" ] || printf 'acq\nmicrosandbox-acq\n' ;;
  install) touch "$HOME/installed" ;;
esac
exit 0
BREW
  chmod +x "$SCRATCH/original prefix/bin/brew"
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$WORK/shims" "$OUT/logs"
    PATH="$2/original prefix/bin:$PATH"
    [ "$3" != drift ] || touch "$FAKE_HOME/drift"
    brew_prepare || { echo "$STAGE_NOTEX $STAGE_FAILS"; exit 1; }
    original=$("$BREW" --prefix)
    isolated=$("${WENV[@]}" brew --prefix)
    [ "$original" = "$isolated" ] || { echo "preparation/wizard prefix mismatch"; exit 1; }
    echo "matching prefixes"
  ' _ "${CONTROL_SUBJECT_ROOT:-$REPO_ROOT}" "$SCRATCH" "$1"
}

@test "Homebrew prefix control: isolated invocation retains the original executable prefix" {
  run_prefix_case preserve
  assert_success
  assert_output --partial 'matching prefixes'
}

@test "Homebrew prefix control: differing environment prefix fails preparation" {
  run_prefix_case drift
  assert_failure
  assert_output --partial 'Homebrew prefix changed'
}

run_clone_case() {
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out; mode=$3; calls=0
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$OUT/logs"
    seed_dirs
    wiz_pipe() {
      calls=$((calls + 1)); WZ_RC=0; WZ_ERR=$OUT/logs/$1.err; : > "$WZ_ERR"
      local repo=$FAKE_HOME/projects/remote-original name scratch url
      for name in original linked example.dev; do
        scratch=$FAKE_HOME/.local/state/acq/clones/$name/project
        [ -d "$scratch" ] || continue
        url=$(fixture_git -C "$repo" config --get "remote.sandbox-$name.url")
        if [ -n "$url" ] && [ "$url" != "$scratch" ]; then
          if [ "$mode" = "damage-$calls" ]; then echo damaged > "$FAKE_HOME/projects/myapp/keep.txt"; fi
          echo "temporary remote was changed" > "$WZ_ERR"; WZ_RC=1; return
        fi
        [ -z "$url" ] || fixture_git -C "$repo" remote remove "sandbox-$name"
      done
      rm -rf "$FAKE_HOME/.local/state/acq/clones"
      if [ "$mode" = "damage-$calls" ]; then echo damaged > "$FAKE_HOME/projects/myapp/keep.txt"; fi
      if [ "$mode" = config-damage ] && [ "$calls" = 1 ]; then
        fixture_git -C "$repo" config user.name unexpected
      fi
    }
    run_stage clone-remotes stage_clone_remotes
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "${CONTROL_SUBJECT_ROOT:-$REPO_ROOT}" "$SCRATCH" "$1"
}

@test "clone protected-tree control: initial unrelated project damage makes the stage FAIL" {
  run_clone_case damage-1
  assert_failure
  assert_output --partial 'clone run changed protected files'
}

@test "clone protected-tree control: every later successful run and refusal detects project damage" {
  local call
  for call in 2 3 4 5; do
    run_clone_case "damage-$call"
    assert_failure
    assert_output --partial 'clone run changed protected files'
    rm -rf "$SCRATCH/work" "$SCRATCH/out"
  done
}

@test "clone config control: only intended owned remote edits are allowed" {
  run_clone_case config-damage
  assert_failure
  assert_output --partial 'unexpected project Git config change'
}

@test "clone protected-tree control: preserved projects and intended remote edits pass" {
  run_clone_case preserve
  assert_success
  assert_output --partial "$(printf 'clone-remotes\tPASS\t')"
}
