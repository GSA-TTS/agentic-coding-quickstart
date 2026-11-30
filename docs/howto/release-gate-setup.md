---
title: "Release Gate Setup (maintainer)"
description: "Current release wiring and administrator prerequisites for independent Bash and Python channels"
status: canonical
tier: 3
last_updated: "2026-11-30"
audience: "maintainers"
keywords: ["release", "release-please", "tier-3", "gate", "branch protection", "required check", "token"]
related_files: ["docs/howto/qualification.md", "docs/adr/0044m-live-cross-platform-qualification-matrix-and-transcript.md", "docs/adr/0053-opt-in-python-prerelease-channel.md", ".github/workflows/release.yml", ".github/workflows/tier3-release-gate.yml", ".github/CODEOWNERS"]
load_priority: "on-demand"
review_cycle: "quarterly"
---

# Release Gate Setup (maintainer)

## Approved M1 boundary and unresolved wiring

[ADR-0053](../adr/0053-opt-in-python-prerelease-channel.md) approves independent
Bash stable 4.x releases and manually authorized Python `v5.0.0-rc.N` previews.
Opt-in-safe code may merge before qualification is recorded on accepted `main`;
publication still requires current native evidence and separate approval of the
exact source and staged bytes. Red Python qualification blocks Python
publication, not Bash releases.

**The current workflow does not yet implement that separation.** It places the
Python Tier-3 gate and Python archive builder on release-please's stable tag
path. It also runs a red Tier-3 PR check before accepted-main evidence can be
recorded. Administrators must reconcile merge-check policy, stable Bash asset
production, manual RC publication, signing and ledger custody. Keep the failure
visible; do not disable it or convert a prerelease label into a waiver. Enabling
`ENABLE_RELEASES` alone is not the approved channel implementation.

The sections below describe existing wiring and token prerequisites, not an
instruction to activate releases or require this check unconditionally on M1
integration. The historical goal was one manual release-PR merge followed by
automatic evidence-gated publication (ADR-0044m).

The ADR-0042m reusable builder in `.github/workflows/build-assets.yml` builds all
four installable archives, standalone validator wheelhouses, provenance and
checksums, then verifies local offline installs on Linux, macOS and Windows.
`release.yml` calls it at the release-please tag and publishes the downloaded
`dist` after attesting every file. The builder also runs without publishing on
pull requests and manual dispatch. Optional platform signing happens before
packing and hashing; see [release signing setup](release-signing.md) for variables,
credentials, verification and rollback (ADR-0050m).

The release gate code is in place. `release.yml` is split so the gate sits
**before the tag and the GitHub Release exist**:

| Job | What it does |
|-----|--------------|
| `Release PR` | keeps the release PR up to date (`skip-github-release`) |
| `Tier-3 release gate (release)` | every claimed cell holds a current green transcript or an unexpired waiver |
| `Release Tag` | creates the tag and the GitHub Release (`skip-github-pull-request`) |
| `build-assets`, `publish` | build at the tag, attest and upload every dist file |

A failing gate therefore leaves **no tag and no Release**. `tier3-release-gate.yml`
reports the same check on pull requests, pushes to `main`, and weekly.

Where you see the failure depends on whether checks run on the release PR itself
(step 2). If they do, you fix the cell before merging. If they do not, the first
failure happens on the push after you merge: the release PR is merged but untagged,
and no new release PR is opened until the gate passes and `Release Tag` runs. That
state resolves itself on the next green push to `main` — nothing is lost, but the
release is stalled until the cell is re-qualified.

What remains is repository configuration, which only a maintainer can do.

## Status at handoff

In the retired development fork, the proposed ruleset,
CODEOWNERS review and required checks are not enforced, and the Tier-3 check
runs as an advisory check. `GSA-TTS/agentic-coding-quickstart` maintainers
decide whether and how to enforce them; workflow presence does not establish
enforcement. See [UPSTREAM-HANDOFF](../UPSTREAM-HANDOFF.md) for the governance
record.

## 0. Enable releases deliberately

`release.yml` directly gates `Release PR` and `Tier-3 release gate (release)`
on `vars.ENABLE_RELEASES == 'true'`; the tag and asset jobs depend on them.
A maintainer chooses whether to set that variable (Settings > Secrets and
variables > Actions > Variables) or change the condition. Release history and
the release-please manifest must agree before enabling it. The fork's release
experiment and disabled-release status are recorded in
[UPSTREAM-HANDOFF](../UPSTREAM-HANDOFF.md).

## 1. Let release-please open its PR (required — releases are broken without it)

If `release.yml` fails on `main` with:

```text
release-please failed: GitHub Actions is not permitted to create or approve pull requests.
```

then no release PR is created at all. Fix it either way:

- **Settings > Actions > General > Workflow permissions**: tick *Allow GitHub Actions
  to create and approve pull requests*. Simplest, and enough to unblock releases.
- **Or** add the token in step 2, which also fixes this.

Verify: re-run the latest `Release` workflow (Actions > Release > Re-run all jobs) and
confirm a `chore(main): release X.Y.Z` PR appears.

## 2. Give release-please its own token (recommended before step 3)

The documented behaviour is that a PR opened with the default `GITHUB_TOKEN` does not
trigger `pull_request` workflows, which would mean the gate never reports on the
release PR and so cannot be required.

**Observed upstream, this is not absolute.** On
`GSA-TTS/agentic-coding-quickstart`, whose `release.yml` has no `token:` input, the
release PRs do get `pull_request` runs. On one recent release PR, the checks were
created four seconds after the PR, but as `action_required` (held for approval).
A maintainer approved them and they passed. An older release PR's checks ran
without approval. The mechanism is not clear, so treat it as "checks may or may
not run, and may need a click".

Either way a PAT removes the question: the PR is authored by a real account, so its
checks run like any other PR's. **Before making the gate a required check, watch one
real release PR and confirm `Tier-3 release gate` reports on it.**

1. Create a fine-grained PAT on the account that should author release PRs, scoped
   to this repository, with **Contents: read and write** and **Pull requests: read
   and write** (a GitHub App token works too).
2. Settings > Secrets and variables > Actions > New repository secret, named
   `RELEASE_PLEASE_TOKEN`.

A PAT carries its own permissions and ignores the workflow's `permissions:` blocks,
which is worth knowing when reading `release.yml`.

Both release-please jobs already use `secrets.RELEASE_PLEASE_TOKEN || github.token`,
so adding the secret is the whole change; nothing to edit.

Verify: the next release PR shows the token owner as author, and the
`Tier-3 release gate` check appears on it without needing approval.

## 3. Decide channel-scoped required-check policy

For M1, apply ADR-0053's merge-before-publication distinction first. The
historical unconditional policy below is a reference, not authorization to
block independent Bash releases on Python evidence or waive a red Python gate.
The administrator owns the final ruleset and publication enforcement.

Settings > Branches (or Rules) > the `main` protection rule:

- **Require status checks to pass**, and add **`Tier-3 release gate`**.
- **Require review from Code Owners** — this is what enforces the `CODEOWNERS` rules
  on `docs/qualification-ledger.json` (the ledger is self-reported evidence, so its
  integrity is a review control), on `qualification/` (the gate and its rules), and
  on the two committed oracles.

> Requiring the check before step 2 makes the release PR unmergeable: the check
> would never report on it.

> **Owner applicability:** the `GSA-TTS` teams in CODEOWNERS can own paths
> only in a repository where those teams are eligible owners. A personal
> repository needs its own ownership and review policy. The maintainer chooses
> the ruleset and required checks; see "Status at handoff" above.

Verify: open a throwaway PR and confirm `Tier-3 release gate` is listed as required.

## 4. Keep the cells current

The gate is only as good as the ledger. Run
`python3 -m qualification.host` on each host when its cell goes stale — 90 days, a
backend `major.minor` change, or a change to the Tier-3 surface. See
[`docs/howto/qualification.md`](qualification.md) and the checklist issue it points
to. `python3 -m qualification.gate check` shows the current state at any time.

## What a release looks like when this is done

1. Conventional commits land on `main`; release-please keeps a release PR open.
2. The release PR carries the `Tier-3 release gate` check. It is red when a cell is
   stale, so you qualify that host and merge afterwards.
3. Merging the PR runs the gate again on `main`; only if it passes does `Release Tag`
   create the tag and the Release, and the wheelhouse and asset jobs publish.
4. Nothing else is manual. A stale cell stops the release rather than being noticed
   by a human, or missed.
