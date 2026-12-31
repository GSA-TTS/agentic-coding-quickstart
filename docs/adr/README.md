---
title: "Architecture decision records"
description: "Index of numeric canonical decision records and their recorded status"
status: canonical
tier: 2
last_updated: "2026-12-15"
---

# Architecture decision records

- [ADR-0079: Exact MSB Admission Before Catalog Access](0079-exact-msb-admission-before-catalog-access.md) — proposed; native 0.8.4 unverified.

All recorded decisions use numeric canonical identifiers. The
[historical identifier crosswalk](HISTORICAL-IDS.md) resolves imported fork links.
Status is recorded in each ADR; renumbering preserves that status and does not
establish upstream adoption. Corrections and amendments are part of the record.

| ADR | Title | Status |
|---|---|---|
| [0075](0075-manual-python-preview-publisher.md) | Freeze Python preview bytes before separately authorized publication | superseded by ADR-0081 |
| [0077](0077-shard-precommit-and-scope-local-bats.md) | Shard pre-commit CI and scope local Bats feedback | proposed |
| [0074](0074-separate-source-registration-from-builtin-trust.md) | Separate removable source registration from immutable built-in trust | proposed |
| [0073](0073-parallel-python-quality-coverage.md) | Combine four whole-file coverage shards behind the existing quality gate | proposed |
| [0054](0054-python-kit-scalar-comments.md) | Use quote-aware scalar comments and refuse flow argv in Python kits | proposed |
| [0072](0072-python-vector-pytest-shards.md) | Shard collected Python tests by whole file and retain the vectors gate | proposed |
| [0071](0071-quiescent-byte-key-transition.md) | Refuse ambiguous legacy mutations and preserve existing state | proposed |
| [0001](0001-sbx-usai-agent-execution-architecture.md) | Use Docker SBX as Isolation Layer for USAi Agent Execution | accepted |
| [0002](0002-version-management-and-release-automation.md) | Adopt Semantic Versioning, Conventional Commits, and release-please for Release Automation | accepted |
| [0003](0003-usai-model-sync-and-default-selection.md) | Automate USAI Model Sync and Default Selection for OpenCode Templates | superseded |
| [0004](0004-playbook-submodule-shared-config.md) | Vendor the Playbook as a Submodule and Symlink Shared Config into the Sandbox Home | superseded |
| [0005](0005-kits-from-patterns-and-agent-trust-model.md) | Deliver Kits from agentic-coding-patterns by Pinned Reference; New Agent Trust Model | accepted |
| [0006](0006-git-ssh-sign-kit.md) | Apply the git-ssh-sign Kit by Default for SSH Commit Signing | accepted |
| [0007](0007-commit-verification-identity-guidance.md) | Commit Verification: Guide Identity Setup, Warn on Missing Identity | accepted |
| [0008](0008-usai-placeholder-recovery.md) | USAi Placeholder Recovery: Offer Session-Preserving Recreate, Then Non-Destructive Rebind | accepted |
| [0009](0009-require-sbx-0.35.0-in-place-kit-healing.md) | Require sbx >= 0.35.0 and Heal Pre-Kit Sandboxes In Place with sbx kit add | accepted |
| [0010](0010-acq-pluggable-backends.md) | Introduce acq Pluggable-Backend Wrapper and Deprecate qsbx | accepted |
| [0011](0011-msb-backend-and-neutral-kits.md) | Add msb (microsandbox) Backend and Neutral hybrid/v1 Kit Translation | accepted |
| [0012](0012-backend-neutral-key-rotation.md) | Make USAi Key Rotation Backend-Neutral via acq_backend_rotate_key | accepted |
| [0013](0013-per-sandbox-github-token-downscoping.md) | Constrain the GitHub Token Per-Sandbox to the Mounted Repositories | accepted |
| [0014](0014-neutral-port-publish-and-background-vocab.md) | Neutral Port-Publish and Background-Command Kit Vocabulary | accepted |
| [0015](0015-msb-post-hoc-port-publish-via-ssh.md) | Post-Hoc Port Publish on msb via SSH serve + Local Forwarding | accepted |
| [0016](0016-kit-bundle-provenance-and-stale-refresh.md) | Record Kit-Bundle Provenance and Offer a Safe Stale-Sandbox Refresh | accepted |
| [0017](0017-msb-create-time-startup-script-staging.md) | Stage msb kit startup commands as a create-time script for restart durability | accepted |
| [0018](0018-msb-balanced-egress-baseline.md) | Mirror the sbx "balanced" network policy as the msb default egress baseline | accepted |
| [0019](0019-msb-balanced-egress-is-egress-only.md) | Scope the msb balanced-egress deny-default to egress only (keep ingress default-allow) | accepted |
| [0020](0020-msb-oci-engine-via-podman.md) | Ensure an OCI container engine in msb sandboxes via rootless podman, not docker-in-docker | superseded |
| [0021](0021-msb-host-ssh-agent-forwarding-via-vsock.md) | Forward the Host ssh-agent into an msb Guest via --vsock | accepted |
| [0022](0022-neutral-image-override.md) | Backend-Neutral Custom Base Image (--image / ACQ_IMAGE) | accepted |
| [0023](0023-neutral-volumes-kit-vocabulary.md) | Neutral Volumes Kit Vocabulary | accepted |
| [0024](0024-neutral-user-facing-docs-vs-backend-specific.md) | Keep neutral user-facing docs in the quickstart repo; backend deep-dives stay symmetric | accepted |
| [0025](0025-adopt-bats-core-for-test-suite.md) | Adopt bats-core for the acq offline unit suite | accepted |
| [0026](0026-installation-and-distribution.md) | Installation and Distribution of acq for Non-Technical Users | accepted |
| [0027](0027-neutral-clone-option.md) | Backend-Neutral Disposable Primary Workspace (--clone) | accepted |
| [0028](0028-windows-native-secret-storage.md) | Windows-Native Secret Storage for acq | accepted |
| [0029](0029-windows-host-guest-path-forms.md) | Windows Host/Guest Path Forms and msb Argument Passthrough (MSYS) | accepted |
| [0030](0030-agent-kits-on-devenv-base.md) | Use Agent Kits on a Devenv-Enabled Agent-Less Base Image | accepted |
| [0031](0031-interactive-acq-configure.md) | Interactive `acq configure` for extra kits and token-scoping defaults | accepted |
| [0032](0032-msb-version-policy-and-migration-recovery.md) | msb Version Policy and Sandbox-State Migration Recovery | accepted |
| [0033](0033-msb-kit-env-is-guest-wide-for-lifecycle-commands.md) | msb kit environment[] is guest-wide for kit lifecycle commands | accepted |
| [0034](0034-host-port-selection-and-publish-override.md) | Per-Sandbox Host Port Selection and the --publish Override | accepted |
| [0035](0035-host-authoritative-sandbox-config.md) | Host-Authoritative Sandbox Configuration (no trust in guest-generated state) | accepted |
| [0036](0036-msb-foreground-node-invocation.md) | Use a fixed shell for foreground MSB Node kit commands | proposed |
| [0037](0037-sbx-trusted-startup-parity.md) | SBX Trusted-Startup Parity (read-only host mount vs native replay vs exec-time injection) | proposed |
| [0038](0038-local-bash32-test-runner.md) | Local Bash 3.2.57 test runner and its provisioning | accepted |
| [0056](0056-portable-acq-v1-compatibility-contract.md) | Portable acq v1 compatibility contract | accepted |
| [0039](0039-bash32-ci-shard-matrix-and-interpreter-handoff.md) | Shard the bash 3.2 CI suite and hand the interpreter to the shards | accepted |
| [0057](0057-rewrite-verification-and-test-retirement-strategy.md) | Rewrite verification and test-retirement strategy | accepted |
| [0040](0040-qualification-evaluator-introduction.md) | Qualification evaluator introduction | proposed |
| [0041](0041-hold-terminal-echo-off-during-secret-entry.md) | Hold terminal echo off throughout secret entry | proposed |
| [0058](0058-backend-adapter-capability-contract.md) | Backend adapter capability contract | accepted |
| [0059](0059-configuration-and-state-migration-behavior.md) | Configuration and state migration behavior | accepted |
| [0060](0060-installation-runtime-ownership-and-update-channels.md) | v1 installation, runtime ownership, and update channels | accepted |
| [0061](0061-language-neutral-test-vector-format-and-runners.md) | Language-neutral test-vector format and runners | accepted |
| [0062](0062-live-cross-platform-qualification-matrix-and-transcript.md) | Live cross-platform qualification matrix and transcript | accepted |
| [0063](0063-home-agent-handoff-and-bounded-autonomy-contract.md) | Home-agent handoff and bounded autonomy contract | accepted |
| [0046](0046-markdown-engine-adapter.md) | Repository-owned Markdown engine adapter | proposed |
| [0064](0064-cli-dispatch-and-command-modules.md) | CLI dispatch layer and command modules | accepted |
| [0065](0065-acq-coexistence-mechanism.md) | acq coexistence mechanism (ACQ_IMPL runtime switch and --channel installer seam) | accepted |
| [0048](0048-macos-uninstall-acceptance-workflow.md) | macOS uninstall acceptance workflow | proposed |
| [0066](0066-windows-defaults-to-the-python-implementation.md) | Historical Windows Python-default decision, M1-superseded | accepted |
| [0067](0067-ci-only-python-quality-tools.md) | CI-only Python quality tools, pinned with hashes | accepted |
| [0068](0068-release-signing-scaffolding.md) | Release signing scaffolding | accepted |
| [0069](0069-sbx-base-kit-is-acq-owned.md) | acq supplies the sbx sandbox base kit instead of a built-in agent | accepted |
| [0070](0070-msb-base-image-is-acq-owned.md) | msb's shell agent and the ro-mount canary use acq's base image | accepted |
| [0053](0053-opt-in-python-prerelease-channel.md) | Use an isolated Python prerelease channel while Bash remains the default | approved |
| [0076](0076-credential-revisions-and-applied-bindings.md) | Use opaque credential revisions and per-instance applied-binding records | proposed |
| [0082](0082-offer-restart-after-msb-key-rotation.md) | Offer a full restart after an msb key rotation, because open connections keep the old key | proposed |
| [0081](0081-github-release-pipeline.md) | Use one automated pipeline for ACQ releases and installation | approved |
| [0078](0078-fresh-only-terminal-preparation.md) | Fresh-only terminal preparation and MSB session admission | proposed |
| [0082](0082-bundle-private-sdk-preparation-payload.md) | Bundle the private SDK preparation payload | proposed |
