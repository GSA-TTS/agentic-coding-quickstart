#!/usr/bin/env bats
# Local selection contracts use an isolated runner fixture, never the full suite.
# shellcheck shell=bats
load 'helper'

setup() {
  FIXTURE="$BATS_TEST_TMPDIR/selection"
  mkdir -p "$FIXTURE/scripts" "$FIXTURE/test/bats" "$FIXTURE/src"
  cp "$REPO_ROOT/scripts/test-acq-bats-changed" "$FIXTURE/scripts/"
  prepare_fixture_config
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
  printf 'baseline guide\n' >"$FIXTURE/guide.md"
  SELECTOR="$FIXTURE/scripts/test-acq-bats-changed"
  acq_clear_git_local_env
  git -C "$FIXTURE" init -q
  git -C "$FIXTURE" add .
  local tree commit
  tree=$(git -C "$FIXTURE" write-tree)
  commit=$(printf 'fixture baseline\n' | GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid \
    GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid git -C "$FIXTURE" commit-tree "$tree")
  git -C "$FIXTURE" update-ref HEAD "$commit"
}

prepare_fixture_config() {
  python3 - "$REPO_ROOT" "$FIXTURE" <<'PY'
import pathlib, sys
text = (pathlib.Path(sys.argv[1]) / '.pre-commit-config.yaml').read_text()
hook = text.split('      - id: test-acq\n', 1)[1].split('      # Offline evaluator', 1)[0]
(pathlib.Path(sys.argv[2]) / '.pre-commit-config.yaml').write_text(
    'repos:\n  - repo: local\n    hooks:\n      - id: test-acq\n' + hook)
PY
}

# Use the real local hook and pre-commit filtering, not a missing-path argv.
run_fixture_hook() {
  command -v pre-commit >/dev/null 2>&1 || {
    echo 'Real hook integration requires pre-commit==4.7.0 on PATH; see docs/PRE_COMMIT_SETUP.md.' >&2
    return 127
  }
  (cd "$FIXTURE" && pre-commit run test-acq --verbose "$@")
}

@test "changed bats: real pre-commit filtered deletion plus test edit runs full suite" {
  mkdir -p "$FIXTURE/acq.backends"
  git -C "$FIXTURE" mv src/widget.sh acq.backends/widget.sh
  # Establish the adapter in the baseline without invoking any commit hooks.
  local tree commit
  tree=$(git -C "$FIXTURE" write-tree)
  commit=$(printf 'adapter baseline\n' | GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid \
    GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid git -C "$FIXTURE" commit-tree "$tree")
  git -C "$FIXTURE" update-ref HEAD "$commit"
  git -C "$FIXTURE" rm -q acq.backends/widget.sh
  printf 'edit\n' >>"$FIXTURE/test/bats/changed.bats"
  git -C "$FIXTURE" add test/bats/changed.bats
  run run_fixture_hook
  assert_success
  assert_line 'runner: shard=unset count=0'
}

@test "changed bats: changed tests plus smoke are sorted and deduplicated" {
  run bash "$SELECTOR" test/bats/changed.bats test/bats/changed.bats
  assert_success
  assert_line 'runner: shard=unset count=2'
  assert_line 'arg: test/bats/10-name-derivation.bats'
  assert_line 'arg: test/bats/changed.bats'
  assert_output --partial 'CI runs the whole suite.'
}

@test "changed bats: scratch honours absolute TMPDIR and ignores relative TMPDIR" {
  mkdir "$FIXTURE/bin" "$FIXTURE/relative-directory" "$FIXTURE/absolute scratch"
  local real_mktemp tmp expected
  real_mktemp=$(command -v mktemp)
  cat >"$FIXTURE/bin/mktemp" <<'MKTEMP'
#!/bin/sh
printf 'scratch template: %s\n' "$1" >&2
exec "$REAL_MKTEMP" "$@"
MKTEMP
  chmod +x "$FIXTURE/bin/mktemp"
  for tmp in relative-directory "$FIXTURE/absolute scratch"; do
    case "$tmp" in /*) expected="$tmp" ;; *) expected=/tmp ;; esac
    run env PATH="$FIXTURE/bin:$PATH" REAL_MKTEMP="$real_mktemp" TMPDIR="$tmp" \
      bash "$SELECTOR" test/bats/changed.bats
    assert_success
    assert_line 'runner: shard=unset count=2'
    assert_line "scratch template: $expected/acq-bats-changed.XXXXXX"
    run find "$FIXTURE/relative-directory" "$FIXTURE/absolute scratch" -type f
    assert_success
    assert_output ''
  done
}

@test "changed bats: real pre-commit deletion-only runs full suite" {
  git -C "$FIXTURE" rm -q test/bats/path.bats
  run run_fixture_hook
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'staged relevant deletion or rename source'
}

@test "changed bats: real pre-commit docs-only edit does not run suite" {
  printf 'guide edit\n' >>"$FIXTURE/guide.md"
  git -C "$FIXTURE" add guide.md
  run run_fixture_hook
  assert_success
  assert_output --partial 'no relevant staged paths; suite not run.'
  refute_output --partial 'runner:'
}

@test "changed bats: real pre-commit irrelevant-only deletion does not run suite" {
  git -C "$FIXTURE" rm -q src/unknown.sh
  run run_fixture_hook
  assert_success
  assert_output --partial 'no relevant staged paths; suite not run.'
  refute_output --partial 'runner:'
}

@test "changed bats: real pre-commit mixed docs and relevant edit stays scoped" {
  printf 'guide\n' >"$FIXTURE/guide.md"
  printf 'edit\n' >>"$FIXTURE/test/bats/changed.bats"
  git -C "$FIXTURE" add guide.md test/bats/changed.bats
  run run_fixture_hook
  assert_success
  assert_line 'runner: shard=unset count=2'
}

@test "changed bats: real pre-commit all-files ignores irrelevant-only staged shortcut" {
  printf 'guide\n' >"$FIXTURE/guide.md"
  git -C "$FIXTURE" add guide.md
  run run_fixture_hook --all-files
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'shared input: .pre-commit-config.yaml'
}

@test "changed bats: deletion and rename fallback preserve original stdin" {
  cat >"$FIXTURE/scripts/test-acq-bats" <<'RUNNER'
IFS= read -r original
printf 'stdin: %s\n' "$original"
if ( : <&3 ) 2>/dev/null; then echo 'diff descriptor leaked'; exit 1; fi
RUNNER
  printf 'original input\n' >"$FIXTURE/original-input"
  git -C "$FIXTURE" mv test/bats/path.bats renamed.txt
  run bash -c 'bash "$1" <"$2"' _ "$SELECTOR" "$FIXTURE/original-input"
  assert_success
  assert_line 'stdin: original input'
  git -C "$FIXTURE" mv renamed.txt test/bats/path.bats
  git -C "$FIXTURE" rm -q test/bats/path.bats
  run bash -c 'bash "$1" <"$2"' _ "$SELECTOR" "$FIXTURE/original-input"
  assert_success
  assert_line 'stdin: original input'
}

@test "changed bats: no staged inputs including amend and empty commits remain unknown" {
  run run_fixture_hook
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'no changed files supplied'
  # A no-change amend and an empty commit expose the same empty index/argv state.
  run bash "$SELECTOR"
  assert_success
  assert_line 'runner: shard=unset count=0'
}

@test "changed bats: merge and cherry-pick contexts with empty argv fail closed" {
  printf 'guide\n' >"$FIXTURE/guide.md"
  git -C "$FIXTURE" add guide.md
  local marker
  for marker in MERGE_HEAD CHERRY_PICK_HEAD; do
    git -C "$FIXTURE" rev-parse HEAD >"$FIXTURE/.git/$marker"
    run bash "$SELECTOR"
    assert_success
    assert_line 'runner: shard=unset count=0'
    assert_output --partial 'merge or cherry-pick context without filenames'
    rm "$FIXTURE/.git/$marker"
  done
}

@test "changed bats: hook regex is the staged-path relevance source of truth" {
  # scripts/ is not wholly relevant: only the hook's explicit names qualify.
  printf 'unrelated\n' >"$FIXTURE/scripts/unrelated"
  git -C "$FIXTURE" add scripts/unrelated
  run bash "$SELECTOR"
  assert_success
  refute_output --partial 'runner:'
  python3 - "$FIXTURE/.pre-commit-config.yaml" <<'PY'
import pathlib, re, sys
path = pathlib.Path(sys.argv[1])
path.write_text(re.sub(r"        files: .*", "        files: '^scripts/unrelated$'", path.read_text()))
PY
  run bash "$SELECTOR"
  assert_success
  assert_line 'runner: shard=unset count=0'
}

@test "changed bats: real pre-commit rename source outside destination filter runs full suite" {
  git -C "$FIXTURE" mv test/bats/path.bats 'renamed source.txt'
  printf 'edit\n' >>"$FIXTURE/test/bats/changed.bats"
  git -C "$FIXTURE" add test/bats/changed.bats
  run run_fixture_hook
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'staged relevant deletion or rename source'
}

@test "changed bats: real pre-commit rename-only outside destination filter runs full suite" {
  git -C "$FIXTURE" mv test/bats/path.bats 'renamed source.txt'
  run run_fixture_hook
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'staged relevant deletion or rename source'
}

@test "changed bats: staged inspection preserves spaces and newlines" {
  local source
  for source in 'test/bats/with space.bats' $'test/bats/with\nnewline.bats'; do
    git -C "$FIXTURE" mv test/bats/path.bats "$source"
    local tree commit
    tree=$(git -C "$FIXTURE" write-tree)
    commit=$(printf 'odd baseline\n' | GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid \
      GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid git -C "$FIXTURE" commit-tree "$tree")
    git -C "$FIXTURE" update-ref HEAD "$commit"
    git -C "$FIXTURE" mv "$source" test/bats/path.bats
    run bash "$SELECTOR" test/bats/changed.bats
    assert_success
    assert_line 'runner: shard=unset count=0'
  done
}

@test "changed bats: failed or malformed staged inspection fails closed" {
  mkdir "$FIXTURE/bin"
  local body
  for body in 'exit 2' "printf 'D\\0'" "printf 'R100\\0src/widget.sh\\0'" \
    "printf 'R100\\0src/widget.sh\\0\\0'" "printf 'D\\0\\0'" "printf 'broken'"; do
    printf '#!/bin/sh\n%s\n' "$body" >"$FIXTURE/bin/git"
    chmod +x "$FIXTURE/bin/git"
    run env PATH="$FIXTURE/bin:$PATH" bash "$SELECTOR" test/bats/changed.bats
    assert_success
    assert_line 'runner: shard=unset count=0'
  done
}

@test "changed bats: irrelevant staged removal does not widen mapped selection" {
  git -C "$FIXTURE" rm -q src/unknown.sh
  run bash "$SELECTOR" test/bats/changed.bats
  assert_success
  assert_line 'runner: shard=unset count=2'
}

@test "changed bats: unstaged and real pre-commit all-files and ref runs work with empty index diff" {
  mv "$FIXTURE/src/widget.sh" "$FIXTURE/src/unstaged.sh"
  run bash "$SELECTOR" test/bats/changed.bats
  assert_success
  assert_line 'runner: shard=unset count=2'
  mv "$FIXTURE/src/unstaged.sh" "$FIXTURE/src/widget.sh"
  run run_fixture_hook --all-files
  assert_success
  assert_output --partial 'runner: shard=unset count='
  run run_fixture_hook --from-ref HEAD --to-ref HEAD
  assert_success
  assert_line 'runner: shard=unset count=0'
  refute_output --partial 'staged inspection failed'
}

@test "changed bats: real pre-commit nonempty ref range runs full suite with nothing staged" {
  printf 'edit\n' >>"$FIXTURE/test/bats/changed.bats"
  git -C "$FIXTURE" add test/bats/changed.bats
  local tree commit base
  base=$(git -C "$FIXTURE" rev-parse HEAD)
  tree=$(git -C "$FIXTURE" write-tree)
  commit=$(printf 'range fixture\n' | GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid \
    GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid \
    git -C "$FIXTURE" commit-tree "$tree" -p "$base")
  git -C "$FIXTURE" update-ref HEAD "$commit"
  run run_fixture_hook --from-ref "$base" --to-ref "$commit"
  assert_success
  assert_line 'runner: shard=unset count=0'
  assert_output --partial 'pre-commit ref-range invocation'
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
assert "always_run: true" in text
pattern = re.search(r"files: " + chr(39) + r"(.*)" + chr(39), text).group(1)
for path in ("scripts/test-acq-bats-changed", ".pre-commit-config.yaml", ".github/workflows/pre-commit.yml", "test/vendor/bats-core", "test/bats/helper.bash"):
    assert re.search(pattern, path), path
' "$REPO_ROOT/.pre-commit-config.yaml"
  assert_success
}
