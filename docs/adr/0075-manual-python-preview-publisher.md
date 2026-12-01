---
title: "Freeze Python preview bytes before separately authorized publication"
description: "Manual main-bound RC assembly, isolated distribution and administrator-owned publication gates"
status: proposed
tier: 2
date: 2026-12-01
last_updated: "2026-12-01"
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
source SHA and an explicit `5.0.0-rc.N` version (`N > 0`). Build once, then freeze
the complete enumerated archives, installers, wheelhouses, provenance and route
artifacts. A SHA-256 manifest binds those bytes to the source SHA, pinned runtime
inputs, backend and Patterns revisions, and harness revision. Refuse existing
version/tag/package collisions, wrong checkout identity and non-main source.
Never silently rebuild or replace an already authorized candidate.

Default to no publication. A later explicit dispatch identifies the frozen build
run and manifest digest, and requires a version-specific confirmation and an
administrator-protected environment. Reverify frozen bytes and current evidence
before writes; missing approval, custody or evidence fails closed. This separates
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

Generate `@gsa-tts/agentic-coding-quickstart` at the explicit RC version with only
preview-named commands and publish exclusively under `python-preview`. Because
this authorized package name is shared with Bash, a global npm install replaces
the previous package; it cannot honestly promise simultaneous global package
coexistence. Record the installed Bash version first, preserve a separately
installed Bash route where coexistence is needed, and back out by reinstalling
that exact recorded Bash npm version. Package contents must include the frozen
offline payload and have no mutable downloads or implicit default flip.

Tap write credentials, npm authority and token scope, protected-environment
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
the native evidence's byte binding. Both are rejected. A new npm package name
would simplify coexistence but is outside the authorized route; the approved
same-name route therefore requires explicit replacement/back-out guidance.

Manual freeze/review/publish costs an extra dispatch and native test cycle. It
keeps administrator privileges out of ordinary builds and leaves stable Bash
independent. Failed or unavailable native cells and custody remain visible
publication blockers, even when local fixture tests pass.

## Links / tracking

- GSA-TTS/agentic-coding-quickstart#742 and GSA-TTS/agentic-coding-quickstart#738.
- [Channel decision](0053-opt-in-python-prerelease-channel.md),
  [signing scaffold](0068-release-signing-scaffolding.md),
  [qualification](0062-live-cross-platform-qualification-matrix-and-transcript.md).

AI-assisted design by OpenCode; human publication approval remains separate.
