#!/usr/bin/env bash
# Sourced by scripts/test-uninstall-macos (ADR-0048). Not executable on its own.
# Synthetic fixture helpers; main creates WORK/HOME only after the hosted gate.
# shellcheck disable=SC2034,SC2154

KC_NAME=acq-uninstall-test.keychain-db
KC_PW=acq-accept-synthetic-pw
PLACEHOLDER=SYNTHETIC-PLACEHOLDER-NOT-A-SECRET
WZ_TIMEOUT=300
BASE_PATH=/usr/bin:/bin:/usr/sbin:/sbin
WORK=''; FAKE_HOME=''; KC=''; WENV=(); WZ_PATH=''
WZ_OUT=''; WZ_ERR=''; WZ_RC=0
ORIG_REAL_KCS=''; ORIG_FAKE_KCS=''; ORIG_REAL_DEF=''; ORIG_FAKE_DEF=''; ORIG_SAVED=0
CLEANUP_FAILS=''

has_text() { grep -F -- "$1" "$2" >/dev/null 2>&1; }
path_missing() { [ ! -e "$1" ] && [ ! -L "$1" ]; }
manifest() { python3 "$HELPER" manifest "$@"; }
check_manifest() { # expected detail manifest-command [paths...]
  local expected=$1 detail=$2 now; shift 2
  now=$("$@") || { fail_note "cannot snapshot files: $detail"; return 1; }
  check "$detail" test "$now" = "$expected"
}
gate_passed() { [ -n "$WORK" ] && [ -n "$FAKE_HOME" ] || { echo 'lib used before the CI gate' >&2; exit 3; }; }

set_wenv() { # PATH
  WZ_PATH=$1
  WENV=(env -i "HOME=$FAKE_HOME" "PATH=$WZ_PATH" TERM=dumb LANG=C LC_ALL=C
    "TMPDIR=$WORK/tmp" 'PS4=+TRACE ')
}

# Keychain commands have no stdin and a deadline to avoid hanging on prompts.
sec_run() {
  local rc
  python3 "$HELPER" run "$WORK/sec.out" 60 --no-tty -- "$@"; rc=$?
  cat "$WORK/sec.out"
  return "$rc"
}
sec() { gate_passed; sec_run "${WENV[@]}" /usr/bin/security "$@"; }
sec_real() { gate_passed; sec_run /usr/bin/security "$@"; }
kc_status() { sec find-generic-password -s acq-secret-store >/dev/null 2>&1; echo $?; }
kc_default_of() { "$@" default-keychain -d user 2>/dev/null | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'; }
kc_list_of() { "$@" list-keychains -d user 2>/dev/null | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'; }

cleanup_fail() { CLEANUP_FAILS="${CLEANUP_FAILS}${CLEANUP_FAILS:+; }$1"; }

# Fail closed when keychain state cannot be read.
kc_read() { # runner subcommand
  local out
  out=$("$1" "$2" -d user 2>/dev/null) || return 1
  printf '%s\n' "$out" | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'
}

# Uninitialized fake HOME may be unreadable; runner state must be readable.
UNREADABLE='<unreadable>'
kc_read_or_unreadable() { kc_read "$@" || printf '%s\n' "$UNREADABLE"; }

keychain_create() {
  gate_passed
  KC="$WORK/keychains/$KC_NAME"
  mkdir -p "$WORK/keychains" "$FAKE_HOME/Library/Preferences" "$FAKE_HOME/Library/Keychains" || return 1
  ORIG_REAL_KCS=$(kc_read sec_real list-keychains) && ORIG_REAL_DEF=$(kc_read sec_real default-keychain) ||
    { echo 'cannot read the runner user keychain state, so it could not be restored or verified' >&2; return 1; }
  ORIG_FAKE_KCS=$(kc_read_or_unreadable sec list-keychains); ORIG_FAKE_DEF=$(kc_read_or_unreadable sec default-keychain)
  ORIG_SAVED=1
  sec create-keychain -p "$KC_PW" "$KC" || return 1
  sec set-keychain-settings "$KC" || return 1
  sec unlock-keychain -p "$KC_PW" "$KC" || return 1
  sec list-keychains -d user -s "$KC" || return 1
  sec default-keychain -d user -s "$KC" || return 1
}

# Require the sole search-list entry to resolve to our temporary keychain.
keychain_only_ours() {
  local list
  list=$(kc_list_of sec)
  [ -n "$list" ] && [ "$(printf '%s\n' "$list" | wc -l | tr -d ' ')" = 1 ] || return 1
  python3 -c 'import os,sys; sys.exit(os.path.realpath(sys.argv[1]) != os.path.realpath(sys.argv[2]))' "$list" "$KC"
}

keychain_add_items() {
  local account
  for account in acq-accept-a acq-accept-b; do
    sec add-generic-password -a "$account" -s acq-secret-store -w "$PLACEHOLDER" -A "$KC" || return 1
  done
  sec set-generic-password-partition-list -S 'apple-tool:,apple:' -s acq-secret-store -k "$KC_PW" "$KC" >/dev/null 2>&1 || true
}

# Restore changed state; readback verification is separate. Do not rewrite unchanged state.
keychain_restore() { # runner label original-list original-default
  local line rc=0
  local -a args=()
  while IFS= read -r line; do [ -z "$line" ] || args+=("$line"); done <<< "$3"
  if [ "$3" != "$UNREADABLE" ] && [ "$(kc_read "$1" list-keychains)" != "$3" ]; then
    "$1" list-keychains -d user -s ${args[@]+"${args[@]}"} >/dev/null 2>&1 || { cleanup_fail "$2 keychain search list restore command failed"; rc=1; }
  fi
  if [ "$4" != "$UNREADABLE" ] && [ -n "$4" ] && [ "$(kc_read "$1" default-keychain)" != "$4" ]; then
    "$1" default-keychain -d user -s "$4" >/dev/null 2>&1 || { cleanup_fail "$2 default keychain restore command failed"; rc=1; }
  fi
  return "$rc"
}

keychain_verify_restored() { # runner label original-list original-default
  local now rc=0
  if [ "$3" != "$UNREADABLE" ]; then
    now=$(kc_read "$1" list-keychains) || { cleanup_fail "cannot read the $2 keychain search list to verify it"; return 1; }
    [ "$now" = "$3" ] || { cleanup_fail "$2 keychain search list was not restored"; rc=1; }
  fi
  if [ "$4" != "$UNREADABLE" ] && [ -n "$4" ]; then
    now=$(kc_read "$1" default-keychain) || { cleanup_fail "cannot read the $2 default keychain to verify it"; return 1; }
    [ "$now" = "$4" ] || { cleanup_fail "$2 default keychain was not restored"; rc=1; }
  fi
  return "$rc"
}

# Every step runs even if an earlier one fails; failures accumulate in CLEANUP_FAILS.
keychain_destroy() {
  local rc=0
  [ -n "$KC" ] || return 0
  keychain_clear_flags || { cleanup_fail 'temporary keychain flags could not be cleared'; rc=1; }
  if [ "$ORIG_SAVED" = 1 ]; then
    keychain_restore sec_real real "$ORIG_REAL_KCS" "$ORIG_REAL_DEF" || rc=1
    keychain_restore sec fake "$ORIG_FAKE_KCS" "$ORIG_FAKE_DEF" || rc=1
  fi
  if ! path_missing "$KC"; then
    sec delete-keychain "$KC" >/dev/null 2>&1 || { cleanup_fail 'temporary keychain delete command failed'; rc=1; }
    path_missing "$KC" || { cleanup_fail 'temporary keychain still exists after delete'; rc=1; }
  fi
  if [ "$ORIG_SAVED" = 1 ]; then
    keychain_verify_restored sec_real real "$ORIG_REAL_KCS" "$ORIG_REAL_DEF" || rc=1
    keychain_verify_restored sec fake "$ORIG_FAKE_KCS" "$ORIG_FAKE_DEF" || rc=1
  fi
  keychain_remove_auxiliary || { cleanup_fail 'temporary keychain auxiliary files remain'; rc=1; }
  KC=''
  return "$rc"
}

make_readonly_tree() {
  mkdir -p "$1/a/b/c" || return 1
  printf 'synthetic\n' > "$1/a/b/c/deep.txt"; printf 'synthetic\n' > "$1/a/b/top.txt"
  find "$1" -type f -exec chmod 0444 {} + && find "$1" -depth -type d -exec chmod 0555 {} +
}

# Prove plain rm fails on read-only generations before trusting wizard removal.
probe_readonly_reproduces() {
  make_readonly_tree "$WORK/probe" || return 1
  if rm -rf "$WORK/probe" >/dev/null 2>&1; then return 1; fi
  [ -d "$WORK/probe/a/b/c" ] || return 1
  find "$WORK/probe" -type d -exec chmod u+rwx {} + && rm -rf "$WORK/probe"
}

seed_dirs() {
  local h=$FAKE_HOME
  mkdir -p "$h/.local/state/acq/provenance" "$h/.local/share/acq/secrets" "$h/.local/share/acq/secret-meta" \
    "$h/.config/acq" "$h/.cache/acq" "$h/.microsandbox/sandboxes" "$h/.local/bin" \
    "$h/projects/myapp" "$h/.local/share/other-app" "$h/.config/other-app" || return 1
  printf '%s\n' "$PLACEHOLDER" > "$h/.local/state/acq/state-note"
  printf '%s\n' "$PLACEHOLDER" > "$h/.local/share/acq/secrets/acq.synthetic-a"
  printf '%s\n' "$PLACEHOLDER" > "$h/.local/share/acq/secret-meta/acq.synthetic-a"
  printf 'acq.synthetic-a\n' > "$h/.local/share/acq/secret-index"
  printf '#!/bin/sh\nexit 0\n' > "$h/.local/share/acq/acq"; chmod 0755 "$h/.local/share/acq/acq"
  printf '{}\n' > "$h/.config/acq/config.json"; printf 'x\n' > "$h/.cache/acq/plain.txt"
  printf 'synthetic\n' > "$h/.microsandbox/config.synthetic"
  printf 'original project work\n' > "$h/projects/myapp/keep.txt"
  printf 'other\n' > "$h/.local/share/other-app/data.txt"; printf 'other\n' > "$h/.config/other-app/settings"
  printf '#!/bin/sh\nexit 0\n' > "$h/.local/bin/other-tool"; chmod 0755 "$h/.local/bin/other-tool"
}

seed_links() {
  local h=$FAKE_HOME
  ln -s "$h/.local/share/acq/acq" "$h/.local/bin/acq" || return 1
  ln -s "$h/.microsandbox/bin/msb" "$h/.local/bin/msb" || return 1
  ln -s "$h/projects/myapp" "$h/.config/acq/project-link" || return 1
  ln -s "$h/projects/myapp/keep.txt" "$h/.local/state/acq/file-link" || return 1
}

seed_shell_rc() {
  {
    printf '# user line: keep me\nexport EDITOR=vim\n'
    printf '# >>> microsandbox >>>\nexport PATH="$HOME/.microsandbox/bin:$PATH"\n# <<< microsandbox <<<\n'
    printf '# Added by acq install.sh \xe2\x80\x94 put acq on PATH\nexport PATH="$HOME/.local/bin:$PATH"\n'
  } > "$FAKE_HOME/.zshrc"
}

seed_files() { # with_sbx_record(0|1)
  gate_passed
  seed_dirs && seed_links && seed_shell_rc || return 1
  make_readonly_tree "$FAKE_HOME/.cache/acq/kits/gen-1" || return 1
  [ "$1" != 1 ] || printf 'synthetic sbx provenance record\n' > "$FAKE_HOME/.local/state/acq/provenance/sbx"
}

seeded_manifest() {
  manifest "$FAKE_HOME/.local/share/acq" "$FAKE_HOME/.local/state/acq" "$FAKE_HOME/.config/acq" \
    "$FAKE_HOME/.cache/acq" "$FAKE_HOME/.microsandbox" "$FAKE_HOME/.zshrc" "$FAKE_HOME/.local/bin"
}

PROTECTED_REL='projects .local/share/other-app .config/other-app .local/bin/other-tool'
protected_manifest() {
  local rel args=()
  for rel in $PROTECTED_REL; do args+=("$FAKE_HOME/$rel"); done
  manifest "${args[@]}"
}

seeded_roots() { printf '%s\n' "$FAKE_HOME/.local/share/acq" "$FAKE_HOME/.local/state/acq" "$FAKE_HOME/.config/acq" "$FAKE_HOME/.cache/acq" "$FAKE_HOME/.microsandbox"; }

# Keep the preview separate from the original seeded-state snapshots (ADR-0048).
preview_supported() {
  [ -f "$SUBJECT/install.sh" ] && [ -f "$SUBJECT/installer/assets.json" ] &&
    [ -f "$SUBJECT/acq.backends/uninstall-preview.sh" ] &&
    has_text 'uninstall_preview_inventory' "$UNINSTALLER" &&
    has_text 'uninstall_preview_remove' "$UNINSTALLER"
}

preview_install() {
  python3 "$HELPER" preview-release "$SUBJECT" "$WORK/preview-release" || return 1
  python3 "$HELPER" run "$OUT/logs/python-install.out" 300 --no-tty -- \
    "${WENV[@]}" /bin/sh "$SUBJECT/install.sh" --channel python --ref 5.0.0-rc.1 \
    --source "$WORK/preview-release" --yes --no-prereq-check
}

preview_preserved_manifest() {
  manifest "$PREVIEW_ROOT/unowned.txt" "$PREVIEW_ROOT/py-acq/src/acq_py/__init__.py" \
    "$FAKE_HOME/.local/share/preview-sibling" "$PREVIEW_ROOT/.acq-python-preview-receipt"
}

preview_assert_removed() {
  local rel
  for rel in acq acq-python acq.backends/common.sh py-acq/runtime/bin/python3 py-acq/runtime/bin/python3.14 wheelhouse/placeholder.whl provenance.json .acq-uninstall-pending; do
    check "preview owned path remains: $rel" path_missing "$PREVIEW_ROOT/$rel"
  done
  local runtime_entries
  runtime_entries=$(manifest "$PREVIEW_ROOT/py-acq/runtime") || { fail_note 'cannot snapshot removed preview runtime'; return 1; }
  if printf '%s\n' "$runtime_entries" | grep -E ' (file|link|other) ' >/dev/null; then
    fail_note 'preview runtime payload remains'
  fi
  check 'preview command remains (possibly dangling)' path_missing "$FAKE_HOME/.local/bin/acq-python"
  check 'preview ownership inventory missing' test -f "$PREVIEW_ROOT/.acq-python-preview-files"
  check 'preview ownership claims remain' test ! -s "$PREVIEW_ROOT/.acq-python-preview-files"
  check_manifest "$PREVIEW_PRESERVED" 'preview unowned/modified files or receipt changed' preview_preserved_manifest
  check_manifest "$PREVIEW_PROTECTED" 'preview removal changed protected files' protected_manifest
}

# Unattended run with a command trace on stderr. env -i keeps runner tokens and
# CI variables out of the subject's code.
wiz_pipe() { # label args...
  local label=$1; shift
  gate_passed
  WZ_OUT="$OUT/logs/$label.out"; WZ_ERR="$OUT/logs/$label.err"
  python3 "$HELPER" run "$WZ_OUT" "$WZ_TIMEOUT" --no-tty --stderr "$WZ_ERR" -- \
    "${WENV[@]}" /bin/bash -x "$UNINSTALLER" "$@"
  WZ_RC=$?
  wizard_output_checks
}

# TTY_REPLIES holds prompt/answer triples; no trace that could spoof a prompt.
TTY_REPLIES=()
wiz_tty() { # label args...
  local label=$1; shift
  gate_passed
  WZ_OUT="$OUT/logs/$label.out"; WZ_ERR=''
  python3 "$HELPER" run "$WZ_OUT" "$WZ_TIMEOUT" ${TTY_REPLIES[@]+"${TTY_REPLIES[@]}"} \
    --reply 'Press Return to exit.' '' -- "${WENV[@]}" /bin/bash "$UNINSTALLER" "$@"
  WZ_RC=$?
  wizard_output_checks
}

# Every wizard route rejects synthetic credential text in either captured stream.
no_credential_output() {
  local file
  for file in "$WZ_OUT" "$WZ_ERR"; do
    [ -n "$file" ] || continue
    [ -f "$file" ] || { fail_note "cannot check ${file##*/}: no such log"; continue; }
    ! has_text "$PLACEHOLDER" "$file" || fail_note "synthetic credential text appeared in ${file##*/}"
  done
}

wizard_output_checks() { no_credential_output; no_sudo; }

no_sudo() {
  [ ! -e "$WORK/priv-shim-called" ] || fail_note 'a privilege-escalation stand-in was invoked'
  [ -z "$WZ_ERR" ] && return 0
  grep -q '^+TRACE ' "$WZ_ERR" || fail_note 'no command trace was captured, so the privilege check proved nothing'
  python3 "$HELPER" trace-privilege "$WZ_ERR" >/dev/null || fail_note 'privilege escalation appears in the wizard command trace'
}

# ------------------------------------------------------------ Homebrew stage

# Restrict every flag mutation to regular side files in the dedicated directory.
keychain_target_safe() {
  keychain_files_safe && keychain_only_ours
}

keychain_files_safe() {
  [ "$KC" = "$WORK/keychains/$KC_NAME" ] && [ ! -L "$WORK" ] &&
    [ ! -L "$WORK/keychains" ] && [ ! -L "$KC" ]
}

keychain_flags() {
  local flag=$1 file
  keychain_files_safe || return 1
  for file in "$WORK/keychains"/* "$WORK/keychains"/.[!.]* "$WORK/keychains"/..?*; do
    [ ! -L "$file" ] || return 1
    [ -e "$file" ] || continue
    [ -f "$file" ] && [ ! -L "$file" ] || return 1
    chflags "$flag" "$file" || return 1
  done
}

keychain_clear_flags() {
  [ "${KC_FLAGS_USED:-0}" = 1 ] || return 0
  keychain_flags nouchg
}

keychain_remove_auxiliary() {
  [ "${KC_FLAGS_USED:-0}" = 1 ] || return 0
  local file
  keychain_files_safe || return 1
  for file in "$WORK/keychains"/* "$WORK/keychains"/.[!.]* "$WORK/keychains"/..?*; do
    [ ! -L "$file" ] || return 1
    [ -e "$file" ] || continue
    [ -f "$file" ] && [ ! -L "$file" ] || return 1
    rm -f "$file" || return 1
    path_missing "$file" || return 1
  done
}

stage_keychain_os_denial() {
  seed_files 0 && keychain_add_items || return 1
  local root
  for root in $(seeded_roots); do check 'denial fixture missing' test -d "$root"; done
  BEFORE_PROTECTED=$(protected_manifest) || { fail_note 'cannot snapshot protected files before keychain denial'; return 0; }
  keychain_target_safe || { fail_note 'denial target is not the isolated temporary keychain'; return 0; }
  KC_FLAGS_USED=1
  keychain_flags uchg || { fail_note 'cannot set immutable temporary-keychain flags'; return 0; }
  local before
  before=$(seeded_manifest) || { fail_note 'cannot snapshot seeded files before keychain denial'; return 0; }
  wiz_pipe keychain-denial --yes
  check 'immutable keychain deletion succeeded' test "$WZ_RC" != 0
  expect_out 'Keychain deletion was denied' "$WZ_ERR"
  check 'denial removed the item' test "$(kc_status)" = 0
  check_manifest "$before" 'denial removed files' seeded_manifest
  keychain_target_safe && keychain_clear_flags || { fail_note 'cannot clear immutable temporary-keychain flags'; return 0; }
  wiz_pipe keychain-denial-retry --yes
  check 'keychain retry failed' test "$WZ_RC" = 0
  check 'keychain retry retained the item' test "$(kc_status)" = 44
  assert_removed keychain-denial-retry
  STAGE_DETAIL='OS-enforced immutable-file write denial on synthetic temporary keychain, preserved item then successful retry; NOT a human Keychain Deny/Allow prompt.'
}

brew_run() { # label timeout args...
  local label=$1 limit=$2; shift 2
  python3 "$HELPER" run "$OUT/logs/$label.out" "$limit" --no-tty -- "${WENV[@]}" \
    HOMEBREW_NO_ASK=1 HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_INSTALL_CLEANUP=1 "$@"
}

# 0 = listed, 1 = not listed, 2 = brew itself failed (never read as "not listed").
brew_listed() {
  brew_run brew-list 120 brew list --formula || return 2
  if grep -Fx -- "$1" "$OUT/logs/brew-list.out" >/dev/null; then return 0; fi
  return 1
}

# Install acq explicitly and microsandbox-acq as its dependency to test removal order.
brew_prepare() {
  local tool before_prefix after_prefix
  BREW=$(command -v brew || true)
  [ -n "$BREW" ] || { STAGE_NOTEX='Homebrew is not installed on this runner'; return 1; }
  BREW_DIR=$(dirname "$BREW")
  set_wenv "$BREW_DIR:$BASE_PATH"
  for tool in acq msb microsandbox sbx; do
    if PATH=$WZ_PATH command -v "$tool" >/dev/null 2>&1; then
      STAGE_NOTEX="$tool is already on the runner PATH; the stage needs a clean slate"; return 1
    fi
  done
  brew_run brew-before 120 brew list --formula || { STAGE_NOTEX='cannot inventory Homebrew'; return 1; }
  if grep -Ex 'acq|microsandbox|microsandbox-acq|microsandbox-acq@[0-9].*' "$OUT/logs/brew-before.out" >/dev/null; then
    STAGE_NOTEX='target Homebrew formula already installed; refusing to alter existing installation'; return 1
  fi
  brew_run brew-prefix-before 120 "$BREW" --prefix || { STAGE_NOTEX='cannot read Homebrew prefix'; return 1; }
  before_prefix=$(cat "$OUT/logs/brew-prefix-before.out")
  [ -n "$before_prefix" ] || { STAGE_NOTEX='Homebrew prefix is empty'; return 1; }
  BREW_CLEANUP=1
  for tool in acq microsandbox-acq; do brew_run "brew-trust-$tool" 120 brew trust --formula "GSA-TTS/tap/$tool" || true; done
  brew_run brew-tap 300 brew tap GSA-TTS/tap || { STAGE_NOTEX='brew tap GSA-TTS/tap failed (see brew-tap.out)'; return 1; }
  brew_run brew-install 900 brew install GSA-TTS/tap/acq ||
    { STAGE_NOTEX='brew install GSA-TTS/tap/acq failed (see brew-install.out)'; return 1; }
  brew_listed acq && brew_listed microsandbox-acq ||
    { STAGE_NOTEX='acq and its microsandbox-acq dependency are not both listed after brew install'; return 1; }
  # Expose brew and its subject launchers, never unrelated global npm commands.
  mkdir -p "$WORK/brew-tools" || return 1
  # Homebrew derives its prefix from the invocation path before resolving links.
  # Execute the original absolute path, even when it contains spaces or quotes.
  printf '#!/bin/bash\nexec %q "$@"\n' "$BREW" > "$WORK/brew-tools/brew" || return 1
  chmod 0755 "$WORK/brew-tools/brew" || return 1
  for tool in acq msb microsandbox; do
    [ ! -x "$BREW_DIR/$tool" ] || ln -s "$BREW_DIR/$tool" "$WORK/brew-tools/$tool" || return 1
  done
  set_wenv "$WORK/shims:$WORK/brew-tools:$BASE_PATH"
  brew_run brew-prefix-after 120 brew --prefix || { STAGE_NOTEX='cannot read isolated Homebrew prefix'; return 1; }
  after_prefix=$(cat "$OUT/logs/brew-prefix-after.out")
  [ "$before_prefix" = "$after_prefix" ] || { STAGE_NOTEX='Homebrew prefix changed in the wizard environment'; return 1; }
}

# A partial install must not leave target formulae behind on this disposable runner.
brew_cleanup() {
  [ "${BREW_CLEANUP:-0}" = 1 ] || return 0
  local formula rc=0
  for formula in acq microsandbox-acq; do
    brew_listed "$formula"
    case $? in
      0) brew_run "brew-cleanup-$formula" 300 HOMEBREW_NO_AUTOREMOVE=1 "$BREW" uninstall "$formula" || rc=1 ;;
      1) ;;
      *) rc=1 ;;
    esac
    brew_listed "$formula"; [ $? = 1 ] || rc=1
  done
  [ "$rc" = 0 ] || cleanup_fail 'Homebrew target formula cleanup failed'
  return "$rc"
}

brew_assert() {
  local uninstall_lines
  assert_removed homebrew
  expect_out 'Homebrew packages:' "$WZ_OUT"
  expect_out 'microsandbox-acq' "$WZ_OUT"
  expect_no_out 'No such keg' "$WZ_OUT"; expect_no_out 'No such keg' "$WZ_ERR"
  brew_listed acq; [ $? = 1 ] || fail_note 'acq formula still installed (or brew list failed)'
  brew_listed microsandbox-acq; [ $? = 1 ] || fail_note 'microsandbox-acq formula still installed (or brew list failed)'
  uninstall_lines=$(grep -E 'brew uninstall (acq|microsandbox-acq)$' "$WZ_ERR" | sed 's/.*brew uninstall //' | tr '\n' ' ')
  [ "$uninstall_lines" = 'acq microsandbox-acq ' ] ||
    fail_note "wizard did not uninstall acq then microsandbox-acq explicitly (traced: ${uninstall_lines:-none})"
  check_manifest "$BEFORE_PROTECTED" 'original project or unrelated files changed' protected_manifest
  [ "$(kc_status)" = 44 ] || fail_note 'keychain item still present'
  local formula
  while IFS= read -r formula; do
    [ -z "$formula" ] || brew_listed "$formula" || fail_note "preexisting Homebrew formula changed: $formula"
  done < "$OUT/logs/brew-before.out"
}

brew_stage() {
  if ! brew_prepare; then
    [ -n "$STAGE_NOTEX" ] || fail_note 'Homebrew preparation failed without an unavailability reason'
    return 0
  fi
  seed_files 0 && keychain_add_items || { fail_note 'cannot seed state for the Homebrew stage'; return 0; }
  BEFORE_PROTECTED=$(protected_manifest) || { fail_note 'cannot snapshot protected files before Homebrew removal'; return 0; }
  wiz_pipe homebrew --yes
  [ "$WZ_RC" = 0 ] || fail_note "removal with Homebrew packages exited $WZ_RC"
  expect_out 'ACQ and Microsandbox have been removed.' "$WZ_OUT"
  brew_assert
}
