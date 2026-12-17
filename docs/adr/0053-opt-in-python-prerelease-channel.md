---
title: "Use an isolated Python prerelease channel while Bash remains the default"
description: "Approved Python preview decisions, with Bash remaining the default and publication separately authorized"
status: approved
tier: 2
date: 2026-11-25
last_updated: "2026-12-14"
decision_makers: ["Peter (repository admin)", "Bret Mogilefsky", "William Zujkowski"]
category: deployment
nist_controls: ["CM-3", "CM-5", "SA-11", "SI-7", "SR-3", "AC-6"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
supersedes: []
related_files: ["docs/adr/0060-installation-runtime-ownership-and-update-channels.md", "docs/adr/0065-acq-coexistence-mechanism.md", "docs/adr/0066-windows-defaults-to-the-python-implementation.md", "docs/howto/acq.md", "release-please-config.json", "installer/assets.json"]
---

# ADR-0053: Use an isolated Python prerelease channel while Bash remains the default

## Context

Python is intended to replace Bash, including on Apple Silicon Macs. We want
people to try it before making that change for everyone. M1 is the opt-in
preview; M2 is the separately approved change of default. This ADR records the
approved goals and release choices. It does not authorize publication or assert
that publishing access, authority or qualification evidence is already in place.

## Agreed Decisions

- **M1 keeps Bash as the default.** Merge the reconciled rewrite into `main`
  without silently switching existing users or ordinary installations to Python.
- **Bash releases continue independently.** Its installers, Homebrew formula,
  npm route and stable tags must keep working during the preview.
- **M2 requires a separate decision.** Merging the rewrite or publishing a
  preview does not approve making Python the default.
- **Uninstall is an M2 gate.** Before the default changes, demonstrate that users
  can install, migrate and remove Python without losing their projects,
  credentials or existing configuration. Preview users must also be able to
  return to Bash; the implementation and acceptance work is tracked separately.
- **Python's macOS support is Apple Silicon only.** Intel macOS is out of scope
  for the replacement, not a reason to disrupt existing Bash releases.

**Decision record — 2026-11-25**

Bret approved all four recommendations:

### Authorized installer-core implementation

The scoped M1 installer work retains the stable Bash installer bodies inline in
the dual installers. Downloaded or piped installers must remain self-contained;
a second fetched helper would introduce another identity and trust contract.
Maintainer authorization grants a file-size exception only for `install.sh` and
`install.ps1`. This implementation choice does not authorize publication or M2.

The preview initially requires an explicit `X.Y.Z-rc.N` version pin and uses
`acq-python-preview` rather than Bash's shared data root. POSIX publishes only
`acq-python`; Windows exposes only preview-named commands in a dedicated `bin`
directory. Preview installation and backout do not edit PATH or shell profiles.
Separate receipts record channel, version, source, archive and checksum identity.
The preview root is user-writable, so local receipt/manifest data is not treated
as authority to delete or overwrite tree entries. Reinstall accepts an existing
archive file only when it exactly matches the incoming pinned asset; otherwise it
fails closed. Backout removes only the proven `acq-python` public command and
preserves the preview tree, modified and unknown content, and shared
configuration. Native acceptance remains a separate qualification requirement.

POSIX reinstall preserves unknown entries but excludes the reserved
`.acq-python-preview-files` and `.acq-python-preview-receipt` basenames from
the prior tree. Generated replacements are linked from fresh private staged
files with non-replacing `ln` publication, rather than copied over preserved
entries. This avoids opening preserved symlink or hardlink targets; a reserved
basename inserted before publication fails closed, including a directory.
Receipt-symlink refusal and existing archive/runtime validation remain unchanged.
The alternative of unlinking then copying leaves a replacement race. Private
staging protects against other users, not malicious processes running as the
installing user: this does not promise immutable directory ancestry or a snapshot
of concurrent same-user edits. Offline regression and guard-mutation evidence
live in `py-acq/tests/test_preview_metadata.py`; native POSIX qualification is
still separate.

POSIX archive-file enumeration is checked before validation; collision checks
run in the installer shell, not a pipeline subshell. This preserves the same
rejection rules while ensuring that Bash 3.2 invoked as `sh` aborts before
publication when an existing file differs from the incoming asset. The checked
file list is reused for inventory generation. Regression and pipeline-mutation
evidence live in `py-acq/tests/test_preview_collision.py`.

Windows updates never recursively copy the mutable prior preview tree. The
trusted staged archive is published using a sibling-directory Win32
`MoveFileExW` rename with flags zero: no replacement and no cross-volume copy.
An occupied destination fails rather than nesting the source underneath it.
The prior root is retained as a backup; failed publication attempts the same
no-clobber rename for rollback. A concurrently created public root is preserved
and leaves the backup for manual recovery. Backups are not automatically adopted
from mutable receipts, and another update requires inspection and moving the
retained backup aside. These transitions do not promise a snapshot of concurrent
same-user edits; they prevent recursive preservation or deletion of that content.

1. **Release line:** use `v5.0.0-rc.N` for Python previews, published manually
   from an accepted `main` SHA. Bash's stable 4.x line and release-please
   automation remain independent; the pending Bash release stays a Bash release.
2. **Installation:** use a Bash-default dual-channel installer, with Python in
   a separate installation root and exposed as `acq-python`. Activate Homebrew's
   `acq-python` formula and npm's `python-preview` dist-tag (never `latest`) only
   after publishing authority and package contents are verified. Installing
   another version of the same npm package replaces the global install; users
   must be told explicitly that rollback means reinstalling their recorded
   Bash version.
3. **Release gates:** merge opt-in-safe code first, then require real-host
   evidence bound to the accepted `main` SHA before Python publication. Gates
   are channel-scoped: red Python qualification blocks the preview, not Bash
   releases. The repository admin owns check policy, signing, releases and
   evidence-ledger custody. A prerelease label is neither a qualification pass
   nor permission to disable a failing check.
4. **Integration and M2:** the integration owner merges `main` into the rewrite
   within one business day of behavior-affecting `main` merges, using signed
   merges, not rebases or cherry-picks, and a reconciliation checklist. M2
   requires credential-refresh, uninstall and native backout evidence, current
   qualification and explicit approval before Python becomes the default.

These are approved human decisions, not completed implementation or release
authorization. Packaging, access verification and evidence collection remain
prerequisites; publication requires separate explicit authorization.

## Alternatives and Tradeoffs

Making Python the default immediately is simpler, but contradicts the agreed
preview period. Reusing Bash's next minor version for the preview risks mixing
the two release lines. A 5.0.0 preview makes the eventual replacement clear,
but release automation must not mistake its tags for stable Bash releases.

Publishing from the rewrite branch would avoid waiting for the main merge,
but could ship something different from the integrated code. A second
release-please setup could automate previews, but adds competing release PRs
and version updates. ADR-0075's manual publisher was retired without use.
ADR-0081 now proposes the single release pipeline with explicit version and byte checks.

Separate commands and installation locations make returning to Bash easier,
but add packaging work. They also do not make migration reversible: Python-only
configuration changes are not automatically copied back into Bash. Users need
that limitation explained before they change configuration in the preview.

## Links / Tracking

- [Runtime ownership](0060-installation-runtime-ownership-and-update-channels.md), [coexistence](0065-acq-coexistence-mechanism.md) and [qualification](0062-live-cross-platform-qualification-matrix-and-transcript.md) describe the underlying contracts.
- Implementation and acceptance: GSA-TTS/agentic-coding-quickstart#709 and its children GSA-TTS/agentic-coding-quickstart#738, GSA-TTS/agentic-coding-quickstart#739, GSA-TTS/agentic-coding-quickstart#740, GSA-TTS/agentic-coding-quickstart#741, GSA-TTS/agentic-coding-quickstart#742, GSA-TTS/agentic-coding-quickstart#743.
- Pending Bash release: GSA-TTS/agentic-coding-quickstart#684. Uninstall work: GSA-TTS/agentic-coding-quickstart#711.

AI-assisted drafting by OpenCode.
