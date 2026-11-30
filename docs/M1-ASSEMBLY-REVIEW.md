---
title: "M1 assembly review and decision boundaries"
description: "Fixed-input audit, proposed ADR mapping and outstanding acceptance work for the opt-in candidate"
status: draft
tier: 2
last_updated: "2026-11-30"
related_files: ["docs/UPSTREAM-HANDOFF.md", "docs/adr/0053-opt-in-python-prerelease-channel.md", "docs/howto/release-gate-setup.md", "scripts/validate-git-executable-modes", "test/bats/150-exec-bits.bats"]
---

# M1 assembly review

AI-assisted audit of Python input
`6ddd4b70d60cf18304a4e92cf0929898e1625673` and main input
`a9267a4f1b55aa208b8dfe2cef7fb10df16e1287`. This records review inputs and
blocked acceptance, not merge, publication or production approval.

## Ancestry and bounded delivery

The Python input already includes the prior main-ancestry restoration, CI
rewrite, Apple Silicon smoke, installer-channel work and delivered safety/parity
fixes. Only main's pinned PR-title action update was missing. Signed merge
`c4ef02960e900369db3d592e5d3276e400c42c35` preserves the exact Python and main
inputs as its two parents. No repeat ancestry-repair commit was needed.

The assembly cleanup is limited to:

| File | Change or disposition |
|---|---|
| `.github/workflows/pr-lint.yml` | Carry the accepted main action pin by signed merge only. |
| `AGENTS.md`, `AGENTS.fork.md` | Preserve fork provenance as a deprecated, non-operative archive, not active permission overrides. |
| `CONTRIBUTING.md` | Correct dual-channel installer and test-suite descriptions; expose separate release approval. |
| `docs/UPSTREAM-HANDOFF.md` | Refresh the 18-record inventory, ancestry and merge/publication boundaries; retain historical evidence. |
| `qualification/BOOTSTRAP.md` | Distinguish historical inactive introduction from current integrated workflow/CLI presence. |
| `docs/howto/release-gate-setup.md` | State the approved channel boundary and unresolved current workflow coupling. |
| `docs/M1-ASSEMBLY-REVIEW.md` | Record this audit and candidate review scope. |
| `docs/adr/*m-*.md`, references, ledger | Held pending mapping/evidence decisions; no rename or evidence rewrite. |

No unrelated secret-recovery or uninstall branches were included. No push, PR
mutation, main merge, default flip, release activation, publication, rebase or
force-push is part of this delivery.

## Proposed ADR mapping — not approved or applied

The exact checkout has 18 `m` records, `0038m` through `0055m`: 15 with
`accepted` frontmatter and three newer `proposed` records. A tracked-text scan
found 980 identifier/slug references in 321 files, including code, tests,
workflows, installer inputs and qualification files. Accepted fork frontmatter
does not itself establish upstream approval.

The combined inventory already uses non-suffixed 0053 for the preview-channel
decision and 0054 for scalar kit comments. Local remote-tracking branches also
claim 0053 for credential revisions and 0054 for terminal preparation. Thus
stripping `m` or using a historical constant offset is unsafe. The following
fresh contiguous range is a **proposal based on local remote refs**, not a live
reservation or instruction to rename:

| Existing identifier | Proposed identifier | Decision |
|---|---|---|
| 0038m | 0056 | Portable compatibility contract |
| 0039m | 0057 | Rewrite verification and test retirement |
| 0040m | 0058 | Backend capability contract |
| 0041m | 0059 | Configuration and state migration |
| 0042m | 0060 | Installation, runtime ownership and channels |
| 0043m | 0061 | Language-neutral vectors |
| 0044m | 0062 | Live qualification matrix and transcript |
| 0045m | 0063 | Historical fork autonomy contract |
| 0046m | 0064 | CLI dispatch and command modules |
| 0047m | 0065 | Coexistence mechanism |
| 0048m | 0066 | Historical Windows Python-default decision |
| 0049m | 0067 | CI-only quality tools |
| 0050m | 0068 | Release signing scaffolding |
| 0051m | 0069 | ACQ-owned SBX base kit |
| 0052m | 0070 | ACQ-owned MSB base image |
| 0053m | 0071 | Limited legacy byte-key transition |
| 0054m | 0072 | Whole-file vector pytest shards |
| 0055m | 0073 | Parallel quality coverage |

**Human decision needed:** reserve a collision-free range against current main
and active branch reservations; approve retaining the historical governance ADR;
resolve proposed ADR statuses; authorize the complete reference/surface rename.
The slug tail can remain unchanged. Update `docs/adr/README.md`, this table,
frontmatter references, source/test/workflow identifiers and the obsolete
absence statement in ADR-0040 in one reviewed transition. Verify all links and
remaining identifier forms, then rerun final-head checks before live evidence.

Two ledger waiver `issue` fields cite the retired fork's qualification tracker.
They are evidence assertions under administrator custody, not ordinary doc
links. Do not change their identifiers, hashes or dates, or relabel old
transcripts. Append new reviewed evidence or make a separately approved ledger
transition. Historical ADR tracking links may remain provenance; they grant no
current authorization. This cleanup deliberately does not erase them.

## Ordinary defaults and release boundaries

Source inspection and focused offline tests support the M1 front doors:

- POSIX `acq` defaults to Bash; `acq-python` explicitly selects Python.
- Ordinary Windows `acq.cmd`/`acq.ps1` default to Git Bash; preview-named
  commands select Python and preserve the caller's implementation choice.
- Dual installers default to Bash. Python requires an explicit RC pin, an
  isolated preview root and preview-named commands. Native update/backout is
  not established by this Linux run.
- `package.json` exposes only Bash `acq` and retains version 4.2.1. The stable
  installer bodies retain brew/npm/clone or Windows Bash routes. Homebrew and
  npm preview activation authority/content were not established here.

The bounded follow-up restores an independent stable Bash workflow; the Python
publisher remains held. Intel macOS support/assets are explicitly excluded from
both channels by the operator's clarified scope.

| Surface | Observed mismatch or required proof |
|---|---|
| `.github/workflows/release.yml` | Restores stable Bash PR/tag/validator/assets jobs with administrator opt-in, main/4.x identity guards and no Python Tier-3/builder dependency. A separate tag phase prevents a merged major/RC manifest from bypassing the stable guard. |
| `.github/workflows/build-assets.yml` | Unconditionally stages `package.json` version plus `-rc.0`, presently `4.2.1-rc.0`, even for signed calls. This is a nonpublished CI fixture, not the approved `5.0.0-rc.N` release identity. |
| `scripts/assemble-release`, `scripts/gen-provenance`, `installer/assets.json` | Need one accepted source/version/channel identity and proof that every staged archive, runtime, checksum and receipt agrees. |
| `release-please-config.json` | Stable automation no longer updates Python version files. Manual preview version/publisher ownership still needs a separately scoped strict input contract. |
| Stable Homebrew/npm/Windows assets | Four-platform stable wheelhouses and Windows Bash/embedded-validator payload are restored and exercised with offline fixtures. Native acceptance and activation remain unproved; Intel Mac assets are not required. |

The existing breaking integration title is historical intent, not a safe M1
squash classification. A non-breaking M1 title is justified only after ordinary
Bash behavior, state and independent release routes are proven. Select final
merge text explicitly without historical closing keywords; reserve default-flip
breaking classification for separately approved M2. Do not mutate PR metadata
or release configuration as part of this documentation delivery.

## Actual Tier-3 failure and administrator decision

Hosted Tier-3 run `46369213129` at the Python input evaluated base-branch rules
successfully and failed with **0 qualified, 2 waived, 5 blocked**. Its Linux
x86_64 MSB entry points at `c0b17a1c0052`, where the hosted gate could not find
the committed oracle; four Mac/Windows entries predate qualification-surface
changes. Local full-history evaluation instead reports that Linux revision is
not an ancestor. The two waivers expire 2027-02-05. Neither result is green or
new qualification.

ADR-0053 permits opt-in-safe merge before publication so new evidence can bind
to accepted main. The host recorder requires a clean revision on a remote main,
while the current PR workflow reports a failing Tier-3 check before that merge.
The administrator must explicitly reconcile required-check policy and reviewed
merge sequencing, then enforce current evidence for Python publication without
blocking independent Bash releases. No check is disabled, waived or relabeled
here; repository settings were not changed or live-audited.

## Verification transcript and candidate blockers

| Check at assembly | Observed outcome |
|---|---|
| `git diff --check` | PASS. |
| Required frontmatter, changed-document local link paths and `related_files` | PASS by a local read-only path/frontmatter check; remote links and anchors still require hosted validation. |
| `sh -n install.sh`, `ACQ_IMPL=bash bash acq version`, `sh install.sh --help` | PASS: syntax accepted, Bash version report emitted, ordinary help described brew/npm/clone; no install or network request. |
| Signed merge parents and ancestry | Exact Python and main inputs preserved; SSH signature verified by Git. |
| `bash scripts/validate-git-executable-modes` | PASS: all 36 curated entries are stage-0 `100755`. |
| Exact manifest versus tracked executable inventory | FAIL: `scripts/test-py-acq-sharded` is tracked `100755` but absent from the curated manifest. Hosted pre-commit and Bash 3.2 shard 3 fail the same completeness test at `test/bats/150-exec-bits.bats:281`. Repair the manifest deliberately; do not weaken the test. |
| `PYTHONPATH="$PWD/py-acq/src:$PWD" pytest -q py-acq/tests/test_preview_install.py py-acq/tests/test_install.py py-acq/tests/test_windows_launchers.py` | PASS: 81 passed, 62 platform skips under Python 3.14.4; not shipped-runtime or native Windows qualification. |
| `python3 -B -s -m unittest discover -s qualification/tests -q` | PASS: 33 offline evaluator tests. |
| `PYTHONPATH="$PWD" python3 -B -s -P -m qualification.gate check` | FAIL: five blocked cells, two waived, zero qualified. An initial invocation without explicit PYTHONPATH failed import under `-P`; corrected evaluator-path invocation produced the actual verdict. |
| `npm run lint:md` | BLOCKED: pinned `markdownlint` dependency absent in this worktree. No dependency installation authorized or performed. |
| Full Bats/Bash 3.2, all pytest shards/coverage, security scans, build/native installs | Not rerun locally for this docs delivery. Bats submodules and Node dependencies are absent; hosted final-head gates remain required. |

## Final-candidate review scope

Freeze the final candidate after approved identifier and release-routing work.
Confirm current-main ancestry and signed carry-forward, then obtain independent
human/non-authoring review of the entire import, not just this docs diff. Review
all changed paths against main, especially credential/terminal handling,
filesystem ownership, subprocess resolution, config migration, backend kit
composition, installers, state/backout and release/evidence trust boundaries.

Run the main-target combined gates at that exact head: pre-commit, markdown/link
validation, complete Bats and Bash 3.2 matrices, vector aggregate with all shard
evidence, pinned Ruff/mypy/Bandit and aggregate coverage, Windows launcher/runtime
checks, native Apple Silicon pytest/install, and packaged offline identity and
completeness. Treat skips and fixtures distinctly from native live evidence.
The executable-manifest failure was repaired by signed increment
`f65d127d79abf4b7e161330dc64e1abf431ff31e`; rerun the full hosted gates before
claiming combined acceptance.

After separately approved opt-in merge, collect source-and-byte-bound native
install/upgrade/backout and live backend transcripts on claimed cells from the
accepted main revision. Administrator review owns signing, release activation,
required-check policy and append-only ledger evidence. Any intervening
behavior/surface change requires renewed checks and applicable evidence.

This author's second-pass diff review is self-review of bounded cleanup, not
independent approval of the 689-path candidate import measured before cleanup.

## Authorized follow-up increments

The executable inventory repair preceded release work: the validator and literal
Bats fixture now include `scripts/test-py-acq-sharded`, with the count assertion
updated to 37. The tracked-index completeness regression is unchanged. The
omission comparison failed before the repair and passes afterward; a real
temporary Git fixture passes with 37 entries and rejects a staged `100644`
runner. ShellCheck and diff hygiene pass. Independent read-only review by agent
`8defe10d-cfde-49db-94a5-7b8ab4d48916` caught the stale fixture/count before
delivery and found no remaining blockers after repair. Full Bats execution is
blocked locally by absent vendored dependencies.

Release separation uses the existing stable main asset contract, excluding Intel
Mac. Workflow regressions execute main/4.x identity refusal and real offline
stable packaging with synthetic wheelhouse/runtime bytes; they do not publish,
contact backends or certify native installs. The initial coupling/guard tests
failed against the old workflow and passed after separation. A local missing
`zip` executable prompted using the standard-library ZIP writer for packaging,
not installing a dependency. Existing optional Python signing scaffold stays
inactive; the stable workflow does not call it. Python fixture `rc.0` identity
is not promoted to publishable `5.0.0-rc.N` input.

**Held decisions remain:** strict manual preview publisher/source/version/bytes
contract, publication/signing activation, administrator Tier-3 required-check
policy, ADR numbering/status transition and evidence-ledger custody. The
unchanged Python Tier-3 failure remains visible. No unrelated branches, default
flip, main merge, push or PR mutations are included.

Independent release review identified historical breaking commit
`91fc86c8` as a possible source of a major release-please proposal. The stable
guard refuses a merged non-4.x manifest; it does not rewrite that history or
choose an override. Maintainers must explicitly choose final integration
classification or a stable-version override before expecting automated Bash
4.x delivery. This is a governance blocker, not authority to activate releases.

Follow-up verification: 99 focused release-workflow/installer/preview tests
passed (18 workflow cases), including real offline stable packaging and
checksum verification with synthetic inputs. Ruff, installer syntax, diff
hygiene and changed-document local paths passed. Independent exact-diff reviewer
`46b3160e-231e-4b4a-b803-410228f48600` reran 52 workflow/install tests and
negative mutations for widened major-version guards, missing manifest checks,
matrix/runtime/hash/permission/credential/attestation changes. All requested
mutations were detected after strengthening the tests; no remaining source
blockers were reported. Historical major-version classification remains a human
blocker. Full hosted gates, Markdown dependencies, real signing/publication and
native qualification remain unexecuted here. The earlier table records the
initial audit, not the status of these later repaired increments.
