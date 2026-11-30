---
title: "Numeric ADR transition verification"
description: "Approved rename scope, checks, negative control and environmental limits"
status: draft
tier: 2
last_updated: "2026-11-30"
related_files: ["docs/adr/HISTORICAL-IDS.md", "docs/adr/README.md", "py-acq/tests/test_adr_numeric.py"]
---

# Numeric ADR transition verification

AI-assisted implementation and review by OpenCode. Human review is still
required. Scoped edit mode: the maintainer explicitly approved the numeric
transition, complete reference update and signed local commits. No push, PR
mutation, release activation, default flip or evidence rewrite is authorized.
Base: `c72cb1d7`; worktree: `741-adr-numeric`.

## Scope and reservation probe

On 2026-11-30, `git fetch origin main` returned upstream main `a9267a4f`.
`git ls-tree -r --name-only origin/main docs/adr`, the open PR inventory
(`gh pr list --state open --limit 100 --json number,title,files,body`), and the
paginated full ADR file list for the integration PR showed no reservation in
0056–0073. Existing competing 0036, 0038, 0053 and 0054 branch reservations
remain out of scope; this transition does not resolve or adopt them.

All 18 records and 322 tracked consumers were mapped before adding verification
artifacts. See the [crosswalk](../adr/HISTORICAL-IDS.md) for exact old/new paths.
The alias surface is one crosswalk, not duplicate ADR/redirect files. Numeric
identifiers change in source comments, diagnostic references, tests, vectors,
frontmatter, documentation and six workflow files plus Dependabot comments.
Parsed workflow configuration is unchanged; a host push coordinator may be
needed for the workflow-path commits.

The stale signing attribute now names the actual ADR-0068 file. ADR-0040 scopes
the old absence statement to its separate evaluator introduction. The fork
archive remains non-operative. All 15 accepted and three proposed imported
statuses, all other accepted/proposed/superseded statuses, and ADR decision
bodies are preserved. No adoption or new qualification is claimed.

## Observed verification (2026-11-30 UTC)

| Check / command | Observed result |
|---|---|
| `python3 -m pytest -q py-acq/tests/test_adr_numeric.py` | PASS: 23 tests; complete crosswalk, statuses/index, no stale consumer, all numeric ADR paths and signing LF attribute. |
| Same command plus `test_release_workflows.py test_line_endings.py` | PASS: 44 passed, one environment-dependent skip. |
| `python3 -B -s -m unittest discover -s qualification/tests -q` | PASS: 33 tests, including immutable evidence and standard-path wiring. |
| Missing-consumer mutation in a disposable temporary Git repo | PASS: a stale workflow comment is detected by the real tracked-text scanner; correcting it returns green. No reviewed file was mutated. |
| Parsed Python AST / JSON / YAML comparison to base after exact ID substitution | PASS: 264 modified files retain identical parsed content. Diagnostic ADR references change identity only. |
| Full renamed ADR comparison to base after exact ID substitution | PASS: all 18 decision bodies/frontmatter exactly preserved. |
| Ledger byte comparison against base | PASS: `docs/qualification-ledger.json` byte-identical. No transcript hash, date, revision or waiver edited. |
| Local Markdown links and frontmatter references | PASS: 267 checked, including repository-root `related_files` globs. |
| `bash scripts/run-shellcheck` on changed shell entry points/helpers and all adapters | PASS. An initial input mistakenly included PowerShell; corrected input excludes it. |
| `ruff check py-acq/src py-acq/tests/test_adr_numeric.py` | PASS after correcting new-test import ordering. |
| `python3 -m compileall -q py-acq/src qualification installer` | PASS. |
| `bash scripts/validate-git-executable-modes` | PASS: 37 intended executables retain index mode 100755. |
| `git diff --check` | PASS after LF normalization of one touched Python source and 13 touched JSON vectors. Their pre-existing CRLF bytes caused edited-line whitespace findings; parsed content is unchanged. |
| Gitleaks 8.30.1 on the diff and new test, repository config, redacted output | PASS: no leaks found (diff scan approximately 736 KB). No exclusions changed. |
| `npm run lint:md` | BLOCKED: pinned `markdownlint` package absent; no dependency install performed. |
| `bash scripts/test-acq-bats test/bats/160-vector-runner.bats` | BLOCKED: vendored Bats absent; no submodule installation performed. |
| `python3 -m pytest -q py-acq/tests` | NOT GREEN: 4056 passed, 132 skipped, 14 failed, 18 errors in 2190.21 seconds; exit 1. All failures/errors are in `test_coverage_shards.py` and trace to `ModuleNotFoundError: No module named 'coverage'` at `scripts/coverage_shards.py:15`, including child-process exit-code assertions. No dependency install or test bypass performed. |

The first link checker treated a pre-existing root-relative frontmatter glob as
a literal file. The corrected checker expands frontmatter globs from the repo
root and resolves Markdown links relative to their document; all resolve.

## Independent review and delivery boundary

A separate review pass compared every modified tracked file against exact
identifier substitution. Only the declared crosswalk/index/audit/archive prose,
historical evaluator clarification, signing attribute correction, new tests,
and touched-file LF normalization differ from that transform. Workflow YAML is
semantically unchanged. The review caught and corrected an archive sentence
whose historical suffix example had become a misleading numeric example.
No additional agent was spawned; this is an independent review pass by the
authoring AI, not a claim of separate-agent or human approval.

There is no INDEX.yaml in this repository; `docs/adr/README.md` is the ADR
inventory and links to the crosswalk. Standard pytest discovery includes the
new tests without changing CI dispatch or gates. No dependencies were added.

Markdown, Bats/Bash 3.2, hosted checks and native/live validation are not claimed
green. Existing tracked M1 integration work owns those final acceptance gates.
The immutable evidence stays expired/nonancestor where it was before; a new
source commit is not replacement live evidence.

The implementation commit's SSH signature was verified with `git verify-commit`;
the working tree was clean at handoff inspection. A provider/network interruption
did not discard the existing mapping or change reservation evidence. The range
check above used successful direct GitHub reads before editing, not an inference
from connectivity failure. The completed full-suite output establishes the
missing coverage dependency as the remaining Python verification blocker; it
does not establish a full pass. Rerun in the approved pinned quality environment
before claiming final acceptance.

Rollback is a reviewed revert of the numeric-transition commits, restoring the
prior filenames and consumers together. It does not undo or alter evidence.
