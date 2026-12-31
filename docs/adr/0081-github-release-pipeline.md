---
title: "Use one automated pipeline for ACQ releases and installation"
description: "Build once, verify packages and VMM-host behavior, then publish to GitHub Releases after administrator approval"
status: approved
tier: 2
date: 2026-12-12
last_updated: "2026-12-18"
decision_makers: ["Bret Mogilefsky", "Peter Burkholder (reviewer)"]
category: deployment
nist_controls: ["AC-6", "CM-3", "SA-11", "SI-7", "SR-3"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/adr/0062-live-cross-platform-qualification-matrix-and-transcript.md", "docs/adr/0068-release-signing-scaffolding.md", "docs/howto/release-gate-setup.md", "install.sh", "install.ps1"]
---

# ADR-0081: Use one automated pipeline for ACQ releases and installation

## Context and decision drivers

ACQ needs an understandable release process and one setup command per supported
platform. The important guarantees are publishing the packages actually tested,
explicit maintainer authorization, trustworthy download verification, working
native installation and clean recovery. Operational simplicity is itself valuable:
maintainers must be able to explain and operate the safeguards.

Use GitHub Actions, GitHub Releases and native package acceptance for the Python
release pipeline, initially for explicit previews and later for stable releases
after the separately approved default flip. The independent stable Bash release
line remains unchanged. Merging the implementation activates preview publication
through the configured protected environment and repository variable; it does not
flip installer defaults.

## Considered options

- Use one workflow with automated acceptance, external host checks and an
  administrator approval gate: understandable operation and explicit release authority.
- Run every check on dedicated virtualization-enabled runners: greater automation,
  but requires maintaining a privileged runner fleet for every supported platform.
- Operate builds, tests and uploads manually: flexible, but increases repetitive
  work and the risk of publishing packages other than those tested.

## Decision

### One build run, explicit publication approval

An authorized release maintainer selects a version on protected main and optionally
a full source SHA. An omitted SHA defaults to the tip of main, resolved once at run
start; an explicit SHA may name an older accepted commit on main. The approval tool
shows the resolved SHA before typed confirmation, and the host report shows that
same resolved SHA. Ordinary GitHub Actions
dispatch starts build and automated acceptance, not publication authorization.
The run then waits at a protected environment for an administrator to review
automated results and remaining VMM-host checks and authorize publication.
The workflow definition runs from protected main; the selected source must be
reachable from main. A unique dispatch correlation value identifies the run to
watch, rather than guessing from the newest run. It is an operational identifier,
not authorization or package identity.

Release-process changes must be testable before merge without requiring an
administrator to remember a separate safety switch. Automatically treat branch
workflows or sources not accepted on main as nonpublishing tests. Publication
eligibility requires both main-owned workflow code and a main-accepted source:
testing an accepted source does not make branch-edited publication code trusted.
Test runs exercise package acceptance without publication privileges; their
results establish development feedback, not release qualification. A harmless
workflow registration on main enables that pre-merge feedback because GitHub
requires default-branch registration before accepting manual branch dispatches.

The workflow shows the resolved source, version and release channel. Stage A
builds; Stage B runs every feasible platform check automatically, then supplies
one host-check command for remaining virtualization-dependent acceptance.
An administrator or agent runs that command on each platform required for the
change. Stage C approval attests that relevant host checks passed for these exact
packages and authorizes publication; passing a host check alone does not.
The administrator-configured `python-release-approval` environment requires
review and restricts deployment to main. The repository variable
`ENABLE_PYTHON_RELEASE=true` permits the guarded release path. Publication
approval is mandatory; requiring a different person from the dispatch actor is
a separate organizational choice.

The VMM-host command handles candidate download and identity verification,
installation and applicable real backend checks, plus optional advisory inference.
It produces a concise report bound to source, package hashes and workflow run,
with observed PASS, FAIL or BLOCKED results. It never rebuilds the candidate or
asks the operator to copy hashes between commands. Retain reports for review;
optional submission uses ordinary GitHub issue comments. GitHub's environment
approval UI has an optional comment, not a custom evidence form: the administrator
can link reports there. Approval is human
attestation, not independent automated observation of external execution.

Any host-command wait longer than 30 seconds must visibly report progress: run URL, current
stage or queued state and elapsed time, with updates at least every 30 seconds
even while no stage changes. Monitoring and jobs have bounded timeouts. Failure,
cancellation, required-check skips and an inability to confirm publication are
nonzero outcomes with an actionable explanation, never a silent or optimistic
pass. A monitoring failure does not imply the remote run stopped; report its URL
and require inspection before retrying.

### Scripted environment approval

An optional maintainer-host approval tool, `scripts/release_approve.py`, reduces
manual evidence assembly without replacing human publication authority. It trusts
only schema-1 external-host reports from repository writers (write, maintain or
admin), bound to the selected run and verified candidate manifest SHA-256. The
newest qualifying issue comment for each advertised platform supplies the review
table; other comments are ignored with reasons. Reports remain human observations,
not independent proof of execution.

The tool requires an interactive reviewer eligible for the pending environment,
and exact typed confirmation naming the verified candidate version. Refusal is
the default for MISSING or BLOCKED platforms: proceeding requires a bounded,
one-line typed reason, recorded with each unverified platform's status in the
approval comment after neutralizing Markdown, mentions and HTML. A FAIL is never
overridable and does not offer a reason prompt. There is no automatic approval.
Its generated approval comment links reports and records candidate identity and
the human's attestation, not raw report bodies. This makes deliberate unverified
platform selection explicit without treating a failed check as a selection choice.
The workflow's protected environment remains the publication gate, and the
existing GitHub UI approval route remains valid. Workflow policy, installer
defaults and the Stage C job are unchanged.

The tool prints the run attempt, pending environment id, candidate identity and
platform table, then rechecks them after confirmation before submitting approval.
Any change requires restarting with fresh typed confirmation. This narrows but
cannot eliminate the race window: the approval API accepts no candidate or attempt
precondition. Do not rerun the workflow or edit the reporting issue while approving.
The tool is a convenience around the same environment approval, not a stronger gate.

### Build once, accept the packages, then publish

The workflow validates source and version, refuses existing version identities,
and builds the enumerated platform packages once using pinned dependencies,
runtimes and backend inputs. Required platform signing occurs before acceptance,
not after it. Generate standard GitHub build-provenance attestations, checksums
and version-bound installers, then retain the output as same-run Actions artifacts.
Acceptance jobs install those artifacts, not substitutes rebuilt from source.

Build and acceptance jobs receive no release-write credentials. Trusted native
host tests use separately scoped test credentials and isolated machines; no
untrusted PR runs on privileged release hosts. The publish job depends on all
required automated acceptance results and protected-environment approval after
external VMM acceptance, downloads only the selected same-run artifacts and
verifies their identities and expected hashes. It never rebuilds or repackages
tested files. Stage C keylessly signs the already-verified `SHA256SUMS` manifest
with Sigstore OIDC, verifies that bundle before draft creation, then verifies the
downloaded bundle before undrafting. The bundle is an additional Release asset,
not a candidate asset or manifest-schema change. Scoped publication, OIDC and
attestation permissions remain separate from ordinary checks; provenance
identifies origin, not approval or correctness.

Publication creates the version tag at the selected source SHA, uploads the exact
files to a draft Release, checks the complete asset set and publishes it with
GitHub-generated release notes. Serialize release publication, including stable
latest selection. Refuse existing tags/releases and asset replacement; a failed
attempt may leave a tag or draft for explicit reconciliation. Preserve original
files and logs, never silently overwrite or retry partial publication. The final
result includes the Release URL, source, version, hashes and acceptance summary.
Retain the candidate-bound host report posted by `release_host --issue N` as an
issue comment, carrying the run id and manifest SHA-256. The approver links that
comment in the environment approval comment. Reports are review evidence, not
machine authorization; issue comments outlast Actions artifact retention.

### Automated and external host acceptance

Every release requires native package acceptance on the advertised matrix:
macOS Apple Silicon, Linux x86_64/aarch64 and Windows x64. Publish supported OS
versions and Linux runtime requirements; do not imply Intel macOS or Windows
ARM64 support. Verify install, launch/version identity, upgrade, uninstall,
recorded-version back-out and preservation of unrelated/stable installations.
Test corruption, unsafe extraction and unsupported-host refusal paths as well.

Hosted platform runners perform every check they can genuinely exercise; they
are not assumed to support virtualization. Remaining checks run through the
provided single command on provisioned VMM-enabled hosts before Stage C approval.
Real backend execution must be tested on appropriately provisioned native hosts,
not simulated as release qualification. Credential substitution is MSB's trusted
upstream behavior and is not a release gate (this deliberately narrows the
required oracles in ADR-0062 for this pipeline); the live oracle still checks the
guest sees only a placeholder. Live inference is an opt-in, advisory host check
requiring interactive operator consent and the operator's own existing global
credential; it never changes the required MSB verdict. Process-absence cleanup
cannot be verified through any supported MSB API and is reported but advisory,
while private-state and catalog/volume cleanup gate.
Establish acceptance for every claimed platform/backend combination before first
support. Package installation support and platform/backend live support are
separate claims; a passing installer cannot establish backend qualification.
MSB, the default backend, is the required working-backend baseline for this
pipeline. SBX failure or unavailability does not block publication when required
MSB acceptance passes. This keeps release delivery dependent on the supported
default rather than an alternative backend. Report SBX results separately and
do not claim verified SBX support for cells without successful acceptance.
Repeat applicable live tests for backend/runtime, credential, installer
or host-integration changes and periodically to detect environmental drift.
Routine releases need not repeat unchanged human OS prompts or every historical
matrix cell. Reviewed test selection must be explicit in the release summary;
unknown relevance requires the affected live checks, not an automatic exemption.
Current-package checks always run; unavailable required hosts block publication.

This ADR owns release selection, currency and failure policy for this Python
pipeline upon acceptance and activation. Preserve real-observation and safe
transcript-handling requirements from [ADR-0062](0062-live-cross-platform-qualification-matrix-and-transcript.md).
Required checks block publication; periodic live checks run at least quarterly,
and relevant changes invalidate previous live acceptance. No release waiver is
provided. Ordinary unit/integration, security and dependency checks remain
required; successful mocks are never presented as successful native execution.

### Stable and preview releases

Expose a prerelease choice, consistent with the version: prerelease identifiers
require prerelease publication, and inconsistent input fails. Explicitly mark
prereleases as not latest; stable releases normally become latest. An explicit
make-latest choice permits a stable maintenance release without advancing that
pointer. Prevent an older stable version from accidentally displacing a newer
latest release. No release-please integration is required initially; it may later
provide version/changelog preparation without changing this pipeline.

### One installation command per supported platform

GitHub Releases is the only ACQ download store (third-party backends retain their
upstream distribution routes). Publish consistently named
`install.sh` for macOS/Linux and `install.ps1` for Windows, plus platform archives.
The stable quickstart uses GitHub's `/releases/latest/download/` asset URLs;
release notes provide exact-version commands for reproducibility, previews and
rollback. No per-release README version-editing PR is necessary. During Bash
coexistence, the generic latest link continues to mean stable Bash: Python
previews use explicit version links until the separately approved default flip.

Resolve the installer once. It embeds its exact version and archive hashes and
fetches only that version's packages; never resolve latest again mid-install.
Verify hashes before safe extraction or execution. Use one user-scoped archive
installation method with bundled Python/dependencies, not npm/Git/package-manager
auto-selection for ACQ itself. No system Python, Node.js or Git Bash is needed
merely to install the Python implementation.

With consent, install the pinned supported backend if absent; diagnose incompatible
existing versions instead of replacing them silently. Configure PATH with consent,
provide access in the invoking/current shell where technically possible, and
otherwise give exact session-refresh guidance. Offer credential setup and run
readiness checks plus a real sandbox/inference smoke test. Human security prompts,
virtualization enablement and reboots cannot be wished away: report installed,
ready, or blocked accurately with a resume command. Do not report working
inference when credentials or live tests were deferred.

Preserve explicit-version and offline installation, preview isolation and
back-out. Keep an ownership receipt with installed version, source, platform and
installation paths. GitHub's existing release metadata and release-note URLs,
consistent asset names and the explicit-version entry point are sufficient for
a future version-selection UX; no custom catalog or automatic updater is needed.
Ordinary ACQ operation never updates itself or accesses release discovery.

## Trust, consequences and limitations

The quickstart trusts GitHub HTTPS, the official release repository, protected
workflows and authorized maintainers. An embedded checksum detects an archive
that differs from the selected installer, not compromise of both. Neither latest
nor a versioned Release URL is an independently authenticated immutable root.
Accept moving stable discovery for interactive setup; retain exact pins for
automation and qualification. Provide download/inspect and standard independent
provenance/signature verification guidance for users needing stronger assurance.
The Stage C Sigstore signature is the selected release signature. Authenticode
and Developer ID/notarization are not performed for these platform binaries;
platform signing remains a separate future decision under ADR-0068.

Benefits are one VMM-host check command per relevant host, ordinary artifacts and
permissions, fewer manual failure points and one user setup command per platform.
Costs include provisioning native hosts, maintaining real package acceptance,
and accepting GitHub/maintainer custody. GitHub Releases guarantees neither
permanence nor protection from a fully compromised administrator; offline
retained packages support recovery.

NIST mappings describe least privilege, change authorization, testing, integrity
and supplier management; they are not an ATO claim.

## Transition and open decisions

The merged workflow is the single publisher for Python previews; it has not yet
made a release. Keep Bash releases independent until an explicit default-change
decision. A future interactive version manager is optional and not a release
blocker. Broader differing-version upgrade, back-out, uninstall and
unsupported-host acceptance remains a known limitation, not a publication block.

## Links / tracking

- Publication work: GSA-TTS/agentic-coding-quickstart#738 and GSA-TTS/agentic-coding-quickstart#742.
- [Qualification policy](0062-live-cross-platform-qualification-matrix-and-transcript.md),
  [signing](0068-release-signing-scaffolding.md) and
  [release setup](../howto/release-gate-setup.md).

AI-assisted implementation; human review remains required.
