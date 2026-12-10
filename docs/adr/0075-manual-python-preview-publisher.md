---
title: "Freeze Python preview bytes before separately authorized publication"
description: "Manual main-bound RC assembly, isolated distribution and administrator-owned publication gates"
status: proposed
tier: 2
date: 2026-12-01
last_updated: "2026-12-10"
decision_makers: ["Bret Mogilefsky", "Peter Burkholder (approver)"]
category: deployment
nist_controls: ["AC-6", "CM-3", "CM-5", "SA-11", "SI-7", "SR-3"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/adr/0053-opt-in-python-prerelease-channel.md", "docs/adr/0068-release-signing-scaffolding.md", "docs/howto/release-gate-setup.md", "installer/assets.json"]
---

# ADR-0075: Freeze Python preview bytes before separately authorized publication

## Context and decision drivers

ADR-0053 authorizes an opt-in delivery design, not publication. The existing
builder produces nonpublished `rc.0` fixtures. Real previews need an immutable
source and byte identity, verified native evidence and administrator approval
without changing Bash's independent stable release line.

The maintainer authorized implementing the publisher and the Homebrew and npm
routes. This record proposes the implementation details; it does not claim
administrative custody, platform signatures or native qualification exist.

## Decision outcome

Use a separate manual-only workflow, dispatched from `main` with a full accepted
source SHA and an explicit `5.0.0-rc.N` version (`N > 0`). A local reusable
workflow executes at the dispatch commit; its `ref` input changes only checkout.
**Maintainer decision:** allow a later dispatch revision only when it descends
from the source and the complete tree delta is a content-only modification of
`docs/qualification-ledger.json`, an existing regular non-executable file.
That is the only file qualification recording writes, including accepted backend
versions. Check this with workflow-owned plain Git before source checkout, then
repeat it in Python. Missing history, unrelated revisions, other paths and ledger
type/mode changes fail closed. The ledger controls reviewed evidence, not payload.
Freeze the actual dispatch as required `builder_revision`, retain source/harness
identity and record `ledger_only_delta`. This makes build-context hashes describe
the unchanged builder even when qualification recording advances main. Build once, then freeze
the complete enumerated archives, installers, wheelhouses, provenance and route
artifacts. A SHA-256 manifest binds those bytes to the source SHA, pinned runtime
inputs, backend and Patterns revisions, and harness revision. Refuse existing
version/tag/package collisions, wrong checkout identity and non-main source.
Never silently rebuild or replace an already authorized candidate.

Default to no publication. A later explicit dispatch identifies the frozen build
run and manifest digest, and requires a version-specific confirmation and an
administrator-protected environment. A separate read-only `evaluate` job verifies
frozen assets, exact-byte approval, native evidence, qualification and attestations
without publication secrets or the protected environment. It seals a result bound
to source/version, manifest/routes/evidence/ledger/signing-policy hashes, the frozen
run and this evaluator's repository, workflow revision, run ID and attempt.
The protected `publish` job requires that successful job and its immutable result
artifact. It checks Actions run/job/artifact provenance and the trusted job-output
digest, then checks byte integrity without rerunning qualification under write
credentials. Missing approval, custody or evidence fails closed. This separates
build-time from approval-time identity and permits native testing of the exact
bytes eventually published. `rc.0` remains fixture-only and cannot enter this
publication path.

Use only the existing GitHub build-provenance action and ADR-0068 signing
families. Attest the frozen payload and manifest using the repository's workflow
OIDC identity. Optional platform signing happens before freezing, never after
native qualification. Azure Authenticode, Apple Developer ID/notarization and
checksum-signing custody, required signing policy and renewal are supplied by
administrators; no certificate, signer or approval identity is invented. Missing
required signing is a blocker, not a successful unsigned qualification.

Create the GitHub release as a prerelease with `make_latest=false`, bound to the
accepted SHA. Refuse preexisting tags/releases and uploads; never use clobber.
Do not change stable discovery, stable installer defaults, release-please,
the stable Homebrew formula, or npm's `latest` dist-tag. Partial publication is
reported as a failure requiring administrator reconciliation, not retried by
moving pointers or replacing bytes.

### Distribution

Generate `GSA-TTS/homebrew-tap`'s separate `acq-python` formula from immutable
versioned assets and recorded hashes. It exposes only `acq-python`, owns a
separate keg, and does not conflict with Bash's `acq`. Retain the prior formula
revision and archive/hash to reinstall a recorded preview version or uninstall
only the preview formula. Native Linux and Apple Silicon tests must verify this
contract before tap activation.

The maintainer clarified that npm installation is Git/GitHub-sourced, **not**
registry-published. There is no npm publish step, registry dist-tag or npm token.
Installations must pin the repository's full immutable commit SHA and verify its
relationship to the RC tag and frozen manifest. A tag alone is not immutable.
Use a separate npm prefix for preview coexistence; record the stable source SHA
and prefix before installation and remove only preview-owned commands on back-out.

**Maintainer decision:** use a dedicated packaging commit/tag, not a change to
the stable root package. Freeze a separate Git repository whose root is the
preview package, including the offline assets, source/manifest binding and
recorded packaging commit. Its versioned `v5.0.0-rc.N-npm` tag is created/pushed
only by the explicitly confirmed, administrator-gated real-publish step. The
dry run supplies a Git bundle for inspection and native install tests of exactly
that commit. Users install from the full packaging SHA in a separate npm prefix;
the RC packaging tag is a discovery aid whose target must match that SHA.
The packaging commit is generated by the publisher, not misrepresented as a
maintainer-authored source commit. Tag collision or failed publication blocks
completion; no force-push or replacement is allowed.

Tap write credentials, protected-environment
reviewers, signing policy and ledger publication authority are administrator
prerequisites. Generated formula/package artifacts alone establish none of them.

### Evidence and qualification

For each claimed installer/npm platform (Windows x64, Linux x86_64/aarch64,
Apple Silicon macOS) and Homebrew platform (the supported POSIX platforms),
collect native install, upgrade, recorded-version back-out, package identity,
Bash preservation and offline-completeness observations. Bind transcripts to
the frozen manifest digest, source, runtime, backend, Patterns and harness
revisions. Map live sandbox/inference/substitution observations to every required
Tier-3 platform/backend cell under ADR-0062. Blocked or skipped observations
never count as passes; waivers require existing explicit approval rules.

Hosted CI can assemble/hash, inspect package contents, validate gates, run offline
install checks and evaluate committed evidence. Native hosted Windows/Linux and
Apple Silicon runners can record installation observations when actually run;
cross-build inspection is not native evidence. Live backend/inference and host
security-policy checks need appropriately provisioned native hosts and human
credential/approval custody. A manifest is integrity evidence, not completeness
or qualification by itself.

## Alternatives and consequences

Automatic publishing or publishing from the migration branch would collapse
integration, evidence and authorization. Rebuilding at publication would break
the native evidence's byte binding. Both are rejected. Registry publication is
not the authorized npm route. A separate npm prefix permits coexistence, but the
dedicated packaging ref preserves the stable Git-source/root-package contract.

Manual freeze/review/publish costs an extra dispatch and native test cycle.
Freeze/test candidate C, merge its reviewed ledger entries as L, then dispatch
publication from main L with source C and the unchanged frozen manifest. Entries
must still name C, not L. The frozen builder identity remains the original freeze
dispatch; publication validates its own dispatch separately without rewriting
tested bytes. A non-ledger advance requires a newly frozen/tested candidate.
Arbitrary independent builder revisions and rebuilding at publication are rejected.
Unequal frozen builder/source identities require complete local Git history for
verification; offline npm routes carry a sealed provenance bundle for that case.
Older manifests without `builder_revision` are rejected, not migrated; they
exist only as unpublished fixtures so far.
This design keeps administrator privileges out of ordinary builds and leaves stable Bash
independent. Failed or unavailable native cells and custody remain visible
publication blockers, even when local fixture tests pass.

## Links / tracking

- GSA-TTS/agentic-coding-quickstart#742 and GSA-TTS/agentic-coding-quickstart#738.
- [Channel decision](0053-opt-in-python-prerelease-channel.md),
  [signing scaffold](0068-release-signing-scaffolding.md),
  [qualification](0062-live-cross-platform-qualification-matrix-and-transcript.md).

AI-assisted design by OpenCode; human publication approval remains separate.
