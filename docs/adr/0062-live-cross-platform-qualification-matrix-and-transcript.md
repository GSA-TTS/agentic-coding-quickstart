---
title: "Live cross-platform qualification matrix and transcript"
description: "Qualification evidence and trust boundary for Python release readiness"
tier: 1
status: accepted
date: 2026-11-02
last_updated: "2026-12-15"
decision_makers: ["Bret Mogilefsky"]
category: development-process
nist_controls: ["CA-2", "CA-7", "SA-11"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
supersedes: []
---

# ADR-0062: Live cross-platform qualification matrix and transcript

> **Release pipeline:** [ADR-0081](0081-github-release-pipeline.md) approves
> automated package acceptance followed by one-command external VMM checks and
> required administrator publication approval. For that pipeline it deliberately
> narrows the required oracles (credential substitution is not a gate; inference
> and process-absence cleanup are advisory). This record's policy otherwise remains
> operative; real observation and safe transcript handling remain requirements.

## Context and Problem Statement

The verification strategy settled that host-enforcement oracles require a
green live transcript against real MSB/SBX, real microVMs, and a native
Windows host, establishing release readiness for the Python-based ACQ.
It left the exact oracle list, the qualified platform/backend matrix, the
transcript contents and durability, and the BLOCKED/staleness/flakiness
handling open.

Evidence is recorded at a revision already on `main`. Requiring fresh evidence
before a surface-changing PR merges prevents the merge-then-qualify sequence;
running the ledger gate on every PR, push and weekly instead reports red during
normal development without establishing a reliable publication control.
ADR-0053 also keeps Python qualification independent of Bash stable releases.

## Decision

Tier-3 qualification is a Python release-readiness gate, not a development-PR
merge gate. Keep offline evaluator tests in PR CI and invoke the committed-ledger
gate manually or as a reusable workflow, with monthly advisory currency monitoring
on the default branch. Before Python tagging or publication,
the ADR-0081 release pipeline must evaluate the exact reviewed, accepted-main
candidate using the reviewed rules at that revision and require a green result. A changed
candidate requires another evaluation. Manual success alone does not authorize
publication; no Python release pipeline is activated by this decision.

Candidate-owned evaluation is advisory: a candidate can weaken its evaluator,
matrix or ledger and make its own run green. It is not an independent publication
control. The separately reviewed ADR-0081 release pipeline must verify protected-main
acceptance and review of the rules and evidence, bind evaluation and assets to
the exact immutable candidate SHA, and require success before tagging or publication.
Changed candidates require re-evaluation and explicit human authorization of
the exact bytes; publication credentials must stay outside the evaluator job.
Reusable calls evaluate the caller's `github.sha`, not the workflow's `@ref`.

Six oracles require Tier 3 (everything else stays Tier 1): the
host-enforced read-only trusted-config mount (ADR-0035/ADR-0037); secret
placeholder/proxy and swap-on-the-wire substitution and secret non-exposure;
real backend behaviour (kit apply, attach, boot contract, version
fail-closed); offline completeness (network-blocked install plus smoke);
the security-exception recreation flow (ADR-0059); and native-Windows
ordinary-user operation.

The qualified matrix is: msb on Linux x86_64, Linux aarch64, macOS arm64,
and Windows x64 (floor ≥ 0.6.9, refusing 0.7.0–0.7.2, with
oracles 1–3 at ≥ 0.7.7); sbx on Linux x86_64, macOS arm64, and Windows x64
(floor ≥ 0.39.0). macOS x86_64 (Intel Mac) is unqualified for every backend,
and sbx on Linux aarch64 is unqualified (not claimed). Each matrix cell is in
exactly one of three states:
qualified (green current transcript), unqualified (not claimed), or
blocked (attempted, no verdict).

A transcript records environment identity (OS build, arch, hypervisor
state), backend and version, glibc floor where relevant, the commit SHA,
artifact SHA-256, the commands run, observed output or a verified digest,
and a PASS/FAIL/BLOCKED verdict with the canonical one-pasteable signature
line already emitted by `scripts/qualify-msb-ro-mount`:
`RESULT <PASS|FAIL|BLOCKED> msb=<ver> image=<image> host=<os arch>
rev=<sha> dir=<abs path>` (the backend token generalises `msb=` to `sbx=`
for sbx cells). Transcripts are attached to the Python release as artifacts with
attestations where available and inlined in the ledger PR for evidence review;
they are not committed. Ordinary surface-changing PRs need not attach fresh
transcripts before merge.

BLOCKED is a first-class recorded outcome, never a pass, distinct from an
unqualified (unclaimed) cell. Python release readiness requires every qualified
cell to hold a green current transcript or an unexpired maintainer waiver.
Surface changes invalidate evidence for publication, not development merges;
the developer owns and runs the fleet after the candidate is on `main`.
An unavailable qualified cell records blocked and holds the publication gate.

A transcript is _current_ while all of the following hold; otherwise it is
stale and the cell is blocked until regenerated:

- it was recorded within the last 90 days (the quarterly re-verification
  cadence, so re-verification is simply the age limit);
- its backend `major.minor` version equals the version under acceptance (a
  patch release does not expire it; a minor or major upgrade does);
- no change to the Tier-3 surface landed after it was recorded. The surface is
  the CLI source tree `py-acq/src/acq_py/` as a whole, the cell and ro-mount
  oracles (`scripts/qualify-backend-cell`, `scripts/qualify-msb-ro-mount`), and
  the run path of the harness (`qualification/__init__.py`, `__main__.py`,
  `cli.py`, `model.py`, `runner.py`, `repro.py`); the matrix, ledger and gate
  only read transcripts, so editing them expires nothing. A commit that
  touches none of these (a release-please version bump, changelog, docs, tests,
  CI) does not expire anything.

  The CLI is on the surface as a whole, not as a per-file whitelist, so a new
  module, subpackage, or data file under `py-acq/src/acq_py/` is on the surface
  by default (the gate fails closed). The code is normative: `TIER3_SURFACE` in
  `qualification/matrix.py` lists the entries and `TIER3_SURFACE_EXCLUSIONS`
  lists the carve-outs, so this prose is not the authority.

  The `version` command is deliberately _off_ the surface. Its data assembly and
  human/JSON output live together in `py-acq/src/acq_py/version_info.py` (the
  `run_version` handler was split out of `cli.py`), so a diff confined to the
  `version` output touches only `version_info.py` and never expires a
  transcript. `cli.py` imports `version_info` (and `doctor`) lazily, so a break
  in either affects only `acq version`/`acq doctor`, never the oracle's contract
  commands; `test_off_surface_modules_are_not_loaded_by_cli` asserts that
  closure. The other excluded modules are `doctor.py`, `runtime.py` (reached
  only through `doctor.py`), and the deterministic test-only `_stub_*.py`
  backends. The package `__init__.py` stays _on_ the surface: it is the
  always-loaded package marker, and the release-please version bump edits
  `package.json` etc., not this file.

  "No oracle asserts it" refers to the two _committed_ oracles only: of
  ADR-0062's six, the cell oracle (boot contract, credential binding and
  non-exposure, kit apply, and on msb the read-only trusted-config mount,
  `scripts/qualify-backend-cell`) and the ro-mount oracle
  (`scripts/qualify-msb-ro-mount`, which the cell oracle runs on msb) are committed; oracle 4 (offline
  completeness) is deferred and oracle 5 (security-exception recreation) is a manual
  sequence, and neither drives `acq version` or `acq doctor`.

  `cli.py` remains wholly on the surface: it still owns the lifecycle/secret/
  migration dispatch and the `version`/`--version` subparser registration, so
  any `cli.py` edit (help strings, whitespace, dispatch) still expires every
  cell's transcript — only output-confined changes, which now live in
  `version_info.py`, are exempt. This is a deliberate coarse residue, not a
  per-line exclusion.

The commit SHA and artifact SHA-256 are recorded as provenance, not as part of
the currency test: every release commit changes both without changing
behaviour, and treating them as binding would force a full live re-run of every
cell for each release. The same host fields (OS build, arch, hypervisor)
remain in the transcript; a different OS major version or hypervisor is a
different environment and is qualified by its own run. The trade-off, accepted
here, is that a release can ship non-surface changes that no live run covered;
those are covered by the Tier-1 vectors and Tier-2 tests, and a surface change
always requires a fresh transcript. The default sandbox image is a mutable tag,
so an upstream image change is bounded only by the 90-day limit. Backend
versions are compared as final `X.Y.Z`; an unknown, pre-release, or otherwise
unparseable version on either side is never current.

"No surface change since the transcript" is computed per transcript from its
recorded commit: the changes between that commit and the commit under
acceptance, restricted to the surface paths. The recorded commit SHA is
therefore the anchor for that computation (and provenance), even though it no
longer decides currency by itself.

A FAIL is confirmed real by re-running up to three attempts where the commit
SHA, artifact SHA-256, backend version, and OS build plus hypervisor state
must match (wall-clock time, transcript directory, nonce, and sandbox name may
differ); a result diverging across three attempts is flaky and is escalated to
a tracking issue plus KNOWN_FAILURE_MODES, never softened. (Within one run
these fields are fixed, so the rule detects genuinely nondeterministic
results.)

## Considered Alternatives

- Retain the PR-wide gate: rejected because evidence recorded on accepted `main`
  cannot reliably qualify a surface-changing PR before it merges.
- Attach the gate to Bash release-please: rejected because it couples the
  independent Bash and Python channels contrary to ADR-0053.
- Use manual or reusable release-readiness evaluation: chosen because it supports
  merge-then-qualify while preserving a required green gate before Python
  publication. Publication enforcement still needs separately reviewed wiring.

## Consequences

A Python release cannot be declared ready without a green current transcript
(or an unexpired waiver) on every qualified cell. Enforcement requires the ADR-0081 release pipeline to depend on a successful
gate invocation before creating a tag or Release, with code-owner review
protecting the ledger and rules. The
gate must not be required as a development-PR status check; any existing
requirement must be removed before the workflow change merges. Bash stable
releases remain independent. See `docs/howto/release-gate-setup.md`.

Stale evidence appears in monthly advisory reports rather than weekly, push or
PR-level reports. Monthly monitoring can leave expired evidence unnoticed for
about a month; mandatory exact-candidate evaluation before publication remains
the safety boundary. Before retiring weekly monitoring, the team should nominate
a monitoring operator and confirm monthly review plus review before each Python
publication candidate (see Links / tracking for ownership acceptance).
A Python candidate that changes none of the Tier-3 surface needs no new live run, so the gate can
evaluate existing transcripts. A claimed cell may carry a dated, reasoned waiver in the ledger,
which lowers the bar: the gate reports it as waived and blocks again once it
expires. Cells that cannot reach a verdict are visible as blocked,
not silently dropped. The repository does not accumulate transcript files;
the durable reference is the release/PR artifact plus its hashes and
attestations.

## Verification

The matrix and the reproduction rule are themselves asserted by the
transcripts they govern: a green current transcript per qualified cell before
Python publication, regenerated after a Tier-3 surface change lands on `main`.
`qualification.is_current` and `touches_surface` implement the currency test and
are covered by `py-acq/tests/test_qualification.py`. The ledger
(`docs/qualification-ledger.json`) records each run as metadata plus the SHA-256
of its `transcript.json`; `python -m qualification.gate check` evaluates the
release gate from it. The `Tier-3 release gate` workflow runs by manual
dispatch or reusable-workflow invocation, checking out the invocation's commit
with full history. Offline evaluator and workflow-contract tests remain in
ordinary PR CI (`py-acq/tests/test_qualification_gate.py` and
`py-acq/tests/test_tier3_workflow.py`). The ledger may carry dated, reasoned
waivers for a claimed cell that has no current transcript; a waiver lowers the
bar, is reported as such, and blocks again once it expires. The ledger is
self-reported and committed, so its integrity is chiefly a review control
(CODEOWNERS requires an admin's review of `docs/qualification-ledger.json`, of
`qualification/`, and of the two committed oracles). Technical checks narrow
what that review has to catch, but none of them proves a run happened:

- `record` sees the transcript and refuses one whose attempts did not run exactly
  the committed cell oracle for the transcript's backend, or a `--platform` that
  is not the transcript's own host. It runs on the recorder's machine, so it stops
  mistakes and tooling misuse, not someone who edits the ledger by hand.
- The gate sees only ledger entries. Each must name the committed cell oracle and
  carry the SHA-256 of that file as committed at the entry's revision (re-read
  from git); its arch and hypervisor must be a host of its cell; no transcript
  hash may be filed twice; its revision must be a full commit id and an ancestor
  of the commit being evaluated; its backend version, and the accepted version,
  must meet the floors above (for the cell oracle, which exercises oracles 1–3:
  msb ≥ 0.7.7 and outside 0.7.0–0.7.2, sbx ≥ 0.39.0; `version_problem` in
  `qualification/matrix.py`). An entry recorded before the binding existed
  counts only if it is field-for-field one of the legacy entries listed in
  `qualification/ledger.py`, and that exemption ends on 2027-02-06
  (`binding_problem`).
- The workflow evaluates `qualification/` from the candidate revision, not a
  separate base-branch checkout. The publisher must establish that the candidate
  and its gate rules are reviewed and accepted on `main`; running unreviewed
  candidate-owned rules is not publication authorization. CODEOWNERS sends
  changes to the ledger, rules and oracles to an admin where repository policy
  enforces that review.

A fabricated transcript, or a hand-written entry that satisfies the gate's checks,
is caught only by that admin review together with an audit of the evidence. The
ledger PR inlines each transcript it records byte for byte (a PR body is not a
committed file). The harness writes a transcript in one canonical byte form with no
host-local path in it (the transcript directory is a token and an absolute
command-line path keeps only its last component, because a local path names the
operator's account); `record` refuses any other transcript; and the published block
is the file itself. So anyone holding the PR can recompute each
`transcript_sha256` and check that the transcript reproduces its entry, without
the runner's files (`python -m qualification.gate verify-evidence --base <rev>`, which
also requires exactly one shown block for every entry the PR adds and rejects
duplicated blocks and blocks hidden in HTML comments). That shows the entries and
the published transcripts agree; it does not show that the run happened.

The sixteen entries recorded before that rule (the legacy entries listed in
`qualification/ledger.py`) hash transcripts that carried local paths and were
published re-serialized and scrubbed, so their PR bodies cannot reproduce their
hashes; only the files on the hosts that ran them can. They need no migration: they
stay valid ledger entries, later Tier-3 surface changes have already expired them,
and the legacy exemption ends on 2027-02-06.

The committed cell oracle checks oracles 1–3 except the facets it cannot check
unattended: swap-on-the-wire substitution (it needs an endpoint that reports what it
received), attach (it needs a terminal) and version fail-closed against a real
older backend. For oracle 1 on msb what it shows is narrower than "the trusted
config is read-only": in the cell's own guest the trusted-config mount point is
listed `ro` in `/proc/mounts`, a write to it fails with EROFS and the host directory
behind it is unchanged; acq's record declares the mount; and the canary shows, in a
separate sandbox, that this msb keeps a `:ro` volume read-only against remount
attempts. It does not show that every trusted file acq relies on lives on that mount,
and it makes no remount attempt in the cell's own guest. Those stay with the Tier-1 vectors and Tier-2 tests and are tracked
in `docs/KNOWN_FAILURE_MODES.md`. The oracle runs every acq subprocess against a
private configuration and state tree, and gives every identifier that reaches a
backend's own store a per-run nonce, so a run leaves the operator's own credentials
and acq state as it found them. Credential environment names use `QUAL_<NONCE>`
and `QUAL_S_<NONCE>`, outside acq's reserved process-control namespaces. The
banner and exact-name sbx cleanup use those same generated names. A run must
be recorded at a commit that is on `main`.

## Correction (2026-11-09): the CODEOWNERS review is not enforced on this fork

Historical note: this describes the retired fork at the time of the correction,
not the current upstream repository or the release-readiness trigger policy.

The Verification section says CODEOWNERS requires an admin's review of
`docs/qualification-ledger.json`, of `qualification/` and of the two committed
oracles, and that a PR loosening the gate is sent to an admin. That holds only
where the repository settings make it hold. On this fork it does not hold:

- `.github/CODEOWNERS` names `GSA-TTS` teams, which cannot own paths in a
  personal repository;
- the `main` ruleset requires no code-owner review and no approving review;
- the `main` ruleset requires no status checks, so the `Tier-3 release gate` is
  advisory.

On this fork the ledger's integrity therefore rests on the maintainer reading
each ledger PR and auditing its inlined transcripts
(`python3 -m qualification.gate verify-evidence`). No technical gate enforces
that review. The technical checks listed above are unchanged.
`docs/howto/release-gate-setup.md` (step 3) gives the settings that would make
the review binding, and ADR-0063's enforcement-status note records what the
repository enforced at that time.

## Amendment (2026-11-13): an msb run is isolated from the operator's msb state

**Status of this amendment:** accepted (2026-11-13), by Bret Mogilefsky.

The decision above says the oracle leaves the operator's own credentials and acq state
as it found them. Live runs on a macOS host showed that did not extend to msb's own
state. The oracle kept `HOME`, so `msb` used the operator's `MSB_HOME`; acq's credential
steps re-feed every running sandbox in that catalog, so a run on a host with other
running msb sandboxes failed (msb 0.7.7 will not add a new binding to a running
sandbox) and had rebound a throwaway `USAI_API_KEY` into the operator's sandboxes.

Decision: an msb run gets a private, short `MSB_HOME` under `/tmp`, removed afterwards,
and sets `ACQ_SECRET_NO_LIVE_REFEED=1`. Where no short directory can be made, the run is
BLOCKED rather than using the operator's `MSB_HOME`. sbx is not isolated: it has no state
override and an empty `HOME` loses its login and secrets; its shared state is documented
and acq does not touch other sbx sandboxes. Consequence: every msb run pulls the image
again (about 2 GB). Because `scripts/qualify-backend-cell` is on the Tier-3 surface,
merging this expires the recorded cells, which are then re-qualified with the same command.

## Amendment (2026-11-14): the ledger PR goes to the upstream repository

**Status of this amendment:** accepted (2026-11-16), by Bret Mogilefsky.

`python -m qualification.host` was written for a personal fork: it pushed only to a
non-upstream remote and hardcoded the whole `GSA-TTS` organisation as off-limits. With the
fork retired and `main` upstream, no remote was valid, and a run could not be recorded.

Decision: the default publish remote is the one whose every URL is
`GSA-TTS/agentic-coding-quickstart` (normally `origin`), and a personal fork is still
accepted with `--remote`. The safety rules that remain: the only ref pushed is a new
`chore/ledger-*` branch, never `main` or a tag; every fetch and push URL of the remote must
name the same one github.com repository; any other `GSA-TTS` repository is refused; the
checkout is never touched; and HEAD must be on that remote's `main`. The ledger's integrity
still rests on review of the ledger PR (CODEOWNERS, `docs/howto/release-gate-setup.md`);
this amendment changes where the branch is pushed, not who reviews the PR.

## Decision update (2026-12-03): Python release readiness

The final release-readiness decision is incorporated into Context, Decision,
Considered Alternatives, Consequences and Verification above. It replaces the
original PR-wide gate and base-branch rule checkout, and replaces weekly monitoring
with monthly advisory reporting; the qualification matrix,
currency rules and evidence-review requirements are unchanged. Operating details
are in `docs/howto/qualification.md` and `docs/howto/release-gate-setup.md`.

## Amendment (2026-12-07): monthly advisory currency report

**Status of this amendment:** proposed (2026-12-07), pending human content review.
This proposed amendment would make the scheduled workflow produce a monthly report rather than
failing merely because ordinary evidence is blocked. It reports every claimed cell as qualified, waived or
blocked using the same evaluator as the strict gate, plus current evidence and
ledger-waiver expiries from the report date through 40 days later, inclusive. This
lookahead covers the next monthly review interval. Evidence follows the existing
90-day timestamp rule; a waiver remains valid through its recorded expiry date and
blocks on the next date.

The manual and reusable workflow paths remain the strict release qualification
check, preserving their exit status. The scheduled report exits successfully only
after it completes: malformed ledger input exits 2, and Git or other evaluator-tool
failures remain nonzero. It does not use blanket failure suppression. The workflow
keeps candidate-owned advisory trust, read-only permissions, disabled credential
persistence, and SHA-scoped concurrency unchanged.

The report reuses `evaluate`, whose ordinary blocked state deliberately combines
missing, stale, failed and non-ancestor evidence. The reporting wrapper separates
Git command failures from that state, but cannot prove that self-reported ledger
evidence represents a live run; that remains the reviewer and ADR-0081
release-pipeline control documented above. Monthly Actions review and a calendar backstop are the proposed
operational ownership. See the qualification operational guide; this amendment does
not claim that any notification delivery has been tested.

## Amendment (2026-12-08): separate monitoring from reusable evaluation

**Status of this amendment:** proposed, pending human/code-owner review.
Put monthly reporting in a separate, non-reusable workflow; keep the manual/reusable
gate unconditional and strict. Reusable context retains the caller's event, so
`github.event_name` routing can give a scheduled release pipeline a successful
advisory report for blocked evidence. Reject event-based routing: separate workflows avoid
that ambiguity without a caller-controlled mode or publication credentials.

Both retain candidate-owned evaluation, read-only permissions, full history and
failure-preserving diagnostics. Expiry, report clock and lookahead dates use UTC.
Summaries are advisory reports, not delivered warnings; operator review and a
calendar backstop remain operational acceptance work. Public-repository schedules
can auto-disable after 60 inactive days. The extra workflow needs contract tests,
but changes no matrix, currency limit or publication policy. See the
[operating guide](../howto/qualification.md) and `py-acq/tests/test_tier3_workflow.py`.

## Links / tracking

- [Python publication authorization](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/742)
  tracks exact-candidate evaluation and human approval before tagging or publication.
- [Replacement currency monitoring](https://github.com/GSA-TTS/agentic-coding-quickstart/issues/796)
   tracks operator acceptance and review of the monthly advisory reports.
