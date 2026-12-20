---
title: "ADR-0082: Bundle the private SDK preparation payload"
description: "Select authenticated bundled delivery and document SDK concurrency risk"
status: proposed
tier: 2
date: 2026-12-20
last_updated: "2026-12-20"
decision_makers: ["Bret Mogilefsky"]
category: architecture
nist_controls: ["CM-3", "SA-11", "SR-3", "SR-11", "SI-7"]
impact_level: low
ato_relevance: no
risk_treatment: accept
related_files: ["../sdk-preparation-packaging-proposal.md", "../explorations/sdk-native-identity.md", "../sdk-payload-build.md"]
---

# ADR-0082: Bundle the private SDK preparation payload

## Context and Problem Statement

Fresh OpenCode preparation requires a private, verified SDK pair. The existing
loader and supervised worker preceded installed runtime selection. Bundled
delivery now supplies a verified installed selection; neither packaging nor
wiring qualifies foreground transport or native execution.

## Decision Drivers

- One authenticated offline installation rather than operator-managed SDK setup.
- Exact package closure and independently authenticated file manifests.
- No host ambient Python import, launch-time dependency resolution or compilation.
- Explicit platform floors, native-component provenance and redistribution duties.

## Considered Options

1. Bundle a private SDK payload in each supported platform release.
2. Ship a separately authenticated payload with operator provisioning.

## Decision Outcome

The maintainer selected **bundled delivery**. Prepare exactly
`microsandbox==0.8.4` and `microsandbox-core==0.8.4` from hash-locked wheels for
macOS arm64 and Linux x86_64/aarch64. Do not commit wheel binaries. Preserve the
supplier SBOM inside the private payload and retain upstream licenses separately.
The manifest digest belongs in the authenticated release identity, outside the
payload it authenticates; a checksum computed from arbitrary installed bytes is
not an independent trust anchor.

This ADR remains proposed pending review of the complete redistribution evidence
and native qualification. The bundled choice is approved, not production use.
Build wiring authenticates the payload digest outside the payload; installed
selection verifies it before a disposable worker obtains native identity and
checks the captured resource identity. This does not establish boot identity,
qualify execution or authorize a
release. Windows, musl and Intel macOS are not selected.

## Consequences

### Accepted operational concurrency hazard

The maintainer accepts the residual concurrency hazard for supported use, not
only preview releases. Operators must not stop, restart, replace or reconfigure
the target through another client while acq performs fresh preparation. Acq's
locks coordinate cooperating acq processes; they do not exclude direct MSB
commands, other SDK clients or privileged writers.

MSB 0.8.4 does not atomically join CLI active-configuration observations with
SDK execution. A competing lifecycle operation can change the instance or boot
between validation and execution. SDK execution can auto-start a stopped resource
or reconnect to a later run of the same resource after a successful ping.
Preparation may therefore run against a target or active configuration different
from the one acq validated. Acq does not guarantee unchanged boot identity,
atomic validation-and-execution, or never-auto-start execution.

Retain authenticated payload verification, validated catalog home, acq locking,
resource-identity comparisons, before/after observations, bounded execution and
quarantine on detected uncertainty. These reduce risk but cannot eliminate this
hazard. An upstream identity-bound running-session API is not a prerequisite
under this accepted contract. Payload integrity, credential protection, cleanup,
redistribution review and native qualification are not waived. This acceptance
does not qualify the separate interactive foreground transport.

### Bounded noninteractive exec

The maintainer also approved a separate SDK `acq exec` path, rather than weakening
interactive foreground refusal or returning to CLI job-inventory inference.
It uses the authenticated disposable worker with explicit opaque argv, guest cwd,
unprivileged user and noncredential session environment. Standard input is closed
and no TTY is allocated. Shell-profile sandboxes avoid OpenCode preparation;
fresh OpenCode sandboxes retain current-invocation preparation and profile checks.
All paths retain host-record, trust, workspace, lifecycle-lock and instance checks.

Execution is bounded to 300 seconds and one MiB combined stdout/stderr, buffered
as bytes until verified STARTED, EXITED and stream closure. Durable quarantine
precedes dispatch and is cleared only after terminal protocol, host rechecks and
native identity reinspection succeed. Failure, worker loss, malformed/oversized
output or cancellation retains quarantine, even if guest cleanup may have succeeded.
The host worker group is terminated and reaped; that alone is not guest cleanup
proof. JSON mode routes requested guest output to stderr and keeps one envelope on
stdout; guest exit status is preserved. No arbitrary host command is dispatched.

The accepted concurrency hazard above applies equally to this path. It does not
promise atomic validation, unchanged boot, never-auto-start or interactive stdin.
Synthetic tests are not hardware qualification; native release-oracle reruns and
independent adversarial review remain required before qualification is claimed.

The compressed SDK adds approximately 52–56 MB per supported platform, including
its CLI, native extension and firmware library. macOS requires 14+; Linux wheels
require glibc 2.28+. These SDK floors may narrow the application's existing matrix.
The distributor owns patching and notices for the complete bundled closure.

The SDK native identity is absent from CLI `inspect` JSON in 0.8.4. Runtime
integration must establish it through an audited identity-bearing SDK inspection
before preparation and preserve same-instance checks. It must not substitute a
name, timestamp or acq credential-instance token. Managed-policy refusal and
foreground-transport refusal remain intact.

## Links / tracking

- GSA-TTS/agentic-coding-quickstart#695 — startup refresh and native qualification.
- [Payload build and supply-chain evidence](../sdk-payload-build.md).
- [Native identity findings](../explorations/sdk-native-identity.md).
