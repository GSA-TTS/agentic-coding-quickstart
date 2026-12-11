---
title: "Use OCI as the canonical store for Python preview distribution"
description: "Phases 2 and 3: digest-pinned GHCR storage of frozen Phase 1 bytes and optional direct OCI installers"
status: proposed
tier: 2
date: 2026-12-10
last_updated: "2026-12-11"
decision_makers: ["Bret Mogilefsky", "Peter Burkholder (approver)"]
category: deployment
nist_controls: ["AC-6", "SR-3", "SI-7", "CM-3", "SA-11"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/adr/0068-release-signing-scaffolding.md", "docs/explorations/780-ghcr-sigstore-distribution.md", "docs/howto/release-gate-setup.md", "installer/assets.json"]
---

# ADR-0080: Use OCI as the canonical store for Python preview distribution

## Context and decision drivers

Python previews need a canonical digest-addressed store independent of npm and
installer language, without rebuilding native-tested payloads. The
[research note](../explorations/780-ghcr-sigstore-distribution.md) distinguishes
measurements, owner documentation and unverified experiments. GHCR supports OCI,
but no registry-enforced write-once-tag control or permanent availability guarantee
was verified. Digest identity, protected approval and recovery remain separate concerns.

This record builds on ADR-0075 Phase 1 (GSA-TTS/agentic-coding-quickstart#780).
Phase 1 owns frozen Release archives/npm tarballs, approval evidence retrieval,
the C→E→L→D topology and narrow publication-dispatch exception. Here **C** remains
the original frozen candidate, **E** its independently pinned approval commit,
**L** the reviewed ledger commit and **D** the publication dispatch; the **pinned
tuple** remains E's full SHA, exact version-specific path and raw-byte SHA-256.
Those contracts are not duplicated or changed by OCI promotion. The ADR-0075 file
link can be added after Phase 1 merges; this branch does not carry a copy.

Stable Bash, explicit preview opt-in, isolated prefixes/kegs, Homebrew's Release
URL/hash route and main-bound qualification remain unchanged. This is local
non-sensitive development distribution, not an ATO or permission to publish.
The detailed design is **proposed**, pending Peter Burkholder's approval and
the unresolved custody/activation choices below.

## Decision outcome

Bret Mogilefsky's decisions of 2026-12-10, scoped into separate records on 2026-12-11:

1. **OCI is the long-term canonical store for Python preview/release artifacts.**
   It supports independently reimplemented installers in other languages and
   repositories, including PowerShell `iex`, without making npm the distribution root.
2. **Public provenance and approval records may enter permanent public Sigstore
   records**, since the ecosystem repositories are public. This is not approval
   to disclose secrets, PII or unreviewed transcripts.
3. **Repository admins own package creation, public disclosure and the digest
   catalog.** Workflow signatures do not replace their approval.
4. Phase 1 ships Release assets first under ADR-0075. Phases 2–3 move the **same
   frozen payload bytes**, not new builds. No npm registry publication or `latest`
   dist-tag is introduced. A signature alone never authorizes publication.

## Phase progression

```mermaid
flowchart LR
    F["Frozen native-tested archives and npm tgz"] --> P1["Phase 1: Release assets - ADR-0075"]
    P1 -->|Same payload bytes| P2["Phase 2: Digest-pinned OCI in GHCR"]
    P2 -->|Fetch approved digest and verify before use| P3["Phase 3: Optional OCI installers"]
    P2 -.-> M["Release assets remain identical-byte mirrors"]
```

### Phase 2: Canonical GHCR storage of the same frozen bytes

Upload the **same archive/tarball bytes**, not a rebuilt candidate. Seal the OCI
envelope (config, layers, manifest and optional index) before approving its digest.
Native evidence binds payload hashes; separate envelope verification proves those
bytes are embedded unchanged. Preserve original freeze attestations and separately
attest OCI promotion, never relabeling it as the original build. Release assets
remain identical-byte delivery mirrors for npm/installers/Homebrew; OCI becomes
the catalog's canonical storage identity. Phase 1 need not wait for this envelope.

#### v3 source and proposed distribution layout

The normative [Docker SPEC-v3](https://github.com/docker/sandbox-kit-spec/blob/2f6134bccc54f1e8ba3f618bb8df3191618b0b7e/docs/spec/SPEC-v3.md)
§§1, 9.3–9.4 and 10 defines **one ordinary OCI image**, with
`application/vnd.oci.image.manifest.v1+json`,
`application/vnd.oci.image.config.v1+json` and filesystem layers: **no kit-specific
media type or `artifactType`**. Compact JSON lives in
`vnd.docker.sandbox.kit.descriptor`; schema-version, capabilities and built-by
annotations accompany it. Sources stage at `/usr/share/sandbox/kit/<stem>/kit.yaml`
and `kit.dockerfile`. Workloads carry rootfs/launch config; mixins carry overlay
deltas. Sets pin constituent manifest digests. Annotation metadata is self-asserted,
not approval; index readers must fall back to platform manifests. Bulk belongs
in layers (descriptor warning above 64 KiB, error above 512 KiB), without wall-clock timestamps.

The [v3 publishing guide](https://github.com/docker/sbx-kits-contrib/blob/b062aa67d51d13e5073e48ffa7603a8a840a4b19/PUBLISHING.md)
uses one `docker.io/sbx/<kit>` image name rather than separate kit/image
repositories. Version/rolling tags point to one build; this is Docker's convention,
**not a requirement for acq rolling/default tags**. The spec does not prescribe
Sigstore referrer types, approval predicates or GHCR fallback. Patterns' current
`hybrid/v1` kit schema and provider-input-bundle/v3 are different contracts.

**Proposed distribution envelope, not executable v3-kit conformance:**

| Element | Design |
|---|---|
| Name | Admin-selected `ghcr.io/gsa-tts/acq-python-distribution`, explicit version pointer and independently cataloged `@sha256:<manifest-or-index-digest>`. No rolling preview/default tag. |
| Manifest/config | Ordinary OCI image manifest/config, no `artifactType`, executable entrypoint or installation hooks. Optional index for independently sealed platform manifests only. |
| Content | Filesystem tar layers (`application/vnd.oci.image.layer.v1.tar+gzip`) containing unchanged archives, `.tgz`, manifests/checksums under `/usr/share/acq/distribution/<version>/`. Deterministic paths/modes/order/timestamps; selective platform layout requires review. |
| Metadata | Standard source/version/license annotations; no generated wall-clock value. Keep preview/route hashes distinct from OCI manifest/index hashes. Seal every descriptor byte before catalog approval. |
| Kit boundary | No forged `vnd.docker.sandbox.kit.*` annotations on an archive store. A genuine workload/mixin needs actual descriptor/staged sources and conformance tests; importing frozen bytes is allowed, rebuilding is not. |
| Evidence/signatures | Original file/build attestations plus separately attested OCI promotion/compact approval. Disclosure-reviewed evidence may have a separate referrer. Referrers attach by `subject` digest, not payload-manifest rewrite. |

This aligns storage with v3's ordinary image/filesystem shape without calling
installer archives rootfs overlays. The research spike's generic
`application/vnd.gsa.acq.preview.v1` ORAS artifact/raw layers/empty config is **not
a v3 kit** or the selected envelope. Whether a genuine kit is required remains
an admin decision; either approved wrapper must preserve the payload bytes.

#### Attestation discovery and catalog integrity

Use native OCI 1.1 referrers when proven; support the Distribution tag-schema
fallback `sha256-<subject-hex>` when the API is unavailable. This differs from
legacy Cosign `.sig`/`.att` tags. Serialize fallback-index writers, preserve
existing entries and exported bundles, and test discovery with pinned verifiers.
GitHub attestations remain the initial signer, not two mandatory signing systems;
Cosign keyless is an explicit open choice. Compact approval binds the Phase 1
approval and OCI digest only after authorization; signing cannot create approval.

Tags are **pointers, never identity**. Admins own a protected, reviewed
version→digest catalog, mirror retention and competing-writer policy. The
no-overwrite publisher refuses existing versions, tag/digest mismatches and
uncertain 403/5xx/timeout responses. HEAD→PUT is not atomic; workflow concurrency
does not constrain all admin/PAT writers. Partial Release/GHCR/tap writes require
reconciliation without replacement. Catalog freshness/rollback need explicit policy.

#### Admin activation, verification and rollback

Add OCI transport/catalog integration around the existing frozen evaluator and
protected publisher without weakening Phase 1 source/native/signing gates. Admins
must inspect namespace ownership, permit package creation, link the package to
the publisher repository, explicitly select public visibility (not inherited from
source visibility), narrowly grant publisher Actions write access and limit other
writers. Retain payloads, referrers, disclosure-reviewed evidence, catalogs,
original/promotion attestations and offline mirrors together. No implementation
or organization setting is changed by this documentation.

Approved scratch acceptance must prove media-type support, exact-byte archive
recovery, anonymous public pull, redirect policy, manifest/index hashes,
referrers/fallback and verifier negatives. Test competing writers, unknown remote
state and partial publications, not just successful pushes. Keep prior catalog
digests and Release mirrors; disable OCI promotion or use the prior approved
Release delivery on failure. Never move a version mapping or delete evidence
to make retry succeed. These live checks are not claimed complete.

### Phase 3: Optional direct OCI installers

Reimplement transport/verification in PowerShell `iex` and non-npm clients,
potentially in other repositories. Fetch the approved catalog digest and verify
manifest/config/layer hashes, contained-file hashes and signer/source policy
**before execution or extraction**, then perform bounded safe extraction. ORAS
is transport, not a Sigstore verifier; npm cannot install an OCI manifest as a
tarball. No custom cryptography or unverified verifier bootstrap is allowed.
The installer entrypoint itself must be independently trusted before `iex`
executes it; later payload checks do not authenticate a downloaded bootstrap script.

Opt-in resolver and offline bundle/root inputs belong in the relevant installer
interfaces (`install.sh`, `install.ps1` and future clients). Keep Release delivery,
separate prefixes/commands, receipts, back-out, signing and qualification. Admins
approve cross-repository signer identities, catalog custody, egress, verifier/root
bootstrap/renewal and retention before each activation. Platform Authenticode,
Apple notarization and WDAC/AppLocker are not replaced by Sigstore.

Live native and disconnected acceptance must prove verification precedes
execution, tamper/wrong identity/stale catalog/unsafe paths refuse and stable
installations survive. Revert opt-in transport to prior approved Release bytes
and digests, not mutable tags. Phase 3 is optional and blocked on Phase 2 plus
independent trust-bootstrap acceptance; no installer implementation is claimed here.

## Security impact and consequences

| Control | Phase 2/3 impact |
|---|---|
| SR-3 | Pinned suppliers/verifiers and retained original provenance; OCI transport does not qualify source. |
| SI-7 | Independently approved digests and signer policy before execution; neighboring checksums/tags are insufficient. |
| CM-3 | Admin-owned catalog, protected promotion, no-overwrite and explicit partial-write reconciliation. |
| SA-11 | Native exact-byte acceptance plus refusal/race/tamper tests for each new transport. |
| AC-6 | Read-only evaluation/build, scoped publication credentials and no secrets in public records. |

These are mappings, not completed assessments or FedRAMP/ATO claims. Public
Rekor/provenance/approval disclosure is accepted, but secrets, PII, internal
hostnames and unreviewed native transcripts are prohibited. Public package
visibility cannot simply be reversed; deleting payloads cannot erase permanent
transparency records. Digests protect integrity, not availability or freshness.

Phase 2 needs job-scoped `packages: write` with repository `GITHUB_TOKEN`, package
linkage and explicit Actions access. Attestation steps need `id-token: write` and
`attestations: write`; inspect the pinned action's storage-record behavior before
granting `artifact-metadata: write`. Build/evaluate inherit no write permissions.
Outside Actions, use only necessary PAT-classic package scopes (`read:packages`
for private reads, `write:packages` for approved publishing), not default
`delete:packages`. Test public client pull without personal tokens. Tap privileges
remain separate; no npm publishing token is introduced.

Current network rules do not generally authorize GHCR/Sigstore. Admins must
approve proxy allowlisting for `ghcr.io`, observed HTTPS blob redirects and the
pinned signing/verifying configuration's OIDC, Fulcio, Rekor, CT/TSA and TUF
endpoints. Typical names include `token.actions.githubusercontent.com`,
`fulcio.sigstore.dev` and `rekor.sigstore.dev`; derive the complete list from
actual configuration/traces, not speculative wildcards. Retaining GitHub
attestations does not waive review. No allowlist/token/workflow is changed here.

OCI enables multi-language installer independence but adds envelope identity,
verifier bootstrap, retention/referrer races and multi-service partial state.
Transport does not dissolve qualification, source/builder checks or refusal-path
testing. Installed trees may mutate despite immutable stored blobs; no global
no-bytecode performance penalty follows from the storage decision.

## Open questions for Bret Mogilefsky and Peter Burkholder

1. Confirm `acq-python-distribution` or another GHCR namespace. Is the ordinary
   distribution-image envelope sufficient, or is a genuine v3 workload/mixin
   required? Which capabilities/platforms and layer selection would it expose?
2. Use GitHub attestations only or also Cosign keyless? Name owners for predicate
   schema, signer/ref/source policy, verifier/root bootstrap and rotation. Is a
   controlled transfer station acceptable for offline Windows?
3. Set retention/mirrors/deletion authority, catalog freshness/rollback and
   reconciliation across Releases, GHCR, evidence and referrers. What recovery
   guarantee is required if a registry digest disappears?
4. Confirm organization creation/visibility/Actions permissions, signing/redirect
   endpoints and platform-signing policy. Who approves each phase's activation
   and cross-repository installer trust?

This proposed record durably tracks these decisions and Phase 2/3 pickup
conditions; no infrastructure activation or public issue is assumed. Phase 1
evidence-exception/custodian decisions remain solely in ADR-0075.

## Alternatives and links / tracking

- Release-only forever: simpler transport, but not the decided long-term OCI
  canonical store and multi-language direction.
- Direct OCI everywhere immediately or two mandatory signers: rejected as
  premature bootstrap/transport complexity; Phase 1 provides bounded first delivery.
- Generic ORAS raw-file artifact as a v3 kit: rejected as a conformance claim;
  storage experiments do not establish kit semantics.
- Builds on ADR-0075 Phase 1 (GSA-TTS/agentic-coding-quickstart#780), not a
  supersession. The Phase 1 approval retrieval/topology/sequence diagrams belong there.
- [Signing scaffold](0068-release-signing-scaffolding.md) and
  [research experiments/sources](../explorations/780-ghcr-sigstore-distribution.md).

AI-assisted documentation by OpenCode; human approval and live phase acceptance
remain separate from this documentation change.
