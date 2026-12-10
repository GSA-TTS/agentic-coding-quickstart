---
title: "Pre-commit Hooks Setup"
description: "Install optional local hooks and understand scoped Bats feedback versus the full CI gate"
status: canonical
tier: 2
last_updated: "2026-12-10"
related_files: [".pre-commit-config.yaml", ".github/workflows/pre-commit.yml", "scripts/test-acq-bats-changed", "CONTRIBUTING.md", "docs/adr/0077-shard-precommit-and-scope-local-bats.md"]
---

# Pre-commit Hooks Setup

This repository includes an optional pre-commit configuration that provides:
- Secret detection (via gitleaks)
- Basic file hygiene checks (trailing whitespace, end-of-file-fixer, YAML/JSON validation)
- ShellCheck, Markdown lint and scoped local Bats feedback

> [!NOTE]
> Pre-commit hooks are **opt-in** — install them yourself with `pre-commit install`.

---

## Why Optional?

Pre-commit hooks can interfere with user workflows, especially when:
- Users have their own pre-commit configurations
- Agents commit code on behalf of users
- Hooks require dependencies not available in all environments

By making hooks opt-in, users can:
- Learn from the example configuration
- Test pre-commit without commitment
- Decide if it fits their workflow

---

## Installing Pre-commit

### On Host Machine

```bash
# Install pre-commit
python -m pip install pre-commit==4.7.0
# or on Mac
brew install pre-commit

# Install the hooks (from repo root)
pre-commit install
```
> [!NOTE]
> Running `pre-commit install` sets up a git hook so checks run automatically on
every commit.

### Inside Docker Sandbox (SBX)

If you're working inside a Docker Sandbox and want to use pre-commit:

```bash
# Install pre-commit (inside sandbox)
python -m pip install pre-commit==4.7.0

# Install the hooks (from repo root)
pre-commit install
```

---

## Running Checks Without Installing Hooks

You can run pre-commit checks on-demand without installing the hooks:

```bash
# Run all hooks on all files
npm run check
# OR
pre-commit run --all-files

# Run all hooks on staged files only
pre-commit run

# Run a specific hook
pre-commit run gitleaks --all-files
```

This is useful for:
- Testing the configuration before installing hooks
- One-time checks before pushing
- CI/CD validation without hook installation

---

## Using Pre-commit with OpenCode

If you're using OpenCode inside a sandbox, the agent can run pre-commit checks
on your behalf:

```bash
# After creating a sandbox and installing pre-commit
acq exec SANDBOX_NAME -- pre-commit run --all-files
```

The agent should be configured to run pre-commit checks before committing if hooks are installed. If hooks are not installed, the agent will commit normally.

## Local Bats Selection and Full CI Coverage

The offline Bats suite requires `pre-commit==4.7.0` on `PATH` (Python 3.10 or
newer) to test real local-hook filename filtering, deletions and ref ranges.
Installing Git hooks is still optional. Missing pre-commit fails the integration
tests locally and in CI; there is no silent skip or opt-out. Both the Pre-commit
and Bash 3.2 shard workflows install this version under Python 3.12 before running
the full suite, independently of the other-hooks job.

The `test-acq` hook passes changed filenames to `scripts/test-acq-bats-changed`.
It runs changed Bats files, tests referencing each changed non-test source path
or basename, plus `test/bats/10-name-derivation.bats` as a small fixed smoke set.
It prints selected files and clearly distinguishes this feedback from full CI.
Unknown, invalid or unavailable inputs and selection failures fall back
to the full suite. Shared runner/harness files, vendor pins, hook configuration
and workflow changes always run the full suite. The always-running hook inspects
all staged paths using its configured `files:` regex, including deletion and
rename sources omitted from pre-commit's filenames. Relevant removals, failed
inspection and ref-range invocations run the full suite. With no filenames, a
known nonempty irrelevant-only staged change set succeeds without Bats; no staged
changes remains unknown (manual hook runs, no-change amend and empty commits).
Merge/cherry-pick contexts with no filenames also fall back. `--all-files` uses
its supplied tracked filenames even if staged changes are irrelevant-only.
To demand every test explicitly:

```sh
ACQ_FULL_SUITE=1 pre-commit run test-acq --all-files
```

The hook id remains `test-acq`; existing `SKIP=test-acq` behavior is unchanged.
CI separates all other hooks (`pre-commit hooks`) from three full-suite
`acq offline suite (shard i/3)` legs. Each has a timing summary and 20-minute
timeout. The required aggregate `pre-commit` fails closed on any failed,
cancelled or unexpectedly skipped dependency. The existing Python-target PR
exception is accepted only with its exact reason; pushes and merge groups
run every shard. Administrators should retain `pre-commit` as the required
check, not select a shard or hooks-only job. See
[ADR-0077](adr/0077-shard-precommit-and-scope-local-bats.md).

---

## Configuration Details

The `.pre-commit-config.yaml` file uses SHA-pinned revisions for security:

- **pre-commit-hooks v6.0.0**: Basic file hygiene
- **gitleaks v8.30.1**: Secret detection

To update hook versions, edit `.pre-commit-config.yaml` and update both the rev (SHA) and the version comment.

---

## Troubleshooting

### "pre-commit: command not found"

Install pre-commit first:
```bash
python -m pip install pre-commit==4.7.0
```

### Hooks failing on existing files

Pre-commit may flag issues in existing files. Fix them or use:
```bash
# Run once to auto-fix what can be fixed
pre-commit run --all-files

# Then stage the fixes
git add -u
```

### Gitleaks false positives

If gitleaks detects a false positive, add it to `.gitleaksignore`:
```bash
echo "path/to/file:line-number" >> .gitleaksignore
```

---

## Next Steps

- [sbx CLI How-To](howto/sbx.md) — Main setup guide
- [Known Failure Modes](KNOWN_FAILURE_MODES.md) — Common issues and solutions
