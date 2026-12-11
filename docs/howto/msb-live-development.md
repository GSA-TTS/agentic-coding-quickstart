---
title: "MSB sibling testing from a coding sandbox"
description: "Request bounded live tests through a session-scoped host worker"
status: draft
tier: 2
last_updated: "2026-12-11"
related_files: ["scripts/msb_live_dev.py", "scripts/msb_live_session.py", "scripts/msb_live_runtime.py", "scripts/qualify-backend-cell", "py-acq/tests/test_msb_live_dev.py", "py-acq/tests/test_msb_live_session.py", "docs/adr/0079-msb-python-live-development-mailbox.md", "docs/howto/qualification.md"]
---

# MSB sibling testing

**Experimental, MSB-only, trusted-candidate development tooling.** Quickstart is
the provisional home because these scenarios test acq's backend behavior. Feedback
is welcome on whether the runner should remain here or live in Patterns or another
repository. This does not establish a general orchestration architecture.

Use this when offline tests cannot establish real guest behavior and the coding
sandbox cannot create nested guests. Prefer ordinary unit tests for local logic
and the separate qualification process for release evidence. The interface accepts
named scenarios, not arbitrary feature commands; adding a reproduction requires
reviewing a new scenario and its snapshot inventory.

| Scenario | Measures |
|---|---|
| `bash-msb` | Bash/MSB provisioning and existing verifier guest checks |
| `source-msb` | Controlled kit discovery, install A, stable resume A, explicit update B |
| `qualify-msb` | Existing Python/MSB oracle as development feedback, not independent qualification |

## Session-scoped host worker

Enable one development session from a reviewed copy of the worker installed
outside the agent-edited candidate checkout:

```sh
python3 /path/to/trusted-tools/scripts/msb_live_dev.py serve \
  --workspace /absolute/path/to/candidate-worktree \
  --expires-in 2h --scenario bash-msb --scenario source-msb
```

Wait for `session ready` before submitting. Requests already present at startup
are excluded, not replayed. Only the enrolled workspace and named scenarios are
accepted. One worker holds the existing mailbox lock and processes one job at a
time. Session authorization lives in the host process, not shared status files.
Expiry accepts no further work and interrupts active execution with cleanup grace.
Ctrl-C or SIGTERM also requests active-job cleanup before stopping the worker.

From the candidate checkout inside the coding sandbox:

```sh
python3 scripts/msb_live_dev.py submit --scenario source-msb
python3 scripts/msb_live_dev.py status REQUEST_ID
python3 scripts/msb_live_dev.py result REQUEST_ID
python3 scripts/msb_live_dev.py cancel REQUEST_ID
```

Status reports queued, running, finished, cancelled, or excluded. A cancellation
request contains only its job identity; it cannot select a host PID or command.
An expired session leaves unstarted requests without results; submit fresh
requests after starting another session. Restart deliberately to update trusted
worker code; it is not reloaded between jobs. Expiry is limited to eight hours.

This is **trusted-candidate-only local development**, not host isolation. Candidate
acq and scenario code execute with the worker account's filesystem permissions.
Use a dedicated development host/account without personal credentials. Do not
grant the coding sandbox an engine socket or general host shell. The session
removes repeated host launches, not the need to authorize the initial session.

### Host terminal visibility

The session prints flushed JSON lifecycle events with UTC timestamps. `job accepted`
identifies the scenario and candidate hash. Every 30 seconds, `worker monitoring`
reports elapsed time: it confirms worker activity, not guest progress. `job finished`
reports the verdict, duration, cancellation and cleanup limitation. Baseline counts
and closed source-lifecycle observations follow as separate events. Failed jobs
include fixed diagnostic categories and the existing sanitized error excerpt, never
raw candidate output. Shutdown announces cleanup waiting; expiry announces worker
termination. Status/result files remain the durable per-job evidence.

After changing worker code, stop the session, refresh all three trusted worker files,
then restart before submitting new jobs. A running session does not reload changes.

From the host's candidate checkout, after reviewing the worker code:

```sh
trusted_worker=$(mktemp -d "$HOME/.cache/acq-sibling-worker.XXXXXX")
cp scripts/msb_live_dev.py scripts/msb_live_session.py scripts/msb_live_runtime.py "$trusted_worker/"
python3 "$trusted_worker/msb_live_dev.py" serve \
  --workspace "$PWD" --expires-in 2h --scenario bash-msb --scenario source-msb
```

## Controlled source lifecycle

With a host session ready, submit
`python3 scripts/msb_live_dev.py submit --scenario source-msb`.
The scenario registers a floating fixture source,
discovers its qualified kit, persists that selection, and creates a real guest.
It observes installed marker A and the recorded commit, moves the fixture branch
to B, stops/starts the guest and checks that both marker and record remain A.
Explicit `kit update --yes` must install B and record its commit. Cleanup is an
explicit observed step. Structured results accept only fixed step/status/marker
values and 40-character commit hashes.

Only the fixture remote transport is mapped to local Git objects. Git fetching,
verification, registration, record persistence and MSB guest commands remain
real; no backend stubs run. Remote authentication and interactive picker UI are
not measured. The source snapshot comes from the checkout where submission runs;
edits in other worktrees are not included. The scenario uses synthetic USAi input
and a private catalog/config/state tree; it reuses the host's already prepared
validator runtime, not its credential stores. Failures return a sanitized excerpt.

## Bash MSB baseline

With a host session ready, submit
`python3 scripts/msb_live_dev.py submit --scenario bash-msb`. This snapshots the
Bash entry point, adapters, verifier and validator bootstrap/requirements, and
uses a private MSB catalog plus a workspace outside protected acq cache state.
The worker restores executable bits on the private entry point and bootstrap,
not on the original checkout. Results expose fixed provisioning and validator
error categories, safe step labels and summary counts, never wholesale raw output.
Failed runs additionally return a bounded, best-effort sanitized error excerpt:
credential-bearing lines are redacted, URLs/paths normalized, and terminal controls
removed. Truncation and redaction counts are explicit. This is not a guarantee
against malicious output; only trusted synthetic-credential scenarios are allowed.
This is a generic live baseline, not proof of floating-source resume/update.

The default verifier workspace must lie beside, not within, acq's protected cache.
Private snapshots restore the entry point and validator bootstrap's executable bits.

The diagnostic run identified an MSB runtime socket path of 108 bytes, exceeding
macOS's less-than-104-byte limit. MSB state now uses a separately allocated short
private temporary directory (at most 40 bytes), while source and workspace mounts
remain under the host cache. Both private trees are cleaned after execution.
The worker omits the caller's SSH agent; the verifier deliberately starts its own
throwaway agent/key for signing checks. No personal agent is required or forwarded.

Real guest execution catches wiring failures that backend stubs cannot. The
coding sandbox submits an immutable candidate snapshot; a manually launched host
worker drives candidate acq and real MSB sibling guests. No nested virtualization,
network listener, or host engine socket is needed. This is AI-assisted local
development tooling, not independent release qualification.

## Authorization and prerequisites

**Candidate acq and scenario code execute on the host under the worker's
account. The mailbox is not a security boundary.** Only launch it for a trusted
checkout and trusted requests. Prefer a dedicated account or development host
without personal credentials. The worker strips credential environment variables
and SSH-agent forwarding, but cannot prevent candidate code from accessing files
that its host account can read.

The initial worker supports macOS and Linux, Python 3.12+, and the repository's
supported MSB version. Run `msb doctor` on the host. The existing oracle requires
at least 6 GB free in its temporary-storage parent and fetches pinned remote
images/kits; launching the worker authorizes those normal oracle operations.
The qualification scenario invokes Python acq; the other scenarios invoke Bash acq.

Confirm bidirectional sharing of `tmp/live-dev/` between the coding sandbox and
host before using this workflow. Run all commands from the repository root.

## Submit, execute, inspect

In the coding sandbox, after edits settle:

```sh
python3 scripts/msb_live_dev.py submit
```

Save the printed request ID. Default `qualify-msb` submission snapshots
`py-acq/src/acq_py/` and both existing live oracles. Bash scenarios snapshot the
entry point, adapters, verifier and validator resources; `source-msb` also snapshots
its fixture scenario. All include uncommitted bytes and exclude Python caches.
Other working-tree changes are not part of the tested candidate. A second source
read rejects edits observed during submission. The request records each file's
SHA-256 and a canonical manifest hash. It accepts no command, host path, or
environment overrides. Symlinks and oversized snapshots are rejected.

Alternatively, without a session, inspect the candidate and request on the host,
then launch the retained one-job mode from that reviewed checkout:

```sh
python3 scripts/msb_live_dev.py worker --once
```

The worker waits up to 300 seconds for a request, runs the first unfinished
request, and exits. Only one cooperating worker can hold the mailbox lock.
It copies and rehashes the requested bytes into private host storage before
invoking the selected scenario. It does not run from the moving checkout.
The oracle uses private acq/MSB state and removes its test resources; its cold
image-cache behavior is unchanged. Execution is bounded to 30 minutes plus
cleanup grace. A timeout is BLOCKED, never PASS.

Back in the coding sandbox, substitute the printed ID:

```sh
python3 scripts/msb_live_dev.py result REQUEST_ID
```

Results live under `tmp/live-dev/results/`. Exit codes are 0 PASS, 1 FAIL, 2
BLOCKED. Results include candidate identity, Python/MSB versions, UTC timestamps,
elapsed time, exit status, recognized oracle success, and output byte counts and
digests. Failed runs may include best-effort sanitized excerpts, not raw logs.
PASS requires exit zero, scenario-specific success evidence (oracle marker,
baseline counts, or complete lifecycle observations), and complete bounded output. Cleanup is
reported as attempted by the oracle, not independently established by the worker.

## Failure handling and evidence limits

The mailbox's unit/process tests need no extra dependencies and also run under
pytest when the project's quality tools are installed:

```sh
python3 -m unittest discover -s py-acq/tests -p 'test_msb_live*.py' -v
```

Missing prerequisites, snapshot mismatch, unknown exit statuses, excessive
output, and timeouts produce BLOCKED. Invalid requests stop the worker with an
explicit error; repair the request rather than repeatedly launching workers.
Interrupted host execution attempts oracle teardown; inspect host resources
after an interrupted or unsuccessful run. Do not remove unrelated sandboxes.

To diagnose failures, run the existing oracle manually on the host against the
same reviewed candidate. Do not dump credentials or copy raw host logs into the
shared mailbox. The bounded result cannot explain every failing assertion.

The worker does not prove interactive attach, real USAi authentication, warm-cache
performance, or independently observed resource absence. No ledger entry or PR
is published. For release evidence use the separate
[qualification process](qualification.md). Rerun after candidate changes.

The baseline's skipped-check reason is not currently returned. Independent cleanup
verification and skipped-reason reporting are tracked limitations of this proposed
tooling, not completed checks; see the [decision record](../adr/0079-msb-python-live-development-mailbox.md).

Rollback is to stop launching the worker; it changes no backend configuration.
Request snapshots/results are retained as local evidence, not committed artifacts.
