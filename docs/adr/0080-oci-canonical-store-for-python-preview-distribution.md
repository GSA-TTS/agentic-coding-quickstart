---
title: "Use OCI as the canonical store for Python preview distribution"
description: "Release-first delivery of frozen Python archives and npm tarballs, followed by digest-pinned OCI storage"
status: proposed
tier: 2
date: 2026-12-10
last_updated: "2026-12-10"
decision_makers: ["Bret Mogilefsky", "Peter Burkholder (approver)"]
category: deployment
nist_controls: ["AC-6", "SR-3", "SI-7", "CM-3", "SA-11"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
supersedes: ["0075 (in part: Git-sourced npm packaging and evidence storage)"]
related_files: ["docs/adr/0075-manual-python-preview-publisher.md", "docs/adr/0068-release-signing-scaffolding.md", "docs/explorations/780-ghcr-sigstore-distribution.md", "docs/howto/release-gate-setup.md", "installer/assets.json"]
---

# ADR-0080: Use OCI as the canonical store for Python preview distribution

## Context and decision drivers

Review of the manual publisher exposed three one-way-door problems: putting roughly 118 MB of binary packaging assets
under an orphan Git tag adds payload history to ordinary clones; exact-byte native evidence can exceed the 48 KB Actions
variable limit; bespoke tag preflights do not establish server-enforced immutability.
The [research note](../explorations/780-ghcr-sigstore-distribution.md) separates measured behavior, documentation and unverified experiments.

The goal is to keep frozen, native-tested bytes and independent approval while removing Git as binary storage and reducing
dependence on npm. Stable Bash, explicit preview opt-in, isolated prefixes/kegs and the main-bound qualification contract remain
unchanged. This is local non-sensitive development distribution, not an ATO or permission to publish. The record is **proposed**
pending Peter Burkholder's approval of the detailed design and unresolved custody choices.

## Decision outcome

Bret Mogilefsky decided on 2026-12-10:

1. **OCI is the long-term canonical store for Python preview/release artifacts.** It fits the v3 kit direction, permits installers
   reimplemented and distributed in other languages/repositories (including the `iex` PowerShell installer), and reduces dependence on npm.
2. **The npm route may change from a Git-sourced install to a `.tgz`.**
3. **Public provenance and approval records may enter permanent public Sigstore records**, since the three ecosystem repositories are public.
4. **Repository admins own package creation, public disclosure and the digest catalog.** Workflow signatures are not substitutes for their approval.
5. **GO for the Release-tarball variant first:** frozen archives and a frozen npm `.tgz` as GitHub prerelease assets, an exact-byte
   evidence file whose SHA-256 is the authorized value instead of `PREVIEW_EVIDENCE_JSON`, and existing GitHub attestations.
   Structure it so the identical frozen bytes can later be pushed to `ghcr.io` as digest-pinned OCI artifacts without rebuilding.

This **supersedes ADR-0075 in part**, specifically its Git-sourced npm packaging decision and evidence-blob storage design.
Its build-once freeze, frozen-builder guard, evaluator/publisher separation, native evidence and approval gates remain.
The proposed evidence contract below narrowly extends only the later publication dispatch tree check; it does not extend the
frozen source/builder check. There is no npm registry publication: **npm `latest` is never touched**. Neither this decision nor
a successful signature authorizes a real release by itself.

## Phased design

The phases move the same frozen payload bytes through new transports, not new builds:

```mermaid
flowchart LR
    F["Frozen native-tested archives and npm tgz"] --> P1["Phase 1: Release assets"]
    P1 -->|Same payload bytes| P2["Phase 2: Digest-pinned OCI in GHCR"]
    P2 -->|Fetch approved digest and verify before use| P3["Phase 3: Optional OCI installers"]
    P1 -.-> X["Delete Git packaging bundle, commit, tag and tag probe"]
    P2 -.-> M["Release assets remain identical-byte mirrors"]
```

### Phase 1: Release archives, npm tarball and exact-byte evidence

Generate the conventional npm tarball once, before route sealing and native acceptance. Freeze the archives, `.tgz`, guard,
file/route manifests and original build attestations. Publish them as versioned prerelease assets with `make_latest=false`;
refuse existing release/tag/assets, never clobber or rebuild. Homebrew's separate `acq-python` formula remains release-URL/hash based initially.

**Chosen proposed retrieval contract:** store reviewed exact-byte evidence at
`docs/preview-approvals/<version>/evidence.json` on protected main, under an
explicit admins CODEOWNERS rule and required code-owner review. Independently
protected configuration pins the approval commit **E** (full lowercase 40-hex
SHA), that exact version-derived path and the raw-byte SHA-256 (64 lowercase hex),
not the evidence contents. Retrieve the blob by plain Git object read at E,
not from a worktree, mutable branch, dispatch checkout or reserialized JSON.
Only admins may change the tuple with independent review; authors/workflows cannot self-authorize. **Not configured today**.

**Topology and guard consequence:** `preview_provenance.ledger_delta`, called by
`preview_publisher.source_guard`, compares the complete endpoint trees at source
**C** and dispatch **D**, with renames disabled. It is not a first-parent commit
range or a check of only the latest commit. An evidence addition between C and D
appears in that tree delta even if E and ledger commit **L** are separate commits.
Pinning E does not remove that path. Choose a narrow publication-only exception,
not the infeasible unchanged check or a new approvals branch/ref:

- Freeze and natively test the original candidate at C before writing evidence.
  Commit its evidence as a separate docs-only E, then the reviewed qualification
  ledger entries as L; dispatch from D on main. Require C ancestor of E, E ancestor
  of L, and L ancestor of or equal to D. E and L are distinct; D may equal L.
  E and D must both be reachable on protected main at dispatch time. Ledger
  entries continue to name C and the original frozen manifest, not E, L or D.
- Permit exactly the ledger modification and the one authorized version-specific
  evidence addition in the C-to-D tree delta, never the approvals directory or a
  wildcard. The evidence path must be absent at C, a regular `100644 blob` at E
  and D, and byte-identical at E and D. E's parent-to-E delta must contain only
  this evidence addition; L changes only the existing regular `100644` ledger.
  Preserve all other ancestry, complete-history, plain-Git and ledger type/mode
  checks. No source, workflow, builder, other evidence path or executable change
  receives an exception. Future candidates freeze prior evidence history;
  each publication permits only its own new evidence path.
- Keep `ledger_delta` unchanged for original frozen builder/source provenance and
  manifest binding. Implement the publication exception as a separately reviewed
  dispatch check in both workflow-owned pre-checkout Git and the publisher's
  source guard. The original builder revision, freeze attestations and tested
  bytes stay unchanged; D is promotion, not a replacement builder.

Protected-main ancestry and the two endpoint-tree guards are separate checks:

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

**Publisher verification:** before any write, establish the protected main/ref
and complete unmodified Git history, C/E/L/D ordering and E's main reachability;
validate the pinned tuple and exact tree/type/mode constraints above. Resolve
E's path with `ls-tree`, then read that blob's raw bytes with `cat-file`, with
replacement objects/grafts, external diff and text conversion excluded as in the
existing provenance checks. Hash before parsing; require the authorized digest
and D's blob equality. Bind E, path, digest, C, original builder, frozen manifest,
routes, ledger and signing policy in the read-only evaluator's sealed approval
result; the publisher verifies it without qualification under write credentials.

Fail closed for E not ancestral to D or not on protected main, missing/shallow
history, wrong path, missing/non-blob/symlink/executable evidence, digest mismatch,
changed evidence at D after authorization, or any extra tree-delta path. Edits
cannot replace E's immutable blob: new bytes need a newly reviewed E/digest tuple
and the same checks. Only disclosure-reviewed evidence is publishable; compact
approval predicates bind its digest without permanent-log native transcripts.

Publication passes read-only evaluation and publisher verification before any write:

```mermaid
sequenceDiagram
    actor A as Admin
    participant M as Protected main
    participant F as Freeze workflow
    participant N as Native evaluators
    participant Q as Evaluate job - read-only
    participant P as Publish job - protected environment
    participant R as Release / GHCR
    A->>F: Freeze candidate at C
    F-->>N: Frozen bytes, manifest and build attestation
    N-->>A: Native tests recorded for C and frozen bytes
    A->>M: Commit docs-only E with admins CODEOWNERS review
    A->>M: Commit reviewed ledger L naming C
    Note over A,M: Protected main order C then E then L then D - D may equal L
    A->>Q: Independently reviewed protected pins - E SHA, exact path, raw-byte SHA-256
    A->>M: Dispatch from D on protected main
    M->>Q: Complete history and dispatch identity
    Q->>M: Plain git ls-tree and cat-file object read at pinned E
    M-->>Q: Raw evidence blob bytes
    Q->>Q: Check main reachability, C/E/L/D order, exact narrow tree delta
    Q->>Q: Keep frozen source/builder guard and manifest binding unchanged
    Q->>Q: Hash raw bytes before parsing and require E/D blob equality
    alt E not ancestor or digest mismatch or extra path
        Q-->>A: Abort - no publish and no writes
    else All evaluation checks pass
        Q-->>P: Sealed identity-bound result and frozen bytes
        Note over P: Scoped write credentials - no qualification here
        P->>P: Verify result identity, approval pins and byte integrity
        alt Result or byte verification fails
            P-->>A: Abort before any write
        else Publisher verification passes
            P->>R: Phase 1 - publish frozen Release assets without overwrite
            opt Separately approved Phase 2
                P->>R: Push same payload in sealed digest-pinned OCI envelope
            end
        end
    end
```

The separately trusted pre-install guard verifies the local `.tgz`'s approved hash, attestation/workflow/source policy and
manifest binding **before npm can execute lifecycle scripts**. Verify the guard itself from independently trusted release
metadata before executing it; a guard delivered beside an untrusted hash is not a trust anchor. Require a NEW separate prefix
before invoking npm on the verified local tarball. Preserve offline assets, package version/source checks, stable-prefix isolation,
receipts and recorded-version back-out. Signature verification must fail closed on missing tools/evidence, unlike the current stable
installers' optional attestation behavior; stable defaults stay unchanged. Independently acquired verifier/root policy is an activation prerequisite.

**Code boundary relative to the reviewed publisher:** remove
`scripts/preview_packaging.py`'s `git`, `bundle`, `publish` and CLI machinery,
generated `preview-npm.bundle`, `packaging.json`, packaging commit and
`v<version>-npm` tag. Rework `scripts/preview_routes.py:generate` to pack/seal the
tarball instead of importing/calling `preview_packaging.bundle`; replace its
Git-specific npm README/metadata. Rework `scripts/preview-npm-install.cjs`'s
`PACKAGING_SHA`/40-hex argument, Git URL and Git-only `--install-links=true`
behavior into verified local-tarball/digest inputs. Retain
`scripts/preview-npm/provenance.cjs`'s source/builder validation and audit its
tarball invocation; it is not the Git packaging publisher. Remove only the `v<version>-npm` probe from
`scripts/preview_collisions.py:check`, not the ordinary RC tag/release probes.
Remove `.github/workflows/python-preview.yml`'s packaging publication and
`PREVIEW_EVIDENCE_JSON` plumbing; adapt `scripts/preview_publish_gate.py:authorize`
to the pinned-file/digest contract and named ordered checks; add the narrow
publication dispatch check described above. These are future changes,
not implementation in this docs-only task.

Keep `preview_publisher.freeze`, `verify`, the source guard except its explicitly
reviewed publication dispatch delta check, original freeze
attestations, `preview_evaluation.verify_result`, `preview_tap.publish`,
qualification and route/native tests. The optional
`preview_routes.provenance_bundle` / npm `provenance.bundle` carries source
history for ledger-only builder verification: it is **not** the deleted packaging
bundle and stays unless its separate provenance contract is reviewed anew.

**Admin activation:** protect evidence/digest custody, promotion reviewers and retention; retain scoped tap credentials and
release/attestation permissions. Retire the packaging-only token use after checking its other consumers; do not delete shared
secrets or already-published refs as part of this change. GHCR package permission is not needed for Phase 1. Review signing-service
egress and public evidence before activation, even when retaining existing attestations.

**Required approval regression:** using real local Git trees and the publisher path, freeze C once, record native approval E
and ledger L, and publish that ORIGINAL candidate from main D without rebuilding. Assert unchanged original builder/manifest/payload
hashes and freeze attestations. Negatives must refuse E not ancestral to D or not on main, digest mismatch, post-authorization
mutation, wrong type/mode and extra C/D delta paths. Prove separate E/L still fails the old check and frozen-builder checks
still reject evidence additions. Required before Phase 1 activation; not implemented or claimed passing here.

**Verification and rollback:** native Windows, Linux x86_64/aarch64 and Apple Silicon install/upgrade/back-out must consume the
exact frozen tarball/archives and preserve Bash. Test tampered tarball/guard/evidence, wrong workflow/source, missing verifier,
occupied prefix and all release/tap refusal paths before any write. Compare frozen and delivered bytes. On failure halt promotion,
preserve partial state for admin reconciliation and reinstall the prior approved preview digest in its own prefix/keg;
never fall back to unverified Git packaging.

### Phase 2: Canonical GHCR storage of the same frozen bytes

Upload the **same archive/tarball bytes**, not a rebuilt candidate. Seal the OCI envelope (config, layers,
manifest and optional index) before approving its digest. Native evidence binds the payload hashes;
separate OCI-envelope verification proves those bytes are embedded unchanged. It does not relabel promotion
as the original build. Existing Release assets remain identical-byte delivery mirrors for npm/installers/Homebrew;
OCI becomes the catalog's canonical storage identity. Phase 1 need not block on an unfinished OCI envelope
or change approved payloads to add it later.

#### v3 source and proposed distribution layout

The accessible normative [Docker SPEC-v3](https://github.com/docker/sandbox-kit-spec/blob/2f6134bccc54f1e8ba3f618bb8df3191618b0b7e/docs/spec/SPEC-v3.md)
§§1, 9.3–9.4 and 10 says a kit is **one ordinary OCI image**, with `application/vnd.oci.image.manifest.v1+json`,
`application/vnd.oci.image.config.v1+json` and one or more filesystem layers; **no kit-specific media type or `artifactType`**.
Compact JSON lives in `vnd.docker.sandbox.kit.descriptor`; schema-version, capabilities and built-by annotations accompany it.
Sources stage at `/usr/share/sandbox/kit/<stem>/kit.yaml` and `kit.dockerfile`. Workloads carry a rootfs/launch config;
mixins carry overlay deltas. Sets pin constituent manifest digests. Annotation metadata is self-asserted, not approval;
index readers must fall back to platform manifests. Bulk belongs in layers (descriptor warning above 64 KiB,
error above 512 KiB), and wall-clock timestamps are prohibited.

The [v3 publishing guide](https://github.com/docker/sbx-kits-contrib/blob/b062aa67d51d13e5073e48ffa7603a8a840a4b19/PUBLISHING.md)
names one `docker.io/sbx/<kit>` image rather than separate `-kit`/`-image` repositories; version and rolling tags point
to one build. That is Docker's publishing convention, **not a requirement to create acq `latest` tags**. The spec does not
prescribe a Sigstore referrer type, approval predicate or GHCR attestation fallback. Those remain acq distribution policy.
Patterns' current `hybrid/v1` kit schema and provider-input-bundle/v3 schema are different contracts, not this OCI layout.

**PROPOSED storage envelope, not a claim of executable v3-kit conformance:**

| Element | Design |
|---|---|
| Name | Admin-selected `ghcr.io/gsa-tts/acq-python-distribution`, explicit version pointer and independently cataloged `@sha256:<manifest-or-index-digest>` identity. No rolling preview/default tag. |
| Manifest/config | Ordinary OCI image manifest and image config, no `artifactType`; no executable entrypoint or installation hooks. Optional index only for independently sealed platform manifests. |
| Content | Standard filesystem tar layers (`application/vnd.oci.image.layer.v1.tar+gzip`), containing unchanged frozen archives, `.tgz`, manifests and checksums under `/usr/share/acq/distribution/<version>/`. Deterministic path/mode/order/timestamps; selective platform layout is a reviewed choice. |
| Metadata | Standard source/version/license annotations; no wall-clock generated creation value. Keep `preview-manifest.json` and route hashes distinct from the OCI manifest/index hash. Freeze every descriptor byte before catalog approval. |
| Kit boundary | Do not forge `vnd.docker.sandbox.kit.*` annotations on a mere archive store. A later genuine workload/mixin must use the actual v3 descriptor, staged sources and conformance tests; importing frozen bytes is allowed, silently rebuilding them is not. |
| Evidence/signatures | Disclosure-reviewed evidence file or separate evidence referrer; GitHub attestation bundles bind exact file and OCI subjects. Referrers attach by `subject` digest; they do not rewrite the payload manifest. |

This aligns storage with v3's **ordinary image/filesystem** shape without misrepresenting installer archives as rootfs overlays.
The research spike's `application/vnd.gsa.acq.preview.v1` ORAS artifact with raw file layers and empty config is **not a v3 kit**
and is not the selected kit-compatible envelope. Confirm whether admins want this distribution image or a true v3 kit before
Phase 2; the payload can remain frozen whichever wrapper is approved.

Use native OCI 1.1 referrers when proven; support the Distribution tag-schema fallback `sha256-<subject-hex>` when the API
is unavailable. This is distinct from legacy Cosign `.sig`/`.att` tags. Serialize fallback-index writers, preserve entries
and exported bundles, and test discovery with the pinned verifier. Retain original file/build attestations; separately attest
OCI promotion and compact approval. GitHub attestations remain the initial signer, not two mandatory signing systems.
Cosign keyless is an explicit open choice.

**Immutability:** tags are pointers, never identity. GHCR has no verified write-once-tag control. Admins own a protected
reviewed version→digest catalog, mirrors and competing-writer policy. The no-overwrite publisher refuses existing versions,
tag/digest mismatches and uncertain 403/5xx/timeout responses; a HEAD followed by PUT is not atomic. Concurrency restricts
this workflow, not all admin writers. Stop and reconcile partial Release/GHCR/tap writes without replacement.

**Code/admin boundary:** add digest-catalog/OCI transport and publication around the existing frozen evaluator/publisher;
extend offline assets for bundles and independently trusted roots as needed. No further Git packaging deletion is needed
after Phase 1. Keep release/tap collisions, source/native/signing gates and Homebrew formula unchanged. Admins must permit
package creation, inspect namespace ownership, link the package to the publisher repository, explicitly choose public
visibility (not inherited from source visibility), grant only the publisher Actions write access, limit other writers,
and approve retention of payloads, referrers, evidence, catalog and offline mirrors together.

**Verification and rollback:** approved scratch testing must prove media-type acceptance, exact-byte archive recovery,
anonymous public pull, redirect policy, manifest/index hashes, referrers/fallback and verifier negatives. Test competing
writers, unknown remote state and partial publications, not just successful pushes. Retain the prior catalog/digests and
Release mirror; disable OCI promotion or use the prior approved Release delivery on failure. Do not move an existing
version mapping or delete old evidence to make a retry succeed.

### Phase 3: Optional direct OCI installers

Reimplement transport/verification in installers such as PowerShell `iex` and non-npm language clients, possibly in other
repositories. Fetch by approved digest, verify manifest/config/layer and contained-file hashes plus signer/source policy
**before execution or extraction**, and perform bounded safe extraction. ORAS is transport, not a Sigstore verifier;
npm cannot install an OCI manifest as a tarball. No custom cryptography or unverified verifier bootstrap is allowed.

**Code/admin boundary:** add opt-in OCI resolver and offline-bundle/root inputs to the relevant installer interfaces
(`install.sh`, `install.ps1` and future clients); keep existing Release delivery, separate prefixes/commands, receipts,
back-out, signing and qualification. No additional packaging-Git machinery exists to delete. Admins approve cross-repository
signer identities, catalog custody, egress, verifier/root renewal and retention before each activation.

**Verification and rollback:** live native and disconnected acceptance must prove verification precedes execution,
tamper/wrong identity/stale catalog and unsafe paths refuse, and stable installations survive. Revert the opt-in transport
to prior approved Release bytes/digests, not mutable tags. This phase is optional and blocked on Phase 2 plus independent
trust-bootstrap acceptance.

## Security impact and consequences

| Control | Design impact in all phases |
|---|---|
| SR-3 | Pinned suppliers/verifiers, original build provenance and reviewed distribution; OCI transport does not qualify the source. |
| SI-7 | Independently approved exact-byte hashes and signer policy checked before execution; a neighboring checksum or tag alone is insufficient. |
| CM-3 | Admin-owned evidence/digest catalog, protected promotion, no-overwrite and explicit partial-write reconciliation. |
| SA-11 | Native exact-byte acceptance and refusal/race/tamper tests remain mandatory in every new transport. |
| AC-6 | Read-only evaluator/build, scoped publication credentials and no secrets in public records. |

These are control mappings, not completed assessments or FedRAMP/ATO claims. Public Rekor/provenance/approval disclosure is
accepted; secret values, PII, internal hostnames and unreviewed native transcripts remain prohibited. Public package visibility
cannot simply be reversed; deleting payloads does not erase permanent transparency records. Digests protect integrity, not
availability or freshness. A protected catalog needs rollback policy and independent retention.

Phase 1 retains existing GitHub attestation permissions; Phase 2 adds job-scoped `packages: write` with repository
`GITHUB_TOKEN`, package linkage and explicit Actions access. Attestation steps need `id-token: write` and `attestations: write`;
inspect the pinned action's storage-record behavior before granting `artifact-metadata: write`. Build/evaluate do not inherit
write access. Outside Actions use only necessary PAT-classic package scopes (`read:packages` for private reads, `write:packages`
for approved publishing), never a default `delete:packages` scope. Public client pull must be tested without personal tokens.
Tap privileges remain separate; no npm publish token is introduced.

The current network rules do not authorize GHCR/Sigstore generally. Admins must approve proxy allowlisting for `ghcr.io`,
observed HTTPS blob redirects and the pinned signing/verifying configuration's OIDC, Fulcio, Rekor, CT/TSA and TUF endpoints
before the corresponding phase runs. Typical names include `token.actions.githubusercontent.com`, `fulcio.sigstore.dev`,
`rekor.sigstore.dev` and Sigstore root services; derive the complete list from actual configuration/traces, not speculative
wildcards. Retaining GitHub attestations does not waive the signing-network review. No allowlist, token or workflow is changed
by this record.

Release-first delivery removes binary Git bloat and the evidence-variable size trap with minimal new tools. OCI preserves
installer independence, but adds envelope identity, verifier bootstrap, registry retention/referrer races and multi-service
partial state. Platform Authenticode, Apple notarization and WDAC/AppLocker requirements are **not** replaced by Sigstore.
Installed trees may mutate even though stored blobs cannot; no global no-bytecode penalty follows.

## Effect on the five review findings

| btylerburton finding | Answer |
|---|---|
| Missing refusal-path tests | **Not dissolved.** Existing identity, 404, 403/5xx/timeout, wrong repository/package, race and partial-write tests remain; tap wrong-formula/existing-SHA tests and signature negatives are required. |
| Main-repo packaging tag | **Dissolved in Phase 1.** Delete `preview_packaging.bundle/publish`, packaging bundle/commit/tag metadata and the npm packaging-tag probe; freeze a `.tgz` instead. Existing published refs need separate deletion authority. |
| Evidence variable size | **Dissolved in Phase 1** by exact-byte file plus independently authorized digest, not by signing alone. Approval custody and validation stay; public custom predicates also have finite size limits. |
| Shared launcher `-B` regression | **Not affected.** Scope no-bytecode to preview/candidate or justify a measured exception; do not penalize stable startup for an installed-tree immutability assumption. The reported roughly 100 ms cost is reviewer evidence, not a new measurement. |
| Gate complexity | **Not dissolved.** Split `authorize` into named ordered checks; preserve source/builder, native evidence, waivers/freshness and signing policy. Independently refactor/justify `installed_matches`, `validate_candidate_runs`, `validate_tier3` and `ledger_delta`; maintained verification tools do not replace them. |

## Open questions for Bret Mogilefsky and Peter Burkholder

1. Approve the chosen protected-main C→E→L→D evidence contract, independently admin-pinned E/path/digest tuple and narrowly
   extended publication dispatch check (not the frozen builder check). Confirm independent reviewers and admin custody for
   both CODEOWNERS-reviewed evidence and protected pinned values; require the original-candidate/no-rebuild regression before activation.
2. Confirm a dedicated `acq-python-distribution` GHCR namespace, or choose another package. Is the ordinary distribution-image
   envelope sufficient, or must Phase 2 produce a genuine v3 workload/mixin? Which capabilities/platforms and layer selection
   contract would that kit expose? Do not claim conformance prematurely.
3. Use GitHub attestations only, or additionally adopt Cosign keyless? Who owns predicate schema, signer/ref/source policy,
   independent verifier/root bootstrap and rotation? Is a controlled transfer station acceptable for offline Windows?
4. Set retention, mirrors, deletion authority, catalog freshness/rollback and reconciliation policy across Releases, GHCR,
   evidence and referrers. What recovery guarantee is required if a registry digest disappears?
5. Confirm actual organization creation/visibility/Actions permissions, permitted signing/redirect endpoints and platform-signing
   policy. Who signs off each phase's activation and cross-repository installer trust?

These questions and Phase 2/3 pickup conditions are durable design tracking in
this proposed record; no infrastructure activation or public issue is assumed.

## Alternatives and links / tracking

- Keep Git packaging: rejected for binary history growth and npm coupling.
- Independently pin E on main with unchanged publication guard: infeasible; separate E/L commits still put evidence in the C/D tree diff.
- Put evidence on a separately protected approvals ref outside the guarded main tree: rejected for now. It would preserve the
  ledger-only dispatch check, but cannot meet E's main ancestry without merging evidence into that tree, and adds ref
  protection/custody/retention. The bounded exact-path/type/mode/digest exception changes a guard protecting future publications:
  explicit approval and regressions are required. It is not a general docs-delta allowance.
- Release-only forever: solves immediate storage problems, but not the decided long-term OCI canonical store and multi-language distribution direction.
- Direct OCI everywhere now or two mandatory signers: rejected for premature transport/bootstrap complexity. Phase 1 provides the bounded first delivery.
- Review context: GSA-TTS/agentic-coding-quickstart#780; ADR reservations: GSA-TTS/agentic-coding-quickstart#810 and
  GSA-TTS/agentic-coding-quickstart#731 use 0078, and GSA-TTS/agentic-coding-quickstart#801 uses 0079. Main `ad8a9d73`, all open PR
  ADR file lists, credential-stack branches and the historical crosswalk were checked on 2026-12-10; 0080 was unused.
  The crosswalk needs no new historical alias.
- [ADR-0075](0075-manual-python-preview-publisher.md),
  [ADR-0068](0068-release-signing-scaffolding.md), and the
  [research experiments and sources](../explorations/780-ghcr-sigstore-distribution.md).

AI-assisted documentation by OpenCode; human approval and live phase acceptance
remain separate from this documentation change.
