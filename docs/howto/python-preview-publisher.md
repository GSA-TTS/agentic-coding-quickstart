---
title: "Manual Python preview freeze and publication"
description: "Exact-byte approval, dedicated Git npm packaging and isolated Homebrew previews"
status: draft
tier: 3
last_updated: "2026-12-10"
related_files: ["docs/adr/0075-manual-python-preview-publisher.md", ".github/workflows/python-preview.yml", "scripts/preview_publisher.py", "scripts/preview_packaging.py", "docs/howto/qualification.md"]
---

# Manual Python preview freeze and publication

The workflow is manual-only and defaults to **no publication**. Stable Bash's
workflow, root npm package, Homebrew formula and installer defaults are unchanged.
Merging this implementation does not enable publication.

## Freeze and inspect

Dispatch `Python preview` from `main` with the full current main tip SHA and
`5.0.0-rc.N` (`N > 0`). Leave `publish=false`. The reusable builder embeds this
identity, checks installed runtime identity, and constructs the offline asset
set. The freeze job generates `preview-manifest.json`, route artifacts and a
dedicated npm Git bundle; it attests the manifest and payload without publishing
a tag, release or tap update. Ordinary builder runs retain their fixture identity.

Download `frozen-preview` and inspect `dist/preview-manifest.json`,
`routes/route-manifest.json` and `routes/packaging.json`. The packaging commit is
an AI-generated transport commit, not an accepted source integration commit.
Its `v5.0.0-rc.N-npm` tag belongs to the dedicated package repository. A dry run
permits cloning `preview-npm.bundle` for exact-commit native tests without any
remote ref creation.

Freeze and test source C, record its qualification, then merge the reviewed ledger
PR as L. Dispatch publication from main L with source C and the original freeze
run/digests. The ledger entry must name C, not L; recording evidence must not force
a new candidate. Only `docs/qualification-ledger.json` may differ between C and L
(including accepted backend versions). L must descend from C on main. Both trees
must contain the ledger as a regular `100644` blob. Any other path, missing ledger,
type/mode change, unrelated commit or shallow history fails closed.

The workflow-owned pre-checkout guard uses plain Git in a fresh bare repository
fetched from main, without executing source code. It compares immutable commit
trees with rename detection, external diff, text conversion and replacements
disabled. The equal case retains the original dispatch/source check. After exact
source checkout, Python repeats the rule and checks dispatch acceptance on main.
A non-ledger main advance requires a newly frozen/tested candidate.

### Frozen manifest schema

`preview-manifest.json` schema 1 requires `fixture`, `version`, `source_sha`,
`builder_revision`, `ledger_only_delta`, `harness_revision`, `patterns_revision`,
`pin_files_sha256`, `runtimes` and `assets`. `builder_revision` is taken from
`GITHUB_SHA` at freeze, not inferred from checkout. It equals source, or descends
with the ledger-only delta above; `ledger_only_delta` records which case applies.
Harness revision remains C because its code is unchanged. The manifest is not
rewritten when later publication advances to L. Verification does not need a
dispatch environment, but unequal revisions require complete local Git history.
Route generation, packaging and installed-candidate verification use that binding;
npm's offline installer verifies unequal identities using a local provenance Git
bundle sealed into the approved route artifacts, never a network fetch.
Older manifests without `builder_revision` are rejected. These have only been
unpublished fixtures so far, so no published-manifest migration is needed.

Local fixture verification is not real RC or native qualification evidence.
Hash verification alone does not establish supplier identity or offline
completeness. The publisher verifies GitHub attestations before writing.

## npm Git-source installation and back-out

There is **no npm registry publication, dist-tag or npm publishing credential**.
The preview package root is on its dedicated packaging commit, not on `main`.
Verify the downloaded guard and packaging metadata against the approved route
manifest and attestation. Use a **new separate npm prefix**:

```sh
node preview-npm-install.cjs /absolute/new-preview-prefix FULL_PACKAGING_SHA
```

The guard refuses existing directories before invoking npm, so it cannot replace
the stable same-name package. Never use bare npm install in the stable prefix.
The package installs only preview commands from bundled offline assets. Git
transport is needed to fetch the packaging commit; installation itself does not
fetch runtimes or validators. The managed runtime contains source and notices.

For an upgrade, install the new recorded packaging SHA into another new prefix,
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
- `PREVIEW_AUTHORIZED_ROUTES_SHA256`: approved route manifest, including bundle.
- `PREVIEW_AUTHORIZED_EVIDENCE_SHA256` and `PREVIEW_EVIDENCE_JSON`: reviewed native
  observations; the JSON's exact UTF-8 bytes must match the authorized digest.
- `PREVIEW_APPROVED_SIGNING_POLICY=attestation-only`: explicit acceptance of this
  builder's unsigned platform payload with verified GitHub provenance. Any other
  policy fails closed; required Authenticode/Developer ID signing needs a
  separately activated pre-freeze signing route, not a fabricated acceptance.
- `PREVIEW_PACKAGING_TOKEN`: repository-scoped permission to create the dedicated
  packaging tag; `PREVIEW_TAP_TOKEN`: permission for the separate tap formula.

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

Dispatch publication from main L (equal to C or the reviewed ledger-only descendant)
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
refuses existing release and packaging tags, pushes the dedicated packaging tag,
creates a GitHub prerelease with `latest=false`, then updates only `acq-python`.

## Partial failure and deferred activation

These writes are not a cross-service transaction. A failed release/tap write
after the packaging tag is public is a **failed publication**, not a green RC.
Stop, preserve the frozen run and inspect the exact remote objects. Normal retry
refuses collisions. Administrators must separately authorize reconciliation of
missing objects using the same approved bytes, or abandon the candidate and use
a new version; never force-push or replace published bytes.

Administrator activation, protected-environment inspection, actual attestation
execution, platform-signing activation when required, native install/upgrade/
back-out and live Tier-3 evidence remain deferred tracked publication work. This
guide does not claim they ran or authorize modifying repository/org settings.

AI-assisted implementation requires human review before activation.
