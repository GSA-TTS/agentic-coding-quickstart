---
title: "Draft simple Python release workflow"
description: "Build once, automated native checks, external VMM acceptance and administrator publication approval"
status: draft
tier: 3
last_updated: "2026-12-14"
related_files: ["../adr/0081-simple-github-release-pipeline.md", "release-gate-setup.md", "qualification.md", "../../.github/workflows/simple-python-release.yml", "../../scripts/release_host.py"]
---

# Draft simple Python release workflow

This local implementation draft follows [ADR-0081](../adr/0081-simple-github-release-pipeline.md).
It is **not an activated release pipeline**. Bash releases and installer defaults
remain unchanged. Do not activate the Python pipeline while evaluating this draft.

## Intended operator experience

### Testing without merging

Once the seed workflow exists on main, select this feature branch in Actions
and provide the same version/source inputs. No mode switch is needed: only a
main-dispatched workflow with a source reachable from main selects release mode.
All other combinations run nonpublishing tests, with read-only package jobs and
no publication environment, tag, Release or provenance-attestation writes.
Branch runs may build either branch sources or main ancestors. Source ancestry
alone never authorizes a branch-edited workflow to publish. Test artifacts can
be downloaded with the host command; they are not release qualification.

1. Dispatch **Simple Python release** on main with a full accepted source SHA
   and `5.0.0-rc.N` version. This starts builds, not publication authorization.
2. Stage A builds packages once. Stage B performs feasible native automated
   checks. The run provides external-host instructions and waits for Stage C
   environment approval.
3. On each relevant provisioned VMM host, from the reviewed tooling checkout:

   ```sh
   python -m scripts.release_host --run RUN_ID --output host-acceptance.json --inference
   ```

   Use `python3` on hosts where `python` is absent. The tooling currently requires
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
    Captured inference output is never printed or copied into the report. Until
    a strict JSON event parser accepts the observed schema, the advisory
    `inference` result is `BLOCKED` with a fixed message. This advisory result
    never changes the required MSB backend verdict. The nonce sandbox is created in
    the operator's real MSB home (not a private one, so the cached image is
    reused), and it and the private candidate state are removed after the attempt;
    if removal is unconfirmed the nonce name is printed for manual cleanup.

4. Review the report and its limitations. Optionally add `--issue 742` to the
   command to submit only the safe report to the existing publication tracking
   issue. No raw subprocess output or credentials are submitted. Submission
   failure preserves the report; do not repeat successful host tests just to
   resubmit it. Issue comments are review evidence, not machine authorization.
5. In **Review deployments**, approve `python-release-approval` only when all
   required host checks passed for the candidate. Link reports and explain the
   platform selection in the optional approval comment. The approval attests to
   those checks and authorizes publication. A successful host command alone does
   not authorize publication.

GitHub provides an optional approval comment, **not a custom evidence form**.
See [GitHub's deployment review documentation](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/reviewing-deployments).
The administrator's environment approval starts Stage C of the same workflow run.

### Diagnosing an unclassified MSB create failure

The host command reports only fixed safe categories by default. When a candidate
MSB create is unclassified, add `--retain-failed-msb-state`. It retains that one
failed run's private MSB state and prints its local path; it does not collect or
print logs. Inspect MSB logs locally, redact before sharing, then delete the
retained private state manually. This diagnostic mode is not acceptance evidence
and must not be used for a passing run.

## Implemented draft boundaries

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
- Protected-environment publication job, draft upload, downloaded-byte verification
  and non-latest preview publication implementation.

**The workflow's publication step deliberately fails closed.** This is not a
completed or qualified pipeline. The remaining activation work is tracked under
GSA-TTS/agentic-coding-quickstart#738 and GSA-TTS/agentic-coding-quickstart#742:

- Configure mandatory administrator reviewers, main-only environment deployment
  and disallow approval bypass; verify reviewer/actor authorization and choose
  numeric actor IDs. Merely naming an environment does not require review.
- Select and implement required signing policy and custody. This draft calls the
  existing unsigned fixture builder; it is not signed release acceptance.
- Extend native automated acceptance to actual differing-version upgrade,
  recorded-version back-out, uninstall, preservation and adversarial extraction
  and unsupported-host tests using the finalized candidate packages.
- Credential substitution is **not** a release gate. MSB's swap-on-the-wire
  injection is trusted upstream behavior; the existing live oracle already checks
  that the guest sees a placeholder and not the real value. The manual verifier
  `scripts/verify-git-https-secret-msb` remains available for periodic checks.
- Review host isolation/cleanup, Windows policy prompts, backend version checks,
  change-sensitive live selection and quarterly currency before activation.
  The current reused oracle has best-effort teardown, not a verified process
  absence check. The host wrapper preserves observed virtualization PASS and
  separately checks removal of POSIX MSB's private state directory. The
  `cleanup` (process absence) field stays BLOCKED and advisory because MSB offers
  no supported process-absence API; private-state and catalog/volume cleanup are
  gating.
  Recovery output contains only validated nonce identifiers.
- Retain the complete automated/external acceptance summary as a Release asset.
- Make qualification policy and release guides consistent with the implemented
  pipeline.

Never change a red result to green by removing the draft guard. Resolve the
requirements and re-review first. No repository settings or release state have
been changed by this draft.
