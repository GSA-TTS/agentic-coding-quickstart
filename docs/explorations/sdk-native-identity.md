---
title: "MSB 0.8.4 native identity inspection"
description: "Source evidence distinguishes CLI inspection from SDK native identity"
status: draft
tier: 2
last_updated: "2026-12-20"
related_files: ["../sdk-preparation-packaging-proposal.md", "../adr/0082-bundle-private-sdk-preparation-payload.md"]
---

# MSB 0.8.4 native identity inspection

## Finding

**CLI `msb inspect NAME --format json` does not emit native `id` in 0.8.4.**
Its JSON builder emits name, status, pause, config, created/updated timestamps,
active config, pending changes and storage. Neither timestamps nor storage paths
are substitutes for the SDK's opaque sandbox identity.

The SDK's `Sandbox.info()` returns a `SandboxInfo` containing native `id`, name,
status and timestamps. Rust serializes the identity with `Display`, not from a
name or creation timestamp. `info()` refreshes the receiver's exact handle without
starting it. The bounded worker now implements this inspection seam, with
offline tests but no new native qualification.

## Current consumer and remaining work

`py-acq/src/acq_py/fresh_launch.py::_prepare_locked` requests SDK identity
capture instead of expecting an `id` in CLI inspection.
`sdk_guest_preparation.run_preparation` refuses
empty target identity, and `sdk_preparation.prepare_context` compares SDK
`sandbox.id` with the supplied identity before `ping()` and execution.

Runtime integration captures native identity and validated home before dispatch
and rechecks for detected replacement. These separate observations do not prove
an atomic join to the CLI-validated target or an unchanged boot. SDK execution
can auto-start or reconnect after the running observation. The maintainer accepts
this operational hazard under [ADR-0082](../adr/0082-bundle-private-sdk-preparation-payload.md):
operators must exclude other clients' lifecycle changes during preparation.
Do not remove the resource comparison or
derive identity from names, timestamps, storage paths or acq instance tokens.
Machine-wide managed configuration still refuses because resolved-home evidence
is unavailable in the current Python binding.

## Evidence and limits

Source inspection on 2026-12-20, exact upstream tag `v0.8.4`:

- [CLI JSON builder](https://github.com/superradcompany/microsandbox/blob/v0.8.4/crates/cli/lib/commands/inspect.rs).
- [SDK inspection and identity serialization](https://github.com/superradcompany/microsandbox/blob/v0.8.4/sdk/rust/lib/sandbox/inspection.rs).
- Local consumers: `fresh_launch.py`, `sdk_guest_preparation.py`,
  `sdk_preparation.py` and `fresh_launch_profile.py` under `py-acq/src/acq_py/`.

This conclusion is from source, not a new native run. Earlier one-off SDK
get/id/ping observations establish primitive feasibility, not lifecycle integration
or an identity-race qualification. No VM, catalog or production state was opened
for this investigation. The implemented SDK inspection path has only offline
tests; no native identity-race qualification is claimed here.
