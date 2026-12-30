---
title: "Use an isolated Python prerelease channel while Bash remains the default"
description: "Approved Python preview decisions, with Bash remaining the default and publication separately authorized"
status: approved
tier: 2
date: 2026-11-25
last_updated: "2026-12-29"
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

## Amendment (2026-12-29): Explicit verified preview version switching

**Approved scope:** separately verified version directories and activation of
only an owned preview command, after real launcher validation. This amends the
flat-tree update behavior above; it does not relax same-version collision checks.
Native acceptance remains a separate gate; see the
[upgrade and rollback guide](../howto/python-preview-upgrades.md).

Explicit differing-version transitions use
`<preview-root>.versions/<exact-version>`. Fresh flat installations and
same-version flat reinstalls retain their existing safeguards. Once the versioned
layout exists, subsequent version selections use it. An existing flat
preview root stays in place, as do earlier version directories and modified or
unknown files. Reinvoking the installer with its existing explicit version,
source and checksum options selects the requested release, including an older
release for rollback. There is no catalog, automatic updater or garbage
collection. A local receipt records identity but cannot authorize overwriting,
deleting or executing retained content: activation requires fresh verification
against the selected pinned assets. An occupied same-version destination with
nonidentical archive files is refused, not repaired or silently bypassed.

Before activation, validate the candidate through its real preview launcher and
bundled runtime, checking version and source identity against verified release
metadata. A caller-supplied substitute runtime or direct Python invocation is
not that check. Validation discards caller runtime overrides; the installer may
pin the real launcher to the checked bundled executable using `ACQ_RUNTIME`
solely to prevent fallback to a host interpreter. A retained interpreter without
execute permission is refused, not repaired or accepted through PATH fallback.
Publish the verified directory without replacing another tree, then switch only
the proven owned command. Until the activation commit point, the old command
must remain usable; a failed or interrupted preparation may leave a retained
candidate directory but must not unlink the old command.

On POSIX, the activation point is an atomic replacement of the exact-owned
public symlink. On Windows, two independent shim replacements are not a
transaction. First convert only the exact legacy CMD shim into a stable delegate
to the existing PS1 shim, preserving its old route. Then atomically replace the
owned PS1 shim as the single activation point. Subsequent switches leave the CMD
delegate unchanged. Standalone native invocation preserves arguments, including
empty strings and quoted/backslash arguments, and exit codes under Windows
PowerShell 5.1. In-process invocation delegates to the release launcher itself,
preserving its PowerShell pipeline and interactive-console behavior without a
custom stdout buffer. It retains that launcher's existing PS5.1 native-argument
limitations; it does not promise the stronger standalone argv contract. Modified
or foreign shims must not be adopted. Interrupted conversion must still launch
the prior version.

Rollback uses the same explicit verification and activation path, never an
unverified backup receipt. Preview removal still removes only proven public
commands and preserves every version tree. Executable rollback does **not**
reverse shared-state or configuration migration. Bash defaults, PATH, shell
profiles, backend infrastructure and release publication authority are unchanged.

This layout is preferable to weakening flat-root collision checks, moving or
recursively copying user trees, or introducing a selector database. The cost is
retained disk usage and explicit operator reconciliation of occupied or modified
destinations. Offline regression evidence belongs in
`py-acq/tests/test_preview_upgrade.py` and
`py-acq/tests/test_preview_windows.py`; these fixtures do not replace native
real-package acceptance required by ADR-0081.

## Proposed local amendment (2026-12-30): Windows validation lifetime

This amendment is a local implementation proposal, not publication approval or
native qualification evidence. Candidate validation under Windows PowerShell
5.1 and PowerShell 7 uses a lazily compiled, embedded Win32 helper so downloaded
installers remain self-contained. Each real PS1/CMD probe owns an unnamed,
noninheritable kill-on-close job. An explicit handle list passes only NUL stdin
and the two output pipes; a job-list process attribute attaches the suspended
child atomically at creation, before its primary thread is resumed. Unsupported
job-list creation or incompatible enclosing jobs fail closed, without breakaway
or an uncontained fallback. The supported baseline is Windows 11 / Server 2022.

Success requires a zero direct exit, EOF on both pipes, an empty job, and one
JSON report matching verified provenance. A monotonic 30-second execution
budget includes descendant exit and EOF. Fair, available-byte pipe polling caps
each stream at 64 KiB. Failure terminates the job and confirms direct-process
exit and job emptiness within one additional five-second cleanup budget;
unconfirmed cleanup is reported distinctly. All handles and attribute storage
are released, retaining kill-on-close through final disposal. Environment
changes are restored even when setup fails. Activation remains after validation.

Parent-only termination, unbounded asynchronous reads, post-start assignment and
the host-execution helper's breakaway/fallback semantics do not meet this
validation contract. The cost of the embedded helper is additional interop code
and fail-closed refusal on unsupported hosts. It bounds the owned process tree,
not hostile same-user activity or arbitrary external services. Native regression
coverage belongs in `py-acq/tests/test_preview_windows.py`, with generated-script
parity in `py-acq/tests/test_python_release.py`; both PowerShell editions and
real-package acceptance still require isolated native validation.

Native fixtures additionally exercise CMD-only process-tree failures after PS1
success, exact stream-size boundaries, and repeated resource disposal. Test-only
copies of the embedded helper pass invalid arguments to real Win32 setup and
termination calls to cover partial allocation and unconfirmed cleanup, while
retaining the real execution and cleanup deadlines. These transformations never
enter the shipped installer and do not simulate an actual unsupported host or
qualify native behavior without running the fixtures. An independent outer job
contains each fixture even when the inner cleanup path is deliberately impaired.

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
