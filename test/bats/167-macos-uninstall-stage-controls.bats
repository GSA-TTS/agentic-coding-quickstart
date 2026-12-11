#!/usr/bin/env bats
# Offline fault injection against actual acceptance stages (ADR-0048).
# Synthetic wizards exercise the stage assertions, not real macOS acceptance.
# shellcheck shell=bats

load 'helper'

setup() { SCRATCH=$(mktemp -d "${BATS_TMPDIR:-/tmp}/acq-167-controls.XXXXXX"); }
teardown() { [ -z "${SCRATCH:-}" ] || rm -rf "$SCRATCH"; }

run_sbx_case() { # preserve|corrupt: refusal followed by otherwise normal retry
  cat > "$SCRATCH/sbx-wizard" <<'WIZARD'
#!/bin/bash
set +x
. "$FIXTURE_LIB"
PS4='+TRACE '
set -x
FAKE_HOME=$HOME
if [ -n "$(command -v sbx)" ]; then
  if [ "$CONTROL_MODE" = corrupt ]; then rm -rf "$HOME/.local/share/other-app"; fi
  echo 'SBX is installed' >&2
  exit 1
fi
for root in $(seeded_roots); do rm -rf "$root"; done
rm "$HOME/.local/bin/acq" "$HOME/.local/bin/msb"
printf '# user line: keep me\nexport PATH="$HOME/.local/bin:$PATH"\n' > "$HOME/.zshrc"
touch "$HOME/credential-removed"
WIZARD
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out; UNINSTALLER=$2/sbx-wizard
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$OUT/logs"
    seed_files() { seed_dirs && seed_links && seed_shell_rc; }
    keychain_add_items() { return 0; }
    kc_status() { [ -f "$FAKE_HOME/credential-removed" ] && echo 44 || echo 0; }
    set_wenv() {
      WZ_PATH=$1
      WENV=(env -i "HOME=$FAKE_HOME" "PATH=$WZ_PATH" TERM=dumb LANG=C LC_ALL=C
        "TMPDIR=$WORK/tmp" "PS4=+TRACE " "FIXTURE_LIB=$LIB" "CONTROL_MODE=$CONTROL_MODE")
    }
    CONTROL_MODE=$3
    run_stage sbx-installed-refusal stage_sbx_installed_refusal
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "$REPO_ROOT" "$SCRATCH" "$1"
}

run_sbx_record_case() { # preserve|corrupt: the unverified-sbx-record refusal stage
  cat > "$SCRATCH/sbx-record-wizard" <<'WIZARD'
#!/bin/bash
set +x
. "$FIXTURE_LIB"
PS4='+TRACE '
set -x
FAKE_HOME=$HOME
if [ "$CONTROL_MODE" = corrupt ]; then rm -rf "$HOME/.local/share/other-app"; fi
echo 'Removal incomplete: SBX sandbox absence is unverified' >&2
exit 1
WIZARD
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out; UNINSTALLER=$2/sbx-record-wizard
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$OUT/logs"
    seed_files() { seed_dirs && seed_links && seed_shell_rc; }
    keychain_add_items() { return 0; }
    kc_status() { echo 0; }
    set_wenv() {
      WZ_PATH=$1
      WENV=(env -i "HOME=$FAKE_HOME" "PATH=$WZ_PATH" TERM=dumb LANG=C LC_ALL=C
        "TMPDIR=$WORK/tmp" "PS4=+TRACE " "FIXTURE_LIB=$LIB" "CONTROL_MODE=$CONTROL_MODE")
    }
    CONTROL_MODE=$3
    set_wenv "$PATH"
    run_stage sbx-record-refusal stage_sbx_refusal
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "$REPO_ROOT" "$SCRATCH" "$1"
}

@test "SBX record refusal control: deleting protected unrelated files makes the stage FAIL" {
  run_sbx_record_case corrupt
  assert_failure
  assert_output --partial "$(printf 'sbx-record-refusal\tFAIL\t')"
  assert_output --partial 'refused run changed protected files'
}

@test "SBX record refusal control: protected files survive the refusal" {
  run_sbx_record_case preserve
  assert_success
  assert_output --partial "$(printf 'sbx-record-refusal\tPASS\t')"
}

@test "SBX refusal control: deleting protected unrelated files makes the stage FAIL" {
  run_sbx_case corrupt
  assert_failure
  assert_output --partial "$(printf 'sbx-installed-refusal\tFAIL\t')"
  assert_output --partial 'SBX refusal changed protected files'
  assert_output --partial 'original project or unrelated files changed'
}

@test "SBX refusal control: protected files survive refusal and normal retry" {
  run_sbx_case preserve
  assert_success
  assert_output --partial "$(printf 'sbx-installed-refusal\tPASS\t')"
}

run_npm_case() { # launcher/protected-tree faults; optional later reseed
  # Root can traverse mode-000 directories: inject EACCES at the real walk's
  # scandir boundary instead, leaving helper/stage behavior otherwise intact.
  cat > "$SCRATCH/unreadable-helper.py" <<'PY'
import errno
import os
import runpy
import sys

if sys.argv[1] == "manifest":
    real_scandir = os.scandir

    def scandir(path):
        if os.fspath(path) == os.environ["CONTROL_UNREADABLE"]:
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real_scandir(path)

    os.scandir = scandir
runpy.run_path(os.environ["CONTROL_HELPER"], run_name="__main__")
PY
  cat > "$SCRATCH/npm-wizard" <<'WIZARD'
#!/bin/bash
rm -rf "$NPM_PREFIX/lib/node_modules/@gsa-tts/agentic-coding-quickstart"
case "$CONTROL_MODE" in
  remove|project|other-app|snapshot-before|snapshot-after|unreadable) rm "$NPM_PREFIX/bin/acq" ;;
  executable) rm "$NPM_PREFIX/bin/acq"; printf '#!/bin/sh\nexit 0\n' > "$NPM_PREFIX/bin/acq"; chmod +x "$NPM_PREFIX/bin/acq" ;;
esac
case "$CONTROL_MODE" in
  project) rm -rf "$HOME/projects" ;;
  other-app) rm -rf "$HOME/.local/share/other-app" ;;
  unreadable) rm "$HOME/projects/myapp/keep.txt" ;;
esac
echo 'npm package: @gsa-tts/agentic-coding-quickstart'
touch "$HOME/wizard-called"
WIZARD
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out; UNINSTALLER=$2/npm-wizard
    NPM_PREFIX=$WORK/npm-prefix; CONTROL_MODE=$3
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$WORK/tools" "$OUT/logs"
    printf "#!/bin/sh\necho fixture-version\n" > "$WORK/tools/node"
    cp "$WORK/tools/node" "$WORK/tools/npm"; chmod +x "$WORK/tools/node" "$WORK/tools/npm"
    PATH=$WORK/tools:$PATH; NODE=$WORK/tools/node; NPM=$WORK/tools/npm; NENV=(env)
    seed_dirs
    if [ "$CONTROL_MODE" = unreadable ]; then
      export CONTROL_HELPER=$HELPER CONTROL_UNREADABLE=$FAKE_HOME/projects/myapp
      HELPER=$2/unreadable-helper.py
    fi
    if [ "$CONTROL_MODE" = snapshot-before ]; then protected_manifest() { return 1; }; fi
    if [ "$CONTROL_MODE" = snapshot-after ]; then protected_manifest() { [ ! -e "$FAKE_HOME/wizard-called" ] && manifest "$FAKE_HOME/projects"; }; fi
    npm_prepare() {
      local package=$NPM_PREFIX/lib/node_modules/@gsa-tts/agentic-coding-quickstart
      mkdir -p "$package" "$NPM_PREFIX/bin" "$NPM_PREFIX/lib/node_modules/acq-accept-unrelated" "$WORK/npm-unrelated"
      printf "{}\n" > "$package/package.json"
      printf "#!/bin/sh\nexit 0\n" > "$package/acq"; chmod +x "$package/acq"
      ln -s ../lib/node_modules/@gsa-tts/agentic-coding-quickstart/acq "$NPM_PREFIX/bin/acq"
      if [ "$CONTROL_MODE" = unowned ]; then ln -sfn "$NODE" "$NPM_PREFIX/bin/acq"; fi
      set_wenv /usr/bin:/bin
      WENV+=("NPM_PREFIX=$NPM_PREFIX" "CONTROL_MODE=$CONTROL_MODE")
    }
    run_stage npm-removal stage_npm_removal
    if [ "$4" = reseed ]; then
      seed_dirs
      run_stage later-reseed seed_dirs
      : > "$OUT/not-exercised.txt"
      python3 "$HELPER" report --require npm-removal --tsv "$OUT/results.tsv" \
        --json "$OUT/results.json" --md "$OUT/summary.md" --not-exercised "$OUT/not-exercised.txt" || true
      cat "$OUT/results.json"
    fi
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "$REPO_ROOT" "$SCRATCH" "$1" "${2:-none}"
}

@test "npm launcher control: retained dangling owned symlink makes the stage FAIL" {
  run_npm_case symlink
  assert_failure
  assert_output --partial 'npm launcher remains'
  [ -L "$SCRATCH/work/npm-prefix/bin/acq" ]
  [ ! -e "$SCRATCH/work/npm-prefix/bin/acq" ]
}

@test "npm launcher control: retained executable makes the stage FAIL" {
  run_npm_case executable
  assert_failure
  assert_output --partial 'npm launcher remains'
  [ -x "$SCRATCH/work/npm-prefix/bin/acq" ]
  [ ! -L "$SCRATCH/work/npm-prefix/bin/acq" ]
}

@test "npm launcher control: package and owned launcher removal passes" {
  run_npm_case remove
  assert_success
  assert_output --partial "$(printf 'npm-removal\tPASS\t')"
}

@test "npm launcher control: unowned launcher fails before invoking removal" {
  run_npm_case unowned
  assert_failure
  assert_output --partial 'npm launcher ownership not established'
  [ ! -e "$SCRATCH/work/home/wizard-called" ]
  [ -f "$SCRATCH/work/npm-prefix/lib/node_modules/@gsa-tts/agentic-coding-quickstart/package.json" ]
}

@test "npm protected-tree control: deleting a project makes the stage FAIL" {
  run_npm_case project
  assert_failure
  assert_output --partial "$(printf 'npm-removal\tFAIL\t')"
  assert_output --partial 'npm removal changed protected files'
}

@test "npm protected-tree control: deleting unrelated other-app makes the stage FAIL" {
  run_npm_case other-app
  assert_failure
  assert_output --partial 'npm removal changed protected files'
}

@test "npm protected-tree control: untouched protected files pass" {
  run_npm_case remove
  assert_success
  [ -f "$SCRATCH/work/home/projects/myapp/keep.txt" ]
  [ -f "$SCRATCH/work/home/.local/share/other-app/data.txt" ]
  assert_output --partial "$(printf 'npm-removal\tPASS\t')"
}

@test "npm protected-tree control: later reseeding cannot erase the recorded failure or final FAIL" {
  run_npm_case project reseed
  assert_failure
  [ -f "$SCRATCH/work/home/projects/myapp/keep.txt" ]
  assert_output --partial "$(printf 'npm-removal\tFAIL\t')"
  assert_output --partial "$(printf 'later-reseed\tBLOCKED\t')"
  assert_output --partial '"verdict": "FAIL"'
}

@test "npm protected-tree control: failed baseline snapshot fails before removal" {
  run_npm_case snapshot-before
  assert_failure
  assert_output --partial 'cannot snapshot protected files before npm removal'
  [ ! -e "$SCRATCH/work/home/wizard-called" ]
}

@test "npm protected-tree control: unreadable descendant fails capture before removal" {
  run_npm_case unreadable
  assert_failure
  assert_output --partial "$(printf 'npm-removal\tFAIL\t')"
  assert_output --partial 'cannot snapshot protected files before npm removal'
  [ ! -e "$SCRATCH/work/home/wizard-called" ]
  [ -f "$SCRATCH/work/home/projects/myapp/keep.txt" ]
}

@test "npm protected-tree control: failed post-removal snapshot makes the stage FAIL" {
  run_npm_case snapshot-after
  assert_failure
  assert_output --partial 'cannot snapshot protected files after npm removal'
}

run_brew_case() { # remove|retain-root: actual Homebrew stage with synthetic observations
  cat > "$SCRATCH/brew-wizard" <<'WIZARD'
#!/bin/bash
set +x
. "$FIXTURE_LIB"
PS4='+TRACE '
set -x
FAKE_HOME=$HOME
for root in $(seeded_roots); do
  if [ "$CONTROL_MODE" = retain-root ] && [ "$root" = "$HOME/.local/share/acq" ]; then continue; fi
  rm -rf "$root"
done
rm "$HOME/.local/bin/acq" "$HOME/.local/bin/msb"
printf '# user line: keep me\nexport PATH="$HOME/.local/bin:$PATH"\n' > "$HOME/.zshrc"
brew() { return 0; }
brew uninstall acq
brew uninstall microsandbox-acq
echo 'Homebrew packages: acq microsandbox-acq'
echo 'ACQ and Microsandbox have been removed.'
WIZARD
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out; UNINSTALLER=$2/brew-wizard
    CONTROL_MODE=$3; RUN_HOMEBREW=1
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$OUT/logs"
    seed_files() { seed_dirs && seed_links && seed_shell_rc; }
    keychain_add_items() { return 0; }
    kc_status() { echo 44; }
    brew_listed() { return 1; }
    brew_prepare() {
      : > "$OUT/logs/brew-before.out"
      set_wenv /usr/bin:/bin
      WENV+=("FIXTURE_LIB=$LIB" "CONTROL_MODE=$CONTROL_MODE")
    }
    run_stage homebrew stage_homebrew
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "$REPO_ROOT" "$SCRATCH" "$1"
}

@test "Homebrew local-state control: retained synthetic ACQ root makes the stage FAIL" {
  run_brew_case retain-root
  assert_failure
  assert_output --partial "$(printf 'homebrew\tFAIL\t')"
  assert_output --partial 'still present: .local/share/acq'
}

@test "Homebrew local-state control: removed synthetic state and preserved projects pass" {
  run_brew_case remove
  assert_success
  assert_output --partial "$(printf 'homebrew\tPASS\t')"
}

@test "Python preview fixture: real installer creates ownership receipt inventory runtime and command" {
  run bash -c '
    . "$1/scripts/test-uninstall-macos"; . "$LIB"
    SUBJECT=$1; WORK=$2/work; FAKE_HOME=$WORK/home; OUT=$2/out
    mkdir -p "$FAKE_HOME" "$WORK/tmp" "$OUT/logs"
    set_wenv "$PATH"
    preview_install || { cat "$OUT/logs/python-install.out"; exit 1; }
    root=$FAKE_HOME/.local/share/acq-python-preview
    test -f "$root/.acq-python-preview-files" && test -f "$root/.acq-python-preview-receipt" &&
      test -L "$root/py-acq/runtime/bin/python3" && test -L "$FAKE_HOME/.local/bin/acq-python"
  ' _ "$REPO_ROOT" "$SCRATCH"
  assert_success
}
