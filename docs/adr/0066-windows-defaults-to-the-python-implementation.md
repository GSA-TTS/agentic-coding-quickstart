---
title: "Historical Windows Python-default decision, superseded by the M1 preview"
status: accepted
date: 2026-11-08
decision_makers: ["Bret Mogilefsky"]
category: architecture
nist_controls: ["CM-5", "CM-7", "SI-7"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
supersedes: []
---

# ADR-0066: Historical Windows Python-default decision, superseded by the M1 preview

## M1 amendment (2026-11-28)

ADR-0053's approved M1 preview supersedes this decision's Windows default:
ordinary `acq.cmd` and `acq.ps1` treat unset **or empty** `ACQ_IMPL` as `bash`.
Python is explicit through `ACQ_IMPL=python` or the preview-named
`acq-python.cmd` / `acq-python.ps1` launchers. This restores the cross-platform
Bash default while preview qualification and backout evidence are collected.
The managed runtime and explicit-Python interpreter-resolution requirements
below remain applicable; M2 requires a separate approval before Python becomes
the ordinary command default again.

## Context and Problem Statement

ADR-0065 keeps the Bash `acq` as the default on every platform, and selects the
Python implementation only when `ACQ_IMPL=python` is set. On Windows, "the Bash
`acq`" means running it under Git Bash (MSYS). A Windows 11 review found that this
path depends on Unix tools Git Bash does not provide:

- MSYS `ps` has no `-o`. The kit-fetch guardian and the provider-input lock
  guardian both rely on it, so under Git Bash every kit fetch and every
  provision/terminate fails silently on fork main. A pending fix teaches both to
  read MSYS `/proc` instead.
- The provider-input helpers run `python3` heredocs that use `os.O_NOFOLLOW` and
  `os.O_DIRECTORY`. Git for Windows has no `python3`, and Windows CPython has
  neither flag. So even with that fix, a Bash `create`, `run` or `rm` cannot
  complete on Windows.

Each incompatibility so far needed its own fix and its own test harness, and no
Windows CI exists to catch the next one.

Windows ships no Python. Its `python.exe` App Execution Alias is on the user
`PATH` by default. Run with arguments, as acq runs it, the alias only prints a
hint to install Python from the Microsoft Store and exits 9009. ADR-0060 makes
acq own an app-private runtime on each platform: python.org's embedded
distribution on Windows. A pending release change stages that runtime and acq's
source into the Windows archive, so an installed acq can run the Python
implementation natively, with no Git Bash and no system interpreter.

The question is whether Windows should keep defaulting to the implementation
that needs a Unix emulation layer.

## Decision

On Windows, `acq.cmd` and `acq.ps1` treat an unset `ACQ_IMPL` as `python`.
`ACQ_IMPL=bash` stays available as an explicit opt-in during the transition. On
macOS and Linux, and when the Bash `acq` script is run directly from a Git Bash
prompt, the ADR-0065 default (Bash) is unchanged.

Whenever the Python implementation is selected (explicitly today, and by default
once the gates below hold), the Windows launchers resolve the interpreter in this
order:

1. `ACQ_RUNTIME`, which must be an absolute path. This is how an IT-approved base
   runtime is selected; a relative value is refused.
2. The managed runtime at `py-acq\runtime\python.exe`.
3. The first `python.exe` found in a drive-rooted or UNC `PATH` entry that passes
   an isolated "Python 3.12 or newer" probe. Relative entries are never searched.
   Older interpreters and the App Execution Alias stub fail the probe and are
   skipped.

The chosen interpreter runs acq in safe-path mode (`-P`), so the current
directory never joins `sys.path`. If nothing qualifies, the launchers **fail
closed**, with a message that names the remedies (install from a release, install
Python 3.12+ on `PATH`, set `ACQ_RUNTIME`, or set `ACQ_IMPL=bash`). They never
silently fall back to Bash.

The default flips only when every gate below holds. Until then this ADR stays
`proposed`, and an unset `ACQ_IMPL` keeps the ADR-0065 behaviour.

1. **Runtime:**
   - an archive built by the release workflow's Windows build steps contains the
     managed runtime and acq's source;
   - `install.ps1 -Source <dir>` installs that archive;
   - the installed launcher reports `"impl": "python"` (`acq version`), and
     `acq doctor` reports the app-private runtime as present.

   This is checkable on the fork, which cuts no releases. The runtime's patch
   cadence, which ADR-0060 leaves to a separate decision and `py-acq/README.md`
   marks as a pending proposal, is settled and has an owner.
2. **Known gaps closed:** the open credential, kit/bootstrap/config and
   state/lifecycle issues for the Python implementation (see Links) are closed,
   with each finding in them fixed or explicitly accepted in the issue. Among
   other things, that covers:
   - secrets bound to their hosts on both backends;
   - the built-in kits being applied;
   - the persisted backend choice being honoured;
   - Bash-created state being read or migrated, so switching the default doesn't
     orphan existing sandboxes.
3. **Sandbox-control parity:** on each Windows backend, the Python implementation
   applies these controls as the Bash implementation does:
   - credential binding;
   - network policy;
   - the read-only trusted config mount;
   - kits.

   A Tier-3 oracle assertion covers each control by checking its effect (for
   example, that a disallowed destination is actually blocked), not just that a
   flag was passed.
4. **Command parity:** every command the Bash `acq` accepts on Windows is
   implemented, or is listed in this ADR as an accepted gap with its replacement.
   `start` and `restart` are implemented on msb; on sbx both refuse with
   `unsupported_capability` and point to `acq run`, as Bash does. (`secret
   set-custom` is not a gap: Bash refuses it with guidance, and Python rejects it
   as an unknown subcommand.)
   `acq configure` is implemented, with two accepted gaps:
   - **The first-run offer.** Bash offers to run `acq configure` the first time
     `acq create`/`run` finds no `config.yaml`. Python does not prompt; the
     replacement is running `acq configure` once by hand. *Update
     (2026-11-10): no longer a gap; Python makes the offer, under the same
     conditions (`py-acq/README.md`, "configure").*
   - **The create-time kit picker.** Bash lets a single `acq create`/`run` change
     the opt-in kits for that sandbox. Python has no picker. It does not apply
     extra kits at all yet (see "Python reads the configure keys" under Links), so
     until it does the replacement is the Bash acq (`ACQ_IMPL=bash`), whose picker
     and `ACQ_EXTRA_KITS` still work. *Update (2026-11-10): no longer a gap;
     Python applies extra kits and has the picker, under the same conditions
     (`py-acq/README.md`, "configure"). So `acq configure` has no accepted gaps
     left.*

   The deliberate behaviour differences of the Python `configure` are listed in
   `py-acq/README.md` under "configure".
5. **Proof:**
   - a Windows CI job runs the pytest and vector suites, and smoke-tests both
     launchers on pull requests;
   - the Tier-3 `windows-x64` transcript is recorded from a gate-1 install with
     `ACQ_IMPL` unset;
   - the Tier-3 surface includes the launchers, `install.ps1`,
     `scripts/stage-windows-runtime` and `py-acq/src/acq_py/runtime.py`, so a
     change to that path makes the ledger stale.
6. **Documentation:** the Windows setup docs and README describe the managed
   runtime, the new default, `ACQ_IMPL=bash`, `ACQ_RUNTIME`, and the existing
   one-time `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` prerequisite
   (the launchers deliberately do not pass `-ExecutionPolicy Bypass`).

## Consequences

- Windows users no longer need Git Bash for acq. The class of bugs that come from
  running Bash code under MSYS stops being reachable by default.
- Windows becomes the first platform where the Python implementation is the
  default. This stages the cutover described in `py-acq/README.md` (ADR-0059: v1
  replaces Bash), starting where the Bash path is weakest, rather than a flag day
  across all platforms.
- Bash-path fixes that only matter under Git Bash become lower priority once the
  default flips, but they still apply while `ACQ_IMPL=bash` is supported.
- The managed runtime is on Windows users' critical path. The pin must stay on a
  CPython line that still publishes Windows embeddable binaries; once a line goes
  security-only, python.org stops publishing them.
- The default path runs the runtime's PSF-signed `python.exe`, DLLs and `.pyd`
  modules, plus acq's unsigned Python and PowerShell sources, from a user-writable
  directory (`%LOCALAPPDATA%`). AppLocker's default path rules block executables
  there whatever their signature (ADR-0060), so managed fleets need a publisher
  rule for the PSF certificate, or an IT-approved base runtime selected through
  `ACQ_RUNTIME`. Where AppLocker script rules are enforced, `acq.ps1` in
  `%LOCALAPPDATA%` also needs its own allowance.
- `acq version` already reports `"impl"`, so bug reports show which
  implementation ran.

## Verification

The following verification evidence is historical; ADR-0053 replaces its
ordinary-command default with M1's explicit Python preview:

- **A Windows CI job showing that:**
  - explicit `ACQ_IMPL=python` runs `py-acq\runtime\python.exe -P -m acq_py`;
  - unset or empty `ACQ_IMPL` reaches Git Bash during M1;
  - an unknown value exits 2;
  - with no managed runtime, an absolute `ACQ_RUNTIME` is honoured and a relative
    one is refused;
  - the App Execution Alias stub and relative `PATH` entries are never selected;
  - with nothing qualifying, the launcher fails closed with the message.
- **An install** of a gate-1 preview archive with an explicit channel/pin,
  followed by `acq-python version`, `acq-python doctor` and a create/rm cycle.
- **The re-recorded Tier-3 `windows-x64` ledger entry** described in gate 5.

## Amendment (2026-11-10): accepted; the default flips now

The project lead approved the flip on 2026-11-10, before every gate above holds.
That historical flip was superseded for M1 by the 2026-11-28 amendment: ordinary
launchers again treat unset (or empty) `ACQ_IMPL` as `bash`, while Python is
explicit. The interpreter order, `-P`, the fail-closed message for explicit
Python selection, and exit 2 for an unknown value remain applicable. The
sentence "The default flips only when every gate below holds" no longer
applies. The gates stay as the record of what the default still owes. Gates
that need a live Tier-3 run or a release no longer block the default; they are
open follow-ups, tracked under Links.

| Gate | State | Evidence |
|------|-------|----------|
| 1. Runtime | Historical evidence; current M1 native acceptance pending | `.github/workflows/build-assets.yml` stages the managed runtime, preview launchers, and validator wheelhouse into `acq-windows-x64.zip`, emits `provenance.json` and `SHA256SUMS`, then runs an explicit pinned preview offline install and its generated `bin\acq-python.cmd` shim on Windows. Historical VM evidence used unset `ACQ_IMPL`; M1 requires renewed evidence through the explicit preview command. Leftover: the runtime patch cadence is still a proposal in `py-acq/README.md`, with no owner. |
| 2. Known gaps closed | Met | The findings this gate names are fixed in the Python implementation: secrets are bound to their hosts on both backends (msb `--secret ENV@HOST`, including binding newly added secrets on stopped sandboxes before `msb start`; sbx custom secrets); the built-in kits are applied (`kit_msb.py`, `kit_sbx.py`); the persisted backend is honoured; and Bash-created state is read and imported (`legacy_bash.py`, `migration.py`, reported by `acq doctor`). The three parity gap issues are closed; remaining live hardware checks are tracked with the re-qualification checklist (Links). |
| 3. Sandbox-control parity | Open | No Tier-3 oracle assertion has been run live on a Windows backend for credential binding, network policy, the read-only trusted-config mount or kits. The read-only mount is not requested on Windows by either implementation (KNOWN_FAILURE_MODES §54). Needs live Tier-3 runs; tracked with the re-qualification checklist (Links). |
| 4. Command parity | Met, with accepted gaps | Every subcommand the Bash `acq help` lists is implemented in the Python CLI (ADR-0065, correction and its 2026-11-10 update), including clone mode, port publishing, the update check, the first-run offer and the kit picker. `start` and `restart` run on msb and refuse on sbx, as in Bash. The gaps a 2026-11-10 capability audit found are now ported: extra workspace paths with `:ro`, `acq run ... -- AGENT_ARGS`, `--image` before the verb, backend and named-sandbox `acq doctor`, external-ref `kit apply`, kit `volumes` on msb, the msb memory/CPU, pull-policy, DNS, upstream-proxy-CA and workspace overrides, and `ACQ_DEBUG` tracing. Two accepted gaps remain, each with `ACQ_IMPL=bash` as the replacement: passing sbx-native (non-neutral) kits through unchanged, and `ACQ_ACTIVATE_PROJECT_ENV` (waiting on direnv in the substrate). On Windows the Bash replacement is subject to the Git Bash limits in KNOWN_FAILURE_MODES §89. |
| 5a. Windows CI job | Configured; current native acceptance pending | `.github/workflows/windows.yml` tests ordinary launchers with Bash-default unset/empty behavior and explicit Python preview launchers. `.github/workflows/build-assets.yml` installs and executes the generated `bin\acq-python.cmd` shim. Native rename/backout tests are selected by the Windows lane; source checks and local non-Windows runs are not evidence that those tests pass. |
| 5b. Tier-3 `windows-x64` transcript | Open | Needs a live Tier-3 run from an explicit pinned preview install. Tracked with the re-qualification checklist (Links). |
| 5c. Tier-3 surface | Open | `TIER3_SURFACE` in `qualification/matrix.py` does not list the launchers, `install.ps1` or `scripts/stage-windows-runtime`, and `TIER3_SURFACE_EXCLUSIONS` excludes `runtime.py` under ADR-0062's rule for modules reached only through `doctor`. The surface applies to every cell, so adding Windows-only files would also expire the macOS and Linux cells. Changing that is a qualification decision of its own, tracked with the re-qualification checklist (Links). |
| 6. Documentation | Met | The README, `docs/howto/acq.md`, `docs/CONCEPTS.md`, `py-acq/README.md` and ADR-0065 describe M1's Bash ordinary default, explicit Python preview, `ACQ_RUNTIME` and the `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` prerequisite. |

The Verification section is met in part:

- **Configured; current native acceptance pending:** the CI job's launcher cases. `py-acq/tests/test_windows_launchers.py`
  covers each bullet: explicit Python runs `py-acq\runtime\python.exe -P -m acq_py`;
  unset and empty values reach Git Bash; an unknown value exits 2; with no managed
  runtime, an absolute `ACQ_RUNTIME` is honoured and a relative one refused; a
  `python.exe` that fails the probe, the real App Execution Alias stub (where
  present) and relative `PATH` entries are skipped; and with nothing qualifying
  the launcher fails closed without starting Bash. Earlier Windows 11 VM
  results applied to the historical implementation; renewed hosted/native
  results are required for the M1 rename and backout changes.
- **Historical evidence only:** the prior install of a gate-1 archive with `acq version` and
  `acq doctor` (gate 1 above). This does not establish current M1 native acceptance. The create/rm cycle on each Windows backend is
  still open; it needs live backends.
- **Open:** the re-recorded Tier-3 `windows-x64` ledger entry (gate 5b).

## Qualification amendment (2026-12-07): Windows MSB read-only canary

The Windows MSB cell now runs `scripts/qualify-msb-ro-mount` instead of
unconditionally blocking Oracle 1. Windows runs on msb 0.7.7 and 0.8.4 observed
14 writes denied and an unchanged host directory (evidence linked below).
The canary proves MSB's host-side `:ro` enforcement, not an acq mount request.
It must report PASS; a canary FAIL fails the cell and an inconclusive run blocks it.

The historical gate-3 entry above remains a record of the earlier exception.
acq still does not request the trusted-config mount on Windows, so the cell skips
only its `ro_host_config` record check and `ro_effect` guest/host-directory check
there. Other platforms retain both checks. The initial disclosure used console
output, which the normal harness discarded; the amendment below replaces that
incomplete recording contract. This amendment
does not change acq's platform gate or establish complete Windows control parity;
see [the qualification guide](../howto/qualification.md#oracle-1--read-only-trusted-config-mount).

## Qualification recording amendment (2026-12-09): durable bounded scope

The approved choice is a fixed, allowlisted scope statement carried in the
transcript, ledger entry and visible generated PR text, rather than relying on
operators to post console output the harness discards. The statement identifies
the skipped `ro_host_config` and `ro_effect` checks and the standalone canary basis.
Arbitrary oracle output remains digest-only. An exit-zero Windows/MSB run without
the statement, or with malformed/duplicate scope, is BLOCKED, not PASS.

This preserves the bounded canary decision, not full acq mount parity. Windows/MSB
uses transcript v2; new Windows/MSB PASS recording requires v2 and exact scope,
including manually supplied evidence and direct ledger append. Historical v1
evidence remains decodable without rewriting
its bytes or hashes. The ledger retains v1 with an optional fixed scope field,
but scope-less Windows/MSB PASS is grandfathered only for the three immutable
entries already committed (MSB 0.7.11; revisions `ad4f66bd6c92`, `548ad9540f41`,
`a05f74d4bdaf`, recorded 2026-11-07/08), keyed by the full recorded identity and
transcript hash, never schema version or a caller-supplied date. They were recorded
before the scope field existed; `ro_host_config` and `ro_effect` were skipped or
not exercised. This limited coverage is documented in the qualification guide;
existing currency rules still apply, and historical verification does not permit
new scope-less recordings. The scope field is reproduced field for field by the
evidence audit. Raw-output storage was rejected
because it could publish secrets; console-only disclosure was rejected because
it does not survive normal recording. See the qualification guide and
`qualification/tests/test_scope.py` for the protocol and regression evidence.

## Links

- ADR-0059 (v1 replaces Bash), ADR-0060 (runtime ownership), ADR-0065
  (coexistence)
- Windows MSB canary evidence (R6/R7): GSA-TTS/agentic-coding-quickstart#787
- Credential gaps (closed): mogul/agentic-coding-quickstart#107
- Kit, bootstrap and trusted-config gaps (closed): mogul/agentic-coding-quickstart#108
- State, migration and lifecycle gaps (closed): mogul/agentic-coding-quickstart#109
- Python reads the configure keys (`extra_kits`, `provider_kit`, `scope_github_token`, `default_agent`; closed): mogul/agentic-coding-quickstart#168
- Python clone-mode port (closes the gate-4 clone gap): mogul/agentic-coding-quickstart#216
- Release assets (closed): mogul/agentic-coding-quickstart#111
- Windows CI (closed): mogul/agentic-coding-quickstart#122
- Bash `create`/`rm` under Git Bash (closed): mogul/agentic-coding-quickstart#128
- Tier-3 re-qualification, including the `windows-x64` transcript (gate 5b), the
  Windows sandbox-control oracle assertions (gate 3) and the Tier-3 surface
  (gate 5c): mogul/agentic-coding-quickstart#60
- Offline-install completeness transcript, which needs a release:
  mogul/agentic-coding-quickstart#61
