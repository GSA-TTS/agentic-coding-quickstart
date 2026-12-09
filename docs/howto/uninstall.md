---
title: "Remove ACQ and Microsandbox"
description: "Guided local removal, standalone Mac recovery, and verification."
status: canonical
tier: 2
last_updated: 2026-12-09
related_files: ["../../acq", "../../acq.backends/uninstall.sh", "../adr/0042-guided-acq-msb-uninstall.md"]
---

# Remove ACQ and Microsandbox

Use this guide to leave ACQ behind or start again with a clean installation.
The guided uninstaller removes **ACQ and all local Microsandbox (MSB) data**.
It does not remove SBX.

**Before continuing:** quit coding-agent sessions and recover any work you need
from sandboxes or temporary project clones. Removal permanently deletes that
work. Your original project folders and unrelated tools are preserved.

## If ACQ still works

Open Terminal and preview removal:

```sh
acq uninstall --dry-run
```

Then start the wizard:

```sh
acq uninstall
```

It lists the locations and packages found and asks you to confirm. Pressing
Return without answering cancels. Do not run it with `sudo`.

Before listing sandboxes, the wizard checks MSB's shared catalog-version policy.
Blocked migration releases, prereleases, and unknown builds stop even a preview
before opening the catalog. Restore a supported final MSB version before retrying.
Standalone `--help` exits immediately; other interactive results stay visible
until you press Return.

For an unattended removal, `acq uninstall --yes` skips the confirmation, not
safety checks. Only use it after reviewing the preview.

## If ACQ is broken or already removed (Mac)

1. Download **uninstall.command** from the
   [ACQ release assets](https://github.com/GSA-TTS/agentic-coding-quickstart/releases/latest).
   This asset is available starting with the release that introduces the wizard.
2. Save it in your Downloads folder. It contains the cleanup code itself; it
   does not reinstall ACQ or download code when opened.
3. Open the file. If macOS allows it to launch, Terminal opens with the wizard.
   Downloaded scripts may lack executable permission; double-click opening is
   not guaranteed. Do not disable Gatekeeper or remove quarantine protection.
4. If the file will not open, use Terminal instead. Paste this preview command:

   ```sh
   /bin/bash -p "$HOME/Downloads/uninstall.command" --dry-run
   ```

   Review the preview, then run:

   ```sh
   /bin/bash -p "$HOME/Downloads/uninstall.command"
   ```

5. Read the warning about sandbox-only work, then type `y` and press Return to
   confirm. macOS may request Keychain access to remove saved ACQ credentials.
6. Leave Terminal open until the result appears. The standalone wizard waits
    for Return before exiting so its results stay visible. `--help` exits
    immediately, including when launched from a terminal.

The download is a shell script, not a signed/notarized Mac application. You may
inspect it before running. Release `SHA256SUMS` includes its checksum.

## What is removed

On the Python implementation, `acq-python uninstall` uses the same wizard.
`acq uninstall` reaches recovery before selecting Bash/Python, so a broken
private runtime does not prevent launching the recovery flow. For Python JSON
state, an existing system Python parser must validate schema versions;
if none works, the wizard stops before deleting files. It never installs a
parser or migrates state during removal.

`config.yaml` is a flat line-based format, not general YAML. Its schema marker
is checked in shell, without Python: schema-less legacy files and supported
duplicate markers pass; every malformed or unsupported top-level marker stops
removal. Recovery limits this file to 1 MiB (the ordinary reader has no size cap).
Only the final `config.yaml` component may be a dotfiles-managed symlink: recovery
resolves one level, requires a readable, user-owned regular target below HOME
with no symlink ancestors, outside all cleanup roots, and applies the same marker check. Cleanup unlinks
the standard-path link, never modifies or removes its external target. Dangling
links, link chains and other symlinked locations still require manual review.

State preflight recognizes binding schemas 1 and 2 separately from schema-1
sandbox/kit records. Generation checkpoints are checked for duplicate fields,
supported generations and valid Bash-import history. Credential-revision records
are checked against their own legacy/current formats before whole-state cleanup.

Before listing any sandbox, the wizard checks MSB's version using the shared
policy in `acq.backends/msb-version-policy.sh` (ADR-0032). Unsupported, unknown,
prerelease, and build-suffixed versions stop before opening the catalog, even for
`--dry-run`. Run `acq uninstall` without global backend or image options.

- Installed ACQ packages found through Homebrew and the current npm global prefix.
- ACQ's managed clone and launcher under `~/.local/share/acq` and `~/.local/bin`.
- Python release-owned files from `.acq-v1-install`, the app-private runtime,
  and the `acq-python` launcher. Unowned files in that directory are preserved,
  including across repeated removal. Custom Python installation roots stop for
  manual ownership review. System Python is kept.
- The active Python preview at `~/.local/share/acq-python-preview`, when its
  receipt matches the default root and public command. Recovery removes only
  files whose hashes (or runtime-alias targets) match `.acq-python-preview-files`.
  Modified and unlisted files are preserved even inside runtime/source directories.
  The receipt and exhausted inventory remain for safe retries; recreated names
  already relinquished by interrupted removal are never reclaimed.
  The receipt and inventory are user-writable ownership bookkeeping, not
  authenticated evidence: they protect against stale inventory, modified files
  and unlisted files, not a same-user attacker who can edit the inventory (and
  can already delete the same files directly). Recovery checks moved payloads
  before deleting them; changed payloads are restored when possible and removal
  stops for review/retry. Same-user mutation of pending paths remains out of scope.
- ACQ settings, state, and caches under `~/.config/acq`, `~/.local/state/acq`,
  and `~/.cache/acq`, including its offline validator runtime.

- All MSB sandboxes, volumes, images, credentials, and files under
  `~/.microsandbox`, plus recognized MSB Homebrew packages and command links.
- Saved ACQ credentials in macOS Keychain, including entries whose on-disk
  index was already removed. No credential values are displayed.
- Temporary `sandbox-NAME` Git remotes whose fetch URLs and any push URLs all
  exactly match ACQ's recorded clone location. Changed or ambiguous remotes block
  cleanup for manual review; symbolic tracking refs never delete local branches.

On Linux, indexed credentials require Secret Service cleanup even if an older
file fallback remains. Metadata-only file fallback records also require Secret
Service tool availability. A no-match deletion succeeds only after a successful
empty search; errors or surviving items preserve credential records for retry. Preview only
validates these records and tool availability; it does not delete credentials.

Custom locations are detected but **not recursively deleted**. A custom path
could be an original project rather than disposable state, so the wizard stops
before removal and names the setting requiring manual review.

## If removal is incomplete

The wizard reports failure instead of claiming that everything is gone. It
preserves remaining cleanup records where possible. Rerunning skips components
already removed; removal is not transactional and does not restore deleted work.

- **MSB cannot list sandboxes:** restore a compatible MSB version so its catalog
  can be opened. The wizard will not delete sandbox data when it cannot establish
  which VMs need stopping.
- **A sandbox will not stop:** stop it manually, then retry. The wizard waits
  up to 30 seconds and never silently escalates to force-killing a VM.
- **A recorded forwarding process remains:** close sessions or restart the Mac,
  then retry. Legacy records lack process-start identity, so the wizard never
  kills a process based only on a stored PID.
- **Keychain access denied:** unlock your login keychain and allow the requested
  access, then retry.
- **Another installation remains:** the result names the command still found.
  Multiple Homebrew prefixes, npm installations, manually copied launchers, or
  custom install directories require reviewing that additional copy.

## What is intentionally kept

For manifest-owned Python installations, the exhausted ownership manifest and
completion marker remain in the installation directory. These contain no
credentials or runtime. Keeping this small receipt prevents an interrupted or
repeated removal from treating user-created files as an old disposable install.
Missing ownership evidence or unknown pending transaction files require manual
review before any cleanup begins.

Original projects, Homebrew, npm, Git, shared PATH entries, manually cloned
checkouts, shell history, backups, and package-manager download caches are kept.
Deleting a stored credential does not revoke the token at its issuer. This is
local component removal, not forensic secure erasure.

Installer-marked MSB shell blocks are removed. ACQ's exact installer-added PATH
line is removed only when its bin directory has no remaining tools; user-added
PATH lines are kept. If SBX is still installed, this MSB-only wizard stops and
names its executable. Check `sbx ls` before removing SBX; do not remove shared
ACQ state while SBX sandboxes still need it. This wizard does not remove SBX's
native storage or daemon.

After SBX is uninstalled, historical ACQ records may remain in
`~/.local/state/acq/provenance/sbx` or `~/.local/state/acq/sbx`. These records are
not sandbox disks. The preview identifies them without blocking, but removal
requires a separate confirmation that no SBX sandboxes remain. If you already
verified an empty SBX inventory before uninstalling it, answer that confirmation
in the wizard. For unattended use, `--confirm-no-sbx-sandboxes` explicitly asserts
the same verification; `--yes` alone does not. Do not make this assertion if the
sandbox inventory is unknown. Restore SBX to check it first.

After success, open a new Terminal window before reinstalling or checking
commands. A missing `acq` command alone is not proof that all state was removed;
the wizard also checks the locations and packages it inventoried.

## Maintainer verification on a disposable Mac account

Build the exact standalone artifact from the checkout:

```sh
/bin/bash -p scripts/build-uninstaller "$HOME/Downloads/uninstall.command"
/bin/bash -p "$HOME/Downloads/uninstall.command" --dry-run
```

Verify cancellation before testing destructive removal. Use disposable
sandboxes and credentials, never valuable project work. Exercise:

1. Homebrew and standalone installs; npm if available.
2. No sandboxes, stopped sandboxes, and a running sandbox.
3. Keychain denial followed by a successful retry; orphaned ACQ Keychain entries.
4. A temporary clone's matching remote and a deliberately changed remote.
5. A forwarding helper still running, then retry after restarting the account.
6. Partial installs, symlinked state roots, and a custom install location.
7. Removal, repeated removal, and preservation of original project contents.
8. Actual browser-downloaded artifact opening, permissions, and security prompts
   once a release containing the artifact is available.

Record actual output. Offline tests cannot prove macOS Keychain, Homebrew, VM
shutdown, or downloaded-file opening behavior. See
[ADR-0042](../adr/0042-guided-acq-msb-uninstall.md) for the safety boundary.
