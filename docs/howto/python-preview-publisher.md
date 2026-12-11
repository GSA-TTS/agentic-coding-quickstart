---
title: "Manual Python preview freeze and publication"
description: "Phase 1 frozen Release tarballs, independently pinned approval evidence and isolated Homebrew previews"
status: draft
tier: 3
last_updated: "2026-12-11"
related_files: ["docs/adr/0075-manual-python-preview-publisher.md", ".github/workflows/python-preview.yml", "scripts/preview_publisher.py", "scripts/preview_packaging.py", "docs/howto/qualification.md"]
---

# Manual Python preview freeze and publication

The workflow is manual-only and defaults to **no publication**. Stable Bash's
workflow, root npm package, Homebrew formula and installer defaults are unchanged.
Merging this implementation does not enable publication.

**Phase 1 implementation: offline implementation and tests on this PR.** ADR-0075 selects frozen
Release archives and a conventional npm `.tgz`, not a Git packaging commit/tag.
The evaluation/publication job split and pinned-file evidence retrieval/dispatch
guards, once-frozen tarball generation, pre-install verification and Release/tap
refusal paths are implemented. This is not live publication, native acceptance,
independent verifier/root custody or administrator activation.

## Freeze and inspect

Dispatch `Python preview` from `main` with the full current main tip SHA and
`5.0.0-rc.N` (`N > 0`). Leave `publish=false`. The reusable builder embeds this
identity, checks installed runtime identity, and constructs the offline asset
set. Phase 1 generates `preview-manifest.json`, route artifacts and a
conventional npm `.tgz` once before sealing; it attests manifest/payload without publishing
a tag, release or tap update. Ordinary builder runs retain their fixture identity.

Download `frozen-preview` and inspect `dist/preview-manifest.json`,
`routes/route-manifest.json` and the sealed npm tarball. Test those exact bytes
without remote ref creation. There is no dedicated package repository, Git bundle
or npm packaging tag. The tarball embeds a payload-only manifest before its own
hash is added to the outer frozen manifest, avoiding a recursive hash dependency.
The outer `npm` identity and tarball SHA-256 are also bound into the route manifest.
The frozen asset set follows `installer/assets.json`, including its recovery assets
(currently `uninstall.command`), plus the installers and `SHA256SUMS`. Freeze rejects
missing enumerated assets and unexpected extras; the npm payload embeds the same set.

Freeze/test source **C**, commit reviewed version-specific evidence as **E**, then
merge reviewed ledger entries as **L**; dispatch publication from **D** on protected
main, where D may equal L. Require C ancestor of E, E ancestor of L, L ancestor of
or equal to D, with E and L distinct and E/D reachable on main. Entries name C and
the original manifest, never E/L/D. Independently admin-owned configuration pins
the **pinned tuple**: full lowercase 40-hex E SHA, exact
`docs/preview-approvals/<version>/evidence.json` path and raw-byte SHA-256 (64 lowercase hex).

The implemented publication-only C..D endpoint-tree exception permits exactly the
ledger content modification and that one evidence addition. Evidence is absent
at C, a regular `100644 blob` at E/D and byte-identical there. E's parent delta
adds only that path; L's parent delta modifies only the existing regular `100644`
ledger. Extra paths, wildcard allowances, type/mode changes, unrelated or shallow
history fail closed. The original frozen-builder/source ledger-only guard is unchanged.

The workflow-owned pre-checkout guard uses plain Git in a fresh bare repository
fetched from main, without executing source code. It compares immutable commit
trees with rename detection, external diff, text conversion and replacements
disabled. The equal case retains the original dispatch/source check. After exact
source checkout, Python repeats the rule and checks dispatch acceptance on main.
Both publication guards enforce the narrow exception; a main advance outside
it requires a newly frozen/tested candidate. Never rebuild to record approval.

### Frozen manifest schema

`preview-manifest.json` schema 1 requires `fixture`, `version`, `source_sha`,
`builder_revision`, `ledger_only_delta`, `harness_revision`, `patterns_revision`,
`pin_files_sha256`, `runtimes` and `assets`. `builder_revision` is taken from
`GITHUB_SHA` at freeze, not inferred from checkout. It equals source, or descends
with the original source/builder ledger-only delta; `ledger_only_delta` records
which case applies. The publication-only evidence exception never applies here.
Harness revision remains C because its code is unchanged. The manifest is not
rewritten when later publication advances to D. Verification does not need a
dispatch environment, but unequal revisions require complete local Git history.
Route generation and installed-candidate verification use that binding. npm's
pre-install guard authenticates the outer manifest and complete tarball before
lifecycle execution; the payload installer performs identity/hash checks as defense
in depth, not independent Git-history or supplier verification.
Older manifests without `builder_revision` are rejected. These have only been
unpublished fixtures so far, so no published-manifest migration is needed.

Local fixture verification is not real RC or native qualification evidence.
Hash verification alone does not establish supplier identity or offline
completeness. The publisher verifies GitHub attestations before writing.

## npm tarball installation and back-out

There is **no npm registry publication, dist-tag or npm publishing credential**.
Phase 1 installs a verified local `.tgz`, not an npm Git-SHA URL. Verify the
guard itself against independently trusted metadata before running it. The guard
verifies the independently approved outer manifest digest, tarball hash and package
name/version/private/preview-command identity without invoking npm. It creates a
**new separate npm prefix**, copies the verified bytes there, then verifies the
manifest and tarball with `gh attestation verify` against this repository's preview
workflow, main source ref and hosted-runner policy. Missing gh or failed verification
refuses installation. Lifecycle scripts are enabled only after these checks.

```sh
node preview-npm-install.cjs NEW_PREFIX acq-python-preview-5.0.0-rc.N.tgz \
  preview-manifest.json INDEPENDENTLY_APPROVED_MANIFEST_SHA256
```

An explicit `--digest-only` option supports offline inspection/installation with an
independently trusted manifest digest. It prints an **OFFLINE DIGEST-ONLY** warning
and records that weaker mode; it does not establish supplier provenance or native
acceptance. It is not an automatic fallback when gh fails. Independently verify
the guard itself; the neighboring Release asset is not its own trust anchor.

The guard refuses existing directories before invoking npm, so it cannot replace
the stable same-name package. Never use bare npm install in the stable prefix.
The package installs only preview commands from bundled offline assets; installation
does not fetch runtimes or validators. Phase 1 removes packaging Git transport;
no source-provenance Git bundle is generated. The managed runtime contains source and notices.
The prefix retains `.acq-preview-owner.json`, the verified tarball and manifest for
inspection/back-out, including failed installations. npm runs offline with no audit
or funding requests and never touches a registry dist-tag or the stable prefix.

For an upgrade, install the new recorded verified tarball into another new prefix,
verify `acq-python version --json`, then explicitly select that prefix's command.
Preserve the old prefix until acceptance. Return to it for back-out; remove the
new package with `npm uninstall --global --prefix NEW_PREFIX
@gsa-tts/agentic-coding-quickstart` only after preserving modified preview data.
No PATH/profile edit or reverse configuration migration is promised.

## Homebrew

The generated `acq-python.rb` uses exact RC archive URLs/hashes and exposes only
`acq-python`, separate from stable `acq`. Test on Apple Silicon and both claimed
Linux architectures. Record the prior formula commit and archive hash before
upgrade. Back out by restoring the recorded preview formula/asset, or uninstall
only `acq-python` and use the preserved Bash command. Tap rollback writes remain
administrator-authorized operations.

The formula creates `.acq-python-preview-receipt` in `libexec` before linking the
launcher. This formula-owned marker is recorded in the hashed route artifact, not
the archive payload; like installer receipts at the root, it is outside the
recorder's source/runtime enumeration. It suppresses bytecode writes during the
formula test and later launches so installed-byte verification remains valid.
Normal non-preview installations keep their warm bytecode cache.

## Required administrator custody

Publication requires `ENABLE_PYTHON_PREVIEW_PUBLISH=true`, the protected
`python-preview-publish` environment, separately reviewed native evidence and
exact manifest approvals. Administrators must configure reviewers and main-only
deployment protection; source code cannot prove those settings exist.

The approval/evidence/signing-policy values below are administrator-owned
**repository variables**, available to the read-only `evaluate` job. Publication
tokens are **protected-environment secrets** available only to `publish`.
Evaluation has no protected environment, write permission or publication secret.

- `PREVIEW_AUTHORIZED_MANIFEST_SHA256`: approved frozen preview manifest.
- `PREVIEW_AUTHORIZED_ROUTES_SHA256`: approved route manifest, including tarball.
- `PREVIEW_AUTHORIZED_EVIDENCE_SHA256`: reviewed evidence's exact raw-byte digest.
  No evidence JSON is held in an Actions variable.
- `PREVIEW_APPROVAL_COMMIT`: independently reviewed full lowercase 40-hex E SHA.
- `PREVIEW_APPROVAL_PATH`: exact `docs/preview-approvals/<version>/evidence.json`.
- `PREVIEW_LEDGER_COMMIT`: full lowercase 40-hex L SHA, distinct from E.
- `PREVIEW_APPROVED_SIGNING_POLICY=attestation-only`: explicit acceptance of this
  builder's unsigned platform payload with verified GitHub provenance. Any other
  policy fails closed; required Authenticode/Developer ID signing needs a
  separately activated pre-freeze signing route, not a fabricated acceptance.
- `PREVIEW_TAP_TOKEN`: permission for the separate tap formula. Phase 1 needs no
  packaging token or GHCR permission. Retire packaging-only use after checking
  other consumers; do not delete shared secrets or existing refs automatically.

Admins must protect the exact evidence path with an explicit admins CODEOWNERS
rule/required code-owner review and independently review changes to E/path/digest.
Only the named admin custodian may change pins; authors/workflows cannot self-authorize.
Read evidence using plain Git `ls-tree`/`cat-file` at E, with replacement objects,
grafts, external diff/text conversion excluded; hash before JSON parsing and require
D's blob equality. Do not read a worktree, branch tip or reserialized document.
The implemented retrieval hashes the raw object before parsing, and the sealed
result binds E/path/digest, L and the original builder. Wrong
reachability/ancestry/path/type/mode/digest, mutation or extra
tree paths stop evaluation before any write.

Evidence records `source_sha`, `manifest_sha256`, `routes_sha256`,
`signing_policy`, `native_routes` and `tier3`. Every claimed installer/npm platform
and POSIX Homebrew platform needs native `install`, `upgrade`, `backout`,
`bash_preserved`, `offline` and `package_identity` results, all `PASS`, with
`native_host`, `recorded_at` and `transcript_sha256`. Administrators review the
actual transcripts; status strings are not independent proof of execution.

The Tier-3 mapping must match the current ledger's source-tree identity,
accepted source SHA, backend version, transcript digest, runtime, Patterns and
harness revisions. The ledger's `git archive` identity is not rewritten into a
release-archive hash. Separately run `python -m scripts.preview_candidate` on the
native installed candidate: supply the frozen dist, manifest digest, installed
root, platform/backend identity, output path and an explicit CLI operation after
`--`. Record `sandbox`, `inference` and `substitution` operations for each cell.
The recorder compares installed payload bytes to the archive and validates baked
identity before executing the managed runtime. The existing harness records
exit/output digests, not raw credential-bearing output. Review the actual live
operation and its observable semantics; an exit-zero command alone is not proof
of inference/substitution. Attach each canonical transcript and its digest under
`candidate_runs[backend/platform][operation]` in the approved evidence document.
The publisher checks archive/context/source bindings for these separate runs.
Approved current ledger waivers remain explicit `waived`
cells with the evaluator's exact reason, never renamed to passes. Hosted CI can
evaluate these records, but live sandbox/inference observations need provisioned
native hosts. Missing, blocked or skipped observations stop publication.

Dispatch publication from main D after the reviewed C→E→L→D sequence
with the prior successful freeze run,
approved source, version, manifest digest and `confirmation="publish 5.0.0-rc.N"`. No rebuilding
occurs. The read-only `evaluate` job verifies the prior frozen run, bytes,
administrator approval, native evidence, qualification and build attestations.
It uploads a result binding source/version, manifest/routes/evidence/ledger and
signing-policy hashes, frozen run ID, repository, evaluator revision/run/attempt
and a canonical-content digest. The protected `publish` job requires evaluation
success and downloads its same-run immutable artifact by the job's artifact ID.
It compares the result's file digest with the trusted job output, checks Actions
run/job/artifact identity (including successful evaluation in this attempt), and
checks the frozen assets' hashes/enumeration. The digest alone is not a signature;
the trusted workflow job output and Actions artifact provenance establish origin.
Publication never reruns authorization or qualification with write credentials.
After these integrity checks and credential preflight, the workflow
refuses existing RC tags/releases/assets, creates a GitHub prerelease with
`latest=false`, upload frozen Release assets without overwrite, then update only
`acq-python`. Tap identity/current-SHA inspection also runs before Release writes;
the Contents API uses that existing SHA as an optimistic update guard.

Before activation, the required real-local-Git publisher regression must freeze C
once, record E/L, and publish the original candidate from D without rebuilding,
preserving builder/manifest/payload hashes and freeze attestations. Negative cases
cover E not ancestral to D/not on main, digest mismatch, post-approval mutation,
wrong type/mode and extra C..D paths; frozen-builder checks must still refuse
evidence additions. Also test tampered tarball/guard, wrong workflow/source,
missing verifier, occupied prefix and partial release/tap writes. The local real-Git
evidence/dispatch authorization regression and its negative/mutation cases pass with
synthetic native qualification. Offline refusal tests and guard mutations cover
remote ambiguity, write ordering, package identity, digest, prefix and attestation
checks; a tiny real-npm fixture exercises lifecycle execution after verification.
Native acceptance and actual attestations remain unverified.

## Partial failure and deferred activation

These writes are not a cross-service transaction. A failed release/tap write
after any Release assets are public is a **failed publication**, not a green RC.
Stop, preserve the frozen run and inspect the exact remote objects. Normal retry
refuses collisions. Administrators must separately authorize reconciliation of
missing objects using the same approved bytes, or abandon the candidate and use
a new version; never force-push or replace published bytes.

Administrator activation, protected-environment inspection, actual attestation
execution, platform-signing activation when required, native install/upgrade/
back-out and live Tier-3 evidence remain deferred tracked publication work. This
guide does not claim they ran or authorize modifying repository/org settings.

AI-assisted implementation requires human review before activation.
