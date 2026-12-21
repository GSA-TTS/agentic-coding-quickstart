---
title: "Private SDK preparation packaging options"
description: "Unselected offline SDK packaging options and qualification gates"
status: draft
tier: 2
last_updated: "2026-12-16"
---

# Private SDK preparation packaging options

AI-assisted proposal. The maintainer selected **bundled delivery**; see
[ADR-0082](adr/0082-bundle-private-sdk-preparation-payload.md) and the
[offline payload builder](sdk-payload-build.md). Installed selection and build
wiring are implemented; release authorization and native qualification remain
outstanding.

| Option | Benefit | Cost / decision |
| --- | --- | --- |
| Bundle private SDK payload in every platform release | Single authenticated offline installation; payload and interpreter tested together | Larger releases; rebuild and review each platform archive when SDK/native components change |
| Separately authenticated offline payload | Independent payload delivery and smaller base releases | Additional trusted manifest/signature distribution, compatibility policy and operator provisioning; absence must refuse, never download during launch |

Both options require exact `microsandbox==0.8.4` and
`microsandbox-core==0.8.4`, with no additional dependency closure silently accepted.
Resolve and review per-platform wheels before release; pin wheel SHA-256 hashes,
authenticate the manifest independently of its payload, and verify every extracted
file via `sdk_context_runtime.py`. Install offline into a private staging tree:

```sh
"$SHIPPED_PYTHON" -m pip install --no-index --find-links "$REVIEWED_WHEELHOUSE" \
  --require-hashes --only-binary :all: --target "$PRIVATE_STAGE" \
  -r "$REVIEWED_SDK_LOCK"
```

Hash locks and exact wheel filenames now exist under `scripts/sdk-requirements-*.txt`
and `scripts/sdk-payload-pins.json`. The wheelhouse is build-time input, not committed.
Do not use `--no-deps` to hide unresolved dependencies. Test the resulting closure
under shipped CPython **3.14.10** on each supported platform. Retain supplier
licenses/notices, examine SPDX expressions for both wheels and bundled MSB,
firmware and native libraries, produce an SBOM, and review vulnerabilities and
dynamic-library provenance. No license or CVE clearance is claimed here.

Use a fresh exclusive child process with minimal explicit environment and a
parent deadline. Native awaitables and Python runner shutdown cannot establish
bounded cleanup. Parent persists quarantine before dispatch and clears it only
after validated success and current-target recheck. Child loss, cancellation,
replacement and protocol refusal retain quarantine. Worker process exit retires
native tasks but is **not** proof that guest execution terminated.

## Evidence still missing; enforced refusal

- The inspected 0.8.4 CLI JSON includes `name`, `created_at`, active configuration
  and storage, but not SDK database identity. The adapter requires matching native
  identity and home; missing identity refuses, never derives identity from name or
  timestamps. SDK inspection supplies resource identity but not an atomic join
  to CLI active configuration or a stable boot token. ADR-0082 accepts this
  concurrency hazard when operators exclude other clients' lifecycle changes;
  no never-auto-start or unchanged-boot execution guarantee is claimed.
- Machine-wide managed policy overlays explicit home, with no resolved-home
  Python accessor. Any managed policy refuses; administrators must exclude policy
  changes during execution. Absence checks are not a privileged-writer boundary.
- SDK `exec_stream` has STARTED and an identity-bound control handle for bounded
  preparation. Interactive foreground stdio/TTY/signal/resize ownership and
  crash reconciliation are not qualified. Production foreground admission raises
  `ForegroundTransportUnqualified` before spawn. Historical CLI ownership tests
  explicitly substitute the unqualified implementation; they are synthetic only.
- Delivery and installed loader selection are implemented. Unbuilt checkouts
  still refuse without an authenticated payload, with no ambient or CLI fallback.

## Native operator qualification checklist

**Do not run these as a success qualification until the above contracts and
packaging are approved.** Use an independently isolated virtualization-capable
POSIX host, exact reviewed SDK payload, and plain-terminal OpenCode/MSB only.

1. Run the approved private load probe with the reviewed config (contains paths
   and hashes only, no credentials):

   ```sh
   "$SHIPPED_PYTHON" -B -s -P -m acq_py.sdk_context_runtime < "$PROBE_CONFIG"
   ```

   Expect fixed load success and no newly created catalog. An existing managed
   policy must produce refusal before import/execution.
2. With future approved identity inspection and foreground transport, run:

   ```sh
   acq create --backend msb --name sdk-qualification opencode "$WORKSPACE"
   acq start sdk-qualification
   acq restart sdk-qualification
   acq run opencode "$WORKSPACE"
   acq attach sdk-qualification
   acq exec sdk-qualification -- /usr/bin/true
   acq shell sdk-qualification
   ```

   Record actual CLI grammar from the approved candidate's `--help` first.
   Observe live enumeration and render completion before lifecycle success or
   admission, then one bounded inference from OpenCode. No first-launch stale
   configuration. Repeat after credential rotation through the approved operator
   secret flow, never embedding values in argv or logs.
3. Use controlled guest/provider fixtures for legitimate empty models, explicit
   provider NONE, malformed/oversized/auth/timeout responses and declared snapshot
   fallback. Preserve user settings; hard failures must not launch stale config.
4. Delay render, interrupt preparation, stop the VM between inspection and ping,
   and remove/recreate a same-name VM between inspection and execution. Expect no
   auto-start/reconnect, no early admission, and retained quarantine on uncertainty.
   Observe real guest termination or unresolved-state refusal, never infer it from
   killing the host worker. Record timing, exit status and secret-free output.

Deferred work is tracked by the existing startup-refresh work item: packaging
approval triggers payload delivery; audited native identity and interactive
ownership contracts trigger native qualification. No helper VM, other-harness or
backend parity is claimed.
