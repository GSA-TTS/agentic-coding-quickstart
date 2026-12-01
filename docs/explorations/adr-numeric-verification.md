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

## Authorized dependency completion and signed integration reconciliation

After the initial handoff, the coordinator authorized pinned test dependency
setup and reconciliation with the two merged integration follow-ups. Direct
GitHub reads and fetch established integration head `e112e360`: its only changes
since `c72cb1d7` are the explicit POSIX runtime-override fix and the Python README
qualification/support clarification. Neither introduces an ADR reservation.
This is a merge of separately reviewed work, not new runtime design by the
numeric transition. The README conflict retains the incoming qualification
wording and substitutes canonical numeric references. No status or ledger edit
was required.

The Python tools were installed from `py-acq/requirements-quality.txt` using
`--require-hashes --no-deps --only-binary :all:`. `pip check` reports no broken
requirements; pytest is 9.2.0 and coverage is 7.17.0. The test environment is
outside the checkout at `/tmp/opencode/741-adr-numeric-quality`. Its initial
project-local location caused Markdown traversal to reject the interpreter
symlink; relocation emitted filesystem attribute I/O errors. The original
directory is absent, imports and `pip check` succeed, and actual test execution
below validates the tools used. No lint exclusions or repository dependencies
were changed.

Pinned Node dependencies were installed with
`npm ci --prefix .github/linters --ignore-scripts --no-audit --no-fund`; no package
scripts execute during setup. The three Bats submodules were initialized at
their existing recorded commits. No pin or submodule commit changed.

| Completion check | Observed result |
|---|---|
| Pinned pytest on `test_coverage_shards.py` | PASS: 35 tests. This file contained all 14 failures and 18 setup errors in the earlier full run. |
| Pinned pytest on coverage shards, numeric ADRs, incoming POSIX runtime overrides, release workflows and line endings | PASS: 260 tests after merge reconciliation. |
| Evaluator offline unittest suite | PASS: 33 tests after reconciliation. |
| `npm run lint:md` | PASS with pinned Markdownlint 0.41.1 after relocation; no diagnostics. |
| `npm audit --prefix .github/linters --omit=dev --audit-level=high` | PASS: zero vulnerabilities. |
| Bats `01-test-runner.bats` and `172-pytest-sharded-runner.bats` | PASS: 23 tests. The initial attempted filename `160-vector-runner.bats` did not exist; corrected to actual runner files. |
| `bash -n acq acq-python` | PASS. |
| ShellCheck on `acq acq-python` | Two SC2034 warnings at acq lines 71–72. Both reproduce exactly on fetched integration head `e112e360`; unchanged by numeric transition/reconciliation. No suppression or out-of-scope fix. |

No repeated full Python run was performed solely to replace its historical
report. The dependency-corrected consumer checks above are separate results,
not a fabricated full-suite pass. Hosted/native/live acceptance remains the
coordinator's integration gate; workflow-comment edits may need a host push.

The independent reconciliation pass confirms `acq` and `acq-python` equal the
incoming integration versions after numeric ID substitution, and the README
equals the incoming support/qualification text after the same substitution.
All 18 renamed statuses and bodies and the immutable ledger remain unchanged.

## Current-base schema reconciliation

The coordinator authorized a further signed merge after the persisted-schema
fix merged into the integration candidate. Clean `ee0e1b8c` was preserved;
direct fetch verified remote Python head
`fc8c976f4e04a8d2c1cdc60f788b965d084fd517`. Its ancestry includes merge commit
`f42d7da54dec86b7e1ca7bdd0193605bc570908d`, whose second parent is fetched
upstream main `a9267a4f1b55aa208b8dfe2cef7fb10df16e1287`. No rebase or history
replacement was used.

The incoming change touches seven schema-related source files and adds
`test_persisted_versions.py`. The only content conflict is a `config_schema()`
docstring: retain the incoming unsupported/malformed/conflicting-marker wording
rather than the old newer-marker-only description. Every one of the eight files
was independently compared with the incoming revision after the exact numeric
identifier transform; all match byte-for-byte as text. Thus schema behavior and
tests are retained, not recreated or weakened. The ledger is byte-identical to
the original base, and no ADR body or status changed during this merge.

| Focused post-resolution check | Observed result |
|---|---|
| Pinned pytest: `test_persisted_versions.py test_config.py test_migration.py test_adr_numeric.py` | PASS: 250 tests in 35.48 seconds. Initial command included nonexistent `test_state.py`, ran no tests, and was corrected to the actual files. |
| Evaluator offline suite | PASS: 33 tests. |
| Exact eight-file incoming comparison | PASS: only numeric ID substitutions relative to `fc8c976f`, including the conflict resolution. |
| ADR local links/frontmatter and complete-consumer tests | PASS. |
| Ruff source/new ADR test, compileall, pinned Markdownlint | PASS. |
| Intended executable modes and diff whitespace | PASS: 37 executable entries, no whitespace diagnostics. |
| Gitleaks 8.30.1, redacted merge diff | PASS: no leaks found, approximately 24 KB scanned. |

The completed full suite was not duplicated for this reference reconciliation.
No new reservation, dependency, release gate, default route, status promotion or
evidence rewrite was introduced. Publication of the existing branch remains
with the coordinator; workflow-comment changes may require a host token.
