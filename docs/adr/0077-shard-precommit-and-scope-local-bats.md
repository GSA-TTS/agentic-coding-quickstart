---
title: "Shard pre-commit CI and scope local Bats feedback"
description: "Preserve the full offline CI gate while selecting relevant Bats files for ordinary local commits"
status: proposed
tier: 2
date: "2026-12-10"
last_updated: "2026-12-10"
decision_makers: ["@mogul"]
nist_controls: ["SA-11", "CM-3", "SR-3"]
impact_level: Low
ato_relevance: no
risk_treatment: mitigate
related_files: [".github/workflows/pre-commit.yml", ".github/workflows/bash32-compat.yml", ".pre-commit-config.yaml", "scripts/test-acq-bats-changed", "CONTRIBUTING.md", "docs/PRE_COMMIT_SETUP.md", "docs/adr/0039-bash32-ci-shard-matrix-and-interpreter-handoff.md"]
---

# Shard pre-commit CI and scope local Bats feedback

## Context and Problem Statement

The measured Pre-commit workflow median is 17 minutes (13–21 minutes observed).
Its `test-acq` hook consumed 1129 seconds for 2115 tests on four workers;
the other hooks took seconds. Four failures occurred in 100 runs. Local commit
feedback takes 15–70 minutes. The full suite also runs under Bash 3.2 behind
the independent required check `acq offline suite under bash 3.2`.

## Decision Drivers

- Shorten the critical path without removing CI coverage or weakening required checks.
- Reuse the existing whole-file shard selector and SHA-pinned actions.
- Make ordinary local feedback useful without pretending it proves the full suite.
- Preserve the migration-target PR exception, with an explicit fail-closed reason.

## Considered Options

1. Keep the full suite inside both the CI hook and every local commit.
2. Only increase worker count: contention and long files still bound wall time.
3. Shard full CI coverage and select local tests, falling back to full coverage
   whenever selection is uncertain.
4. Scope CI too: rejected because textual dependency mapping cannot prove coverage.

## Decision Outcome

Implement option 3, as authorized by @mogul for this change; this record remains
proposed pending human review and merge. CI runs the full suite across three
whole-file shards, separate from `pre-commit hooks` (`SKIP=test-acq`). The aggregate
job alone is named exactly `pre-commit`; it requires the policy job, hooks job,
and matrix result to succeed. A skipped matrix is accepted only for an explicitly
identified Python-target PR. Cancelled, missing, failed or unexpected results fail.
Push and merge-group events run every shard. Each leg has a 20-minute limit:
three partitions reduce the former 25-minute single-job workload, retaining
substantial setup/long-file margin; timing summaries expose whether this is adequate.

The local hook selects changed Bats files, tests referencing each non-test source
path or basename, and the fixed `10-name-derivation.bats` smoke file. That small
file exercises foundational sandbox naming without long process-lifetime waits;
its measured focused runtime is recorded in the verification report. Unknown,
unreadable or invalid inputs trigger the full suite. Shared harness,
runner, vendor, configuration and workflow changes also trigger the full suite;
`ACQ_FULL_SUITE=1` is the explicit escape hatch. Selection is printed, and never
used by CI shard jobs. Pre-commit filters deleted paths and supplies only rename
destinations, so the selector first inspects staged NUL-delimited name-status
records with rename detection, using the hook's `files:` regex as the single
source of path relevance. Relevant deletions, rename sources and inspection
errors run the full suite. The hook always runs so deletion-only commits reach
the guard. Empty filename lists with a known nonempty irrelevant-only staged
change set return success without Bats; an empty index and empty filenames remain
unknown (manual hook runs, no-change amend and empty commits). Merge/cherry-pick
contexts with no filenames also fall back to full coverage. `--all-files` uses
its supplied tracked filenames, not the irrelevant-only shortcut. Inspection
uses a separate descriptor, closed before dispatch, preserving the suite's stdin.
An empty staged
diff still allows ordinary supplied-filename selection, while ref-range invocations
fall back to the full suite because the index need not represent that range.

## Consequences

The full suite's real-hook filtering tests require pre-commit independently of
the other-hooks job. Provision the existing tool as `pre-commit==4.7.0` in both
shard workflows and the hooks job, using the existing Python 3.12 setup and pip
installation pattern. Local suite runs require the same version on PATH, without
requiring Git hook installation. Missing tooling fails the integration tests;
no required coverage is skipped. Moving these tests into a new required check
was rejected: provisioning the existing tool has the smaller blast radius, keeps
Bash 3.2 exercising the same files, and leaves both aggregate gates untouched.

Staged-inspection scratch follows the existing user-directory rule: accept only
absolute TMPDIR, otherwise use `/tmp`, never a path relative to the checkout.

- Every CI Bats file remains covered automatically, including newly added files.
- Local selection is heuristic feedback, not a substitute for full CI or live checks.
- More hosted jobs add setup cost, but shorten the wall-clock critical path.
- Required-check settings keep `pre-commit`; administrators must not replace it
  with an individual shard or the hooks-only job. No action pins change.
- The independent Bash 3.2 gate and existing migration policy remain unchanged.
- Shared-file edits intentionally remain expensive locally; uncertainty never
  silently drops coverage.

## Links

- [Bash 3.2 shard precedent](0039-bash32-ci-shard-matrix-and-interpreter-handoff.md)
- [Contributor workflow](../../CONTRIBUTING.md)
- [Local hook usage](../PRE_COMMIT_SETUP.md)
