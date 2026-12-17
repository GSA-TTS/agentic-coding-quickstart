---
title: "Release Gate Setup (maintainer)"
description: "Independent Bash stable wiring and administrator prerequisites for the ADR-0081 Python release pipeline"
status: canonical
tier: 3
last_updated: "2026-12-15"
audience: "maintainers"
keywords: ["release", "release-please", "tier-3", "gate", "required check", "token"]
related_files: ["docs/howto/qualification.md", "docs/adr/0053-opt-in-python-prerelease-channel.md", ".github/workflows/release.yml", ".github/workflows/build-assets.yml", ".github/workflows/tier3-release-gate.yml", ".github/CODEOWNERS"]
load_priority: "on-demand"
review_cycle: "quarterly"
---

# Release Gate Setup (maintainer)

> **Python release pipeline:** [Python release](python-release.md) documents the
> ADR-0081 pipeline: automated build/acceptance, external VMM-host command and
> required Stage C administrator approval, then Sigstore-signed publication.
> Bash routing remains unchanged.

[ADR-0053](../adr/0053-opt-in-python-prerelease-channel.md) separates ordinary
Bash stable 4.x releases from manually authorized Python `v5.0.0-rc.N` previews.
Merging opt-in-safe code may precede evidence recorded on accepted `main`;
publication requires separate approval of exact source, bytes and native
evidence. Intel macOS support and assets are not required for either channel.

## Stable Bash route

`.github/workflows/release.yml` has no Python Tier-3 dependency and does not call
the Python archive builder. Its jobs are:

| Job | Contract |
|---|---|
| `Release PR (Bash stable)` | Only an administrator-enabled run on `refs/heads/main`; matching package/manifest identities must be stable 4.x. Updates the PR without tagging. |
| `Release Tag (Bash stable)` | Runs after the guarded PR phase; creates the tag/Release without opening another PR. A merged major/RC manifest fails the preceding identity guard. |
| `Validator Wheelhouse` | Builds hash-pinned dependencies for Linux x86_64/aarch64, macOS arm64 and Windows x86_64; includes Windows' separate embedded validator runtime. |
| `Release Assets (Bash stable)` | Uses the release tag checkout, embeds the exact clone SHA, packages Bash Windows launchers/adapters and validator payload, attests and uploads the stable installers, ZIP, wheelhouses and checksums. |

Asset jobs additionally require `release_created` and a `v4.` tag. The stable
package exposes only `acq`; release-please no longer owns Python version files.
The dual installer defaults remain Bash. A Python preview installation is a
separate explicit pin/root/command, never implicit activation by a stable tag.

The workflow is **not activated by these source changes**. `ENABLE_RELEASES`
remains an administrator-owned opt-in variable; this guide is not authorization
to set it, publish a release, configure signing or change repository policy.
Hosted checks and native asset acceptance are still needed before activation.
As in the existing stable route, the tag/Release precedes asset assembly. A
failed wheelhouse or packaging job can leave a Release without complete assets;
maintainers must inspect and recover that run, not claim completed publication.

Historical breaking commits can cause release-please to propose a major version.
The guard refuses tagging a merged non-4.x manifest but does not choose the
stable version on the maintainer's behalf. Final integration classification or
a separately authorized stable `Release-As` override remains a human decision;
no history rewrite or release-version override is applied here.

## Python builder versus release pipeline

`.github/workflows/build-assets.yml` builds and verifies four offline Python
archives, wheelhouses, provenance and checksums. It uploads workflow artifacts
only, never tags or publishes a Release. The current package-version-plus-`rc.0`
identity is a **nonpublished test fixture**, not a publishable RC.

That fixture identity remains unchanged in this bounded separation. The optional
signing scaffold is not activated, and stable release jobs no longer call it.
Before activating the ADR-0081 preview release pipeline, separately approve a
strict explicit `5.0.0-rc.N` input, accepted-main revision verification,
immutable source/byte identity, signing and evidence binding, and publication authority. Fixture builds
or a prerelease label do not satisfy those prerequisites. See
[release signing setup](release-signing.md) for the existing inactive scaffold.

## Administrator-owned prerequisites

- **Activation and tokens:** decide release ownership and whether to enable the
  stable workflow. Both release-please phases use
  `secrets.RELEASE_PLEASE_TOKEN || github.token`. A default-token PR may not
  trigger checks because of GitHub's recursion guard; observe actual required
  checks before relying on that path. A separately approved App/PAT requires
  repository-scoped contents, pull-request and issue permissions needed by
  tagging/comment/label operations. Do not print or persist token values.
- **Required-check policy:** `tier3-release-gate.yml` runs by manual dispatch,
  or as an unconditional strict reusable workflow, not on ordinary PRs or pushes.
  Separate `qualification-currency.yml` monthly reports do not qualify a candidate.
  Remove its job name from any required PR checks before this change merges;
  otherwise PRs may wait forever for a check that never reports. No ruleset
  change or waiver is implemented here. [ADR-0081](../adr/0081-github-release-pipeline.md)
  supersedes the requirement for the Python release pipeline to invoke this gate
  and require green before tagging/publication. Its replacement gates are Stage A's
  build-once candidate, Stage B's automated native acceptance plus external VMM
  host checks, and Stage C's approval on the protected environment.
  `tier3-release-gate.yml` remains available by manual dispatch and is not a
  dependency of publication.
  Do not use the independent Bash stable release-please route for the Python pipeline.
  Candidate-owned success is advisory; the Python pipeline's publication trust
  contract is in ADR-0081.
- **Evidence custody:** CODEOWNERS review and repository policy govern the
  ledger and evaluator/oracles. New evidence is recorded on accepted main;
  old transcripts/waivers are not silently renamed, rehashed or redated.
  Follow [qualification](qualification.md) for real-host runs. Recording or
  publishing ledger branches requires its own authorization.
- **Preview activation:** verify Homebrew/npm authority and package contents,
  native install/upgrade/backout, offline completeness, exact runtime/source
  hashes and current live qualification before approving manual publication.

No release, signing credential, branch-protection setting or ledger entry is
changed by this guide. The [assembly review](../M1-ASSEMBLY-REVIEW.md) records
local verification and remaining exact-head acceptance work.
