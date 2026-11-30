---
title: "Retired fork rules archive"
description: "Non-operative provenance record of the retired development fork's permissions"
status: deprecated
tier: 2
last_updated: "2026-11-30"
---

# Retired fork rules archive

> Non-operative history, retained for provenance rather than authorization.
> Current work follows `AGENTS.md` and applicable maintainer instructions.
> The historical permissions below grant no standing authority in this checkout.

The retired fork supplemented its `AGENTS.md` with these rules. The human was
the sole merge approver and decider of exceptions, license acceptance, and
dependency installation.

## Historical AI attribution

Public artifacts were attributed as "AI-assisted" only. PR-level disclosure was
required; the optional commit trailer was
`Co-authored-by: AI-assisted <responsible-human-email>`; resolution comments ended
"AI-assisted planning session." The fork did not use harness/model attribution.

## Bounded standing authorization (home agents)

Home agents held standing authorization for fork-only writes on the retired
development fork: issue/comment writes, map Decisions-so-far
edits, branches, commits and pushes to non-protected branches, and opening pull
requests. Everything else remained gated. `main` was the only protected branch,
reached solely through a pull request with the human as sole merge approver.

The retained gates — required checks, adversarial review by a distinct
non-authoring agent, and human oversight — and the exception classes, generic
attribution, and cost/stop conditions are defined in ADR-0063.

## Historical permission deltas

Historically permitted, on that fork only: issue/comment writes, map
Decisions-so-far edits, branch creation, commits to and pushes of non-protected
branches, and opening pull requests from fork branches.

Historically gated — explicit approval every time: force-push (history rewrite);
any write to `upstream` (`GSA-TTS/agentic-coding-quickstart`); dependency
installation or a new dependency; license/EULA acceptance; CI/CD configuration
changes; secrets/credential values (sandbox-backend injection only, never in
code, commits, or logs); merging one's own pull request; anything crossing the
fork boundary; privileged setup or elevation (never).

Historically prohibited: writing to `upstream`; pushing directly to `main`
(reached only via pull request); escalating privileges or performing privileged
setup.

## ADR status lifecycle

ADRs could be recorded as `proposed` on a non-`main` branch, but the fork required
acceptance before merging the associated change.

Fork ADRs used an `m` suffix to avoid upstream collisions. The subsequently
approved numeric mapping is recorded in
[the historical crosswalk](docs/adr/HISTORICAL-IDS.md); this archive did not
authorize that transition and grants no current permissions. Evidence changes
remain separately gated.
