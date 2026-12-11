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

run_preview_case() {
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out; mode=$3
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$OUT/logs"
    seed_dirs
    preview_supported() { [ "$mode" != unavailable ]; }
    preview_install() {
      mkdir -p "$PREVIEW_ROOT/acq.backends" "$PREVIEW_ROOT/py-acq/runtime/bin" "$PREVIEW_ROOT/py-acq/src/acq_py" "$PREVIEW_ROOT/wheelhouse"
      for rel in acq acq-python acq.backends/common.sh py-acq/runtime/bin/python3.14 wheelhouse/placeholder.whl py-acq/src/acq_py/__init__.py provenance.json; do
        [ "$mode:$rel" != install-provenance:provenance.json ] || continue
        echo synthetic > "$PREVIEW_ROOT/$rel"
      done
      printf "channel=python\nversion=5.0.0-rc.1\n" > "$PREVIEW_ROOT/.acq-python-preview-receipt"
      printf "hash acq-python\n- @link:py-acq/runtime/bin/python3@python3.14\n" > "$PREVIEW_ROOT/.acq-python-preview-files"
      ln -s python3.14 "$PREVIEW_ROOT/py-acq/runtime/bin/python3"
      ln -s "$PREVIEW_ROOT/acq-python" "$FAKE_HOME/.local/bin/acq-python"
    }
    calls=0
    wiz_pipe() {
      calls=$((calls + 1)); WZ_RC=0; WZ_OUT=$OUT/logs/$1.out; WZ_ERR=$OUT/logs/$1.err
      : > "$WZ_ERR"
      if [ "$2" = --dry-run ]; then
        printf "Dry run. Nothing removed.\n%s\n" "$PREVIEW_ROOT" > "$WZ_OUT"
        case "$mode" in
          dry-files) rm -f "$PREVIEW_ROOT/acq-python" ;;
          dry-project) rm -rf "$FAKE_HOME/projects" ;;
          dry-status) WZ_RC=1 ;;
        esac
      else
        if [ "$calls" = 2 ]; then
          WZ_RC=1
          echo "Preview file changed; restored and preserved:" > "$WZ_ERR"
          mkdir -p "$PREVIEW_ROOT/.acq-uninstall-pending"
          case "$mode" in
            refusal-status) WZ_RC=0 ;;
            refusal-evidence) rmdir "$PREVIEW_ROOT/.acq-uninstall-pending" ;;
            refusal-preserve) rm -f "$PREVIEW_ROOT/unowned.txt" ;;
          esac
          return
        fi
        rm -rf "$PREVIEW_ROOT/.acq-uninstall-pending"
        for rel in acq acq-python acq.backends/common.sh py-acq/runtime wheelhouse/placeholder.whl provenance.json; do
          [ "$mode:$rel" != provenance:provenance.json ] || continue
          [ "$mode:$rel" = owned:acq-python ] || rm -rf "$PREVIEW_ROOT/$rel"
        done
        [ "$mode" = command ] || rm -f "$FAKE_HOME/.local/bin/acq-python"
        : > "$PREVIEW_ROOT/.acq-python-preview-files"
        case "$mode" in
          unowned) rm -f "$PREVIEW_ROOT/unowned.txt" ;;
          modified) rm -f "$PREVIEW_ROOT/py-acq/src/acq_py/__init__.py" ;;
          sibling) rm -rf "$FAKE_HOME/.local/share/preview-sibling" ;;
          protected) rm -rf "$FAKE_HOME/projects" ;;
          receipt) rm -f "$PREVIEW_ROOT/.acq-python-preview-receipt" ;;
          inventory) echo stale > "$PREVIEW_ROOT/.acq-python-preview-files" ;;
          pending) mkdir -p "$PREVIEW_ROOT/.acq-uninstall-pending" ;;
          runtime) mkdir -p "$PREVIEW_ROOT/py-acq/runtime"; echo surviving > "$PREVIEW_ROOT/py-acq/runtime/extra" ;;
          status) WZ_RC=1 ;;
          repeat) [ "$calls" != 4 ] || WZ_RC=1 ;;
          repeat-preserve) [ "$calls" != 4 ] || rm -f "$PREVIEW_ROOT/unowned.txt" ;;
        esac
        echo "ACQ and Microsandbox have been removed." > "$WZ_OUT"
      fi
    }
    run_stage python-preview stage_python_preview
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "${CONTROL_SUBJECT_ROOT:-$REPO_ROOT}" "$SCRATCH" "$1"
}

@test "Python preview control: fake install and preserved files pass dry-run removal and repeat" {
  run_preview_case preserve
  assert_success
  assert_output --partial "$(printf 'python-preview\tPASS\t')"
}

@test "Python preview control: unsupported subject is visibly NOT-EXERCISED" {
  run_preview_case unavailable
  assert_success
  assert_output --partial "$(printf 'python-preview\tNOT-EXERCISED\t')"
  assert_output --partial 'subject lacks Python-preview'
}

@test "Python preview control: missing installed provenance fails before removal" {
  run_preview_case install-provenance
  assert_failure
  assert_output --partial "$(printf 'python-preview\tFAIL\t')"
  assert_output --partial 'installed preview file missing: provenance.json'
}

@test "Python preview control: leftover provenance fails despite cleared ownership inventory" {
  run_preview_case provenance
  assert_failure
  assert_output --partial "$(printf 'python-preview\tFAIL\t')"
  assert_output --partial 'preview owned path remains: provenance.json'
}

@test "Python preview control: each removal preservation retry and exit assertion catches faults" {
  local mode
  for mode in owned unowned modified sibling protected receipt inventory pending runtime command status repeat repeat-preserve \
    refusal-status refusal-evidence refusal-preserve dry-files dry-project dry-status; do
    run_preview_case "$mode"
    assert_failure
    assert_output --partial "$(printf 'python-preview\tFAIL\t')"
    rm -rf "$SCRATCH/work" "$SCRATCH/out"
  done
}
