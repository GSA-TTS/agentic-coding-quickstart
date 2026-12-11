---
title: "Run the macOS uninstall acceptance workflow"
description: "Dispatch the hosted macOS acceptance run for the guided uninstaller and read its summary"
status: canonical
tier: 2
last_updated: "2026-12-11"
audience: "developers"
keywords: ["macos", "uninstall", "acceptance", "github actions", "keychain"]
related_files: ["../../.github/workflows/macos-uninstall-acceptance.yml", "../../scripts/test-uninstall-macos", "../adr/0048-macos-uninstall-acceptance-workflow.md"]
load_priority: "on-demand"
review_cycle: "quarterly"
---

# Run the macOS uninstall acceptance workflow

This workflow tests the guided uninstaller on a GitHub-hosted Apple Silicon macOS runner using
synthetic files and a temporary keychain. It does not touch anything of yours and
does not replace the manual checks on a disposable Mac account. See
[ADR-0048](../adr/0048-macos-uninstall-acceptance-workflow.md) for scope and limits.

## Run it

Pick the commit to test. The workflow file must be on the default branch, and the
tested commit must contain `scripts/build-uninstaller`.

```sh
gh workflow run macos-uninstall-acceptance.yml -f ref=<commit-sha>
```

Homebrew is enabled by default: the real `GSA-TTS/tap/acq` formula and its
`microsandbox-acq` dependency are installed on the disposable runner, then removed
with the wizard. Add `-f homebrew=false` to skip it explicitly. Direct harness
invocation has the same default and accepts `--no-homebrew`; its hosted-CI gate
still prevents local/offline runs from installing anything. Requested Homebrew
that cannot run is NOT-EXERCISED and fails the required-stage verdict.

Find the run with `gh run list --workflow macos-uninstall-acceptance.yml`, then open
it with `gh run view <run-id> --web`. Use a full commit SHA when you need the run to
fail if the checkout is any other commit.

## Read the result

The required `python-preview` stage runs after the original destructive/repeat
checks and before reseeding. It installs through the **subject's real
`install.sh --channel python --ref 5.0.0-rc.1 --source <local-assets> --yes
--no-prereq-check`**, into the same isolated HOME. Assets are a checksum-valid
offline fixture with synthetic launcher, source, wheel and private-runtime
contents, plus a relative runtime alias and clearly synthetic provenance.
POSIX archive names come from the subject's `installer/assets.json`. This is
not a complete published release asset set or a real runtime build: building
those requires pinned runtime and wheel downloads, which this stage avoids.

The real installer creates the ownership manifest, receipt, preview launcher,
private runtime tree and command symlink. The stage also requires installer-owned
`provenance.json` to exist in `~/.local/share/acq-python-preview` after installation.
The stage adds an unowned file, modifies
an owned source file, and adds an unrelated sibling. It checks dry-run leaves the
installation unchanged. The first removal must report the modified-file refusal,
restore that file and keep pending/inventory retry evidence; a retry then deletes unchanged owned files,
runtime payload/alias, `provenance.json` and command (no dangling `acq-python`), while preserving the changed and
unowned files, sibling, protected projects and retry receipt/inventory. No pending
payloads or ownership claims may remain. Empty runtime directories may remain:
ownership is per-file, not recursive directory ownership. A second removal must succeed unchanged.
Snapshots are checked before any later reseeding. Subjects lacking preview
uninstall support report a named NOT-EXERCISED reason and fail the required-stage
verdict, rather than silently skipping or claiming a pass.

A native PASS proves this real installer-to-uninstaller filesystem path on
macOS arm64 with synthetic payloads. It does **not** prove shipped Python/runtime
or wheel execution, publication/signing, a Python-default channel flip, or
Gatekeeper/browser download behavior. Offline controls only rehearse assertions;
the native evidence requires an actual hosted `macos-15` dispatch.

The `macos-15` (Apple Silicon) runner has its own job summary. It starts with
the tested commit, the runner image, the macOS and bash versions, and the SHA-256 of
the built `uninstall.command`. A table follows, with one row per stage:

| Result | Meaning |
| --- | --- |
| PASS | The stage ran and every assertion held. |
| FAIL | A stage ran and an assertion failed; the detail names it. |
| BLOCKED | Not run because an earlier stage failed. |
| ABORTED | The script exited during the stage. |
| NOT-EXERCISED | Deliberately not run, for example Homebrew when the input is false or the formulae cannot be installed. Never a pass. |

The overall verdict is PASS only when every required stage passed. The summary ends
with the list of behaviors this workflow cannot check. The artifact
`macos-uninstall-acceptance-<runner>` holds `results.json`, the built uninstaller and
each wizard run's output (`logs/*.out`, plus `logs/*.err` command traces), kept for 14 days.

Required additional stages check real Git original/linked-worktree remote cleanup
(including changed URLs and dotted-name lookalikes), isolated npm package removal,
SBX-installed refusal against an obvious shim, and immutable-file Keychain write
denial/retry. npm uses a packed subject tarball with `--ignore-scripts`, not the
published package's postinstall. The temporary-keychain denial is OS-enforced,
not a human Deny/Allow prompt; the shim is not a real SBX installation. These do
not qualify real sandboxes, reboot persistence or browser/Gatekeeper opening.

The last row, `cleanup`, covers putting the keychain search list and default keychain back,
deleting the temporary keychain and removing the working directory. Each is verified rather
than assumed. If any step fails or cannot be verified the row is FAIL and names the step, the
verdict is FAIL and the job fails, even when every other stage passed.

If a run is cancelled while a wizard is running, the helper that runs it stops the
wizard's whole process group before it exits (status 128 plus the signal number) and
notes `interrupted by SIG...` in that run's `logs/*.out` and on stderr. An interrupted run
is never recorded as a pass.

## Reproduce a failure

The harness refuses to run unless it is on a GitHub-hosted macOS runner, so it cannot
be run on your own Mac. Read the stage's log in the artifact, then follow the
"Maintainer verification" section of `docs/howto/uninstall.md` (added by the guided uninstaller change) on a
disposable account.
