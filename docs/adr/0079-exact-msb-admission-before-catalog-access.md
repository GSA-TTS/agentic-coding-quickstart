---
title: "ADR-0079: Exact MSB Admission Before Catalog Access"
description: "Bound MSB admission and select exact 0.8.4 artifacts without floating recovery"
status: proposed
tier: 2
date: 2026-12-05
last_updated: 2026-12-10
decision_makers: ["Bret Mogilefsky"]
category: architecture
nist_controls: ["CM-3", "SA-11", "SI-17", "SR-11"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
---

# ADR-0079: Exact MSB Admission Before Catalog Access

## Context and Problem Statement

The floor-and-defect-window policy in [ADR-0032](0032-msb-version-policy-and-migration-recovery.md)
admits unknown future migration behavior. Catalog access itself can migrate a
home, even for a listing. The catalog boundary begins at 0.7.11; 0.7.12 adds
protected state that can refuse down-migration. A binary rollback is not a
host-state rollback.

## Decision Drivers

- Refuse before catalog access, including direct Python adapter calls.
- Preserve historical admission without silently accepting new migration releases.
- Select exact artifacts and avoid executing downloaded installers.

## Considered Options

1. Keep a floor only: admits untested future catalogs.
2. Admit all 0.8.x through a numeric ceiling: incorrectly implies intermediate releases were tested.
3. Preserve historical admission through 0.7.7 and add exact 0.8.4: selected by the maintainer.

## Decision Outcome

Retain final 0.6.9 through 0.7.7, excluding known-defective 0.7.0–0.7.2.
Add exact final 0.8.4, not all 0.8.x. Bash and Python distinguish untested
versions from known-defective migration releases before catalog-opening calls.
Direct Python captured and foreground calls also check the gate.

Both installer families select the 0.8.4 bundles. Their pinned hashes were
cross-checked against GitHub's release asset digests and `checksums.sha256`.
Historical 0.7.3 remains the defect-fix threshold and 0.6.18 the rollback target;
floating `msb self update` is not an exact recovery mechanism. Upstream installers
support explicit version selection since 0.7.15, but acq retains verified bundles.

**Exact-code session qualification remains outstanding.** The platform rehearsals
below establish limited migration and recovery observations about the release
binaries, not qualification of this code, its SDK pair or foreground contract.
Admission remains a maintainer-selected candidate and this decision remains
proposed; existing ledger entries and historical transcripts are unchanged.
Offline tests prove selection and refusal wiring, not native runtime qualification.

## Consequences

Untested versions fail closed with `msb --version` as a non-catalog diagnostic.
There is no automatic downgrade of a migrated home. Stop all writers and take a
consistent backup of the MSB home before the first catalog-opening command with
0.8.4. Recovery means restoring a consistent pre-upgrade backup with its matching
binary, or using the migrating binary's upstream-supported recovery.

The stable installers require one stopped-writer/consistent-backup acknowledgement
before replacing any existing msb with exact 0.8.4, including successful legacy
catalog listings and rollback fallback. Refusal leaves that replacement path
untouched; fresh installs do not ask for an existing-home backup. Dry runs retain
the acknowledgement gate. Bash `confirm()` treats explicit `--yes` as consent
for ordinary installer gates and otherwise declines non-interactive requests;
PowerShell's `Confirm-Action` likewise accepts explicit `-Yes`. Neither consent
authorizes msb's separate interactive rollback-plan review.

Observed on macOS arm64 (a rehearsal with the verified 0.7.7 and 0.8.4 release
bundles in a throwaway home): the first catalog-opening 0.8.4 command migrates
the home (29 to 33 migrations) and keeps the sandbox, but `msb start` on a
sandbox created by 0.7.7 then refuses with "macOS legacy storage requires
explicit maintenance recovery". Recovery is an interactive
`msb self repair --sandbox NAME` that confirms twice (proceed, and that every VM
and legacy writer is stopped), estimates 4 GiB for one small sandbox, and leaves
the sandbox stopped; a later `msb start` then works and guest data written under
0.7.7 is intact. `--format json` is refused for this repair. A sandbox created
on 0.8.4 needs none of this. Restoring the pre-upgrade backup with its matching
0.7.7 binary also worked, and `msb self downgrade 0.7.7` driven by 0.8.4
succeeded in that home.

Observed on Linux x86_64 under WSL2 with KVM: the same 0.7.7 to 0.8.4 migration
advances 29 to 33 migrations, and the existing sandbox starts without repair.
The guest marker survives, and restoring the backup with 0.7.7 works.

Observed on Windows x64: the same migration advances 29 to 33 migrations and
the existing sandbox starts normally in a private home under the user profile.
If an ancestor of `MSB_HOME` grants Modify to another account, both start and
`msb self repair --sandbox NAME` refuse with "private storage grants access to
another account". An A/B/A rehearsal with the same binaries and path refused
with the inherited ancestor ACL, started with the ancestor hardened, and refused
again after restoring the ACL. Backup restoration with 0.7.7 preserves the marker.
The upstream owner acknowledged the report; upstream main already adds ACE detail
to the diagnostic. That source change is not evidence about the pinned bundle.

These observations do not qualify the SDK pair, exact-code session flow or
foreground contract. Several sandboxes at once, a running sibling VM, other
platforms and versions, and 0.9.x remain outside this qualification. No production
qualification or ledger acceptance is claimed.

## Links / tracking

- Native rehearsals R7–R9: GSA-TTS/agentic-coding-quickstart#787.
- Corrected platform discussion: GSA-TTS/agentic-coding-quickstart#801.
- Windows ancestor-ACL report: superradcompany/microsandbox#2284.

## Distribution gate

The separate Homebrew formula must carry the same version and three platform
digests before coordinated distribution. Moving the pin later cannot roll back
already-migrated host state. New releases require an explicit admission change
and fresh native qualification evidence.
