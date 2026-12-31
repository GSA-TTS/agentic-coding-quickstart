---
title: "Python RC release runbook (maintainer)"
description: "First-time setup, exact-candidate acceptance, human approval and evidence-preserving recovery"
status: canonical
tier: 3
last_updated: "2026-12-22"
audience: "maintainers"
related_files: ["../adr/0081-github-release-pipeline.md", "release-gate-setup.md", "release-signing.md", "qualification.md", "../../.github/workflows/python-release.yml", "../../scripts/release_host.py", "../../scripts/release_approve.py", "../../scripts/release_publish.py"]
---

# Python RC release runbook (maintainer)

This active workflow follows [ADR-0081](../adr/0081-github-release-pipeline.md).
**Build → test exact packages → review host evidence → approve → publish → verify.**
Bash releases and installer defaults remain unchanged. Dispatch starts a build,
not permission to publish. A human's protected-environment approval authorizes
Stage C. Passing installation/host tests alone is not publication approval or
complete platform qualification. This guide grants no authority to change settings,
spend inference requests, publish or remove resources.

## First-time setup

### Administrator: configure once, verify before each release

In the official `GSA-TTS/agentic-coding-quickstart` repository:

- Ensure Actions is enabled and **Python release** is registered on main.
- In **Settings → Environments**, configure `python-release-approval` with required
  reviewers and deployments restricted to main. Decide reviewer eligibility and
  self-review policy explicitly; dispatch authority does not confer approval.
- In **Settings → Secrets and variables → Actions → Variables**, confirm
  `ENABLE_PYTHON_RELEASE` is exactly `true`. `ENABLE_PYTHON_PREVIEW_PUBLISH` must
  be unset or not `true`, preventing a competing publisher.
- Confirm organization/repository policy allows scoped workflow permissions:
  contents-read for packages, OIDC/attestations-write for provenance, and
  contents-write/actions-read/OIDC for Stage C. It uses `github.token` and keyless
  Sigstore, not a personal release token or platform-signing secrets.
- Arrange native host coverage and evidence custody. External checks are reviewed
  by humans, not an automatic publication gate. Review obsolete Tier-3 PR required
  checks through normal policy change; the separate ledger gate does not authorize
  this pipeline. Do not enable the Bash route to work around Python failures.

These are prerequisites to **verify**, not claims about current settings. See
[release gate setup](release-gate-setup.md) for independent Bash/policy context and
[release signing](release-signing.md) for signing boundaries.

### Operator and host checker: prepare tools and access

- Use a clean, reviewed tooling checkout, normally current main; record its SHA.
  Run modules from the repository root with Python 3.12+ and Git. These are
  maintainer tools, not end-user installation requirements.
- Have GitHub CLI (`gh`) with authorized official-repository access: workflow-run
  authority for dispatch, Actions metadata/artifact-read for host checks,
  issue-comment authority for posting reports, and an eligible environment reviewer
  for approval. Scripted approval also reads reporter permissions. Obtain access
  through the normal process; never print tokens.
- Provision relevant native VMM (virtual machine monitor) hosts: glibc Linux
  x86_64/aarch64 with KVM, Apple Silicon macOS with HVF, or Windows x64 with working
  virtualization. No Intel Mac, musl or Windows ARM64 qualification is implied.
  See [host setup](acq.md#msb-host-setup) and [MSB setup](msb.md). Current candidate
  backend admission targets exact MSB 0.8.4; older qualification-guide floors are
  not a substitute for candidate requirements.
- Put the backend CLI on PATH and verify host readiness before acceptance. Windows
  needs `pwsh` for installation and usable Git Bash for the mount canary, with
  approved execution policy. POSIX MSB acceptance uses private state and may pull
  a fresh image: allow 6 GB free in executable `/tmp`, network access and time.
  Run native acceptance on the host, not inside a sandbox.
- Optional inference needs an existing global USAi entry and interactive consent.
  Optional SBX checks need its login/global USAi proxy entry; see
  [qualification prerequisites](qualification.md#qualify-this-host-in-one-command).
  Do not substitute `qualification.host`: it writes ledger evidence and can
  commit/push a PR, unlike the candidate report command below.

Read-only tool checks: `python3 --version`, `git --version`, `gh --version`.
Resolve missing tools/access/virtualization before dispatch; this guide does not
install them or change host policy automatically.
Independent release verification also needs `cosign` (Stage C uses v3.1.4) and a
SHA-256 checker; provision these through the approved tooling process.

## Release operator steps

### 1. Choose source, version and workflow branch

Use an unused `5.0.0-rc.N`, N > 0, **without `v`**, and a full lowercase 40-character
source SHA. Both inputs are required; there is no current-main default, correlation
input, prerelease switch or stable-release mode. Stage C adds the tag's `v` prefix.
Check existing tag/Release identities first; the publisher never replaces them.

For pre-merge feedback, select a feature branch and provide the same inputs.
Only a main-dispatched workflow with a source reachable from main selects release mode.
All other combinations run nonpublishing tests, with read-only package jobs and
no publication environment, tag, Release or provenance-attestation writes.
Branch runs may build either branch sources or main ancestors. Source ancestry
alone never authorizes a branch-edited workflow to publish. Test artifacts can
be downloaded with the host command; they are not release qualification.

In **Actions → Python release → Run workflow**, select main for publication and
enter both inputs. An available source not reachable from main selects test mode
even when dispatched on main. Alternatively, an authorized operator can replace
`VERSION` and `SOURCE_SHA` in this command:

```sh
gh workflow run python-release.yml --repo GSA-TTS/agentic-coding-quickstart \
  --ref main -f version=VERSION -f source_sha=SOURCE_SHA
```

Use `--ref FEATURE_BRANCH` for nonpublishing branch feedback. A standalone
**Build assets** run produces fixture artifacts, not this release workflow.

### 2. Identify the run and review automated results

Save the run URL returned by `gh` if available, or open the new run in Actions.
If no URL is returned, list candidates rather than guessing the newest run:

```sh
gh run list --repo GSA-TTS/agentic-coding-quickstart \
  --workflow python-release.yml --event workflow_dispatch --branch main \
  --json databaseId,displayTitle,createdAt,headBranch,headSha,url,attempt,status
gh run view RUN_ID --repo GSA-TTS/agentic-coding-quickstart
```

For branch tests, replace the branch filter. Match dispatch time/actor in Actions,
workflow branch and title `Python VERSION from SOURCE_SHA`; confirm the validate
job's inputs and resolved mode. `headSha` identifies workflow code, **not necessarily
the selected package source**. If duplicates remain ambiguous, stop and resolve
their IDs with the dispatcher. There is no unique correlation field.

Stage A builds once and seals `python-release-candidate`. Stage B installs those
bytes on Linux x86_64/aarch64, macOS arm64 and Windows x64 runners. Release mode also
creates provenance attestations. After automated acceptance, the external-host
summary gives run ID, attempt and manifest SHA-256; Stage C waits at
`python-release-approval`. Keep that identity with evidence. Branch tests finish
without Stage C. Failures/skips are not acceptance; see
[recovery](#recovery-inspect-first-never-blindly-rerun).

### 3. Check exact-candidate packages on required hosts

For first support, establish every claimed platform/backend combination. Later,
document which live checks the change affects; unknown relevance requires all
affected required MSB checks. An installer pass establishes no backend qualification.
On each relevant provisioned VMM host, from the reviewed tooling checkout:

```sh
python3 -m scripts.release_host --run RUN_ID --output host-acceptance.json --inference
```

Use `python` on Windows where appropriate. The command downloads the official
same-run candidate, checks identity/bytes, installs it privately, executes real
backend/credential/mount checks and checks final bytes again. It defaults to MSB;
`--backend sbx` selects a separate optional report. SBX failure/unavailability does
not block publication when required MSB checks pass, but is not verified SBX support.
Keep MSB-only baseline and SBX reports separate: either can fail a combined probe.

For retained offline candidates use `--dist DIR --manifest-sha256 HASH`, with HASH
obtained independently from the trusted run summary, not that directory. Keep the
original full candidate asset set. This does not prove network-blocked installation.

The host command's `--inference` is optional, advisory and interactive. It asks
`[Y/n]` before spending one real request to `usai/claude-sonnet-5` at
`api.gsa.usai.gov`; Enter, `y` or `yes` consents, anything else declines. Omit the flag
when no request is authorized. It uses the existing global credential via a
presence-only predicate, never displays its value or captured inference output,
and accepts only the observed JSON stream with one `READY` reply. Declined/unavailable
inference stays advisory BLOCKED. Operator interrupts remain interrupts.
Its nonce sandbox uses the normal MSB home/cache and is removed afterwards;
unconfirmed removal prints its name for inspection, not permission to delete it.

### 4. Retain and share the safe reports

Review the JSON's candidate source/version/run/attempt, manifest hash, platform,
results and limitations against the trusted summary. Choose a **new** output filename
for every attempt/host; existing files are refused. Expected result is
`PASS: report …; this is NOT publication approval.` Exit 0 is PASS, 1 FAIL, 2 BLOCKED.
Virtualization, private-state and backend catalog/volume cleanup are required;
inference and process-absence `cleanup` are advisory. BLOCKED is never PASS.

Keep reports, original candidate identity, tooling SHA, run URL/attempt and
host-selection rationale in the approved evidence record beyond Actions retention.
Append `--issue ISSUE_NUMBER` to post the safe report to an existing official-repository
issue. Interactive consent defaults to Yes for PASS and No for FAIL/BLOCKED;
`y` or `yes` posts. Copy the printed comment link for the approver. No raw subprocess
output or credentials are submitted. Declining/failure preserves the local report;
`--issue` alone cannot resubmit without repeating tests. Comments are evidence,
not machine authorization.

If posting fails or is declined, review the retained safe JSON and paste it manually
into the existing issue comment inside exactly one fenced `json` block, with run URL
and outcome outside it. The scripted approver accepts schema-1
`external-host-observation` reports from repository writers (write/maintain/admin),
matching the run and manifest hash; the newest matching comment per platform wins.
Do not run host tests again solely to post their report.

### 5. Human reviewer: authorize Stage C, then verify publication

Review automated results and required host checks for the exact candidate. In
**Review deployments**, approve `python-release-approval` only when required checks
passed. Link reports and explain platform selection in the optional comment.
Approval attests to those checks and authorizes publication; host success alone does not.

GitHub provides an optional approval comment, **not a custom evidence form**.
See [GitHub's deployment review documentation](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/reviewing-deployments).
The administrator's environment approval starts Stage C of the same workflow run.

Alternatively, an eligible human can submit the same approval from the reviewed
tooling checkout:

```sh
python3 -m scripts.release_approve --run RUN_ID --issue ISSUE_NUMBER
```

This optional interactive tool verifies the candidate, lists newest matching writer
reports and asks for exact `publish VERSION` confirmation (no surrounding whitespace).
It submits the same environment approval, not a bypass or independent execution proof.
It prints run attempt, pending environment ID, manifest hash, version/source and a
four-platform table. Any FAIL refuses. MISSING/BLOCKED refuses by default; proceeding
needs a one-line reason (at most 300 characters, no controls), recorded with unverified
statuses. This is **not a PASS or authority to waive a required missing check**;
apply the reviewed selection policy first. The official repository is the only `--repo`.

The tool rechecks after confirmation; changes require fresh review/confirmation.
Do not rerun the workflow or edit reporting comments while approving. The approval
API has no attempt/candidate precondition, so rechecking narrows but cannot remove
the race window. Reviewer eligibility and the same environment gate still apply.

Stage C signs the original checksums, uploads original assets to a draft, verifies
downloaded bytes/signature, then publishes a non-latest prerelease. Approval response
alone does not confirm publication. Inspect Stage C's result/Release URL and
[verify the release](#verify-a-published-release). Retain source, version,
run/attempt, manifest hash, report links, selection rationale, human approval and
verification results; do not claim completion on a build pass.

## Recovery: inspect first, never blindly rerun

Stop approval on a failure or uncertain result. Preserve logs, candidate artifacts,
safe reports and exact run/attempt/hash before diagnosing; never replace evidence.
Inspect the selected attempt and remote state with read-only commands:

```sh
gh run view RUN_ID --attempt ATTEMPT --repo GSA-TTS/agentic-coding-quickstart
gh run view RUN_ID --attempt ATTEMPT --log-failed --repo GSA-TTS/agentic-coding-quickstart
gh release view vVERSION --repo GSA-TTS/agentic-coding-quickstart \
  --json url,isDraft,isPrerelease,tagName,targetCommitish,assets
git ls-remote origin refs/tags/vVERSION
```

Ensure `origin` is the official repository. A failed read is not proof of absence;
resolve access/network errors. Inspect logs locally and redact before sharing.
`targetCommitish` alone does not prove the resolved tag commit; compare tag identity
and the candidate's manifest/source during review.

| Observation | Safe next decision |
|---|---|
| Validate/build/native acceptance fails before publication | Inspect job and inputs. Without a candidate there is no host acceptance. Fix source through normal review or resolve tooling/access. Before an explicitly authorized new attempt/run, establish no publication occurred and review source/version again. |
| Artifact upload/download or provenance fails | Preserve available artifacts/logs; check retention, access and complete asset set. Do not rebuild substitutes under old evidence. A new candidate needs new identity review and applicable host acceptance. |
| Required host FAIL/BLOCKED, byte mismatch or cleanup unconfirmed | Do not approve. Inspect fixed diagnostics and only printed nonce resources; preserve reports. Resolve the cause before an authorized repeat with a new output path. Advisory inference/process-absence BLOCKED differs from required cleanup failure. |
| Attempt, manifest hash, source, version or report table changes | Stop approval; retain old evidence separately. Retrieve the new identity, repeat applicable host acceptance and obtain fresh review. Never relabel an old report as the new attempt. |
| Stage C leaves a tag or draft after upload/verification failure | Preserve tag/draft and original bytes/logs. Compare source, asset enumeration/hashes and signature with the candidate. The publisher refuses existing identities and has no resume/overwrite mode. Request an explicit reconciliation decision, not a blind rerun or manual undraft. |
| Approval POST or undraft confirmation fails/times out | Remote approval/publication may have succeeded. Inspect deployment/run and Release state before retrying. If public, verify assets and record reality; if still draft/unknown, preserve evidence and escalate for reconciliation. |
| Published release fails independent verification | Do not endorse or replace its bytes. Preserve evidence and request a correction decision; consumers can pin a previous verified release. A new tag requires its own build, acceptance and approval. |

There is no automatic rollback/resume command for partial publication. Destructive
cleanup of tags, releases, retained state or nonce resources needs explicit human
authority and a target-specific reviewed plan. Do not overwrite assets, delete
identities to unblock reruns, bypass approval or run `release_publish` locally.
Recovery does not change installer defaults or authorize new signing settings.

### Native execution diagnostics

Run `release_host` against the exact branch candidate before interpreting local
source or a different `acq` on PATH as qualification. The oracle first creates
a shell sandbox and executes a fixed arithmetic-output probe. A create pass
followed by an exec failure is an execution/admission failure, not proof that
OpenCode preparation failed. Fixed error categories now distinguish unsupported
transport, admission/protocol refusal, host trust, unavailable backend and
timeouts. They never include arbitrary guest output or credential-bearing errors.

Non-interactive MSB exec uses a bounded SDK worker: closed stdin, no TTY, a
300-second execution budget and one MiB combined buffered output. Output is
emitted only after terminal/stream closure and host checks; `--json` keeps the
single stdout envelope and sends requested guest output to stderr. A command
expecting interactive stdin or more output is outside this path's contract.
Interactive `run`, `attach` and `shell` remain refused pending their separate
transport qualification. Declining advisory inference does not explain a failed
required shell-execution probe and does not turn it into a pass.

During fresh preparation, exclude concurrent lifecycle changes to the target:
do not stop, restart, replace or reconfigure it through another shell, direct
`msb` command or SDK client. Acq locks coordinate cooperating acq processes only.
MSB 0.8.4 may auto-start a stopped target or reconnect to a newer boot after a
running-state check. Acq's resource checks and quarantine detect some changes,
but do not guarantee atomic validation/execution or unchanged boot identity.
This operational hazard is accepted for supported use, not only preview releases;
see [ADR-0082](../adr/0082-bundle-private-sdk-preparation-payload.md).
It does not waive credential protection, payload verification, cleanup or host
qualification. If interference is suspected, do not treat that run as acceptance
evidence; inspect the target and repeat under exclusive operation.

### Diagnosing an unclassified MSB create failure

The host command reports only fixed safe categories by default. When a candidate
MSB create is unclassified, add `--retain-failed-msb-state`. It retains that one
failed run's private MSB state and prints its local path; it does not collect or
print logs. Inspect MSB logs locally and redact before sharing. Keep evidence until
a human authorizes target-specific cleanup. This diagnostic mode is not acceptance evidence
and must not be used for a passing run.

## Pipeline guarantees and limitations

- Enumerated, same-run candidate identity and hash verification.
- Generated version/archive-hash-bound Python preview installers; stable source
  installers are untouched.
- Native current-package install, version/source identity, identical reinstall,
  owned-command removal, unrelated-file preservation and reinstall after removal.
- One-command candidate download, install and existing real VMM/credential/mount
  oracle. Optional MSB inference uses a `[Y/n]` consent prompt, a presence-only secret
  predicate, isolated state, and strict non-disclosing event parsing.
- Post-teardown MSB catalog and volume inspection in the same private state,
  before its deletion. Only the nonce sandbox/canary and their derived volume
  prefixes are tested. Results are reported as `backend_resource_cleanup`, not
  proof of host process absence.
- Safe compact host report, optional ordinary issue-comment submission and
  progress at intervals below 30 seconds.
- Protected-environment publication job, draft upload, downloaded-byte verification,
  Sigstore keyless checksum signing, and non-latest preview publication.
- Verify the administrator configured `python-release-approval` with required
  reviewers and main-only deployments. The repository variable
  `ENABLE_PYTHON_RELEASE=true` permits only the guarded main release path.
- Stage C signs `SHA256SUMS` keylessly and verifies both its local and downloaded
  bundle before a draft release is published. The candidate asset manifest remains
  unchanged; `SHA256SUMS.sigstore.json` is an additional Release asset.

Known limitations, which are not publication blockers:

- Extend native automated acceptance to actual differing-version upgrade,
  recorded-version back-out, uninstall, preservation, adversarial extraction and
  unsupported-host breadth using finalized candidate packages.
- Credential substitution is **not** a release gate. MSB's swap-on-the-wire
  injection is trusted upstream behavior; the existing live oracle already checks
  that the guest sees a placeholder and not the real value. The manual verifier
  `scripts/verify-git-https-secret-msb` remains available for periodic checks.
- Review host isolation/cleanup, Windows policy prompts, backend version checks,
  change-sensitive live selection and quarterly currency.
  The current reused oracle has best-effort teardown, not a verified process
  absence check. The host wrapper preserves observed virtualization PASS and
  separately checks removal of POSIX MSB's private state directory. On Windows,
  where MSB's home is not redirected, it checks removal of the oracle's isolated
  ACQ directories, including its credential store. It does not claim removal of
  unobserved credentials from shared backend state. The
  `cleanup` (process absence) field stays BLOCKED and advisory because MSB offers
  no supported process-absence API; private-state and catalog/volume cleanup are
  gating.
  Recovery output contains only validated nonce identifiers.

Platform binaries are deliberately unsigned: this release uses Sigstore keyless
signing only. Authenticode and Developer ID/notarization are separate future
decisions, not implied by this pipeline.

## Verify a published release

Download the published `vVERSION` asset set into a new evidence directory, including
`SHA256SUMS`, `SHA256SUMS.sigstore.json` and `release-candidate.json`. Confirm the
Release is public/prerelease and its tag/source and manifest match the approved
candidate. Downloading does not execute/install a package:

```sh
gh release download vVERSION --repo GSA-TTS/agentic-coding-quickstart --dir EVIDENCE_DIR
```

From that directory, use the exact workflow identity rather than a broad pattern:

```sh
cosign verify-blob --bundle SHA256SUMS.sigstore.json \
  --certificate-identity 'https://github.com/GSA-TTS/agentic-coding-quickstart/.github/workflows/python-release.yml@refs/heads/main' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com SHA256SUMS
sha256sum --check SHA256SUMS
```

On macOS use `shasum -a 256 -c SHA256SUMS`. Expect successful signature verification
and every payload checksum to match. The candidate manifest and signature bundle
are additional assets; compare the manifest hash with the trusted run summary
separately. A valid signature proves origin/integrity, not qualification.

Verify GitHub build provenance for a downloaded asset as well:

```sh
gh attestation verify ASSET --repo GSA-TTS/agentic-coding-quickstart
```
