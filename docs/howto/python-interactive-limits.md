---
title: "Python MSB interactive limits"
description: "Distinguish lifecycle support, bounded SDK exec and unavailable interactive sessions"
status: canonical
tier: 2
last_updated: "2026-12-29"
---

# Python MSB interactive limits

The Python CLI does not provide qualified MSB interactive transport. Both forms
of `acq run` (agent/workspace and sandbox name), `acq attach` and `acq shell`
refuse with `unsupported_capability`, in human and JSON modes. On a
session-compatible MSB version, this refusal precedes onboarding, guest creation,
resume, setup and delivery. A refused interactive request must not provision a
new guest or restart a stopped one. Starting a sandbox first does not enable
interactive sessions. SBX behavior is unchanged.

## Available alternatives

- `acq create shell PATH --no-provider-kits` provisions a detached shell-profile
  sandbox. Detached creation remains subject to the existing lifecycle, trust
  and profile checks; it does not promise an interactive connection.
- `acq exec NAME -- CMD...` uses bounded noninteractive SDK execution on MSB
  0.8.4 with the authenticated SDK payload. It has closed stdin and no TTY, a
  300-second bound and a one-MiB combined output bound. It is not an alternative
  way to obtain an interactive shell. Shell profiles avoid OpenCode preparation;
  fresh OpenCode profiles still require current-invocation preparation.

SDK execution retains the operational concurrency limitation accepted in
[ADR-0082](../adr/0082-bundle-private-sdk-preparation-payload.md): do not stop,
replace or reconfigure the target through another client during preparation or
execution. Acq locks do not exclude other clients. Payload verification and
bounded execution are not proof of unchanged boot identity or native qualification.

## Interpret doctor correctly

`acq doctor` distinguishes three facts:

1. Backend detection, lifecycle-version admission and host readiness do not
   establish session support. An older admitted lifecycle version such as 0.7.7
   can pass those checks while failing the session-version prerequisite.
2. `backend-msb-session-version` reports whether the detected version is exactly
   0.8.4. A pass does not verify the installed SDK payload, CLI help capabilities
   or native execution. Session commands retain their own prerequisite checks.
3. `backend-msb-interactive` warns that run/attach/shell remain unqualified even
   on 0.8.4. Upgrading alone does not remove this limitation.

Before upgrading an existing MSB home, stop all writers and take a consistent
backup. Follow [ADR-0079](../adr/0079-exact-msb-admission-before-catalog-access.md);
replacing a binary does not roll back a migrated catalog.

The early gate and final transport defense live in
`py-acq/src/acq_py/fresh_launch.py`; lifecycle and session dispatch call the early
gate without adding interactive refusal to the prerequisite shared with SDK exec.
The transport qualification boundary remains separate from the candidate design
in [ADR-0078](../adr/0078-fresh-only-terminal-preparation.md).
