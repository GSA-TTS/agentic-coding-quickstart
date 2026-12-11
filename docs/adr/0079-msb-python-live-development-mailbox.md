---
title: "Use a session-scoped host worker for MSB sibling testing"
description: "Proposed host-worker boundary for sandbox-requested live development runs"
status: proposed
tier: 2
date: "2026-12-11"
last_updated: "2026-12-11"
nist_controls: ["AC-6", "AU-3", "SA-11"]
impact_level: Low
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/howto/msb-live-development.md", "scripts/msb_live_dev.py", "scripts/msb_live_session.py", "scripts/msb_live_runtime.py", "py-acq/tests/test_msb_live_dev.py", "py-acq/tests/test_msb_live_session.py"]
---

# Use a session-scoped host worker for MSB sibling testing

## Context and drivers

The coding sandbox cannot boot MSB guests, but a developer's virtualization-capable
host can. A shared checkout provides bidirectional file access. Development needs
real guest observations tied to candidate bytes, including uncommitted edits,
without exposing a host shell or confusing development feedback with release evidence.

## Proposed decision

Use an explicitly launched, session-scoped Python host worker and a filesystem
mailbox. Enroll one workspace with a scenario allowlist and bounded lifetime.
Exclude requests that predate the session and serialize new jobs under the existing
worker lock. Retain the one-job mode for manual checks. Snapshot candidate source
at submission, verify its hashes, and execute from private host storage.

The local prototype additionally supports a Bash baseline and a controlled source
lifecycle scenario. A fixture-only Git transport redirect keeps source revisions
controllable without backend mocks or remote writes. Results expose closed
marker/revision observations and bounded best-effort sanitized failure excerpts.
This validates noninteractive selection and guest lifecycle, not picker UI or
remote authentication. Initial host launch remains the authorization boundary;
session expiry and job-scoped cancellation bound the delegated work. Trusted worker
code is installed separately from candidate code and is not reloaded between jobs.
Timestamped lifecycle logs and heartbeats expose worker activity without claiming
unobserved backend progress or streaming raw candidate output.

This is an AI-assisted proposal authorized for local implementation and testing,
not an accepted project-wide architecture or production authorization.

## Alternatives

- Nested MSB requires virtualization access absent from the current coding guest.
- A network execution service adds authentication and transport machinery before
  a filesystem channel has demonstrated the loop.
- Manual commands already work but leave the coding agent unable to request and
  inspect a run itself.
- An always-on service adds installation and persistent authorization before a
  session-scoped worker has established a need for them.
- A kit alone can distribute client tools and instructions, but cannot authorize
  host virtualization; packaging remains separate from the execution boundary.

## Consequences and unresolved questions

The candidate CLI and oracle execute on the host, outside the child VM boundary.
The worker must be launched only for trusted candidates, preferably under a
dedicated account with no personal credentials. The mailbox is coordination,
not containment; same-account candidate code can exercise that account's powers.

Cold private image caches remain deliberately unchanged. Attach, warm-cache
development scenarios, and independent release qualification are not provided by
this milestone. Bounded sanitized diagnostics improve debugging but do not guarantee
safe disclosure of malicious output. Independent resource-absence verification and
exposure of the baseline's skipped-check reason remain unimplemented; neither may
be claimed as passed. A future isolation design is needed before accepting untrusted
candidates. See the
[runbook](../howto/msb-live-development.md) for usage and evidence limits.
