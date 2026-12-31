---
title: "Python release workflow"
description: "Build once, automated native checks, external VMM acceptance and administrator publication approval"
status: canonical
tier: 3
last_updated: "2026-12-18"
related_files: ["../adr/0081-github-release-pipeline.md", "release-gate-setup.md", "qualification.md", "../../.github/workflows/python-release.yml", "../../scripts/release_host.py"]
---

# Python release workflow

This active workflow follows [ADR-0081](../adr/0081-github-release-pipeline.md).
Merging its activation change enables Python prerelease publication. Bash releases
and installer defaults remain unchanged.

## Release operator experience

### Testing without merging

Select a feature branch in Actions and provide the same version/source inputs.
No mode switch is needed: only a
main-dispatched workflow with a source reachable from main selects release mode.
All other combinations run nonpublishing tests, with read-only package jobs and
no publication environment, tag, Release or provenance-attestation writes.
Branch runs may build either branch sources or main ancestors. Source ancestry
alone never authorizes a branch-edited workflow to publish. Test artifacts can
be downloaded with the host command; they are not release qualification.

1. Dispatch **Python release** on main with a `5.0.0-rc.N` version. The full
   source SHA is optional: leaving it empty defaults to the tip of main, resolved
   once at run start. An explicit SHA may name an older accepted commit on main.
   The run summary shows the resolved SHA, version and mode; the candidate manifest
   is the authority for the source built. This starts builds, not publication
   authorization. The approval tool shows the resolved SHA before typed confirmation,
   and the host report shows that same resolved SHA.
2. Stage A builds packages once. Stage B performs feasible native automated
   checks. The run provides external-host instructions and waits for Stage C
   environment approval.
3. On each relevant provisioned VMM host, from the reviewed tooling checkout:

   ```sh
   python3 -m scripts.release_host --run RUN_ID --output host-acceptance.json --inference
   ```

   The tooling currently requires
   Python 3.12+, GitHub CLI and host prerequisites; this is a maintainer tool, not
   a dependency imposed on end-user Python installation. `--dist DIR` supports
   retained offline candidates and requires `--manifest-sha256` obtained from the
   trusted Stage A summary, not a checksum supplied by an untrusted directory.
   `--backend msb` or `--backend sbx` selects an
   explicitly reviewed cell. MSB is the required default-backend baseline;
   unavailable or failing SBX does not block the pipeline when required MSB
   acceptance passes. SBX observations remain separate and must not be presented
   as verified support without a successful check. The host command defaults to
   MSB; `--backend sbx` explicitly requests a separate alternative-backend probe.
   Unknown relevance requires all affected required MSB checks.
   An explicitly requested combined MSB/SBX probe reports failure if either probe
   fails; that combined exit code is not the required-MSB publication verdict.
   Use the default MSB-only report for baseline acceptance and separate reports
   for optional SBX observations.

    The approver command includes `--inference` so the advisory MSB smoke check
    is performed by default in this workflow. It remains opt-in for manually
    constructed commands, is unavailable in non-interactive runs, and asks a
    `[Y/n]` question naming `usai/claude-sonnet-5`, `api.gsa.usai.gov` and the one
    real request it will spend. Enter, `y` or `yes` proceeds; anything else declines.
    Before creating its nonce sandbox, the installed candidate runs only
    `acq secret has -g usai` against the operator's normal global secret store;
    it never reads or displays a credential value. The isolated candidate then
    resolves that entry normally and runs OpenCode with a tool-free prompt.
    Captured inference output is never printed or copied into the report. The
    strict JSON event parser accepts only the observed schema with exactly one
    `READY` text reply and permitted lifecycle events; a successful command and
    accepted stream can report advisory `inference: PASS`. Refusal, unavailable
    execution or rejected output reports `BLOCKED`; expected refusal or execution
    errors still preserve required results after final candidate byte checks.
    Operator interrupts remain interrupts. This advisory result
    never changes the required MSB backend verdict. The nonce sandbox is created in
    the operator's real MSB home (not a private one, so the cached image is
    reused), and it and the private candidate state are removed after the attempt;
    if removal is unconfirmed the nonce name is printed for manual cleanup.

4. Review the report and its limitations. Optionally add `--issue 742` to the
   command to submit only the safe report to the existing publication tracking
   issue. Submission requires an interactive consent prompt after a short summary;
   Enter posts a PASS report, but defaults to No for FAIL or BLOCKED. Explicit `y`
   or `yes` posts; other nonempty answers decline. No raw subprocess output or
   credentials are submitted. After posting, the command prints the comment link;
   the administrator should paste it into the environment approval comment (link
   manually if no URL was captured). Declining or submission failure preserves the
   report for manual posting; `--issue` alone cannot resubmit it without repeating
   host tests. Do not repeat successful host tests just to resubmit it.
   Issue comments are review evidence, not machine authorization.
5. In **Review deployments**, approve `python-release-approval` only when all
   required host checks passed for the candidate. Link reports and explain the
   platform selection in the optional approval comment. The approval attests to
   those checks and authorizes publication. A successful host command alone does
   not authorize publication.
   Alternatively, from the reviewed tooling checkout on the maintainer's host,
   use `python3 -m scripts.release_approve --run RUN_ID --issue N`. This optional
   interactive route verifies the candidate, lists the newest matching host
   reports from repository writers, and asks you to type `publish <version>`
   exactly. MISSING or BLOCKED platforms refuse by default: to proceed, first
   supply a one-line reason (at most 300 characters, no control characters), then
   the exact publication phrase. The comment records each unverified platform's
   status and the reason with Markdown, mentions and HTML neutralized. Any FAIL
   is never overridable and offers no reason prompt. It submits the
   same environment approval with report links and your attestation; it does not
   bypass reviewer eligibility or change the workflow gate. The official
   repository is the default and the only accepted `--repo` value.
   It prints the run attempt, pending environment id, manifest hash, version,
   source SHA and platform table, then rechecks them after exact confirmation
   (no surrounding whitespace is accepted). Any change requires restarting the
   tool with fresh confirmation. The recheck narrows but cannot eliminate the
   window because the approval API accepts no candidate or attempt precondition:
   do not rerun or edit the reporting issue while approving. This is a convenience
   around the same environment approval, not a stronger gate.

GitHub provides an optional approval comment, **not a custom evidence form**.
See [GitHub's deployment review documentation](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/reviewing-deployments).
The administrator's environment approval starts Stage C of the same workflow run.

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
print logs. Inspect MSB logs locally, redact before sharing, then delete the
retained private state manually. This diagnostic mode is not acceptance evidence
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
- The administrator has configured `python-release-approval` with required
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

Download `SHA256SUMS` and `SHA256SUMS.sigstore.json`, then use the exact workflow
identity rather than a broad identity pattern:

```sh
cosign verify-blob --bundle SHA256SUMS.sigstore.json \
  --certificate-identity 'https://github.com/GSA-TTS/agentic-coding-quickstart/.github/workflows/python-release.yml@refs/heads/main' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com SHA256SUMS
sha256sum --check SHA256SUMS
```

Verify GitHub build provenance for a downloaded asset as well:

```sh
gh attestation verify ASSET --repo GSA-TTS/agentic-coding-quickstart
```
