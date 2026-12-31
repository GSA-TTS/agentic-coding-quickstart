---
title: "Python preview cross-version rehearsal"
description: "Rehearse pinned RC3 to candidate activation and executable back-out through public launchers"
status: canonical
tier: 2
last_updated: "2026-12-31"
audience: "developers"
keywords: ["python", "release", "upgrade", "acceptance", "back-out"]
related_files: ["scripts/release_upgrade_acceptance.py", "py-acq/tests/test_release_upgrade_acceptance.py", "docs/adr/0081-github-release-pipeline.md"]
load_priority: "on-demand"
review_cycle: "quarterly"
---

# Python preview cross-version rehearsal

`scripts/release_upgrade_acceptance.py` retains an offline, reproducible
**RC3 → later candidate → RC3** installation exercise. A same-version reinstall,
non-RC3 starting version, or older candidate is rejected. The old package's
verified installer performs the initial install;
one separately reviewed, digest-pinned **candidate-source switch installer**
performs both the incoming switch and the executable back-out. The old RC3
installer must not perform the switch.

This is a local observation, **not publication authorization**, supplier/backend
qualification, or proof of shared-state compatibility. Executable back-out does
not reverse configuration changes, database/catalog migrations, credentials,
sandbox state, or work performed by the candidate. No backend is invoked here.
The runner does not fetch anything or install prerequisites. Use an independently
justified isolated workspace sandbox, not an ordinary host worktree.

## Required retained inputs

- Complete old RC3 and candidate package directories in the exact format checked
  by [`release_candidate.verify`](../../scripts/release_candidate.py). Both
  `release-candidate.json` SHA256 values must be independently recorded before
  this run; deriving a new expected hash from an untrusted directory during the
  run does not authenticate it. Run/attempt, source revision, version and every
  enumerated asset hash are retained in the report.
- A reviewed switch-capable `install.sh` or `install.ps1`, its independently
  recorded SHA256, and its full lowercase candidate source SHA. The source must
  equal the incoming package's source revision. The runner checks the bytes and
  identity syntax/equality, **not Git history or the claimed source-to-file
  relationship**; the operator must establish that binding independently.
  No installer is generated, patched or copied over a retained release asset.
- A new report filename outside both package directories; existing reports are
  never overwritten. Retain the report and reviewed input identities as review
  evidence. Reports omit absolute paths, raw subprocess output, environment
  variables and host inventory.

The switch installer automatically selects versioned activation from the explicit
`--ref`/`-Version` and local `--source`/`-Source` arguments in **both** directions.
There is no separate switch flag. Every invocation also passes `--sha256` or
`-Sha256`, using the selected manifest's verified `SHA256SUMS` asset digest.
It must support the retained
old package, not only its own embedded candidate archive hash. This runner does
not implement the switch itself. A version-bound installer without this capability
fails; that failure must not be recorded as successful back-out acceptance.

## Run on the native target

From a reviewed checkout with Python 3.12 or newer, inside the approved sandbox:

```sh
python -m scripts.release_upgrade_acceptance \
  --old-dist /evidence/rc3 \
  --old-manifest-sha256 "$RECORDED_RC3_MANIFEST_SHA256" \
  --candidate-dist /evidence/candidate \
  --candidate-manifest-sha256 "$RECORDED_CANDIDATE_MANIFEST_SHA256" \
  --switch-installer /evidence/reviewed-installer/install.sh \
  --switch-installer-sha256 "$RECORDED_SWITCH_INSTALLER_SHA256" \
  --switch-installer-source "$CANDIDATE_SOURCE_SHA" \
  --report /evidence/upgrade-observation.json
```

These variables contain public hashes, not credentials. On native Windows use
the same module/options with local Windows paths and the reviewed `install.ps1`.
Both PowerShell 7 (`pwsh`) and the CMD launcher's Windows PowerShell must be
available. Do not substitute a POSIX or mocked Windows run for that observation.
The existing native-platform helper rejects unsupported targets; there is no
platform override or emulation switch.

The runner:

1. Verifies both complete package directories against their required manifest
   pins and verifies the external switch installer before executing anything.
2. Creates temporary private install/bin, home, USERPROFILE, XDG, AppData, MSB and
   temporary-file roots. Children receive an allowlisted environment, without
   inherited credentials, Python path/runtime overrides or installer knobs.
   Installers use explicit paths and skip prerequisite installation; Windows
   also receives `-NoPath`. No host profile is intentionally changed. Private
   directories alone are not a security boundary for installer execution.
   Tool resolution uses `acq_py.hostexec.which` through the existing oracle
   loader, searches only absolute PATH entries, and requires an absolute result.
   Empty, relative and implicit current-directory entries cannot select an
   interpreter. Absolute tool directories still require independent trust.
3. Installs old, switches to candidate, then switches back to old. At every step
   it invokes the **installed public POSIX symlink**, or **both installed
   `bin/acq-python.ps1` and `bin/acq-python.cmd` routes on Windows**, with
    `version --json`. It requires the supported integer `schema_version` of `1`
    and exact `impl`, version and source identity.
    It never substitutes the direct-Python shortcut in `release_host.install`.
    Before public invocation, the selected bundled runtime must resolve to a
    regular file within its runtime tree; POSIX also requires execute bits and
    executable access. Archive-verified internal runtime symlinks remain allowed.
    A healthy PATH Python cannot compensate for a nonexecutable bundled runtime.
    This check does not execute the candidate; the installer selecting a version
    does not independently establish launchability.
4. Compares installed and retained payload bytes to the verified archives. On
   POSIX the public symlink must resolve to the exact verified `acq-python` file,
   not another file beside an intact payload. On Windows **both complete PS1 and
   CMD files** must match expected bytes extracted statically from literal
   templates in the independently reviewed, digest-pinned installer. No
   PowerShell is evaluated to obtain that contract, and no installed shim is
   asked where it points before byte comparison. The parser accepts the reviewed
   literal template forms only; changed forms require review, not a fallback to
   checking a comment. This binding depends on independent review of the pinned
   installer, not trust in arbitrary candidate code. Initial routes select the
   flat tree; versioned routes select `<preview-root>.versions/<version>`.
   Both public Windows routes must then report the selected identity.
   Retained trees
   are located by payload bytes and fixture markers rather than a hard-coded
   version-directory name. Stable Bash command fixtures and synthetic profiles
   retain bytes, file type and mode, including the stable public symlink target.
   The public stable fixture is also invoked at every transition with its exact
   expected output and zero exit status (both PS1/CMD fixtures on Windows).
   These fixtures are not an installed Bash distribution. User files added and then modified alongside each
   installed version must remain byte-identical through subsequent transitions.
   The original flat RC3 tree is retained separately from the versioned RC3 tree
   selected during back-out; user-file checks do not assume they are the same root.
   Runtime executables are **not** modified: modifying an old executable before
   back-out would correctly make ownership verification refuse it.
5. Re-verifies immutable source assets at every transition and after back-out.
   It records input identities/hashes, native platform, per-transition installer
   hashes, public launcher hashes/observed identities, and preservation results.
   The private installations are removed at exit; the JSON observation remains.

Commands use the existing progress/process supervisor: installer limit 300
seconds, launcher limit 60 seconds, bounded stop/reap handling and Windows Job
cleanup. Captured child output is not printed or retained. Failure reports keep
the last phase and error type, not potentially sensitive child diagnostics.
Inspect the reviewed installer separately after a failure; do not retry silently.

## Evidence limits and validation

`passed-local-rehearsal` means only that the supplied inputs completed this local
exercise. `native_artifact_qualification` and `publication_authorized` remain
false even on success. Real retained RC3 and final candidate assets, an approved
switch installer, and actual native runs are still needed for release decisions.
Windows native execution remains pending until performed through the existing
native Windows route; command-construction tests are not that execution.

The focused fixture suite is:

```sh
python -m pytest py-acq/tests/test_release_upgrade_acceptance.py
```

Run it only in the workspace sandbox. By default, Linux tests create synthetic
packages whose shell launchers print constant identity JSON without invoking the
bundled runtime. They perform real subprocess/symlink transitions, including a failed
back-out and lost-user-file case. The suite also invokes the repository's real
POSIX installer against a minimal matching package, checks rejection of a wrong
checksum pin, and requires both real and fixture parsers to reject unknown flags.
The synthetic runtime delegates to the test interpreter; it is not a supplier
runtime.

A separate negative fixture uses the unchanged repository POSIX launcher with
synthetic Python module source and a healthy test Python on PATH. Removing only
the bundled runtime's execute bits still lets that launcher return the expected
identity through PATH fallback. The runner must refuse before public execution,
without modifying source assets, installed bytes/modes, or preservation fixtures.
This is runner regression coverage, not supplier-runtime qualification.

For the complete real-switch-installer fixture, the primary must additionally set
`RELEASE_TEST_UPGRADE_INSTALLER` to the reviewed external POSIX installer and
`RELEASE_TEST_UPGRADE_INSTALLER_SHA256` to its independently recorded digest inside
the sandbox before running the same suite. That test is explicitly skipped when
no installer is supplied; it must not be counted as executed. It runs the real
repository installer for initial installation and the unmodified external
installer for forward activation and back-out. Its package versions/source
identities are synthetic. Independently run the CLI above with complete authentic
retained packages afterward; synthetic fixture success is not that observation.

Windows version-template parser fixtures append **synthetic** version helpers to
the repository's real legacy templates. They do not establish parity with an
external switch installer, and do not imply that repository `install.ps1` contains
those version helpers. Any separately performed external PS1 contract observation
must retain the named reviewed source revision and independently recorded file
SHA256 alongside its result. Neither such static extraction nor command-construction
tests establish native Windows execution. Complete authentic retained RC3 inputs
are still required; release qualification remains pending.

Other tests reject missing/wrong pins, wrong public identity, same-version inputs
and the old installer as switcher, inspect both Windows public routes and the
synthetic full selector contract, and ensure the progress helper does not print either
captured child stream. Negative fixtures cover a correct-identity unarchived
sibling launcher beside intact payload bytes, changed Windows selector bodies
and CMD routes, relative/current-directory tool shadows, and an installer that
removes the stable fixture's execute bit without changing its bytes.
None establishes native release-artifact qualification or
shared-state rollback. See
[the Python release workflow design](../adr/0081-github-release-pipeline.md)
for the separate release authorization boundary.
