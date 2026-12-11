---
title: "Contributing to Agentic Coding Quickstart"
description: "Development, verification, and contribution workflow for acq"
status: canonical
tier: 2
last_updated: "2026-12-10"
---

# Contributing to Agentic Coding Quickstart

Thank you for contributing! This repository helps GSA teams use AI coding agents effectively.

## Ecosystem Overview

This repo is one of three in the agentic coding ecosystem:

| Repo | Focus | Typical Contributions |
|------|-------|----------------------|
| **[Quickstart](https://github.com/GSA-TTS/agentic-coding-quickstart)** (you are here) | Environment setup | SBX fixes, troubleshooting docs, config improvements |
| **[Playbook](https://github.com/GSA-TTS/agentic-coding-playbook)** | Standards & practices | Coding standards, skills, templates |
| **[Patterns](https://github.com/GSA-TTS/agentic-coding-patterns)** | Community sharing | Workflows, lessons learned, tool examples |

**Not sure where your contribution belongs?** Open a GitHub issue to discuss.

## Getting Help

- **Questions:** Open a GitHub issue or start a discussion (others benefit too)
- **Bugs:** Open a GitHub issue with steps to reproduce
- **Security issues:** See [SECURITY.md](SECURITY.md) — direct fixes preferred

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Commit Message Guidelines](#commit-message-guidelines)
- [Pull Request Process](#pull-request-process)
- [Development Standards](#development-standards)
- [Testing Requirements](#testing-requirements)

---

## Code of Conduct

This project operates under professional standards of conduct. All contributors:

- Be respectful and constructive in all interactions
- Follow security requirements outlined in `AGENTS.md` and `CODING_PRACTICES.md` (in the GSA agentic-coding-playbook)
- For security issues, see [SECURITY.md](SECURITY.md)

---

## Getting Started

### Prerequisites

- Docker (for SBX containers)
- Git
- Basic understanding of the SBX tooling and USAi API endpoints

### Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/GSA-TTS/agentic-coding-quickstart.git
   cd agentic-coding-quickstart
   ```

2. Read the core documentation:
   - `AGENTS.md` — Behavioral rules for AI agents
   - `CODING_PRACTICES.md` (GSA agentic-coding-playbook) — Secure coding standards
   - `docs/howto/sbx.md` — sbx CLI setup guide

3. Follow the quickstart to set up your environment

### What's in this repo

| File/Directory                      | Purpose                                                    |
| ----------------------------------- | ---------------------------------------------------------- |
| `acq`                               | Entry point — pluggable-backend wrapper (msb by default, or sbx) |
| `acq.backends/`                     | Backend adapters (`common.sh`, `sbx.sh`, `msb.sh`, `kit-translate.sh`, `secret-store.sh`, `progress.sh`, `prompt.sh`) |
| `install.sh`, `install.ps1`         | Bash-default dual-channel installers (ADR-0053). Ordinary invocation retains the stable Bash route; an explicit pinned Python preview uses an isolated root and preview-named commands. The preview verifies the release archive and provenance, supports offline assets, and never installs the current checkout (see `docs/howto/acq.md`, "acq v1 installers"). |
| `scripts/rotate-apikey`             | Rotate your USAi API key secret (`acq usai-rotate-api-key`) |
| `scripts/test-acq-bats`             | Offline unit suite for acq (bats-core) |
| `scripts/test-acq-bats-changed`     | Local hook: changed/referencing Bats files plus smoke, full suite on uncertainty |
| `scripts/test-acq-bash32`           | Same suite, or a syntax preflight, under a verified Bash 3.2.57 (helpers: `scan-heredoc-subst.py`, `fetch-bash32-oci.py`) |
| `scripts/bats-shard`                | Picks the `test/bats` files for shard `I/N` (used by `ACQ_BATS_SHARD=I/N`) |
| `scripts/verify-backends`           | Live end-to-end backend verification (needs Docker or KVM) |
| `.pre-commit-config.yaml`           | Optional pre-commit hooks (secret detection, file hygiene) |
| `AGENTS.md`                         | Rules for working **on this quickstart repo**              |
| `docs/howto/acq.md`                 | acq how-to guide and backend selection                     |
| `docs/BACKEND_GUIDE.md`             | Per-backend strengths, tradeoffs, and configuration       |
| `docs/howto/msb.md`                 | msb (microsandbox) setup guide — the default backend       |
| `docs/howto/sbx.md`                 | sbx CLI setup guide — the alternative backend              |
| `docs/CONCEPTS.md`                  | How it works, customizing, extra kits, optional integrations |
| `docs/KNOWN_FAILURE_MODES.md`       | Troubleshooting guide                                      |

---

## Local Development Checks

Run CI checks locally before pushing to catch issues early.

### Experimental sibling testing

When a sandboxed coding agent cannot create nested guests, the
[session-scoped MSB sibling worker](docs/howto/msb-live-development.md) lets it
request supported live reproductions and inspect results through a shared mailbox.
A user explicitly starts a reviewed host worker once per development session.
Candidate code runs with that host account's permissions: use trusted development
candidates only. Prefer offline tests first; required remote CI remains authoritative.
The runner's repository home is provisional, and feedback on ownership and the
small interface is welcome. This is not a kit or a general host-command service.

### Python quality and coverage

With the hash-pinned `py-acq/requirements-quality.txt` tools installed in your
development environment, run from the repository root:

```sh
python -m scripts.coverage_shards static
python -m scripts.coverage_shards local tmp/local-coverage --jobs 4
```

The coverage output directory must be new; choose a different path for another
run. Local execution uses the same four whole-file shards, Linux-neutral test
selection, branch coverage and final configured floor as CI. `--jobs 1` through
`--jobs 4` bounds concurrency without changing the four partitions. The runner
prints the actual interpreter; add `--require-shipped-runtime` to demand exactly
Python 3.14.10, as CI does. Other compatible versions provide local feedback,
not qualification of the shipped runtime. CI's `worker` and `aggregate` modes
use the same implementation and additionally require same-run/head evidence.
See [ADR-0073](docs/adr/0073-parallel-python-quality-coverage.md).

### Install dependencies

#### Markdown linter (Node.js)
```bash
npm ci --prefix .github/linters
```
#### Pre-commit hooks (Python) — optional but recommended
- requires `pre-commit` installation and setup
- see `docs/PRE_COMMIT_SETUP.md` for instructions

Installing Git hooks remains optional, but the offline Bats suite requires
`pre-commit==4.7.0` on `PATH` for its real-hook filtering integration tests.
Install it in your development environment with
`python -m pip install pre-commit==4.7.0` (Python 3.10 or newer).
Missing pre-commit fails those tests; it never silently skips coverage.
Both CI shard workflows provision that same version with their Python 3.12 runtime.

### Available scripts

| Command | What it does |
|---------|-------------|
| `npm run lint:md` | Lint markdown files (same rules as CI) |
| `npm run lint` | Run all linters |
| `npm run lint:secrets` | Run gitleaks at the version pinned in `.pre-commit-config.yaml` (pre-commit fetches it; no separate install) |
| `npm run check` | Run the full pre-commit suite (gitleaks, shellcheck, YAML/JSON validation, whitespace, markdown lint) |
| `npm run validate:exec-bits` | Verify intended entry points are `100755` in the Git index (see below) |
| `npm run fix:exec-bits` | Restore working-tree executable bits the Git index records (see below) |

> [!NOTE]
> `npm run check` auto-fixes some issues (markdown, whitespace, EOF) — review and stage the changes it makes.

### Local Bats feedback and the CI gate

Ordinary local `test-acq` hooks receive filenames from pre-commit and run
`scripts/test-acq-bats-changed`: changed `test/bats/*.bats` files, every Bats file
referencing each changed source's path or basename, and the small fixed
`10-name-derivation.bats` smoke file. Selection is printed and deduplicated.
This is heuristic feedback, not proof of the full suite. Missing/unknown inputs,
selection errors, shared runners/harnesses, vendor pins, `.pre-commit-config.yaml`
and workflow changes run the full suite. Before trusting filenames, the selector
checks all staged paths against the hook's own `files:` regex: relevant deletions
and rename sources or inspection errors
run the full suite, because pre-commit omits deleted paths and supplies only rename
destinations. The hook always runs so deletion-only commits reach this guard;
an empty filename list with a successfully inspected, nonempty irrelevant-only
staged change set returns success without running Bats. With no staged changes
and no filenames, the input is unknown and runs the full suite (including
no-change amend and empty commits). Merge/cherry-pick contexts with no filenames
also run the full suite. `--all-files` supplies tracked filenames and does not use
the irrelevant-only shortcut. An empty staged diff does not prevent
ordinary filename selection. Ref-range invocations run the full suite rather than
trusting an index that may not describe that range. Force the full suite with:

```sh
ACQ_FULL_SUITE=1 pre-commit run test-acq --all-files
```

CI never uses scoped selection. The Pre-commit workflow runs all other hooks as
`pre-commit hooks` with `SKIP=test-acq`, and the full offline suite as three
`acq offline suite (shard i/3)` legs, each with a 20-minute limit and timing
summary. The sole aggregate is named exactly `pre-commit`, preserving required
check settings. It fails unless policy detection, every other hook and every
shard succeed; failure, cancellation or unexpected skip cannot turn green.
Only PRs targeting `migration/python-cross-platform` may skip Bats, with the
explicit policy reason; pushes and merge groups run all shards. The independent
Bash 3.2 required gate is unchanged. See
[ADR-0077](docs/adr/0077-shard-precommit-and-scope-local-bats.md).

This repository carries Bash and Python implementations with offline Bats,
pytest, vector and qualification-evaluator suites. The community kits it
applies — and their tests (permission-matrix, model-sync, per-kit
`scripts/verify`) — live in the
[agentic-coding-patterns](https://github.com/GSA-TTS/agentic-coding-patterns)
repo under `integrations/isolation/acq-kits/`. Changes to provider config,
rules, skills, or CA trust belong there.

### If a script suddenly says "Permission denied"

Run:

```bash
npm run fix:exec-bits      # or: scripts/fix-exec-bits
```

Clones on a **container/host shared mount** (virtiofs, Docker Desktop file
sharing, WSL drvfs) do not round-trip POSIX permissions reliably, so such clones
typically set `core.fileMode = false` to stop git reporting a storm of spurious
mode changes. That is the right call, and it creates a blind spot:

- git applies the index mode on **checkout**, so a fresh clone is correct;
- but almost every editor, formatter, and coding agent saves by writing a temp
  file and renaming it. That is a **new inode** with the ambient umask (0644),
  so the executable bit is gone;
- with `core.fileMode = false`, git is **blind** to that. A 100755 → 0644
  regression with identical content yields an empty `git status` *and* an empty
  `git diff --summary`.

The symptom is an entry point that stops working with no visible cause —
`./scripts/verify-backends` exiting 126, or the vendored bats failing several
execs deep (`bin/bats` re-execs `libexec/bats-core/bats`, which execs
`bats-exec-suite` and a formatter, so a stripped bit surfaces as a confusing
downstream error rather than an obvious permission one).

`scripts/fix-exec-bits` compares every tracked file against its **index** mode
and restores the bit. The index is the criterion, not the presence of a shebang:
`acq.backends/*.sh` are *sourced* and `test/bats/*.bats` are read *by bats*, so
both are correctly non-executable. It covers initialized submodules too, and
`--check` makes it report-only (that form runs as a pre-commit hook, and
`scripts/verify-backends` self-heals at startup).

`npm run validate:exec-bits` is the separate, read-only fresh-checkout gate. It
checks the curated user-facing, package, and verification entry points against
the Git **stage-0 index**, requiring exactly `100755`. This catches a different
failure: a file can be executable on a permissive shared mount while its staged
mode is `100644`, so a fresh CI checkout receives a non-executable file. It does
not infer executability from shebangs; sourced adapters and Bats files remain
non-executable by design. For an intended executable, stage its content and set
only that path's recorded mode:

```sh
git update-index --chmod=+x scripts/example-entry-point
```

Do not use a blanket `chmod`, change `core.fileMode`, or use the repair command
to make this index check pass: those actions do not record the intended Git mode.

The fresh-checkout gate covers this repository's own shipped entry points. Its
vendored Bats runner is a Git submodule, so `scripts/fix-exec-bits` checks and
repairs the Bats repository's **own** recorded modes too. If a shared mount has
dropped local execute bits, inspect first, then apply only that index-derived
repair:

```sh
bash scripts/fix-exec-bits --check
bash scripts/fix-exec-bits
```

There is one offline unit suite (stubbed `sbx`/`msb`/`opencode`, no Docker or
network), built on [bats-core](https://github.com/bats-core/bats-core) (ADR-0025):

- **`scripts/test-acq-bats`** — covers `acq` dispatch, backend resolution, secret
  command shapes, kit translation, provisioning, and the msb restart/forwarding
  paths. Run after changing `acq`, `acq.backends/*.sh`, or the stub library.
  bats and its helpers are pinned git submodules under `test/vendor/`;
  initialize them once, then run the suite:

  ```bash
  git submodule update --init test/vendor/bats-core \
    test/vendor/bats-support test/vendor/bats-assert
  ./scripts/test-acq-bats
  ```

  The tests live in `test/bats/*.bats` (one file per topic). Each `@test` runs
  in its own subshell for isolation; `test/bats/helper.bash` wires bats-assert
  and sources the shared stub library `scripts/test-acq-lib.sh` (the sbx/msb/ssh
  stubs, `make_stubs`/`load_acq`, the offline kit-dir). Add a new test as a new
  `@test` in the relevant file, or add a new `NN-topic.bats` file — the runner
  picks up every `test/bats/*.bats` automatically. See
  `docs/adr/0025-adopt-bats-core-for-test-suite.md`.

  The suite runs test files **in parallel** when [GNU
  parallel](https://www.gnu.org/software/parallel/) (or `shenwei356/rush`) is on
  `PATH` — roughly halving wall-clock on a 2-core machine — and falls back to
  file-level `xargs -P` otherwise, or serial if neither is available. CPU
  detection uses `nproc` on Linux and `sysctl -n hw.ncpu` on macOS. Override the job count with
  `ACQ_BATS_JOBS=<n>`, or force serial with `ACQ_BATS_JOBS=1` (handy when
  debugging a failure, so TAP output isn't interleaved).

  To investigate performance without changing which tests run:

  ```bash
  ACQ_BATS_TIMING=1 ACQ_BATS_JOBS=2 ./scripts/test-acq-bats
  ./scripts/test-acq-bats --timing test/bats/90-sbx-startup-kit.bats
  ```

  To run only part of the suite, set `ACQ_BATS_SHARD=I/N`, e.g. `ACQ_BATS_SHARD=2/3
  ./scripts/test-acq-bats`. The bash 3.2 CI job runs the suite as a matrix of three
  shard legs this way ([ADR-0039](docs/adr/0039-bash32-ci-shard-matrix-and-interpreter-handoff.md)).
  To reproduce one leg locally, see
  [`docs/howto/bash32-testing.md`](docs/howto/bash32-testing.md).
  `scripts/bats-shard` derives each shard from the `.bats` files on disk (balanced
  by `@test` count; no checked-in table), so a new test file joins a shard
  automatically, and an invalid spec or empty shard fails closed with exit 2.

  Timing mode reports the worker count and Bats' per-test elapsed time, including
  setup and teardown. Explicit file/flag arguments still pass directly to Bats;
  they do not implicitly enable parallelism. CI enables timing and verbose
  pre-commit output so successful runs retain measurements. The fallback buffers
  output per file, so log-arrival timestamps are not test durations.

  `scripts/summarize-bats-timing` turns the timing output into a Markdown table
  (slowest tests and files, summed vs wall time, margin to a job timeout) and a
  JSON record for comparing runs. It is advisory and always exits 0. Run it with
  `ACQ_BATS_TIMING=1 ./scripts/test-acq-bats 2>&1 | tee bats.log` and then
  `python3 scripts/summarize-bats-timing --log bats.log --timeout-minutes 25`.
  Files are attributed by matching test names against `test/bats/*.bats`.
  It reads both timing formats the pinned bats prints: `ok N name in 123ms`
  (plain `bats --timing`, `--jobs`, and the xargs fallback) and
  `ok N name # in 123 ms` (the `tap` formatter behind `--report-formatter`).
  Real captures live in `test/bats/fixtures/` and are checked in
  `test/bats/155-summarize-bats-timing.bats`. The tool is split into
  `scripts/summarize-bats-timing` (entry point) and `scripts/bats_timing_core.py` /
  `scripts/bats_timing_render.py` to stay within the size limits in Development Standards.
  Each Pre-commit and bash 3.2 CI shard leg runs it after the suite: the table appears in that leg's
  job summary under `bats timing (shard: <i>of<n>)`, and the JSON record is uploaded
  by bash 3.2 as the artifact `bats-timing-<i>of<n>-<run attempt>` (30 days).
  Pre-commit retains the table in its job summary. Timing reporting is advisory
  and cannot fail the job.

  The shared harness uses an offline Git transport fixture for the exact pinned
  Patterns kit fetch. Local fixture repositories still use real Git; unhandled
  remote transports fail locally. This covers direct provider-input discovery as
  well as the MSB adapter's kit path. Tests of fetch failures and kit contents
  supply explicit overrides. The pinned Patterns validator checks run once as
  part of the full CI suite, using the checkout and interpreter supplied by CI.
  Real process-lifetime and locking tests retain their actual waits. See
  [ADR-0025](docs/adr/0025-adopt-bats-core-for-test-suite.md) for measurements and
  the distinction between production behavior and test transport fixtures.

  ShellCheck is also batched in groups of eight files and runs up to four batches
  concurrently. Use `SHELLCHECK_JOBS=1 bash scripts/run-shellcheck acq
  acq.backends/*.sh scripts/test-acq-lib.sh scripts/test-acq-bats
  scripts/run-shellcheck test/bats/*.bats test/bats/helper.bash` to force serial
  batches when diagnosing a lint failure; its runner validates invalid values
  before invoking ShellCheck.

  **One file is deliberately not stubbed.**
  `test/bats/101-sbx-grammar-acceptance.bats` asserts that the **real** `sbx`
  still accepts the kit grammar acq's translator emits. The stub cannot answer
  that question — its fallthrough case is `*) exit 0`, so `sbx kit validate`
  against the stub reports success for any input, including a malformed spec.
  When `sbx` is absent its tests **skip with a reason** rather than passing, so a
  run without `sbx` reports *"could not check"*, never *"accepted"*. The live
  verifier `scripts/verify-backends` runs this file as a required sbx preflight
  when `sbx` is installed, so a sandbox-capable sbx validation fails if grammar
  acceptance could not be measured. It stays within the offline contract: `sbx
  kit validate` is a local read-only validator and creates no sandbox, container,
  network request, or registry push.

  > **Watch for a shadowed `env`.** The bats launcher ends with
  > `exec env … bats`. If a directory earlier on your `PATH` contains an `env`
  > that is not the system one (some dotfile setups install a no-op stub at
  > `~/.local/bin/env`), the whole suite exits **0 having run nothing** — a
  > silent false green. If `./scripts/test-acq-bats` prints no TAP output, run
  > it as `PATH="/usr/bin:$PATH" ./scripts/test-acq-bats` and compare.

**Check Bash 3.2 compatibility before pushing.** macOS ships Bash 3.2.57 and the CI
gate runs the suite under it, as a matrix of three shard legs after a single
interpreter-prepare job (see ADR-0039). Get the same
feedback locally with `scripts/test-acq-bash32 --syntax` (seconds) or
`scripts/test-acq-bash32 [test/bats/file.bats ...]` (focused or full suite under a
verified 3.2.57; set `ACQ_BASH32=/path/to/bash` or run `--install`). It checks the
bash interpreter only, not BSD/macOS utilities; CI stays authoritative. See
[`docs/howto/bash32-testing.md`](docs/howto/bash32-testing.md).

To verify the backends end-to-end against the **real** toolchain (requires a
host that can create sandboxes — Docker for sbx, or KVM for msb):

```bash
./scripts/verify-backends
```

It exercises the kit/agent/USAi flow on each installed backend. It cannot run
inside a sandbox (no nested sandboxes).

Focused live checks for specific fixes (also require a sandbox-capable host):

```bash
./scripts/verify-issue-320          # sbx 0.38 re-attach heal loop
./scripts/verify-sbx-startup-barrier # sbx startup barrier before attach
./scripts/verify-ports-live         # msb post-hoc port publish (ADR-0015)
./scripts/verify-msb-secret-update  # live check of the msb secret-update paths on a private MSB_HOME; needs msb
./scripts/verify-net-default-egress # msb create-time published port (ADR-0019)
./scripts/verify-image-override     # backend-neutral --image/ACQ_IMAGE (ADR-0022)
```

### Quick pre-push check

```bash
npm run lint
```

Or for the most comprehensive local check (requires pre-commit):

```bash
npm run check
```

---

## Commit Message Guidelines

This project follows **Conventional Commits 1.0.0** for automated version management and changelog generation.

### Commit Message Format

```
<type>(<optional-scope>): <subject>

<optional-body>

<optional-footer>
```

### Commit Types

| Type | Version Bump | When to Use |
|------|--------------|-------------|
| `feat` | Minor (0.X.0) | New feature added (backward-compatible) |
| `fix` | Patch (0.0.X) | Bug fix (backward-compatible) |
| `docs` | None | Documentation only changes |
| `style` | None | Code style/formatting (no logic change) |
| `refactor` | None | Code refactoring (no feature or bug change) |
| `perf` | Patch (0.0.X) | Performance improvement |
| `test` | None | Adding or updating tests |
| `chore` | None | Maintenance tasks (no production code change) |
| `ci` | None | CI/CD pipeline changes |
| `build` | None | Build system changes |
| `revert` | Depends | Reverting a previous commit |
| `security` | Patch (0.0.X) | Security fixes |

### Breaking Changes

Breaking changes trigger a **Major version bump** (X.0.0) and MUST be indicated in one of two ways:

1. **Footer notation** (preferred):
   ```
   feat(api): migrate authentication to OAuth 2.0

   BREAKING CHANGE: API authentication now requires OAuth 2.0 tokens
   instead of API keys. Clients must update their authentication flow.
   ```

2. **Type suffix**:
   ```
   feat(api)!: migrate authentication to OAuth 2.0
   ```

### Commit Message Rules

✅ **DO:**
- Use lowercase for type, scope, and subject
- Keep subject line ≤72 characters
- Use imperative mood ("add" not "added" or "adds")
- Separate subject from body with a blank line
- Wrap body text at 100 characters
- Reference issues/tickets in the footer (e.g., `Fixes: #42`, `Refs: #123`)

❌ **DON'T:**
- End subject line with a period
- Use past tense in subject line
- Write vague messages ("fix bug", "update code")
- Skip the commit type prefix
- Exceed 100 characters in the header

### Examples

#### Feature Addition (SBX setup)
```
feat(sbx): add network policy configuration step

Adds explicit network policy configuration to SBX setup guide.
Includes examples for allowing USAi API endpoints and blocking
external network access.

Refs: #39
```

#### Bug Fix (Command syntax)
```
fix(docs): correct sbx version command syntax

Changed 'sbx --version' to 'sbx version' per CLI documentation.
Also updated network policy flag from --policy to --global.

Fixes: #36
```

#### Documentation Update (Quickstart guide)
```
docs(readme): clarify Docker and SBX requirements

Updates README to explicitly list:
- Docker Desktop 4.0+ requirement
- SBX installation steps
- Link to full quickstart guide

```

#### Breaking Change (API migration)
```
feat(api)!: migrate authentication to OAuth 2.0

BREAKING CHANGE: API authentication now requires OAuth 2.0 tokens
instead of API keys. Clients must update their authentication flow.

Migration guide: docs/migration/oauth-migration.md
Refs: #123
```

### Validation and Merge Strategy

Conventional-commit format is enforced on the **pull request title** by a
pinned GitHub Action (`amannn/action-semantic-pull-request`, see
`.github/workflows/pr-lint.yml`) — **no local tooling or `npm install` is
required**.

**Squash-merge is the preferred merge strategy.** On squash, the validated PR
title becomes the squashed commit subject, which is exactly what the release
automation (release-please) consumes to determine version bumps. Keep the PR
title in `type(scope): description` form, e.g.:

```
feat(sbx): add reset target for stale sandbox paths
```

Per-commit messages on a feature branch are not individually linted (they are
squashed away), so focus on getting the PR title right.

---

## Pull Request Process

1. **Create a feature branch** from `main`:
   ```bash
   git checkout -b feat/your-feature-name
   ```

2. **Make your changes** following the coding standards in `CODING_PRACTICES.md` (GSA agentic-coding-playbook)

3. **Write tests** if applicable — all new features should include tests

4. **Commit your changes** using conventional commit format:
   ```bash
   git commit -m "feat(scope): add new feature"
   ```

5. **Push to your fork**:
   ```bash
   git push origin feat/your-feature-name
   ```

6. **Open a pull request** with:
   - Clear description of changes
   - Reference to related issues
   - Screenshots (if UI changes)
   - Test results (if applicable)

7. **Address review feedback** — reviewers will check for:
   - Compliance with `AGENTS.md` and `CODING_PRACTICES.md` (GSA agentic-coding-playbook)
   - Conventional commit format
   - Test coverage
   - Security implications

8. **Squash and merge** — Use a conventional commit message for the squash commit title

---

## Development Standards

All code must comply with:

- **AGENTS.md** — Behavioral rules for AI agents
- **`CODING_PRACTICES.md`** (GSA agentic-coding-playbook) — Secure coding standards including:
  - Input validation and output encoding
  - Secrets management (no secrets in code!)
  - Dependency security (exact version pinning)
  - Architecture discipline (ADRs for major decisions)
  - Size limits (functions ≤50 lines, files ≤400 lines)
  - Test-driven development

### Architecture Decision Records (ADRs)

For Python integration review, start with the
[M1 assembly review](docs/M1-ASSEMBLY-REVIEW.md) and the
[ADR index](docs/adr/README.md). Publication approval remains separate; see the
[release gate setup guide](docs/howto/release-gate-setup.md).

Major architectural changes require an ADR before implementation:

- Format: MADR (Markdown Architecture Decision Record)
- Location: [ADR index](docs/adr/README.md)
- Naming: `NNNN-title-of-decision.md`
- See: `docs/adr/0002-version-management-and-release-automation.md` for template

Create an ADR before:
- Adding external dependencies
- Changing authentication/authorization flows
- Introducing new data stores
- Altering module boundaries
- Selecting AI models or frameworks

---

## Testing Requirements

- All patterns must be reproducible from scratch
- Test inside SBX containers, not directly on host
- Verification must not expose secrets
- Document what worked, what failed, and why

For code contributions:
- Write tests alongside code (TDD: red → green → refactor)
- Cover happy path + edge cases + error cases
- Add regression tests for bug fixes
- Ensure tests pass before submitting PR

---

## Release Process

ADR-0053 separates integration, preview publication and the later default flip.
Bash's stable 4.x release line remains independent. Python previews use manually
authorized `v5.0.0-rc.N` releases from accepted `main` revisions; merging code or
passing offline checks does not authorize publication.

The checked-in `release.yml` separates Bash's guarded main/4.x PR, tag and
stable asset path from the Python builder and Tier-3 evidence. The Python
builder remains nonpublishing `rc.0` fixture infrastructure, not a real preview
publisher. Administrator activation, manual RC inputs and required-check policy
remain separately gated. Intel Mac support/assets are not required. See
[release gate setup](docs/howto/release-gate-setup.md).

The release-please version-management contract is:

1. Commits to `main` are analyzed for conventional commit types
2. Version bump is determined automatically:
   - `feat:` → Minor version bump
   - `fix:`, `perf:`, `security:` → Patch version bump
   - `BREAKING CHANGE:` → Major version bump
3. CHANGELOG.md is auto-updated
4. Git tag is created (`vX.Y.Z`)
5. Publication follows the separately approved channel, signing and evidence policy

**No manual version bumping is required** — just use correct commit types!

---

## Questions or Issues?

- **Questions:** Open a GitHub issue or start a discussion
- **Security issues:** See [SECURITY.md](SECURITY.md)
- **Bug reports:** Open a GitHub Issue with:
  - Steps to reproduce
  - Expected vs actual behavior
  - Environment details (OS, Docker version, etc.)

## Teams

- **[@GSA-TTS/agentic-coding-team](https://github.com/orgs/GSA-TTS/teams/agentic-coding-team):** Team members — review, contribute, provide feedback
- **[@GSA-TTS/agentic-coding-admins](https://github.com/orgs/GSA-TTS/teams/agentic-coding-admins):** Repository administrators — merge, release, maintain

---

## Public domain

This project is in the public domain within the United States, and copyright and
related rights in the work worldwide are waived through the CC0 1.0 Universal
public domain dedication. See [`LICENSE`](LICENSE) for details.

All contributions to this project will be released under the CC0 dedication. By
submitting a pull request or issue, you are agreeing to comply with this waiver
of copyright interest.

---

**Thank you for helping improve the Agentic Coding Quickstart!**
