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

run_npm_case() { # remove|symlink|executable|unowned: isolated npm fixture
  cat > "$SCRATCH/npm-wizard" <<'WIZARD'
#!/bin/bash
rm -rf "$NPM_PREFIX/lib/node_modules/@gsa-tts/agentic-coding-quickstart"
case "$CONTROL_MODE" in
  remove) rm "$NPM_PREFIX/bin/acq" ;;
  executable) rm "$NPM_PREFIX/bin/acq"; printf '#!/bin/sh\nexit 0\n' > "$NPM_PREFIX/bin/acq"; chmod +x "$NPM_PREFIX/bin/acq" ;;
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
    npm_prepare() {
      local package=$NPM_PREFIX/lib/node_modules/@gsa-tts/agentic-coding-quickstart
      mkdir -p "$package" "$NPM_PREFIX/bin" "$NPM_PREFIX/lib/node_modules/acq-accept-unrelated" "$WORK/npm-unrelated"
      printf "{}\n" > "$package/package.json"
      printf "#!/bin/sh\nexit 0\n" > "$package/acq"; chmod +x "$package/acq"
      ln -s ../lib/node_modules/@gsa-tts/agentic-coding-quickstart/acq "$NPM_PREFIX/bin/acq"
      if [ "$CONTROL_MODE" = unowned ]; then
        ln -sfn "$NODE" "$NPM_PREFIX/bin/acq"
      fi
      set_wenv /usr/bin:/bin
      WENV+=("NPM_PREFIX=$NPM_PREFIX" "CONTROL_MODE=$CONTROL_MODE")
    }
    run_stage npm-removal stage_npm_removal
    cat "$OUT/results.tsv"
    [ "$ANY_FAIL" = 0 ]
  ' _ "$REPO_ROOT" "$SCRATCH" "$1"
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
