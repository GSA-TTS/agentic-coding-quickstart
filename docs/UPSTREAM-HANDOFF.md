---
title: "Python integration handoff"
description: "M1 review inputs, stable ADR identifiers and separate merge/publication boundaries"
status: draft
tier: 2
last_updated: "2026-11-30"
related_files: ["docs/adr/0053-opt-in-python-prerelease-channel.md", "docs/adr/README.md", "docs/howto/release-gate-setup.md", "docs/M1-ASSEMBLY-REVIEW.md"]
---

# Upstream handoff

The [assembly review](M1-ASSEMBLY-REVIEW.md) records the fixed-input audit,
proposed identifier mapping, blocked checks and final-candidate review scope.

This branch brings the Python `acq` implementation and its supporting work, developed
in a personal fork that has since been retired, into
`GSA-TTS/agentic-coding-quickstart`. It records review inputs, not an acceptance
decision. Repository settings described here are checkout records, not a live
GitHub settings audit.

**Decision boundary.** [ADR-0053](adr/0053-opt-in-python-prerelease-channel.md)
approves M1 opt-in integration before publication: ordinary commands and
installers remain Bash, and Python publication requires separate approval of
accepted-main source, staged bytes and current native evidence. It does not
authorize a default flip, release activation or evidence-ledger changes.

**ADR identifiers.** Eighteen imported decisions currently use `0038m` through
`0055m`. Keep those identifiers until maintainers approve one combined mapping
against the current main and reserved branch inventory. A rename touches code,
tests, workflow references and the qualification surface; it requires fresh
evidence, not relabeling old transcripts or rewriting ledger assertions.

## What is included

- **Python implementation:** readable, stdlib-only runtime code in
  [`py-acq`](../py-acq/README.md), versioned JSON results, backend adapters,
  host-held configuration and state migration, and bundled pinned kits.
  `ACQ_IMPL` selects the implementation; ordinary Windows launchers default to Bash during M1,
  while the POSIX Bash entry point defaults to Bash (ADR-0047m/0048m).
- **Installers:** the explicit pinned Python preview routes in `install.sh` and
  `install.ps1` verify release archives and
  `provenance.json` against `SHA256SUMS`, accept an independent
  `--sha256`/`-Sha256` pin of that file, verify GitHub artifact attestations
  when `gh` is available, support offline sources and user-scope installation,
  record informational provenance receipts, and preserve backend setup. Local
  receipts do not authorize deletion of preview-tree contents. Ordinary installer
  invocation retains the stable Bash route. See
  [acq v1 installers](howto/acq.md#acq-v1-installers).
- **Qualification:** the [`qualification/`](../qualification/README.md) harness,
  language-neutral vectors, live backend oracles, and
  [`qualification-ledger.json`](qualification-ledger.json) implement three tiers
  of evidence. Supported platforms and currently qualified cells are different
  claims; offline tests do not establish live enforcement.
- **Release asset build:** `.github/workflows/build-assets.yml` builds every
  per-platform archive from pinned runtimes (python-build-standalone for POSIX,
  the python.org embed for Windows) and the exact-hash validator `wheelhouse/`
  as `installer/assets.json` enumerates them, generates `provenance.json`,
  enumerates the complete set with `scripts/gen-install-assets`, and installs it
  offline on Linux and Windows. On pull requests it runs as a dry run
  (uploading workflow artifacts only, cross-building `macos-arm64` on Linux
  because Apple-silicon runners did not start on the fork);
  It remains nonpublishing fixture infrastructure, not a `5.0.0-rc.N` publisher.
  `.github/workflows/release.yml` independently assembles Bash stable installer,
  Windows ZIP and validator-wheelhouse assets after a main/4.x guarded tag.
  Neither route requires Intel Mac assets. Preview publisher inputs, signing and
  activation require separate authorization (ADR-0042m, ADR-0050m, ADR-0053).

## Suggested review order

1. Read [`docs/spec/acq-v1.md`](spec/acq-v1.md), its approval-status note,
   [`GLOSSARY.md`](../GLOSSARY.md), and ADR-0038m through ADR-0045m (then 0051m and 0052m, the acq-owned sbx base kit and msb base image).
2. Review migration and trust boundaries against ADR-0032/0035/0037, then the
   adapter capability contract and Python implementation notes. Read corrections
   and amendments in ADR-0046m/0047m/0048m as well as their original decisions.
3. Compare the vector manifest and
   [test-retirement inventory](test-retirement-inventory.md) with Tier-1 and
   Tier-2 checks; inspect the live transcript metadata and waivers separately.
   The ledger gate requires recorded revisions to be ancestors of the evaluated
   commit. Squashing or cherry-picking the branch may require new evidence.
4. Review installers, runtime provenance, release packaging and the
   [release setup guide](howto/release-gate-setup.md) together. Compare the
   enumerated assets with what the workflow actually produces.
5. Resolve the governance and administration choices below before relying on
   the proposed gates. All ADRs are linked in the [ADR index](adr/README.md).

## Imported ADR inventory (identifiers retained pending mapping approval)

Statuses below are the recorded frontmatter statuses, not upstream approvals.
“None” means no upstream ADR is explicitly extended or superseded by this
record; sibling fork decisions are cited in the records themselves.

| ADR and title | Status | Summary | Upstream relationship |
|---|---|---|---|
| [0038m — Portable acq v1 compatibility contract](adr/0038m-portable-acq-v1-compatibility-contract.md) | accepted | Preserves deliberate commands, state and security semantics while defining structured results. | None; defines the replacement contract. |
| [0039m — Rewrite verification and test-retirement strategy](adr/0039m-rewrite-verification-and-test-retirement-strategy.md) | accepted | Separates subprocess contract evidence, implementation tests and live qualification. | Builds on the Bash suite adopted in ADR-0025; no formal supersession. |
| [0040m — Backend adapter capability contract](adr/0040m-backend-adapter-capability-contract.md) | accepted | Declares transport-neutral capabilities, error codes and trust ownership. | Supersedes ADR-0010's Adapter contract section. |
| [0041m — Configuration and state migration behavior](adr/0041m-configuration-and-state-migration-behavior.md) | accepted | Defines forward-only, atomic migration and consented security-exception recreation. | Extends ADR-0035 host authority; preserves ADR-0032 backend-state boundary. |
| [0042m — v1 installation, runtime ownership, and update channels](adr/0042m-installation-runtime-ownership-and-update-channels.md) | accepted | Specifies app-private CPython, checksum-verified archives and the offline asset set. | Continues the installation subject of ADR-0026; no formal supersession. |
| [0043m — Language-neutral test-vector format and runners](adr/0043m-language-neutral-test-vector-format-and-runners.md) | accepted | Defines JSON vectors, dual runners, normalization and sentinel conformance. | None. |
| [0044m — Live cross-platform qualification matrix and transcript](adr/0044m-live-cross-platform-qualification-matrix-and-transcript.md) | accepted | Defines live oracles, currency, waivers and the ledger gate. | Qualifies ADR-0035/0037 host enforcement; no formal supersession. |
| [0045m — Home-agent handoff and bounded autonomy contract](adr/0045m-home-agent-handoff-and-bounded-autonomy-contract.md) | accepted | Records fork-only authorization, retained gates, stop conditions and their enforcement limits. | None; fork governance. |
| [0046m — CLI dispatch layer and command modules](adr/0046m-cli-dispatch-and-command-modules.md) | accepted | Separates Python dispatch from command handlers and records remaining size-limit debt. | None. |
| [0047m — acq coexistence mechanism (ACQ_IMPL runtime switch and --channel installer seam)](adr/0047m-acq-coexistence-mechanism.md) | accepted | Defines implementation selection and installer channels; corrects earlier completeness claims. | None. |
| [0048m — historical Windows Python-default decision](adr/0048m-windows-defaults-to-the-python-implementation.md) | accepted, M1-superseded | Records the managed runtime gates; ADR-0053 restores Bash as the ordinary command default. | ADR-0053 supersedes its default selection for M1. |
| [0049m — CI-only Python quality tools, pinned with hashes](adr/0049m-ci-only-python-quality-tools.md) | accepted | Pins lint, typing, security and coverage tooling outside the runtime. | None. |
| [0050m — Release signing scaffolding](adr/0050m-release-signing-scaffolding.md) | accepted | Secret-gated Sigstore, Authenticode and macOS signing that is a no-op until upstream configures credentials. | None; extends ADR-0042m's release provenance. |
| [0051m — acq supplies the sbx sandbox base kit instead of a built-in agent](adr/0051m-sbx-base-kit-is-acq-owned.md) | accepted | Passes acq's own base kit to `sbx create` so a change in sbx's built-in agent kit format cannot break create. | Builds on ADR-0030 (acq's devenv base image). |
| [0052m — msb's shell agent and the ro-mount canary use acq's base image](adr/0052m-msb-base-image-is-acq-owned.md) | accepted | The Bash msb backend and the canary use the same base image as the Python backend. | Builds on ADR-0030. |
| [0053m — Fail-closed limited legacy transition](adr/0053m-quiescent-byte-key-transition.md) | proposed | Refuses ambiguous non-ASCII mutations without automatic legacy key migration. | Extends ADR-0041m. |
| [0054m — Python vector pytest shards](adr/0054m-python-vector-pytest-shards.md) | proposed | Retains whole-file coverage and fail-closed aggregate checks. | None. |
| [0055m — Parallel Python quality coverage](adr/0055m-parallel-python-quality-coverage.md) | proposed | Shares bounded local and hosted coverage partitions. | Extends ADR-0049m. |

## Governance facts for upstream decision

- **Specification approval:** the spec records its merge on 2026-11-02, but no
  human approval of its user stories. Implementation proceeded although
  ADR-0045m deferred implementation until final specification approval. Upstream
  decides how to resolve that recorded status.
- **Historical red gates:** ADR-0045m's enforcement-status note records merges
  touching the Tier-3 surface while its gate was red, followed by later or still
  pending re-qualification. ADR-0048m records the project lead's Windows default
  approval before every original gate held. These records remain review inputs.
- **Retired permissions:** [`AGENTS.fork.md`](../AGENTS.fork.md) is a deprecated,
  non-operative archive. Current authorization follows `AGENTS.md` and applicable
  maintainer instructions; archived permissions do not override them.
- **ADR-0045m gates:** distinct-agent review, human-only merging and fresh live
  evidence are recorded policy. Required checks and reviews are not enforced
  in the fork. The dated ADR note records PR-only, signed-commit, no-delete and
  no-force-push protections, but an empty required-check list and zero required
  approvals. The proposed release ruleset and CODEOWNERS review are not enforced;
  upstream chooses rulesets, owners, required checks and review requirements.
- **Ledger waivers:** two waivers for msb/Linux aarch64 and sbx/Linux x86_64
  expire on 2027-02-05 and cite the retired fork's qualification issue (the
  earlier msb/Linux x86_64 waiver was retired by a live PASS run). They are
  retained as evidence metadata, not silently transferred acceptance. Live
  qualification requires new reviewed live runs; historical waiver references
  and ledger changes remain under administrator custody.
- **Releases and tokens:** `ENABLE_RELEASES` is recorded as unset in the fork.
  A fork experiment exercised the PR/gate/tag sequence but proposed `4.0.1`
  against a `4.1.1` manifest without release tags; that PR was closed. Upstream
  decides release enablement, version history, token ownership and permissions.
- **Signing:** ADR-0050m adds release steps for Sigstore keyless signing of
  `SHA256SUMS`, Windows Authenticode and macOS codesign plus notarization, each a
  no-op until its repository variable and credentials are set
  ([release signing](howto/release-signing.md)). Upstream decides whether to
  enable them, the signing identities, credential custody and access, and runtime
  patch ownership/cadence (still a proposal in `py-acq/README.md`). Artifact
  attestations and checksums do not supply OS code signing.

## CI and administration assumptions

`vars.ENABLE_RELEASES == 'true'` and `refs/heads/main` gate the stable Bash
`Release PR` phase; its matching stable 4.x identity check precedes the tag job
and Bash-only assets. The Python builder and Tier-3 gate are not dependencies.
`secrets.RELEASE_PLEASE_TOKEN` is optional and falls back to `github.token`.
Actions must be allowed to open PRs, and release PRs must reliably receive
checks before a maintainer makes those checks required. No repository settings
are changed by this documentation.

ADR-0045m records these check contexts. They are candidates to reconcile with
upstream policy, not an enforced required-check list:

| Check name | Role |
|---|---|
| `pre-commit` | Hook checks, including ShellCheck and markdownlint |
| `Markdown Lint` | Markdown changes |
| `vectors` | Tier-1 corpus |
| `ruff, mypy, bandit and coverage` | Python quality |
| `acq offline suite under bash 3.2` | Stable aggregate over the Bash matrix |
| `Windows` | Stable Windows aggregate |
| `Conventional Commit Title` | PR title validation |
| `Tier-3 release gate` | Ledger check on PRs, main pushes and weekly runs |

The unchanged Tier-3 PR workflow uses the base branch's qualification rules;
changing the gate and satisfying it are separate reviews. ADR-0053 allows
opt-in-safe merging before accepted-main evidence, but the current PR check is
still red. The administrator must explicitly reconcile required-check policy
with that sequencing, retaining a visible blocking gate for Python publication.
A prerelease label does not waive qualification. The stable Bash release route
is independent; the manual Python publisher remains separately held.

[CODEOWNERS](../.github/CODEOWNERS) has ten entries: `*` names
`@GSA-TTS/agentic-coding-team`; each of `/.github/workflows/`, `/AGENTS.md`,
`/SECURITY.md`, `/docs/qualification-ledger.json`, `/qualification/`,
`/scripts/qualify-backend-cell`, `/scripts/qualify-msb-ro-mount` and
`/.github/CODEOWNERS` and `/py-acq/src/acq_py/hostexec.py` names
`@GSA-TTS/agentic-coding-admins`. Those teams cannot
own paths in the personal fork. Upstream must confirm team eligibility and
choose whether to require their reviews.

`qualification.host` publishes a `chore/ledger-*` branch and PR to the upstream
repository (the remote whose URLs are all `GSA-TTS/agentic-coding-quickstart`,
normally `origin`), or to a personal fork named with `--remote` (ADR-0044m, amendment
of 2026-11-14). It never pushes `main` or a tag and refuses any other `GSA-TTS`
repository. Whether an agent may run it without per-run approval, and whether
workflows should run on those branches, are maintainer decisions. Running the
publisher requires separate approval of its network writes.

## Integration and evidence boundaries

- Carry current `main` into the candidate with signed merges, preserving its
  ancestry. The evaluator and prior ancestry restoration are already integrated.
  Choose final integration text and strategy separately: M1 is non-breaking only
  if all ordinary Bash contracts remain intact. Historical breaking titles and
  closing keywords are not authorization to ship M2 or close issues.
- Recorded entries cannot carry over a Tier-3 surface change or ADR-renaming
  commit. Fresh evidence is recorded after acceptance on `main`; no existing
  transcript or waiver is silently reidentified.
- Offline tests, and local runs of the oracles that are not recorded as transcripts,
  are not live qualification evidence.
