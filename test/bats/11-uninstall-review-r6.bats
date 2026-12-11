#!/usr/bin/env bats
# shellcheck disable=SC2034,SC2154
load uninstall-fixture

npm_fixture() {
  package="$HOME/.local/lib/node_modules/@gsa-tts/agentic-coding-quickstart"
  mkdir -p "$package"
  printf '{}\n' > "$package/package.json"
  printf '#!/bin/bash\nexit 0\n' > "$package/acq"
  chmod +x "$package/acq"
  # npm's POSIX global bin link is relative to prefix/bin, not the ACQ data root.
  ln -s ../lib/node_modules/@gsa-tts/agentic-coding-quickstart/acq "$HOME/.local/bin/acq"
  cat > "$FIXTURE/bin/npm" <<'STUB'
#!/bin/bash
case "$*" in
  'root -g') printf '%s\n' "$HOME/.local/lib/node_modules" ;;
  'uninstall -g --ignore-scripts @gsa-tts/agentic-coding-quickstart')
    printf '%s\n' "$*" >> "$CALLS"
    [ ! -f "$HOME/retain-npm" ] || exit 0
    rm -f "$HOME/.local/bin/acq"
    rm -rf "$HOME/.local/lib/node_modules/@gsa-tts/agentic-coding-quickstart" ;;
  *) exit 99 ;;
esac
STUB
  chmod +x "$FIXTURE/bin/npm"
}

@test "npm global relative launcher passes dry run and is removed only by npm" {
  npm_fixture
  run uninstall_main --dry-run
  [ "$status" = 0 ]
  [ -L "$HOME/.local/bin/acq" ]
  [ -f "$package/acq" ]
  [ ! -s "$CALLS" ]
  run uninstall_main --yes
  [ "$status" = 0 ]
  [ "$(cat "$CALLS")" = 'uninstall -g --ignore-scripts @gsa-tts/agentic-coding-quickstart' ]
  [ ! -L "$HOME/.local/bin/acq" ]
  [ ! -e "$package" ]
}

@test "npm exact absolute launcher is accepted but surviving package launcher blocks cleanup" {
  npm_fixture
  rm "$HOME/.local/bin/acq"
  ln -s "$package/acq" "$HOME/.local/bin/acq"
  run uninstall_main --dry-run
  [ "$status" = 0 ]
  touch "$HOME/retain-npm"
  run uninstall_main --yes
  [ "$status" = 1 ]
  [[ "$output" == *'npm launcher still present after package removal'* ]]
  [ -L "$HOME/.local/bin/acq" ]
  [ -f "$package/acq" ]
  [ -s "$CALLS" ]
}

@test "npm launcher preflight requires inventoried package and exact target" {
  npm_fixture
  run uninstall_main --dry-run
  [ "$status" = 0 ]
  for target in "$HOME/other/acq" ../lib/node_modules/other/acq ../lib/node_modules/@gsa-tts/agentic-coding-quickstart/other; do
    rm "$HOME/.local/bin/acq"
    ln -s "$target" "$HOME/.local/bin/acq"
    run uninstall_main --yes
    [ "$status" = 1 ]
    [[ "$output" == *'unrecognized launcher target'* ]]
    [ -L "$HOME/.local/bin/acq" ]
    [ ! -s "$CALLS" ]
  done
  rm "$HOME/.local/bin/acq" "$package/package.json"
  ln -s "$package/acq" "$HOME/.local/bin/acq"
  run uninstall_main --yes
  [ "$status" = 1 ]
  [[ "$output" == *'unrecognized launcher target'* ]]
  [ ! -s "$CALLS" ]
}

installation_fixture() {
  root="$HOME/.local/share/acq"
  mkdir -p "$root"
  printf '4.1.1\nREADME.md\n' > "$root/.acq-v1-install"
  printf 'keep\n' > "$root/README.md"
}

@test "empty and malformed ownership version headers explain refusal before deletion" {
  installation_fixture
  for header in '' $'\n' $'bad header\nREADME.md\n'; do
    printf '%s' "$header" > "$root/.acq-v1-install"
    run uninstall_main --yes
    [ "$status" = 1 ]
    [[ "$output" == *'installation ownership manifest version header'* ]]
    [ -f "$root/README.md" ]
    [ ! -s "$CALLS" ]
  done
}

@test "wrong installation bookkeeping types explain refusal before deletion" {
  installation_fixture
  for marker in .acq-v1-install .acq-uninstalled .acq-uninstall-pending; do
    case "$marker" in
      .acq-v1-install) rm "$root/$marker"; mkdir "$root/$marker"; expected='ownership manifest must be a regular file' ;;
      .acq-uninstalled) mkdir "$root/$marker"; expected='exhausted ownership marker must be a regular file' ;;
      .acq-uninstall-pending) touch "$root/$marker"; expected='pending installation path must be a directory' ;;
    esac
    run uninstall_main --yes
    [ "$status" = 1 ]
    [[ "$output" == *"$expected"* ]]
    [ -f "$root/README.md" ]
    rm -rf "${root:?}/$marker"
    printf '4.1.1\nREADME.md\n' > "$root/.acq-v1-install"
  done
}

@test "empty ownership claims explain refusal before deletion" {
  installation_fixture
  printf '4.1.1\n' > "$root/.acq-v1-install"
  run uninstall_main --yes
  [ "$status" = 1 ]
  [[ "$output" == *'Empty installation ownership manifest'* ]]
  [ -f "$root/README.md" ]
  [ ! -s "$CALLS" ]
}

preview_receipt_fixture() {
  root="$HOME/.local/share/acq-python-preview"
  mkdir -p "$root"
  printf 'keep\n' > "$root/acq-python"
  printf '%s acq-python\n' "$(uninstall_preview_hash "$root/acq-python")" > "$root/.acq-python-preview-files"
  printf 'channel=python\nroot=%s\ncommand=%s\n' "$root" "$HOME/.local/bin/acq-python" > "$root/.acq-python-preview-receipt"
}

@test "preview receipt channel root and command mismatches explain refusal" {
  preview_receipt_fixture
  for field in channel root command; do
    preview_receipt_fixture
    sed "s|^$field=.*|$field=wrong|" "$root/.acq-python-preview-receipt" > "$FIXTURE/receipt"
    mv "$FIXTURE/receipt" "$root/.acq-python-preview-receipt"
    run uninstall_main --yes
    [ "$status" = 1 ]
    [[ "$output" == *"Preview receipt $field mismatch"* ]]
    [ -f "$root/acq-python" ]
    [ ! -s "$CALLS" ]
  done
}

@test "preview pending path wrong type explains refusal" {
  preview_receipt_fixture
  touch "$root/.acq-uninstall-pending"
  run uninstall_main --yes
  [ "$status" = 1 ]
  [[ "$output" == *'Preview pending path must be a directory'* ]]
  [ -f "$root/acq-python" ]
}

@test "invalid preview pending names and payloads explain refusal" {
  preview_receipt_fixture
  mkdir "$root/.acq-uninstall-pending"
  touch "$root/.acq-uninstall-pending/unknown"
  run uninstall_main --yes
  [ "$status" = 1 ]
  [[ "$output" == *'Invalid preview pending entry name'* ]]
  rm "$root/.acq-uninstall-pending/unknown"
  mkdir "$root/.acq-uninstall-pending/acq-python"
  touch "$root/.acq-uninstall-pending/acq-python/keep"
  run uninstall_main --yes
  [ "$status" = 1 ]
  [[ "$output" == *'Unsupported preview pending payload'* ]]
  [ -f "$root/acq-python" ]
  [ -f "$root/.acq-uninstall-pending/acq-python/keep" ]
}

@test "malformed root formatting explains refusal" {
  run uninstall_validate_root "$HOME//acq" acq
  [ "$status" = 1 ]
  [[ "$output" == *'unsafe location format'* ]]
}

@test "invalid preview inventory discovered during removal explains refusal" {
  preview_receipt_fixture
  uninstall_paths
  uninstall_installation_inventory
  printf 'malformed\n' > "$root/.acq-python-preview-files"
  run uninstall_preview_remove
  [ "$status" = 1 ]
  [[ "$output" == *'Invalid preview file inventory during removal'* ]]
  [ -f "$root/acq-python" ]
}

@test "incomplete preview restoration explains refusal and preserves payload" {
  preview_receipt_fixture
  uninstall_paths
  uninstall_installation_inventory
  uninstall_preview_line "$(cat "$root/.acq-python-preview-files")"
  mkdir "$root/.acq-uninstall-pending"
  pending="$root/.acq-uninstall-pending/acq-python"
  mv "$root/acq-python" "$pending"
  printf 'modified\n' > "$pending"
  mv() { return 0; }
  run uninstall_preview_pending_check "$pending" "$root/acq-python" "$(cat "$root/.acq-python-preview-files")"
  [ "$status" = 1 ]
  [[ "$output" == *'Preview restoration did not complete'* ]]
  [ -f "$pending" ]
}
