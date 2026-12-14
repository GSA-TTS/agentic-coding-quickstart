---
title: "Freeze Python preview bytes before separately authorized publication"
description: "Phase 1 frozen Release assets, independently pinned approval evidence and administrator-owned publication gates"
status: superseded
tier: 2
date: 2026-12-01
last_updated: "2026-12-14"
superseded_by: ["docs/adr/0081-simple-github-release-pipeline.md"]
decision_makers: ["Bret Mogilefsky", "Peter Burkholder (approver)"]
category: deployment
nist_controls: ["AC-6", "CM-3", "CM-5", "SA-11", "SI-7", "SR-3"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/adr/0053-opt-in-python-prerelease-channel.md", "docs/adr/0068-release-signing-scaffolding.md", "docs/howto/release-gate-setup.md", "installer/assets.json"]
---

# ADR-0075: Freeze Python preview bytes before separately authorized publication

> **Superseded (2026-12-14):** [ADR-0081](0081-simple-github-release-pipeline.md)
> replaces this never-used publisher design with the simple single-run release
> pipeline. Approving and merging the pull request that carries both changes
> affirms this supersession. The implementation described below is historical
> only; its workflow, scripts, tests, and guide were retired without publishing
> a release.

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
The frozen-builder guard allows a later builder revision only when it descends
from the source and the complete tree delta is a content-only modification of
`docs/qualification-ledger.json`, an existing regular non-executable file.
That is the only file the frozen source/builder exception permits, including accepted backend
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

### Phase 1 distribution

**Maintainer decision, 2026-12-11:** publish frozen archives and a conventional
npm `.tgz` as versioned GitHub prerelease Release assets. Generate the tarball
once before route sealing and native acceptance; freeze its hash, guard, manifests
and original build attestations. There is no Git packaging repository, commit,
bundle or npm packaging tag, and no npm registry publication, dist-tag or token.
The ordinary RC release tag remains a discovery pointer, not byte identity.

Generate `GSA-TTS/homebrew-tap`'s separate `acq-python` formula from immutable
versioned assets and recorded hashes. It exposes only `acq-python`, owns a
separate keg, and does not conflict with Bash's `acq`. Retain the prior formula
revision and archive/hash to reinstall a recorded preview version or uninstall
only the preview formula. Native Linux and Apple Silicon tests must verify this
contract before tap activation.

An independently trusted pre-install guard checks the local `.tgz`'s approved
hash, attestation/workflow/source policy and manifest binding **before npm can
execute lifecycle scripts**. Verify the guard itself against independently
trusted metadata; a neighboring guard/checksum is not a trust anchor. Missing
verifiers or evidence fail closed. Require a new separate prefix before invoking
npm on the verified local tarball. Retain offline assets, version/source checks,
receipts, stable-prefix isolation and recorded-version back-out. Record the stable
source SHA/prefix first; remove only preview-owned commands. Stable defaults stay
unchanged; independently acquired verifier/root policy is required for activation.

Tap write credentials, protected-environment
reviewers, signing policy and ledger publication authority are administrator
prerequisites. Generated formula/package artifacts alone establish none of them.

### Evidence and qualification

**Chosen proposed retrieval contract:** commit reviewed exact-byte evidence at
`docs/preview-approvals/<version>/evidence.json` on protected main, with an explicit
admins CODEOWNERS rule and required code-owner review. Independently protected
configuration pins the approval commit **E** (full lowercase 40-hex SHA), exact
version-derived path and raw-byte SHA-256 (64 lowercase hex): the **pinned tuple**.
Store the tuple, not evidence JSON, in administrator-owned configuration. Retrieve
the blob by plain Git object read at E, never a mutable branch, worktree, dispatch
checkout or reserialized JSON. Only admins with independent review may change
the tuple; authors and workflows cannot self-authorize. This is not configured today.

Freeze and natively test candidate **C**; commit its evidence as docs-only **E**,
then reviewed qualification ledger entries as **L**; dispatch publication from
**D** on main. Require C ancestor of E, E ancestor of L, and L ancestor of or equal
to D. E and L are distinct; D may equal L. E and D must be reachable on protected
main at dispatch. Ledger entries name C and the original frozen manifest, never E/L/D.

The publication guard compares complete **C..D endpoint trees**, not a first-parent
commit range. Separating E and L does not hide evidence from that delta. Permit
exactly a content-only modification of the existing regular `100644` ledger and
addition of the one authorized version-specific evidence path. Evidence must be
absent at C, a regular `100644 blob` at E and D, and byte-identical at E and D.
E's parent-to-E delta contains only that addition; L's parent-to-L delta changes
only the ledger, with its type/mode preserved. No directory/wildcard allowance,
source, workflow, builder, other evidence or executable change is permitted.
Future candidates freeze prior evidence history and allow only their own new path.

Implement this narrow **publication-dispatch exception** in workflow-owned
pre-checkout Git and the publisher source guard. Keep `preview_provenance.ledger_delta`
unchanged for original frozen source/builder provenance and manifest binding.
Preserve complete-history, ancestry, plain-Git and ledger type/mode checks. D is
promotion, not a replacement builder; no tested bytes or attestations are rewritten.

```mermaid
flowchart LR
    subgraph MAIN["Protected main - ancestry order"]
        C["C: Frozen native-tested candidate"] --> E["E: Docs-only evidence - admins CODEOWNERS"]
        E --> L["L: Reviewed ledger commit"] --> D["D: Dispatch - may equal L"]
    end
    C -.-> DELTA["Compare C and D endpoint TREES - not commit range"]
    D -.-> DELTA
    DELTA --> ALLOW["Only modify docs/qualification-ledger.json and add one evidence file"]
    ALLOW --> EXACT["docs/preview-approvals/VERSION/evidence.json - same blob at E and D"]
    subgraph FROZEN["Frozen-builder guard - unchanged"]
        S["Original source"] -->|Ancestor of builder| B["Original frozen builder"]
        B --> G["Source and builder endpoint TREES - ledger-only delta"]
        S -.-> G
    end
    C -.->|Retains original source, builder and manifest binding| G
```

Before any write, verify protected main/ref, complete unmodified history, C/E/L/D
ordering, reachability, pinned tuple and exact tree/type/mode constraints. Resolve
E's path with `ls-tree` and read the blob with `cat-file`, excluding replacement
objects/grafts, external diff and text conversion. Hash raw bytes **before parsing**;
require the authorized digest and D's blob equality. Bind E/path/digest, C, original
builder, manifest/routes/ledger/signing-policy hashes in the read-only evaluator's
sealed result. The publisher verifies it without qualification under write credentials.

Fail closed on E not ancestral to D or not on main, missing/shallow history, wrong
path, missing/non-blob/symlink/executable evidence, digest mismatch, mutation at D
or any extra delta path. New bytes require a newly reviewed E/digest tuple and
the same checks. Review disclosure before publishing evidence; compact approval
predicates bind its digest without putting native transcripts in permanent logs.

```mermaid
sequenceDiagram
    actor A as Admin
    participant M as Protected main
    participant F as Freeze workflow
    participant N as Native evaluators
    participant Q as Evaluate job - read-only
    participant P as Publish job - protected environment
    participant R as Release assets
    A->>F: Freeze candidate at C
    F-->>N: Frozen bytes, manifest and build attestation
    N-->>A: Native tests recorded for C and frozen bytes
    A->>M: Commit docs-only E with admins CODEOWNERS review
    A->>M: Commit reviewed ledger L naming C
    Note over A,M: Protected main order C then E then L then D - D may equal L
    A->>Q: Independently reviewed pinned tuple - E SHA, exact path, raw-byte SHA-256
    A->>M: Dispatch from D on protected main
    M->>Q: Complete history and dispatch identity
    Q->>M: Plain git ls-tree and cat-file object read at pinned E
    M-->>Q: Raw evidence blob bytes
    Q->>Q: Check main reachability, C/E/L/D order and exact narrow tree delta
    Q->>Q: Keep frozen source/builder guard and manifest binding unchanged
    Q->>Q: Hash before parsing and require E/D blob equality
    alt E not ancestor or digest mismatch or extra path
        Q-->>A: Abort - no publish and no writes
    else All evaluation checks pass
        Q-->>P: Sealed identity-bound result and frozen bytes
        Note over P: Scoped write credentials - no qualification here
        P->>P: Verify result identity, approval pins and byte integrity
        alt Result or byte verification fails
            P-->>A: Abort before any write
        else Publisher verification passes
            P->>R: Publish frozen Release assets without overwrite
        end
    end
```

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
not the authorized npm route. Git binary packaging is rejected in favor of frozen
tarballs, avoiding binary Git history and a dedicated packaging publisher. A separate
npm prefix permits coexistence without changing the stable root package.

Manual freeze/review/publish costs an extra dispatch and native test cycle.
Freeze/test C, record E and L, then dispatch from D with source C and the unchanged
frozen manifest. The frozen builder identity remains the original freeze dispatch;
publication validates D separately. An advance outside the narrow publication
exception requires a newly frozen/tested candidate. An unchanged ledger-only
publication guard is infeasible with E on main; an independent approvals ref is
not chosen because it adds custody/protection and changes the required topology.
Arbitrary independent builder revisions and rebuilding at publication are rejected.
Unequal frozen builder/source identities require complete local Git history for
publisher verification; npm authenticates the entire frozen tarball before execution
rather than carrying a Git provenance bundle.
Older manifests without `builder_revision` are rejected, not migrated; they
exist only as unpublished fixtures so far.
This design keeps administrator privileges out of ordinary builds and leaves stable Bash
independent. Failed or unavailable native cells and custody remain visible
publication blockers, even when local fixture tests pass.

## Implementation, activation and rollback

**Phase 1 implementation: offline implementation and tests on this PR.** The workflow separates
read-only `evaluate` from protected `publish`; `scripts/preview_evaluation.py`
binds source/version, manifest/routes/evidence/ledger/signing-policy hashes, frozen
run and evaluator repository/revision/run/attempt, then verifies same-run Actions
job/artifact provenance and trusted job-output digest. That digest is not a signature.
The evidence-in-a-variable plumbing is replaced by plain Git object retrieval from
the independently pinned E/path/digest tuple; `PREVIEW_LEDGER_COMMIT` also pins L.
Both publication dispatch guards enforce the narrow C→E→L→D exception, independently
of the unchanged frozen-builder ledger-only guard. The evaluator result binds these
pins and the original builder. Local real-Git tests exercise authorization of the
unchanged candidate after E/L/D, negative history/type/digest/delta cases and guard
mutations; native qualification is explicitly synthetic in that regression.
The npm tarball is generated once during freeze, before route sealing, with its
identity/hash in the outer manifest and route seal and the existing attestation
subjects. Its embedded payload-only manifest avoids recursive hashing. Git packaging
commits/tags/bundles and the packaging credential are removed. The guard verifies
independently approved manifest bytes, tarball digest and package identity before
npm can run lifecycle scripts, requires a new separate prefix and records ownership.
Default verification requires GitHub attestations; explicit offline digest-only
mode warns and records its weaker assurance, never silently falls back. Release
publication verifies the read-only handoff and refuses existing identities before
writes; tap inspection checks formula identity/current SHA before Release creation.
Offline refusal and mutation tests and a tiny real-npm lifecycle fixture cover these
boundaries. No live Actions publication, native acceptance, independent verifier/root
custody or administrator activation is claimed.
Freeze and npm payload enumeration include the recovery assets from
`installer/assets.json`; regression checks run the builder's checksum enumerator
and retain exact-set rejection. The Homebrew formula writes a formula-owned preview
receipt at the launcher root, suppressing bytecode without changing ordinary installs.
An offline formula-style install/launch check uses the real launcher and installed-byte
recorder, including a no-receipt negative control; it is not native Homebrew acceptance.

**Required regression before activation:** use real local Git trees and the publisher
path to freeze C once, record E then L, and publish the ORIGINAL candidate from D
without rebuilding. Assert unchanged builder/manifest/payload hashes and freeze
attestations. Refuse E not ancestral to D or not on main, digest mismatch,
post-authorization mutation, wrong type/mode and extra C..D delta paths. Prove
separate E/L fails the old publication check, while frozen-builder checks still
reject evidence additions. Native exact-byte install/upgrade/back-out, tampered
tarball/guard, wrong workflow/source, missing verifier, occupied prefix and partial
release/tap refusal paths remain required. The local evidence/dispatch regression
is implemented; it does not establish native acceptance or freeze attestation execution.

Admins must configure the main-only protected publication environment/reviewers,
independently reviewed variables for the pinned tuple and manifest/routes/signing
policy, required evidence CODEOWNERS, scoped release/attestation and tap permissions,
verifier/root custody and disclosure review. **No GHCR permission is needed in
Phase 1.** Retire packaging-only token usage only after checking other consumers;
do not delete shared credentials or existing refs as part of implementation.

On partial Release/tap failure, halt, preserve frozen bytes and remote state, and
require separately authorized reconciliation without overwrite. Disable promotion
and reinstall the prior approved preview in its own prefix/keg, preserving Bash;
never silently rebuild or fall back to unverified Git packaging.

### Security impact

SR-3: pinned suppliers/verifiers, original provenance and reviewed distribution.
SI-7: independent exact-byte approval and verification before execution.
CM-3: admin-owned pins, protected promotion and explicit partial-write reconciliation.
SA-11: native acceptance and required negative/no-rebuild regressions. These are
design mappings, not completed assessments or ATO claims. Public records must
contain no secrets, PII or unreviewed transcripts; platform signing is not replaced
by GitHub provenance. Administrator custody and unavailable native cells remain blockers.

### Open questions and forward compatibility

Bret Mogilefsky and Peter Burkholder must accept the narrow publication-only
exception and name the custodian/independent reviewers for evidence and pinned
values before activation. This proposed record tracks those remaining decisions.

An earlier, unmerged ADR-0080 proposed later OCI distribution of the same frozen
bytes. That proposal was withdrawn in favor of ADR-0081's simpler Release-only
direction. No OCI layout, catalog or installer activation was adopted; GHCR setup
is not a prerequisite for this historical Phase 1 design.

## Links / tracking

- GSA-TTS/agentic-coding-quickstart#742 and GSA-TTS/agentic-coding-quickstart#738.
- [Channel decision](0053-opt-in-python-prerelease-channel.md),
  [signing scaffold](0068-release-signing-scaffolding.md),
  [qualification](0062-live-cross-platform-qualification-matrix-and-transcript.md).

AI-assisted design by OpenCode; human publication approval remains separate.
