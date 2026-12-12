---
title: "Use one automated pipeline for ACQ releases and installation"
description: "Replace bespoke preview approval and OCI distribution with build-once acceptance and GitHub Releases"
status: proposed
tier: 2
date: 2026-12-12
last_updated: "2026-12-12"
decision_makers: ["Bret Mogilefsky", "Peter Burkholder (reviewer)"]
category: deployment
nist_controls: ["AC-6", "CM-3", "SA-11", "SI-7", "SR-3"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/adr/0075-manual-python-preview-publisher.md", "docs/adr/0062-live-cross-platform-qualification-matrix-and-transcript.md", "docs/adr/0068-release-signing-scaffolding.md", "docs/howto/release-gate-setup.md", "install.sh", "install.ps1"]
---

# ADR-0081: Use one automated pipeline for ACQ releases and installation

## Context and decision drivers

ACQ needs an understandable release process and one setup command per supported
platform. The important guarantees are publishing the packages actually tested,
explicit maintainer authorization, trustworthy download verification, working
native installation and clean recovery. Operational simplicity is itself valuable:
maintainers must be able to explain and operate the safeguards.

[ADR-0075](0075-manual-python-preview-publisher.md) addressed those goals through
separate freeze and publication dispatches, evidence and ledger commits, an
independently configured approval tuple and tightly constrained source-history
deltas. Much of that complexity was self-inflicted by storing release approval
in a particular commit topology, rather than attaching acceptance to a build run.
The earlier, unmerged ADR-0080 proposal added OCI envelopes, catalogs, referrers
and another publication destination. Multi-language installers do not require
OCI: all can download and verify ordinary HTTPS archives.

This proposal replaces that design with commonly used GitHub Actions, GitHub
Releases and native package acceptance. It does not claim the replacement is
implemented, activate publication, change repository settings or authorize the
Python default flip. ADR-0075 remains historical and operative until an accepted
replacement is implemented and deliberately activated. The independent stable
Bash release line remains unchanged during that transition. The target is the
Python replacement's release pipeline, initially for explicit previews and later
for stable Python releases after the separately approved default flip. This
proposal neither replaces Bash's publisher nor releases both implementations
through one new workflow.

## Considered options

- Retain ADR-0075 and later add the proposed OCI distribution: stronger bespoke
  evidence bookkeeping, but a large operational and maintenance burden.
- Use a single build/test/publish workflow and Release assets: conventional,
  understandable and sufficient for the selected trust model.
- Introduce release-please, package registries and package-manager routes now:
  useful future conveniences, not prerequisites for reliable installation.

## Proposed decision

### One authorized command, one workflow run

An authorized release maintainer selects a version and a full source SHA on
protected main; the current main SHA is the default. One command dispatches the
main-owned workflow, follows that exact run and returns success only after
publication is confirmed. Use ordinary GitHub CLI dispatch/watch operations;
any small wrapper supplies convenience, not a new approval or evidence protocol.
The workflow definition runs from protected main; the selected source must be
reachable from main. A unique dispatch correlation value identifies the run to
watch, rather than guessing from the newest run. It is an operational identifier,
not authorization or package identity.

The maintainer command shows the resolved source, version and release channel
before dispatch. Dispatch is authorization to publish if required checks pass;
there is no routine second approval click, evidence transcription or promotion
dispatch. An administrator-configured release environment restricts deployment
to main; an explicit maintainer authorization check restricts dispatch actors,
since workflow dispatch permission alone is broader than release authority.
Use a small explicit allowlist of GitHub numeric user IDs in the protected
workflow definition, checked against the initiating and rerunning actors before
privileged jobs. This needs no team-membership token or separately maintained
per-release configuration. Changes to the allowlist, workflow and permissions
retain protected-branch review. Optional
second-person environment approval is a separate policy choice, not the default.

Any wait longer than 30 seconds must visibly report progress: run URL, current
stage or queued state and elapsed time, with updates at least every 30 seconds
even while no stage changes. Monitoring and jobs have bounded timeouts. Failure,
cancellation, required-check skips and an inability to confirm publication are
nonzero outcomes with an actionable explanation, never a silent or optimistic
pass. A monitoring failure does not imply the remote run stopped; report its URL
and require inspection before retrying.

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
required acceptance results, downloads only the selected same-run artifacts and
verifies their identities and expected hashes. It never rebuilds, repackages or
signs tested files. Scoped publication and attestation permissions remain separate
from ordinary checks; provenance identifies origin, not approval or correctness.

Publication creates the version tag at the selected source SHA, uploads the exact
files to a draft Release, checks the complete asset set and publishes it with
GitHub-generated release notes. Serialize release publication, including stable
latest selection. Refuse existing tags/releases and asset replacement; a failed
attempt may leave a tag or draft for explicit reconciliation. Preserve original
files and logs, never silently overwrite or retry partial publication. The final
result includes the Release URL, source, version, hashes and acceptance summary.
Retain the compact acceptance report as a versioned Release asset beyond Actions
retention, bound to the tested package hashes and the workflow run.

### Qualification without an approval ledger protocol

Every release requires native package acceptance on the advertised matrix:
macOS Apple Silicon, Linux x86_64/aarch64 and Windows x64. Publish supported OS
versions and Linux runtime requirements; do not imply Intel macOS or Windows
ARM64 support. Verify install, launch/version identity, upgrade, uninstall,
recorded-version back-out and preservation of unrelated/stable installations.
Test corruption, unsafe extraction and unsupported-host refusal paths as well.

Real backend execution, credential handling and inference must be tested on
appropriately provisioned native hosts, not simulated as release qualification.
Establish acceptance for every claimed platform/backend combination before first
support. Package installation support and platform/backend live support are
separate claims; a passing installer cannot establish backend qualification.
Repeat applicable live tests for backend/runtime, credential, installer
or host-integration changes and periodically to detect environmental drift.
Routine releases need not repeat unchanged human OS prompts or every historical
matrix cell. Reviewed test selection must be explicit in the release summary;
unknown relevance requires the affected live checks, not an automatic exemption.
Current-package checks always run; unavailable required hosts block publication.

This deliberately proposes replacing ADR-0062's per-candidate ledger obligations
with automated package acceptance and change-sensitive live acceptance. Upon
acceptance and activation, this ADR owns release selection, currency and failure
policy for this Python pipeline, superseding ADR-0062's exact-candidate committed
ledger and release-waiver requirements for it. ADR-0062's real-observation and
safe transcript-handling requirements remain. No new release waiver is provided:
required checks block; periodic live checks run at least quarterly and relevant
changes invalidate previous live acceptance. This is not a waiver under current
policy. Implementation must update ADR-0062's status notes and the qualification
and release guides consistently before activation. Ordinary unit/integration,
security and dependency checks remain required; successful mocks are never
presented as successful native execution.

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
Platform signing policy under ADR-0068 remains distinct from GitHub provenance.

Benefits are one maintainer command, ordinary artifacts and permissions, fewer
manual failure points and one user setup command per platform. Costs include
provisioning native hosts, maintaining real package acceptance, and accepting
GitHub/maintainer custody rather than an independent evidence-authorization
protocol. GitHub Releases guarantees neither permanence nor protection from a
fully compromised administrator; offline retained packages support recovery.

No OCI store, npm distribution, custom signed approval schema or C/E/L/D
commit exception is required. NIST mappings describe least privilege,
change authorization, testing, integrity and supplier management; they are not
an ATO claim or a mandate for bespoke release machinery.

## Transition and open decisions

Keep this proposal and its implementation PR draft until the replacement is
operable and reviewed. Acceptance of this ADR proposes superseding ADR-0075's
release protocol; activation also requires guide/policy reconciliation, reviewed
workflow permissions and demonstrated native installation. Do not run both
publishers for the same channel. Keep Bash releases independent until explicitly
approved migration; accepting this ADR alone does not flip defaults.

Before activation, maintainers must select supported native runner hosts and
their owners, required platform-signing policy and release-actor authorization.
Those setup decisions are real prerequisites, not recurring evidence-copying
steps. A future interactive version manager is optional and not a release blocker.

## Links / tracking

- Previous unmerged ADR-0080 and research: [GSA-TTS/agentic-coding-quickstart#819](https://github.com/GSA-TTS/agentic-coding-quickstart/pull/819), closed in favor of this direction; the original branch is retained.
- Publication work: GSA-TTS/agentic-coding-quickstart#738 and GSA-TTS/agentic-coding-quickstart#742.
- [Historical publisher](0075-manual-python-preview-publisher.md),
  [qualification policy](0062-live-cross-platform-qualification-matrix-and-transcript.md),
  [signing](0068-release-signing-scaffolding.md) and
  [release setup](../howto/release-gate-setup.md).

AI-assisted proposal by OpenCode; human review and activation remain required.
