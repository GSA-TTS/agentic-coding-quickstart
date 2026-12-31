---
title: "Upgrade and roll back a pinned Python preview"
description: "Explicit verified version switching without replacing prior preview trees"
status: canonical
tier: 2
last_updated: "2026-12-31"
---

# Upgrade and roll back a pinned Python preview

Use an installer containing the version-switch support described in
[ADR-0053](../adr/0053-opt-in-python-prerelease-channel.md). Older preview
installers intentionally reject differing files in the flat installation tree;
removing their public command does not remove that collision.

Record your current `acq-python version --json` output, installation root and
verified release assets before switching. Keep the prior assets, checksum pin
and a compatible installer for rollback. Do not delete or move your installation
to make an upgrade succeed.

## Select a release explicitly

Download and inspect the installer separately. Select an exact `X.Y.Z-rc.N`
version and its verified asset directory; use that release's independently
recorded SHA-256 of `SHA256SUMS`. These examples use variables, not current
release recommendations.

POSIX:

```sh
sh ./install.sh --channel python --ref "$VERSION" \
  --source "$ASSETS" --sha256 "$SUMS_SHA256" --no-prereq-check
acq-python version --json
```

Windows PowerShell:

```powershell
.\install.ps1 -Channel python -Version $Version -Source $Assets `
  -Sha256 $SumsSha256 -NoPrereqCheck
& "$InstallRoot\bin\acq-python.ps1" version --json
```

For custom installations, pass the same `--install-dir` and `--bin-dir` on
POSIX, or `-InstallDir` on Windows, every time. `InstallRoot` above means that
configured preview root. PATH and shell profiles are not changed; use the
absolute command printed by the installer if it is not on PATH. Add `--dry-run`
or `-DryRun` to inspect the plan without writes.

Fresh flat installs and same-version flat reinstalls retain their existing
behavior. A differing-version request stages the selected package separately at
`<preview-root>.versions/<version>`. The installer verifies archive and provenance
checksums and retained file bytes, then switches only an owned preview command.
It never executes the candidate runtime or launcher. **Success means verified
bytes and command selection, not launchability or runtime identity.** The
`version --json` commands above are explicit user checks, not installer steps;
native runtime acceptance remains a separate release gate. The flat root, user
modifications and prior versions remain in place. Subsequent selections use
version directories.

The Windows public commands remain in the original preview `bin` directory.
An exact-owned CMD shim first becomes a delegate to the still-old PS1 shim;
replacing PS1 is the single activation point. Two independent file replacements
are not presented as an atomic pair.
Both platforms check the resulting selector before reporting success. POSIX
refuses a public link whose target is a directory and never moves a replacement
inside that directory. Foreign commands and retained directory contents stay intact.

## Roll back or remove the public command

To roll back, repeat the same installation command with your recorded prior
version, its verified assets and its checksum pin. The installer rechecks
retained files against those assets; a local receipt alone is not proof.
Confirm both version and source revision through the public command afterward.

**Executable rollback does not reverse shared-state or configuration migration.**
Restoring incompatible state requires its own compatible backup and documented
recovery procedure. This installer does not migrate or restore state for you.

To stop exposing the preview, use `--channel python --remove-preview` on POSIX
or `-Channel python -RemovePreview` on Windows, with the same custom paths if
applicable. Removal preserves all version trees and user files. Explicit pinned
installation can reactivate a verified version later. Bash commands are unchanged.

## Failed or interrupted switches

- Before activation, the previous command stays usable. A fully published but
  inactive candidate directory may remain after failure; retry with the same
  pin and verified assets to recheck it.
- A nonidentical file in an occupied version destination is refused. The
  installer does not repair, overwrite or delete it. Preserve the contents and
  inspect the discrepancy before taking a separate manual recovery action.
- Unknown files in retained executable search trees also prevent reactivation;
  unknown files elsewhere remain untouched. Retention is not verification.
- Foreign or modified public commands are not adopted. Inspect them instead of
  forcibly replacing them.
- A historical `.acq-python-preview-previous` recovery backup still requires
  manual inspection; this path does not silently adopt or remove it.

There is no automatic update or garbage collection. These user-writable trees
are not protected against concurrent hostile edits by processes running as the
installing user. Native package acceptance remains required before publication;
offline fixture results alone do not qualify a release.
