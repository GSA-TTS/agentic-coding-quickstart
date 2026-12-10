#!/usr/bin/env bats
# Local selection contracts use an isolated runner fixture, never the full suite.
# shellcheck shell=bats
load 'helper'

setup() {
  FIXTURE="$BATS_TEST_TMPDIR/selection"
  mkdir -p "$FIXTURE/scripts" "$FIXTURE/test/bats" "$FIXTURE/src"
  cp "$REPO_ROOT/scripts/test-acq-bats-changed" "$FIXTURE/scripts/"
  cat >"$FIXTURE/scripts/test-acq-bats" <<'RUNNER'
printf 'runner: shard=%s count=%s\n' "${ACQ_BATS_SHARD:-unset}" "$#"
printf 'arg: %s\n' "$@"
exit "${RUNNER_STATUS:-0}"
RUNNER
  : >"$FIXTURE/test/bats/10-name-derivation.bats"
  : >"$FIXTURE/test/bats/changed.bats"
  printf 'src/widget.sh\n' >"$FIXTURE/test/bats/path.bats"
  printf 'widget.sh\n' >"$FIXTURE/test/bats/base.bats"
  : >"$FIXTURE/src/widget.sh"
  : >"$FIXTURE/src/unknown.sh"
  SELECTOR="$FIXTURE/scripts/test-acq-bats-changed"
}

@test "changed bats: changed tests plus smoke are sorted and deduplicated" {
  run bash "$SELECTOR" test/bats/changed.bats test/bats/changed.bats
  assert_success
  assert_line 'runner: shard=unset count=2'
  assert_line 'arg: test/bats/10-name-derivation.bats'
  assert_line 'arg: test/bats/changed.bats'
  assert_output --partial 'CI runs the whole suite.'
}

@test "changed bats: source path and basename select every referencing file" {
  run bash "$SELECTOR" src/widget.sh
  assert_success
  assert_line 'runner: shard=unset count=3'
  assert_line 'arg: test/bats/base.bats'
  assert_line 'arg: test/bats/path.bats'
  refute_output --partial 'arg: test/bats/changed.bats'
}

@test "changed bats: full-suite escape hatch clears inherited shard" {
  run env ACQ_FULL_SUITE=1 ACQ_BATS_SHARD=1/3 bash "$SELECTOR" test/bats/changed.bats
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'ACQ_FULL_SUITE=1'
}

@test "changed bats: empty unknown missing and invalid input fail closed to full suite" {
  run bash "$SELECTOR"
  assert_success
  assert_line 'runner: shard=unset count=0'
  local input
  for input in src/unknown.sh missing.sh test/bats/deleted.bats '' ../outside $'odd\npath'; do
    run bash "$SELECTOR" "$input"
    assert_success
    assert_line 'runner: shard=unset count=0'
  done
  run env ACQ_FULL_SUITE=unknown bash "$SELECTOR" test/bats/changed.bats
  assert_line 'runner: shard=unset count=0'
}

@test "changed bats: every shared input triggers the full suite even after mapped input" {
  local input
  for input in scripts/test-acq-bats scripts/test-acq-bats-changed scripts/test-acq-bash32 \
    scripts/bats-shard test/bats/helper.bash scripts/test-acq-lib.sh .pre-commit-config.yaml \
    .github/workflows/pre-commit.yml .github/workflows/bash32-compat.yml test/vendor/bats-core .gitmodules; do
    run bash "$SELECTOR" src/widget.sh "$input"
    assert_success
    assert_line 'runner: shard=unset count=0'
    assert_output --partial "shared input: $input"
  done
}

@test "changed bats: grep failure and missing smoke cannot silently drop tests" {
  mkdir "$FIXTURE/bin"
  printf '#!/bin/sh\nexit 2\n' >"$FIXTURE/bin/grep"
  chmod +x "$FIXTURE/bin/grep"
  run env PATH="$FIXTURE/bin:$PATH" bash "$SELECTOR" src/widget.sh
  assert_success
  assert_line 'runner: shard=unset count=0'
  mv "$FIXTURE/test/bats/10-name-derivation.bats" "$FIXTURE/smoke-unavailable"
  run bash "$SELECTOR" test/bats/changed.bats
  assert_success
  assert_line 'runner: shard=unset count=0'
}

@test "changed bats: filenames are literal and selected runner failure propagates" {
  : >"$FIXTURE/src/with space[1].sh"
  printf 'with space[1].sh\n' >"$FIXTURE/test/bats/spaces.bats"
  run bash "$SELECTOR" 'src/with space[1].sh'
  assert_success
  assert_line 'runner: shard=unset count=2'
  assert_line 'arg: test/bats/spaces.bats'
  run env RUNNER_STATUS=9 bash "$SELECTOR" test/bats/changed.bats
  assert_failure 9
  run env RUNNER_STATUS=9 ACQ_FULL_SUITE=1 bash "$SELECTOR"
  assert_failure 9
}

@test "changed bats: pre-commit passes filenames serially and includes shared triggers" {
  run python3 -c '
import pathlib, re, sys
text = pathlib.Path(sys.argv[1]).read_text().split("      - id: test-acq\n", 1)[1].split("      # Offline evaluator", 1)[0]
assert "entry: bash scripts/test-acq-bats-changed" in text
assert "pass_filenames: true" in text and "require_serial: true" in text
pattern = re.search(r"files: " + chr(39) + r"(.*)" + chr(39), text).group(1)
for path in ("scripts/test-acq-bats-changed", ".pre-commit-config.yaml", ".github/workflows/pre-commit.yml", "test/vendor/bats-core", "test/bats/helper.bash"):
    assert re.search(pattern, path), path
' "$REPO_ROOT/.pre-commit-config.yaml"
  assert_success
}
