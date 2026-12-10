---
title: "Require explicit restart recovery for MSB secret updates"
description: "Separate credential storage from active sandbox injection and prevent implicit fleet restarts"
status: proposed
tier: 2
date: 2026-11-17
last_updated: 2026-12-08
decision_makers: ["Bret Mogilefsky"]
category: security
nist_controls: ["IA-5", "CM-3", "SI-17"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
related_files: ["acq.backends/msb.sh", "docs/KNOWN_FAILURE_MODES.md"]
---

# ADR-0043: Explicit MSB secret-update recovery

## Context and Problem Statement

Saving a new credential in acq's host store does not establish that an existing
MSB sandbox uses it. MSB can reject a modification requiring restart, while acq
previously hid the error and returned success. A global update also resolved
one global value for all sandboxes instead of preserving scoped precedence.

## Decision Drivers

- Credential values must never enter argv or diagnostic output.
- Failed injection must produce a failure status, including partial fleet failure.
- Updating a global credential must not implicitly interrupt running processes.

## Considered Options

1. Always request restart during a global update: rejected as disruptive.
2. Report failed application and offer an explicit named-sandbox restart: chosen.
3. Leave storage-only success: rejected because authentication remains broken.

## Decision Outcome

Resolve each target's value and endpoint separately. Preserve successful storage
but fail the command if any target rejects application. Report safe sandbox and
service context rather than forwarding untrusted backend output.

For MSB, `acq secret set SANDBOX SERVICE --restart` explicitly permits restarting
that sandbox. This recovery exists only in the Bash implementation, so the command
is written `ACQ_IMPL=bash acq --backend msb secret set SANDBOX SERVICE --restart`
wherever it is advertised. Supply its other credentials from the existing host-side binding
resolver in a subshell. Do not support global restart. See ADR-0012 for the
backend-neutral rotation seam.

Validate every credential binding before exporting a stored value or using an
environment fallback, including other credentials required by restart. Unsafe
names and malformed or unreadable endpoint metadata are failures; only genuinely
absent custom mappings may be skipped. Invalid scoped metadata must not select a
global endpoint instead. These checks live in `_acq_msb_binding_ok` and
`_acq_msb_secret_meta_binding` in `acq.backends/msb.sh`.

Explicit secret restart requires successful restoration of the whole selected
kit set, including extra-kit fetches and startup commands. Preserve an earlier
startup failure even when a later command succeeds. Report a sanitized partial
restoration failure after successful modification, rather than claiming the
sandbox is fully restored. Normal best-effort kit healing keeps its existing
built-in provenance verdict. Regression probes are in
`test/bats/46b-msb-secret-review.bats`.

Metadata discovery deduplicates services before validating their effective
scoped-or-global records: directories and dangling sidecars are errors, not
missing credentials, unless shadowed by a valid scoped record. Strict recovery
also captures the real file, environment, and command parsers' exit statuses
before consuming their output; an unreadable kit spec must fail even when it
emits no records.

## Consequences

- Live rotation remains non-disruptive when MSB accepts it.
- Operators get actionable failures and can recover without recreating a sandbox.
- Explicit restart interrupts running processes. Credentials bound outside acq
  must still be supplied by the operator's environment; MSB remains authoritative
  about whether the modification can be applied.
- Stub regressions prove error propagation and command shape, not a live
  authentication round trip; live verification requires a sandbox-capable host.
