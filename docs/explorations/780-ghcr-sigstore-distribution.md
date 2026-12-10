---
title: "GHCR and Sigstore for Python preview distribution"
description: "Primary-source research and bounded experiments on OCI preview storage, provenance, evidence and native installation"
status: draft
tier: 3
last_updated: "2026-12-10"
keywords: [python-preview, ghcr, oci, sigstore, provenance, offline-installation, supply-chain]
related_files: ["docs/adr/0080-oci-canonical-store-for-python-preview-distribution.md", "docs/adr/0075-manual-python-preview-publisher.md"]
---

# GHCR and Sigstore for Python preview distribution

## Summary and recommendation

**Decision update, 2026-12-10:** Bret Mogilefsky chose OCI as the long-term
canonical Python preview/release store, allowed Git-sourced npm installation to
become a `.tgz`, accepted permanent public Sigstore provenance/approval records,
and assigned package creation, disclosure and digest-catalog custody to repository
admins. **GO for Release archives + frozen npm `.tgz` first**, exact-byte evidence
file plus independently authorized SHA-256 instead of `PREVIEW_EVIDENCE_JSON`,
and existing GitHub attestations; later publish the identical frozen bytes to
GHCR without rebuilding. The proposed phased design and remaining questions are
in [ADR-0080](../adr/0080-oci-canonical-store-for-python-preview-distribution.md),
which supersedes ADR-0075 in part. This note remains **tier 3 / draft** research;
the earlier recommendation and experiment transcript below are retained as history,
not competing authorization. No public package or release is authorized here.

**Evidence contract correction:** ADR-0080 now proposes protected-main evidence
commit E, separately admin-pinned by full SHA/path/raw-byte digest, followed by
ledger commit L and dispatch D for the original frozen candidate C. The retained
guard compares C/D endpoint trees, not first-parent commits: separating E and L
does not hide the evidence addition. The proposal therefore requires a narrow
publication-only exception for exactly the approved evidence path, verified as
an unchanged regular `100644` blob at E and D; the frozen builder guard remains
ledger-only. Original-candidate publication without rebuilding and negative
ancestry/digest/mutation/extra-path regressions are activation prerequisites, not
measured results. Earlier general file/locator recommendations below are research
history, not a claim that the unchanged dispatch guard supports this topology.

**v3 source correction:** the accessible normative
[Docker SPEC-v3](https://github.com/docker/sandbox-kit-spec/blob/2f6134bccc54f1e8ba3f618bb8df3191618b0b7e/docs/spec/SPEC-v3.md)
§§1, 9.3–9.4 and 10 defines ordinary OCI images with image config, filesystem
layers, compact `vnd.docker.sandbox.kit.descriptor` annotations and staged sources;
**no kit-specific media type or `artifactType`**. Docker's
[v3 publishing guide](https://github.com/docker/sbx-kits-contrib/blob/b062aa67d51d13e5073e48ffa7603a8a840a4b19/PUBLISHING.md)
uses one image name, not separate kit/image repositories. The generic ORAS
`artifactType`/raw-file examples below prove OCI artifact transport only, **not
v3 kit conformance**. ADR-0080 proposes an ordinary image-shaped distribution
envelope and explicitly leaves true workload/mixin semantics unresolved. The
spec does not prescribe Sigstore referrer/approval types or GHCR fallback.

Search provenance: inspected Quickstart docs/ADRs for `v3`, `oci`, `kit spec`,
`artifactType` and `ghcr`; inspected Patterns main's recursive tree, kit README
and provider-input-bundle/v3 schema (the latter is data-only discovery, not a kit
OCI contract); searched Docker code for v3/kit/OCI and artifactType; followed
`docker/sbx-kits-contrib` main's v3 migration pointer to its v3 README,
CONTRIBUTING and PUBLISHING, then to `docker/sandbox-kit-spec`. An attempted
`sbx-kits-contrib/spec/OCI-v3.md` returned 404; the discovered normative spec was
read successfully. No guessed media type is attributed to it.

### Original research recommendation (before the decision)

**Conditional go for a small hybrid spike; no-go for replacing every delivery route with OCI, or claiming GHCR makes tags immutable.** Store frozen preview payloads outside Git, optionally in GHCR; use the existing GitHub attestation policy, not a second mandatory Cosign signing system. Keep GitHub Release assets as the straightforward installer/npm/Homebrew delivery surface. GHCR is useful as a digest-addressed artifact store and mirror, but a Release-only tarball design also solves the two immediate storage problems with less new machinery.

The decisive facts:

- **Measured:** the reviewed build's `dist` is 117,953,982 bytes as an Actions ZIP, containing 118,528,163 bytes of release files. The largest individual archive is 38,198,399 bytes, comfortably below GHCR's documented **10 GB/layer, 10 minute/upload** limits. This belongs in artifact storage, not an orphan commit tagged in the main Git repository. [R1, G1]
- **Measured:** anonymous public GHCR manifest and blob downloads work with plain curl and SHA-256 verification. However, `/referrers/<existing-digest>` returned **404** for a public Homebrew package. Design for the OCI referrers **tag fallback**, not guaranteed native OCI 1.1 discovery. [E2, O1]
- **Documented:** GHCR supports OCI and ORAS documents arbitrary artifact push/pull to GHCR. **No registry-enforced tag-immutability setting was verified.** Digest identity prevents undetected replacement, not tag movement, deletion, equivocation between approved releases, or loss of availability. [G1, O1, O2]
- **Documented:** GitHub attestations already use public Sigstore for public repositories. Switching to Cosign does not introduce public Rekor for the first time, nor avoid its immutable-public-record implications. A custom Sigstore deployment is possible, but adds services, roots and policy ownership. [A1, S1]
- **Measured:** a real Cosign release's keyless bundle verifies offline with an independently obtained trusted root and exact identity/issuer. An initially wrong identity was rejected. This proves offline cryptographic verification is feasible, **not** that the current acq installers enforce it. [E4, S2]

**Smallest viable design (proposal):** freeze the existing file manifest, archives and a new npm `.tgz`; retain their exact hashes. Keep approval evidence as an exact-byte file in a reviewed durable location, with **only its digest** in administrator configuration. Generate an OCI image manifest with explicit `artifactType`, immutable layer digests and source annotation; freeze its bytes/digest before approval. Attest the OCI digest plus delivered file digests using the trusted workflow. Publish only from the protected environment, never rebuild, never install by tag alone. Export attestation bundles and trusted-root material with the offline asset set. Mirror identical archives/tarball on a GitHub prerelease; native routes keep their separate roots/commands. Attest a small custom approval predicate binding source, frozen file-manifest digest, OCI digest and evidence digest **after** authorized evidence validation. Signing a predicate does not replace that validation. [A2, A3, R2–R7]

Proceed only after a personal/scratch namespace proves generic-artifact attestation interoperability, tag fallback, offline installation and proxy behavior. An org admin must explicitly approve public package visibility, permissions and Sigstore policy. This note is AI-assisted research, **not an ADR, release authorization, FedRAMP determination or production approval**. Scope was expedited and read-only except this document and its requested copy; no GitHub/GHCR writes or commits occurred.

## Evidence conventions and scope

**D** = verified against owner documentation/source; **E** = directly observed experiment; **U** = unverified; **P** = proposed design/inference. All measurements are from 2026-12-10 UTC. Current preview source is `c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e`, inspected read-only in `780-fix`. Repository links below pin that revision, not a mutable branch. Findings were obtained from the first-party [PR comments API](https://api.github.com/repos/GSA-TTS/agentic-coding-quickstart/pulls/780/comments), filtered to btylerburton and that revision. No security-sensitive payloads or credentials were printed.

Official Sigstore/ORAS/Homebrew/npm sites sometimes failed transport; their owners' GitHub source docs were used instead. Several incorrect documentation paths returned 404 and were replaced by discovered paths. API connectivity temporarily failed and was reported before later successful requests. No `INDEX.yaml` exists in the output checkout; no index was created because authorization covers only this note.

## 1. GHCR: storage, access and lifecycle

| Question | Finding | Status/source |
|---|---|---|
| Non-container content | OCI Distribution is content-type agnostic. ORAS explicitly documents pushing `artifact.txt:application/vnd.unknown.layer.v1+txt` to GHCR. Use OCI image manifest media type `application/vnd.oci.image.manifest.v1+json`, a chosen artifact type and accurately typed file layers; these are not runnable container images. | D: G1, O1, O2; local layout E1 |
| OCI 1.1 fields | `artifactType` describes the artifact; `subject` attaches a referrer to a manifest digest. An empty OCI config and individual file layers are supported by ORAS. Artifact type is metadata, not a verification policy or executable contract. | D: O3; E1 |
| Actions authentication | Prefer repository `GITHUB_TOKEN`, job `packages: write`, associated package and permitted workflow access. Previously created unlinked packages can reject that token. Login with password stdin; never print token or put it in a URL. | D: G1, G2 |
| Outside Actions | GitHub documents **PAT classic**, `read:packages` for private pulls, `write:packages` for publishing, and `delete:packages` for deletion; SSO authorization may be necessary. Do not assume a fine-grained PAT works. Package permission must also permit the operation. | D: G1 |
| Visibility/linkage | First publication defaults **private**. Workflow-token publication links the workflow repository; the source annotation `org.opencontainers.image.source=https://github.com/OWNER/REPO` provides linkage. Matching the repository's name alone does not link it. A public source repo does **not** automatically make its package public. | D: G1, G2 |
| Inheritance | A pre-linked package normally inherits **access permissions, not visibility**. Post-publication linkage needs explicit inheritance selection. Org owners can disable automatic inheritance; package settings can grant Actions access separately. | D: G2 |
| Org prerequisites | Owner checks Settings → Packages → package creation visibility permissions, permits intended package creation, selects inheritance or narrowly grants publisher repository access, then package admin makes intended package public. Existing namespace ownership/access must be checked first. Actual GSA-TTS settings were not inspected. | D: G2; U: GSA-TTS configuration |
| Public disclosure | Once made public, a package **cannot be made private again**. Review payload and evidence for public disclosure before this one-way change. | D: G2 |
| Price | Public Packages use is free; inbound transfer is free. GHCR container storage/bandwidth are currently free, with at least one month's advance notice before policy change. No perpetual-price promise or unlimited-service SLA follows from that. Private general Packages quotas differ by plan. | D: G3 |
| Size | GitHub specifies **10 GB per layer** and **10 minute upload timeout**. A separate generic-artifact aggregate quota or distinct arbitrary-blob cap was not verified; conservatively keep every file layer below that limit and measure actual uploads. | D: G1; U: extra artifact-specific limits |
| Retention/deletion | Packages are not merely expiring Actions run artifacts. Admins can delete versions/packages under documented rules; public versions above 5,000 downloads require GitHub Support, and packages cannot ordinarily be deleted if any version exceeds that threshold. Restore within 30 days only if namespace/version is available. No permanent availability guarantee or automatic referrer-retention guarantee was verified. | D: G4 |
| Tags | OCI tags are human-readable pointers; write-once is not an OCI guarantee. GitHub recommends digest pulls to always get the same image. No first-party GHCR immutable-tag option was found in the reviewed settings docs. Treat tags as **mutable**, pending scratch write experiment. | D: O1, G1; U: GHCR write experiment |
| Referrers API | OCI requires fallback on 404; fallback index lives at `sha256-<subject-hex>`, and clients must maintain it. Concurrent fallback updates can lose entries. Live GHCR existing Homebrew digest returned 404, so native support is not established and was absent for this observed package. | D: O1; E2 |

**Anonymous curl does not mean zero HTTP authentication steps.** Public GHCR commonly issues a bearer challenge. A client requests a scoped anonymous bearer from `/token?service=ghcr.io&scope=repository:OWNER/PACKAGE:pull`, then fetches manifest and blobs with that bearer. No personal credential is required. The bearer is not a stable tarball URL or something to log. curl suffices for HTTP; parsing JSON/descriptors and checking hashes require a parser/hash tool (our experiment used Python standard library). Follow HTTPS redirects without forwarding credentials to unrelated hosts; enforce an approved host policy. Downloading manifests is not unpacking assets or verifying Sigstore. [G1, G2, O1, E2]

**Integrity versus permanence:** digest-pinned bytes cannot be changed without a hash mismatch under the SHA-256 assumption, but an administrator can delete them and a mutable tag can point elsewhere. A tag preflight is check-then-write, not atomic create-if-absent. GitHub workflow concurrency constrains that workflow, not every PAT/admin writer. Retain version→digest mappings in a protected reviewed catalog and offline mirror; serialize writers and refuse both existing identities and uncertain registry answers. GHCR does not dissolve collision refusal. [O1, G4, R5; P]

## 2. Sigstore and GitHub attestations

### Signing and verification policy

**D:** In GitHub Actions, `cosign sign --yes "$IMAGE@$DIGEST"` can use ambient GitHub OIDC (`id-token: write`), obtain a short-lived Fulcio certificate and publish signature material to the registry/transparency services. Typical non-reusable workflow identity is:

```text
https://github.com/GSA-TTS/agentic-coding-quickstart/.github/workflows/python-preview.yml@refs/heads/main
issuer: https://token.actions.githubusercontent.com
```

The identity is the **signer workflow**, not the person approving an environment, the package's registry namespace, or necessarily the checkout SHA. Reusable workflows change the signer identity; inspect the certificate and enforce the actual trusted workflow/ref, source revision and hosted-runner policy. Do not use the GitHub interactive-login issuer for Actions. [S3, A3]

**D:** `cosign attest --yes --predicate evidence-predicate.json --type "$PREDICATE_URI" "$IMAGE@$DIGEST"` signs an in-toto predicate about that subject. `cosign verify` checks signatures; `cosign verify-attestation --type "$PREDICATE_URI"` checks attestations. Keyless verification requires `--certificate-identity` (or restricted regex) and `--certificate-oidc-issuer`; useful additional flags constrain GitHub workflow repository/ref/SHA. Then separately validate expected predicate schema, exact source, evidence digest and qualification requirements. Arbitrary JSON assertions remain controllable by the signing workflow. [S2, S4, A3]

**D:** `actions/attest-build-provenance` v4 is a wrapper over `actions/attest`; upstream now recommends the latter for new implementations. Keep the repo's already SHA-pinned action for a minimal spike rather than silently upgrading. Registry mode needs a **single fully qualified subject name without tag**, e.g. `ghcr.io/OWNER/acq-preview`, and `subject-digest: sha256:...`, `push-to-registry: true`, registry login and `packages: write`. Attestation uses `id-token: write`, `attestations: write`; current generic action also documents `artifact-metadata: write` when creating its default storage record. A personal scratch repo should use `create-storage-record: false`; storage records are org-only. Inspect the exact pinned action's inputs and set that permission or disable the record explicitly. [A2, A4; R2 L118–129]

**D:** Verification choices:

```sh
# GitHub API attestation lookup is the default.
gh attestation verify "oci://$IMAGE@$DIGEST" --repo "$REPO" \
  --signer-workflow "$REPO/.github/workflows/spike.yml" \
  --source-ref refs/heads/main --source-digest "$SOURCE_SHA" \
  --deny-self-hosted-runners

# Registry bundle lookup, not the default:
gh attestation verify "oci://$IMAGE@$DIGEST" --bundle-from-oci \
  --repo "$REPO" --signer-workflow "$REPO/.github/workflows/spike.yml" \
  --source-ref refs/heads/main --source-digest "$SOURCE_SHA"

cosign verify "$IMAGE@$DIGEST" \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
cosign verify-attestation "$IMAGE@$DIGEST" --type "$PREDICATE_URI" \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

`gh` supports `--cert-identity`, `--cert-oidc-issuer`, `--signer-workflow`, `--signer-digest`, `--source-ref`, `--source-digest`, custom predicate type and trusted root. Its manual says OCI use needs registry authentication; generic-artifact anonymous verification must be tested rather than promised. Source shows digest retrieval uses `remote.Get`; registry bundles are selected by `application/vnd.dev.sigstore.bundle...` artifact type and parsed from the referrer's first layer. A raw evidence referrer will **not** become a GitHub attestation merely by attachment. [A3, A5 L48–120]

### Which system fits acq?

| Choice | Benefit | Limitation |
|---|---|---|
| Existing GitHub attestations | Existing pinned action, API lookup and workflow-specific `gh` policy; supports files and OCI subjects, custom predicates and exported bundles. Least additional signing machinery. | Needs gh for cryptographic verification; registry interoperability is a spike; public repo uses public Sigstore. API lookup adds GitHub dependency. [A1–A5, R2] |
| Cosign keyless | Registry-native signature/attestation tooling and explicit bundles/roots; usable outside GitHub attestation API; configurable private Sigstore components. | Adds a large tool binary, trust/configuration maintenance and potentially a second format/discovery policy. A plain signature is not GitHub SLSA provenance. [S1–S4, E3–E4] |
| Both mandatory | Cross-tool compatibility experiment is useful. | Two required signers/verifiers increase failure modes without automatically improving qualification or code trust. Not recommended for the first viable design. [P] |

**SLSA:** GitHub says artifact attestations provide **SLSA v1.0 Build Level 2**; vetted reusable workflows can provide isolation needed for Level 3. This repo's mutable, input-sensitive same-repo build/publish wiring is not demonstrated Level 3 merely because it calls a reusable workflow. Cosign signing alone does not establish a SLSA level. Also distinguish attesting a *promotion* from proving who built the original candidate: retain original freeze attestations; do not relabel publish-time promotion provenance as original build provenance. [A1, A3; R2 L82–129, L146–183; P]

### Public log and federal policy

**D:** Public-repository GitHub attestations use Sigstore's Public Good Instance and publicly readable immutable transparency records. Private/internal repositories use GitHub's private Sigstore instance, which has **no transparency log** and requires the appropriate GitHub plan. Merely making the GHCR package private does not change which signing service a **public source repository** uses. Rekor's documentation describes an immutable ledger and a public-instance 99.5% availability SLO. Never put secrets, internal hostnames, PII or unapproved native transcripts in a public predicate. [A1, A2, S5]

**D/P:** Cosign can use custom Fulcio/Rekor/CT and TUF or a manually administered trusted-root file. A private deployment is not a free drop-in checkbox for a public GitHub attestation action; it introduces certificate issuance, log operation, root rotation, OIDC trust, monitoring and availability ownership. If public immutable records are unacceptable, resolve policy before public signing; do not “solve” it with `--insecure-ignore-tlog` in a keyless production policy. [S1]

**P/U:** SR-3 is supported by controlled suppliers, pinned tools, auditable provenance and reviewed distribution; SI-7 by independently trusted hashes/signatures verified before execution; CM-3 by reviewed digests and protected promotion; SA-11 by actual native acceptance and refusal tests. These are design mappings, **not completed control assessments**. Neither GHCR nor Sigstore confers FedRAMP/ATO coverage; GSA's actual authorization, procurement and outbound-service policy need an admin/security determination. The repo describes local non-sensitive development, not an authorized hosted system, and its current endpoint allowlist does not include GHCR/Sigstore. [R15; A1]

### Offline and bootstrap verification

**D:** `gh attestation download FILE --repo OWNER/REPO` exports digest-named JSONL bundles. `gh attestation trusted-root` exports roots; offline verification supplies both `--bundle` and `--custom-trusted-root` with a **local file**. An `oci://` subject still needs a registry lookup even when a bundle is local; for a genuinely disconnected check, verify delivered files or a saved OCI manifest against an attestation containing that subject digest. Subject-name policy should be checked explicitly where saved-file and OCI names differ. Bundles do not prove today's repository-name ownership if names were reassigned. [A3, A6]

```sh
# Online preparation; keep bundle and root alongside approved bytes.
gh attestation download SHA256SUMS --repo "$REPO"
gh attestation trusted-root > trusted_root.jsonl
# Offline file verification (rename downloaded JSONL to a portable bundle filename).
gh attestation verify SHA256SUMS --bundle checksums.attestation.jsonl \
  --custom-trusted-root trusted_root.jsonl --repo "$REPO" \
  --signer-workflow "$REPO/.github/workflows/python-preview.yml" \
  --source-ref refs/heads/main --source-digest "$SOURCE_SHA"

# Cosign bundle verification; do not fetch a root from the same untrusted bundle.
cosign verify-blob SHA256SUMS --bundle checksums.sigstore.json \
  --trusted-root trusted_root.json --offline \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**Version caution:** commands above use Cosign **v3.0.2**, whose actual help exposes `--offline`, `--use-signing-config=false`, `--tlog-upload=false` and `--insecure-ignore-tlog`. Current main docs have changed to threshold/no-signing-config flags. Do not mix versions. Our synthetic local-key test alone disabled the log; the real keyless bundle test did not. Trusted roots must be obtained independently, distributed with version/expiry/rotation policy and updated before air-gap transfer; a root supplied by the artifact is not automatically authoritative. [E3–E4, S2]

**Current installers are weaker than the suggested strict policy.** `install.sh` hashes files and can pin SHA256SUMS, but skips cryptographic attestations when gh is unavailable/old or no attestation exists; invalid present attestations fail. `install.ps1` behaves similarly. Offline/local-directory source does not get a GitHub release repository identity, so bundle verification is not currently enforced by that path. `installer/assets.json` enumerates source/runtime/wheelhouse/launchers, not verifier binaries, bundles or roots. The preview routes' npm installer and provenance logic are Node scripts, not a Python installer module under `py-acq/src`; no `*install*.py` was found there. A proposed strict offline design must explicitly extend the asset set and trust-bootstrap story without changing stable Bash defaults. [R6 L1864–1895, L2122–2125, L2203–2209; R7 L1012–1045, L1220–1265; R3; R4 L47–103]

**Verifier requirements:** transport-only curl + parser + hash tool needs neither gh nor cosign. Signature/provenance policy requires **gh or cosign**, or an independently reviewed existing Sigstore verifier implementation. ORAS pulls files but is not a Sigstore verifier. Docker is unnecessary for generic OCI downloads. A thin package fetching and verifying a verifier would create a bootstrap trust problem; do not invent custom cryptography or execute an unverified verifier. Windows must have a supported verifier binary or do verification in a controlled transfer station before installation, with the assurance difference documented. [O2, A3, S2; P]

## 3. Existing mechanisms: replacements and limits

| Current mechanism | Proposed OCI/hybrid equivalent | What stays |
|---|---|---|
| Orphan npm packaging commit/tag in main Git | Produce a conventional npm `.tgz`, freeze its digest, upload as OCI layer and/or Release asset. Delete the Git packaging **mechanism**, not source history. | Source SHA and package version binding, file enumeration, offline npm assets, prefix guard. Changing the authorized Git-sourced route requires a new human decision. [R4 L50–88; R9 L83–100] |
| `PREVIEW_EVIDENCE_JSON` variable | Reviewed exact-byte evidence file; small protected configuration stores digest and locator, not transcripts. Optionally attach evidence as OCI referrer and attest a compact approval predicate. | Administrator approval must preexist the signature; transcript validation and exact-byte digest remain. File storage alone solves the 48 KB issue; GHCR is optional. [G5, R2 L161–175, R10 L40–52] |
| Bespoke remote tag/release/package refusal | OCI HEAD/resolution preflight, reject existing version mapping, unknown response or different digest; protected single writer and independently trusted digest catalog. | No verified GHCR atomic write-once tag primitive. Still needs refusal/race/partial-write tests and explicit reconciliation. Release/tap collisions remain in hybrid. [O1, R5] |
| Frozen `preview-manifest.json` SHA-256 | Keep it as a layer. **Add**, not equate it with, OCI manifest digest (hash of different JSON bytes). Freeze annotations/order/media types as well; default generated timestamps change OCI digests. | Original native-tested file hashes/context and original freeze attestations. Evidence attached after freeze must not rewrite tested manifest. [E1; R11 L84–127] |
| Three approval digests and source guard | Compact approval record binds source, original builder, file manifest, routes, evidence and OCI digest. | OCI cannot determine approved main ancestry, allowed ledger-only deltas, native platform outcomes, waiver freshness or custody. [R10 L16–147; R11 L52–61] |
| GitHub prerelease | Keep as user-facing version discovery and identical-byte mirror, `--prerelease --latest=false`. | Stable tags/defaults untouched; no ambiguous “latest preview” selection. No cross-service atomic transaction. [R2 L210–216] |
| Homebrew formula activation | Keep current release-URL formula initially; GHCR bottle transport is a later option using Homebrew's own bottle conventions. | Formula generation, checksums, keg isolation, tap optimistic update, native acceptance. [R4 L17–43; R12] |

### npm: OCI is not a native npm registry

**D/P:** npm supports a local gzipped package tarball or HTTPS tarball URL. An OCI manifest URL returns JSON, not a tarball; a GHCR blob URL requires bearer negotiation and can redirect. A one-line `npm install https://ghcr.io/v2/.../blobs/...` is therefore **not a verified supported route**, even though a pre-authenticated HTTP client can fetch the blob. npm does not negotiate ORAS discovery or verify a Sigstore predicate automatically. [N1 L89–111, O1, E2]

Options, smallest first:

1. **Preferred hybrid:** frozen `acq-python-preview-<version>.tgz` as a Release asset. A separately trusted guard verifies its authorized digest/attestation **before npm executes lifecycle code**, then `npm install --global --prefix NEW_PREFIX ./verified.tgz`. npm URL installation alone lacks that pre-execution policy.
2. **OCI transfer:** `oras pull ghcr.io/OWNER/acq-preview@sha256:... --output candidate`, verify trusted manifest/attestation and tarball, then npm installs the local tarball. Requires ORAS + gh/cosign at transfer time, not necessarily on the disconnected install machine.
3. **Thin npm package fetcher:** publish a distinct package that fetches platform artifacts and verifies them. Adds npm publishing authority, lifecycle/bootstrap/proxy dependencies, cache/error paths and offline staging; **not the smallest preview change**, and not authorized by this research. A distinct name avoids same-name global replacement but still needs coexistence tests.

The current guard creates a *new* prefix before running npm because lifecycle scripts run too late to prevent same-name stable replacement. Retain that ordering with either tarball route. GHCR does not fix it. Never change npm `latest`; this PR currently has **no npm registry publish or dist-tag**. [R13 L3–18; R9 L83–100; P]

### Homebrew, Windows and coexistence

**D:** Homebrew bottles are gzipped installed-keg tarballs, with formula bottle hashes and `root_url`. Homebrew's GitHubPackages implementation uses `ghcr.io`, computes tap-specific paths and uploads OCI layouts with skopeo. It also performs its **own existing-tag preflight**, demonstrating that GHCR alone does not give it write-once versions. A custom tap can use bottle root URLs; acq's existing release archive/formula is **not automatically a Homebrew bottle**. Converting needs native bottle creation, relocation/layout and platform acceptance, not simply retagging the archive. [H1 L37–76, H2 L20–22, L215–240, L745–788]

**D/P:** Keep acq-python's separate keg and only its command. Windows retains separate preview root/bin, explicit version, source/runtime hashes, receipts and backout behavior. Registry transport does not solve Authenticode, WDAC/AppLocker, Apple notarization, safe extraction, local tree collisions or Python bytecode mutation. Platform signing still happens **before** archive freeze; Sigstore is not an OS trust signature. Stable Bash installers, Homebrew formula, npm route and default command remain independent. [R8 L30–65, L88–114; R14 L43–75; R7]

### New problems and non-solutions

- **P:** Tag lists are lexical, not trustworthy semantic-version catalogs. Pin an explicit version **and independently approved digest**. A signed catalog still needs rollback/freshness policy and custody. [O1]
- **D/P:** Add sanctioned egress for `ghcr.io` and observed HTTPS blob redirect hosts; signing may require `token.actions.githubusercontent.com`, Fulcio, Rekor/its current log endpoints, CT/TSA services and Sigstore TUF endpoints (currently public roots include `rekor.sigstore.dev` and `log2025-1.rekor.sigstore.dev`). Derive the full list from the pinned tool's signing configuration and a scratch trace, **not a guessed timeless list**. Current AGENTS permits GitHub/USAi/workshop endpoints, not these services. No network-policy change was made here. [S1, S2, R15; E4]
- **P:** Referrer fallback indexes and legacy Cosign `sha256-HEX.sig`/`.att` storage are different conventions. Pin versions and prove discovery across both tools; save bundles independently so referrer deletion/discovery failure does not strand offline users. [O1, S2, A5]
- **D/P:** Public visibility and public transparency records are irreversible disclosures; registry payload deletion is possible but limited at high download counts. Package cleanup must preserve payloads, approval evidence, signatures and offline mirrors together. No permanent retention guarantee was verified. [G2, G4, A1]
- **P:** GHCR + Release + tap publication introduces more partially completed states. Transport/signing does not reduce native qualification or simplify source/builder checks. Set a reconciliation procedure; do not silently overwrite or rebuild after any write.

## 4. First-party prior art

**GitHub Actions and CLI extensions.** Actions attestations bind file or OCI digest subjects to workflow provenance and publish bundles to the GitHub API and optionally registry; `gh attestation verify` enforces workflow/source policy and can use saved bundles. GitHub CLI extensions demonstrate a different distribution pattern: script extensions are cloned from Git repositories, while precompiled extensions install release binaries. That is precedent for keeping binaries **outside Git**; it is not precedent that CLI extensions use OCI or enforce this preview's qualification policy. Sources: [A2–A6], [GitHub CLI extension install manual](https://cli.github.com/manual/gh_extension_install).

**Homebrew bottles.** Bottles have platform-specific installed-keg tarballs, formula digests and configurable root URLs. Homebrew's maintained code publishes them through GHCR with OCI manifests and registry-aware downloading; custom tap paths are computed from organization/repository. Its own preupload refusal and kept-old/index behavior are important counterexamples to “OCI deletes collision code.” Use its conventions, not an arbitrary ORAS archive masquerading as a bottle. Sources: [H1, H2], [Homebrew GHCR download strategy](https://github.com/Homebrew/brew/blob/555f92abda69866e29cc7944cb9b3c03d419aeff/Library/Homebrew/download_strategy/curl_github_packages_download_strategy.rb).

**npm provenance.** `npm publish --provenance --access public` from a supported hosted CI environment uses Sigstore public signing and public logs; trusted publishing generates provenance without that explicit flag. npm provenance includes build and registry publish attestations, and `npm audit signatures` verifies downloaded packages' registry signatures/attestations. It does not prove code is safe and does not magically attach provenance to an arbitrary GHCR tarball. acq's currently authorized Git-sourced installation is not npm publishing. Source: [N2 L7–45, L47–75, L152–170].

**Docker/Helm OCI artifacts.** OCI Distribution standardizes manifests/blobs independent of content type; Helm packages charts into OCI with Helm-specific config/content media types, pushes `.tgz` using `helm push`, and uploads adjacent `.prov` material when present. Helm's Sigstore plugin is a separate option from traditional GPG provenance. Docker-style registry storage thus supports non-container payloads, but installation semantics and trust policy remain client-specific. Sources: [O1], [Helm owner docs](https://github.com/helm/helm-www/blob/main/docs/topics/registries.mdx#L79-L103), [manifest types](https://github.com/helm/helm-www/blob/main/docs/topics/registries.mdx#L199-L240).

## 5. Spike plan and observed transcript

These experiments are **proposed**, except rows explicitly marked observed. Do not run scratch writes under `GSA-TTS`, and do not interpret this plan as permission to create public packages or workflows. Use a human-approved personal test namespace and a throwaway repo; administrator approves package disclosure and cleanup separately. All commands avoid token values; disable shell tracing around credentials. Resolve every action tag to a reviewed full commit SHA before use; the known attestation pin is shown below. Store tools only in `/tmp/opencode` and verify release checksums.

### Observed locally / read-only remotely

| Experiment | Actual output and conclusion |
|---|---|
| Docker daemon probe | `/usr/bin/docker info --format '{{.ServerVersion}}'` failed: `dial unix /var/run/docker.sock: connect: no such file or directory`. **BLOCKED:** no local registry container push/pull/referrers test occurred. Do not start a daemon or seek elevated access. |
| Official pinned tools | ORAS v1.3.0 and Cosign v3.0.2 downloaded from their official GitHub Releases; release-checksum matches verified before execution. Initial amd64 execution exited 126 `Exec format error`; `uname -m` was `aarch64`; corrected ARM64 binaries ran. ARM64 SHA256: ORAS archive `7649738b48fde10542bcc8b0e9b460ba83936c75fb5be01ee6d4443764a14352`; Cosign binary `17fd784737ca54d7d8a343c82da6c5d6dbdee971e66644d923d1b057fb97d7ed`. Checksums prove same-release integrity, not independent signer trust; later Cosign verification provides stronger evidence. [T1, T2] |
| E1: OCI layout, not registry | `oras push --oci-layout layout:rc.1 --artifact-type application/vnd.gsa.acq.preview.v1 tiny.txt:text/plain --export-manifest oci-manifest.json`; attach/discover/pull all exit 0; payload byte equality true. Manifest: **558 bytes**, `sha256:67102a2e4d0a30f9d1c2df65f3108e92916d235ab4e24b581762693d7c7f15d1`; attached evidence manifest **891 bytes**. Exported manifest hashes exactly to reported digest. Earlier absolute file path correctly refused; retry used a relative path rather than disabling validation. This proves file-layer/artifactType/subject shapes and local ORAS handling only. |
| E2: anonymous public GHCR | Public `homebrew/core/jq:1.8.1` manifest HTTP 200, **10,801 bytes**, digest `sha256:93f902ae812c900a0181e9e107b9cc29c6ee1cfc365e83458419946f6d6e4b64`, matched response digest. Existing-digest referrers request HTTP **404 MANIFEST_UNKNOWN**. Repeated retrieval using plain curl (headers sent over stdin, never printed) verified manifest and a **491,876-byte** blob `sha256:274b391020473ad15697b0eaf0dc7e44a57312e7eaa7642e1bc8426ca9c0a54d`. No credential or registry write used. live endpoint `https://ghcr.io/v2/homebrew/core/jq/manifests/1.8.1` (requires an anonymous bearer token, so the plain URL answers 401 to a link checker) |
| E3: synthetic local key | Generated disposable encrypted-key-format Cosign keypair with empty password solely for local fixture; never printed key. `sign-blob --key local-spike.key --bundle local.sigstore.json --tlog-upload=false --use-signing-config=false --yes tiny.txt` exit 0; `verify-blob --key local-spike.pub --bundle local.sigstore.json --offline --insecure-ignore-tlog tiny.txt` exit 0 `Verified OK`, with explicit insecure/no-transparency warning. A modified blob exited 1 with `invalid signature`. **Not keyless, not release-policy proof.** |
| E4: real keyless offline verification | Downloaded official `cosign-linux-arm64.sigstore.json`; `gh attestation trusted-root` exit 0, exported public/private root JSONL. Selected public root by Rekor endpoints into a JSON file. First verify with GitHub SAN regex failed: actual SAN `keyless@projectsigstore.iam.gserviceaccount.com`. Inspected DER certificate using OpenSSL; actual issuer `https://accounts.google.com`. `cosign verify-blob --offline --bundle release.sigstore.json --trusted-root public-trusted-root.json --certificate-identity keyless@projectsigstore.iam.gserviceaccount.com --certificate-oidc-issuer https://accounts.google.com cosign-linux-arm64` exit **0, Verified OK**. No tlog bypass. This uses a real public release bundle, not the requested scratch Actions identity. [T2] |
| Payload measurement | First-party Actions run **47478795608**, exact source C, successful Build assets. API artifact ID **15914918239** `dist` size **117,953,982** bytes, expired false. Downloaded ZIP and enumerated compressed/uncompressed entries without executing content. Sum **118,528,163** bytes; SHA256 downloaded ZIP `d737a78a581acb24e856cb0c931895b6418c68a0b553a7ed543ac12b9f80e049`. This is a build-assets artifact, **not a successful published/frozen RC run**. [R1] |

Payload file sizes (bytes), measured from that ZIP:

| Asset | Bytes |
|---|---:|
| acq-linux-x86_64.tar.gz | 38,198,399 |
| acq-linux-aarch64.tar.gz | 32,158,804 |
| acq-macos-arm64.tar.gz | 28,848,498 |
| acq-windows-x64.zip | 13,954,460 |
| validator wheelhouse, Linux x86_64 | 1,408,682 |
| validator wheelhouse, Linux aarch64 | 1,376,867 |
| validator wheelhouse, macOS arm64 | 1,768,004 |
| validator wheelhouse, Windows x86_64 | 611,801 |
| install.sh / install.ps1 | 118,296 / 81,822 |
| provenance.json / SHA256SUMS | 1,447 / 1,083 |

The maximum archive is ~0.38% of a decimal 10 GB limit. A 118.5 MB single packed layer needs roughly 0.20 MB/s to finish in 600 seconds (before overhead); payload-per-platform layers reduce repeat downloads. Sizes do not prove proxy timeouts or OCI media-type acceptance. Four platform archives and four extra validator wheelhouses are intentional enumerated inputs; build workflow creates them from pinned runtime URLs and exact-hash pip wheel downloads. [R3 L15–66; R16 L99–174, L265–273, L318–343]

### A. Tiny GHCR artifact: 15–30 minutes, scratch only

**Requires:** human-approved personal/test repo and package namespace, Actions `packages: write`, repository/package access, package admin makes it public after checking synthetic content. No production org writes. In a scratch workflow with the token already supplied as `GH_TOKEN`, no tracing:

```sh
printf '%s' "$GH_TOKEN" | oras login ghcr.io -u "$GITHUB_ACTOR" --password-stdin
printf 'synthetic acq spike\n' > tiny.txt
oras push "$IMAGE:rc.1" --artifact-type application/vnd.gsa.acq.preview.v1 \
  --annotation "org.opencontainers.image.source=https://github.com/$REPO" \
  tiny.txt:text/plain --export-manifest manifest.json
sha256sum manifest.json tiny.txt
oras manifest fetch --descriptor "$IMAGE:rc.1"
```

After admin public visibility, disconnected from any personal credential store, use a small Python/curl driver equivalent to E2: fetch anonymous bearer, `GET /v2/$NAME/manifests/$DIGEST` with OCI Accept, hash exact returned bytes; select layer by title, fetch `/blobs/$LAYER_DIGEST`, hash and compare size. Headers go to curl `--header @-` via stdin; never print bearer. **Pass:** arbitrary typed payload accepted, exact bytes anonymously recoverable by manifest/blob digest. **Kill:** public distribution prohibited, client needs account credentials, wrong media-type/digest handling, or redirects outside approved transport boundary. Native referrers remain a separate test.

### B. Attestation and keyless signature: 30–60 minutes

**Requires:** scratch hosted Actions workflow; `contents: read`, `packages: write`, `id-token: write`, `attestations: write`. Disable storage record for a personal repo; if enabled in org, also `artifact-metadata: write`. No PAT is needed in Actions. Outside Actions private verification needs package read access/PAT classic `read:packages`; `gh` API access must be authenticated appropriately to repository visibility. Anonymous public verification should be measured, not assumed from gh's manual.

After step A records **exact** OCI digest:

```yaml
- uses: actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8
  id: attest
  with:
    subject-name: ${{ env.IMAGE }}
    subject-digest: ${{ env.DIGEST }}
    push-to-registry: true
    create-storage-record: false
```

```sh
cosign sign --yes --bundle signature.sigstore.json "$IMAGE@$DIGEST"
cosign attest --yes --predicate approval.json --type "$PREDICATE_URI" "$IMAGE@$DIGEST"
oras discover "$IMAGE@$DIGEST" --format json
```

Run the four policy verification commands in §2, using exact scratch workflow identity and source SHA. Test `gh` API and `--bundle-from-oci` separately. Also try Cosign verification of the **GitHub attestation**, not just the additional Cosign signature; successful `cosign verify` of a separately signed artifact does not prove cross-format compatibility. Try wrong workflow, wrong source SHA, wrong digest and modified predicate; each must fail or be rejected by explicit predicate policy. **Pass:** generic ORAS manifest is a valid subject, correct tool/policy pairs pass, negatives refuse, bundle export works. **Kill/reduce scope:** cross-tool generic/referrer incompatibility; use GitHub API/file bundles and Release delivery instead of adding compatibility glue. No scratch workflow was run in this session.

### C. Size and transfer: measured read-only; 10–30 minutes for upload

Reproduce current measurement without credentials in output:

```sh
gh api repos/GSA-TTS/agentic-coding-quickstart/actions/runs/47478795608/artifacts \
  -q '.artifacts[]|[.name,.size_in_bytes,.expired,.id]|@tsv'
gh api repos/GSA-TTS/agentic-coding-quickstart/actions/artifacts/15914918239/zip > dist.zip
python3 - <<'PY'
import zipfile
with zipfile.ZipFile('dist.zip') as archive:
    for item in archive.infolist():
        print(item.filename, item.file_size, item.compress_size)
    print('total', sum(item.file_size for item in archive.infolist()))
PY
```

**Requires:** Actions artifact read access (workflow `actions: read`; outside workflow appropriate repository read credential). Read-only fetch already completed. Scratch full-payload upload needs step A's permissions and explicit approval to copy source content; use the smallest representative 38 MB synthetic file first. **Pass:** max blob below 10 GB, upload within 10 minutes on representative proxy, no unexpected media-type/aggregate limits. **Unverified:** complete frozen routes/npm duplication overhead; existing `routes/npm/assets` copies dist, then a Git bundle copies it again. Do not mistake the measured dist for total frozen-preview storage. [R4 L50–88]

### D. Offline bundle/roots: 20–40 minutes

Run the preparation and offline commands in §2 using a scratch Actions attestation on SHA256SUMS, not an OCI URL. Export files, bundle, approved source/workflow policy and independently obtained roots to a network-disabled runner/VM under human control. Ensure both verifier versions are pinned; use filesystem/network tracing to prove no successful outbound access. Modify one payload byte, bundle signature, identity, digest and root separately. **Pass:** good file passes while fully disconnected, bad bytes/policy fail; certificate expiration is evaluated using trusted log/timestamp evidence. **Kill:** bundle lacks necessary log proof/timestamp, trust is fetched online, or Windows/native transfer cannot implement approved trust policy. Real Cosign keyless offline verification E4 passed with `--offline`; isolated network-disabled `gh --bundle` verification and acq installer enforcement are **U**, not complete.

### E. Mutability/referrers/collision: 15–30 minutes

Scratch only, deliberately reuse `rc.1` after saving its digest:

```sh
oras manifest fetch --descriptor "$IMAGE:rc.1" > before.json
printf 'different synthetic bytes\n' > tiny.txt
oras push "$IMAGE:rc.1" --artifact-type application/vnd.gsa.acq.preview.v1 tiny.txt:text/plain
oras manifest fetch --descriptor "$IMAGE:rc.1" > after.json
oras pull "$IMAGE@$ORIGINAL_DIGEST" --output original
oras attach --distribution-spec v1.1-referrers-api \
  --artifact-type application/vnd.gsa.acq.evidence.v1 "$IMAGE@$ORIGINAL_DIGEST" tiny.txt:text/plain
oras attach --distribution-spec v1.1-referrers-tag \
  --artifact-type application/vnd.gsa.acq.evidence.v1 "$IMAGE@$ORIGINAL_DIGEST" tiny.txt:text/plain
```

**Requires:** package write, explicit approval to overwrite synthetic scratch tag; no deletion needed. **Pass for investigation:** captures whether same tag changes, original digest still returns exact original bytes, API/fallback behavior is explicit. **Product no-go if:** requirements demand registry-enforced immutable tags and GHCR has none. Simulate two writers and uncertain 403/5xx/timeout in unit tests; assert fail closed before promotion. HEAD→PUT alone is not sufficient. Referrer fallback must serialize writers or preserve every entry under race. Admin deletion/restore can be a later separately authorized scratch experiment; do not delete as routine cleanup.

### Local registry alternative (currently blocked)

On a separately approved daemon-capable test host, bind only loopback and pin `registry:2` to an independently resolved image digest. An internal Docker network can avoid exposing a host port; the following TLS fixture permits secure client testing without `--insecure`:

```sh
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -keyout registry.key -out registry.crt -subj /CN=localhost \
  -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1'
docker run --detach --name acq-oci-spike --publish 127.0.0.1:5443:5000 \
  --mount "type=bind,src=$PWD,dst=/certs,readonly" \
  --env REGISTRY_HTTP_TLS_CERTIFICATE=/certs/registry.crt \
  --env REGISTRY_HTTP_TLS_KEY=/certs/registry.key "registry:2@$REGISTRY_IMAGE_DIGEST"
oras push --ca-file registry.crt localhost:5443/acq:rc.1 tiny.txt:text/plain
oras pull --ca-file registry.crt localhost:5443/acq:rc.1 --output pulled
oras attach --ca-file registry.crt --distribution-spec v1.1-referrers-tag \
  --artifact-type application/vnd.gsa.acq.evidence.v1 localhost:5443/acq:rc.1 tiny.txt:text/plain
oras discover --ca-file registry.crt localhost:5443/acq:rc.1 --format json
```

Local Docker v2 registry may lack native referrers; forced API/fallback tests characterize **that registry only**. This is a planned test, not a workaround run here. This repo's agent rules prohibit listeners by default; the host operator must authorize this isolated fixture and its eventual removal. No TLS validation bypass or privileged daemon startup is proposed.

## 6. Recommendation boundaries and the five review findings

| btylerburton finding | Answer |
|---|---|
| Missing refusal-path tests | **Not dissolved.** Add tests of current or replacement remote probes: existing identities, 404 absence, 403/5xx/timeout/transport ambiguity, repository/package identity mismatch, and races/partial writes. Keep tap wrong-formula/existing-SHA tests. Signature-negative tests are additional, not substitutes. [R5, R12] |
| Main-repo packaging tag | **Dissolved by non-Git payload storage.** Remove `preview_packaging.bundle/publish` and generated `preview-npm.bundle`, packaging commit/tag JSON and main-repo npm tag probe, replacing them with a frozen npm tarball/digest. GHCR is one option; Release assets alone also solve this. Do not remove refs already published without separate authority. [R17 L20–72; R4 L86–92] |
| Evidence variable size | **Dissolved by a reviewed exact-byte file + authorized digest**, regardless of GHCR. Optional attested referrer/predicate gives distribution/binding but must not mutate/reformat approved bytes. Action custom predicates have a documented 16 MB limit—much more headroom than 48 KB, still finite. Protect approval custody, not merely signature creation. [G5, A2, R10 L40–52] |
| Shared launcher `-B` regression | **Not affected by OCI.** Scope no-bytecode behavior to candidate/preview execution or decide a measured exception. OCI blobs remain immutable while installed trees need not; avoid global stable startup penalty to preserve an immutable installed-tree assumption. The review's ~100 ms cost is reviewer evidence, not independently rebenchmarked here. [review API; R8] |
| Gate complexity | **Not dissolved.** Split `authorize` into ordered named checks and preserve tests; artifact identity/signature checks can use maintained tools, but route/native evidence, main/source/builder, waiver/freshness and signing-policy logic remain. Refactor or justify `installed_matches`, `validate_candidate_runs`, `validate_tier3`, `ledger_delta` separately. [R10, R11; review API] |

**What would be deleted/reworked:** `scripts/preview_packaging.py` Git-tree/commit/bundle/push machinery; `preview_routes.generate` packaging-bundle call and Git-specific package metadata; Git packaging tag check in `preview_collisions.check`; `preview-npm-install.cjs` Git URL/40-hex packaging SHA argument; npm provenance validation tied specifically to a generated packaging commit. Replace with tarball+authorized SHA256 and retain pre-npm prefix validation. The optional source-history `provenance.bundle` in `preview_routes.provenance_bundle` is a **different** bundle used for ledger-only source/builder verification; OCI signing does not justify deleting it unless a separately reviewed provenance contract replaces its checks. [R4 L67–103, R13, R17]

**What remains:** `preview_publisher.freeze/verify/source_guard`, file-manifest integrity/context, original builder identity, evidence and qualification gate, route generation/native tests, `preview_tap.publish`, installer safety/coexistence/backout, platform signing, original freeze attestations, protected promotion and explicit version. In the hybrid, `preview_collisions` still checks GitHub release/tag identity; only the orphan npm tag probe disappears. `installer/assets.json`, offline delivery and docs need extensions if strict bundle verification becomes required. Existing implementation must remain unmodified until a design decision authorizes this work. [R2–R17]

**Admin actions required before adoption:** approve changed non-Git npm delivery contract; select GHCR namespace and ownership; permit package creation/public disclosure; ensure correct repository linkage/inheritance/Actions write access; limit competing writers; approve immutable version→digest catalog custody and reconciliation/retention; retain protected promotion environment/reviewers; decide public Sigstore/transcript disclosure; sanction proxy endpoints and verifier bootstrap/roots; choose attestation-only versus required Authenticode/Apple policy; resolve ATO/FedRAMP relevance with the responsible security owner. Existing tap write credentials remain in hybrid; main-repo packaging-token secret is no longer needed once its only use is removed. [G1–G4, R2 L132–139, L184–222, R14–R15; P]

## Open questions for @mogul and @pburkholder

**Resolution update:** questions 1, 3 (public provenance/approval disclosure),
5 (npm `.tgz`; retain current Homebrew route initially) and 6 (admins own package
creation/disclosure/catalog) now have the decisions recorded above. The remaining
custody, evidence location/change authority, distribution-image versus genuine
v3 kit, dedicated GHCR namespace, signer/bootstrap, retention and activation
questions are consolidated in ADR-0080. The original questions below preserve
the research's decision trail; they are not requests to reopen settled choices.

1. Is the goal **preventing Git bloat/evidence-size failure**, or establishing OCI as the long-term canonical store? If the former, why not frozen Release tarballs + exact-byte evidence files + existing attestations, with no GHCR client dependency?
2. Does “immutable” require **server-enforced write-once names**, or independently pinned content digests and no-overwrite publisher policy? GHCR has not supplied the former; a protected digest catalog and mirrors address a different guarantee.
3. May public provenance and approval predicates enter permanent public Sigstore records? May native evidence itself be public, or should only a digest be attested and the actual file stay in approved internal storage?
4. Must **every end user's machine** cryptographically verify offline, or can an approved transfer station verify and deliver pinned offline assets? What independent trust bootstrap is acceptable for roots/verifier binaries, especially Windows?
5. Is changing the expressly authorized Git-sourced npm route to a `.tgz` acceptable? Must there be a one-line npm command, or is a verified pre-install guard acceptable? Are real Homebrew bottles necessary, or is the current versioned archive formula enough?
6. Who owns public package disclosure, competing writer permissions, digest catalog, roots/log-service policy, retention and partial-publish reconciliation? What GSA-TTS organization settings actually permit this? None were assumed.
7. What exact signing policy must an RC satisfy, and what source/builder provenance is required for promotion after ledger-only qualification? A publish-time signature cannot retroactively establish original build provenance or native qualification.

## Document verification

- Research-only change; no application build/unit tests apply. Source files were read, not modified or executed.
- Official variable reference HTML independently confirmed: “Individual variables are limited to 48 KB in size.” The attempted owner-repository Markdown path returned 404; the official rendered reference is the authority. [G5]
- Checked frontmatter required fields, Markdown fences, cited reference identifiers and output copy byte equality locally. Markdown lint/security-scan tooling is not installed in this checkout; those checks remain **BLOCKED**, not reported as passes. No dependency install was performed. No remote link validator was run; accessed source URLs and unresolved runtime experiments are distinguished above.
- Registry writes, scratch Actions signatures, isolated-network gh verification, native installs and GSA-TTS admin policy remain **unverified**. Exact follow-up experiments and pickup criteria are recorded in §5, within this durable research artifact; no public issue was posted.

## Primary-source index

- **G1:** [GitHub Container registry support/authentication/linkage/size](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
- **G2:** [GitHub package permissions, inheritance, public visibility and creation settings](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).
- **G3:** [GitHub Packages billing](https://docs.github.com/en/billing/concepts/product-billing/github-packages).
- **G4:** [GitHub package deletion/restoration](https://docs.github.com/en/packages/learn-github-packages/deleting-and-restoring-a-package).
- **G5:** [GitHub Actions variable size limits, individual variables 48 KB](https://docs.github.com/en/actions/reference/variables-reference#limits-for-configuration-variables).
- **O1:** [OCI Distribution v1.1.1: pulls/pushes, tags, exact bytes, referrers and fallback](https://github.com/opencontainers/distribution-spec/blob/v1.1.1/spec.md).
- **O2:** [ORAS owner GHCR artifact push/pull documentation L267–285](https://github.com/oras-project/oras-www/blob/main/versioned_docs/version-1.3/compatible_oci_registries.mdx#L267-L285).
- **O3:** [OCI image manifest v1.1: artifactType, subject and artifact guidance](https://github.com/opencontainers/image-spec/blob/v1.1.0/manifest.md).
- **A1:** [GitHub artifact attestation concepts, SLSA and public/private Sigstore](https://docs.github.com/en/actions/concepts/security/artifact-attestations).
- **A2:** [actions/attest inputs, predicates, registry mode, permissions and limits](https://github.com/actions/attest#readme).
- **A3:** [GitHub CLI attestation verify manual](https://cli.github.com/manual/gh_attestation_verify).
- **A4:** [attest-build-provenance v4 wrapper status](https://github.com/actions/attest-build-provenance#readme), [exact repo action pin](https://github.com/actions/attest-build-provenance/blob/4d101475d8b20a2381f78447822ac1eab6504dd8/action.yml).
- **A5:** [GitHub CLI registry subject/referrer handling L48–120](https://github.com/cli/cli/blob/trunk/pkg/cmd/attestation/artifact/oci/client.go#L48-L120).
- **A6:** [gh bundle download](https://cli.github.com/manual/gh_attestation_download), [trusted-root export](https://cli.github.com/manual/gh_attestation_trusted-root).
- **S1:** [Sigstore custom Fulcio/Rekor/TUF components and roots](https://github.com/sigstore/docs/blob/main/content/en/cosign/system_config/custom_components.md).
- **S2:** [Cosign v3.0.2 verify-blob flags](https://github.com/sigstore/cosign/blob/v3.0.2/doc/cosign_verify-blob.md), [sign-blob flags](https://github.com/sigstore/cosign/blob/v3.0.2/doc/cosign_sign-blob.md), [verify](https://github.com/sigstore/cosign/blob/v3.0.2/doc/cosign_verify.md).
- **S3:** [Sigstore owner Actions keyless examples and identities L161–198](https://github.com/sigstore/docs/blob/main/content/en/quickstart/quickstart-ci.md#L161-L198).
- **S4:** [Cosign v3.0.2 attest](https://github.com/sigstore/cosign/blob/v3.0.2/doc/cosign_attest.md), [verify-attestation](https://github.com/sigstore/cosign/blob/v3.0.2/doc/cosign_verify-attestation.md).
- **S5:** [Rekor immutable ledger and public-instance SLO L12–24](https://github.com/sigstore/docs/blob/main/content/en/logging/overview.md#L12-L24).
- **T1:** [Official ORAS v1.3.0 release and checksums](https://github.com/oras-project/oras/releases/tag/v1.3.0).
- **T2:** [Official Cosign v3.0.2 release, checksums and verification bundles](https://github.com/sigstore/cosign/releases/tag/v3.0.2).
- **H1:** [Homebrew bottle format and root_url L37–76](https://github.com/Homebrew/brew/blob/555f92abda69866e29cc7944cb9b3c03d419aeff/docs/Bottles.md#L37-L76).
- **H2:** [Homebrew GHCR publisher](https://github.com/Homebrew/brew/blob/555f92abda69866e29cc7944cb9b3c03d419aeff/Library/Homebrew/github_packages.rb), especially L20–22, L144–189, L215–240, L745–788.
- **N1:** [npm owner tarball installation docs L89–111](https://github.com/npm/documentation/blob/main/content/cli/v11/commands/npm-install.mdx#L89-L111).
- **N2:** [npm owner provenance documentation](https://github.com/npm/documentation/blob/main/content/packages-and-modules/securing-your-code/generating-provenance-statements.mdx).

Repository facts (all Quickstart links fixed to inspected source C):

- **R1:** [Build assets run](https://github.com/GSA-TTS/agentic-coding-quickstart/actions/runs/47478795608), [artifact API](https://api.github.com/repos/GSA-TTS/agentic-coding-quickstart/actions/runs/47478795608/artifacts).
- **R2:** [python-preview.yml L82–222](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/.github/workflows/python-preview.yml#L82-L222).
- **R3:** [installer/assets.json L1–67](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/installer/assets.json#L1-L67).
- **R4:** [preview_routes.py L17–103](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview_routes.py#L17-L103).
- **R5:** [preview_collisions.py L12–27](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview_collisions.py#L12-L27).
- **R6:** [install.sh L1864–1895](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/install.sh#L1864-L1895), [hash/attestation call L2190–2210](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/install.sh#L2190-L2210).
- **R7:** [install.ps1 attestation L1012–1045](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/install.ps1#L1012-L1045), [offline hashes L1220–1265](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/install.ps1#L1220-L1265).
- **R8:** [ADR-0053 opt-in/coexistence/approval L30–123](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/docs/adr/0053-opt-in-python-prerelease-channel.md#L30-L123).
- **R9:** [ADR-0075 authorized Git npm design L83–100](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/docs/adr/0075-manual-python-preview-publisher.md#L83-L100).
- **R10:** [preview_publish_gate.py L16–147](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview_publish_gate.py#L16-L147).
- **R11:** [preview_publisher.py source/freeze/verify L52–127](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview_publisher.py#L52-L127).
- **R12:** [preview_tap.py L14–33](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview_tap.py#L14-L33).
- **R13:** [preview-npm-install.cjs L3–29](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview-npm-install.cjs#L3-L29).
- **R14:** [ADR-0068 signing L43–75](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/docs/adr/0068-release-signing-scaffolding.md#L43-L75).
- **R15:** [AGENTS.md Network Access L415–437](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/AGENTS.md#L415-L437), [local-development purpose/project context](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/AGENTS.md#project-context).
- **R16:** [build-assets.yml matrix/inputs L99–174](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/.github/workflows/build-assets.yml#L99-L174), [assembly L265–343](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/.github/workflows/build-assets.yml#L265-L343).
- **R17:** [preview_packaging.py L20–72](https://github.com/GSA-TTS/agentic-coding-quickstart/blob/c9b24d7b1388e81e3effecc9e9bc434e0cb1d14e/scripts/preview_packaging.py#L20-L72).
