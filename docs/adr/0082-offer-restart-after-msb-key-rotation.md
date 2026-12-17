---
title: "Offer a full restart after an msb key rotation, because open connections keep the old key"
description: "Rotation reaches new msb connections only; usai-rotate-api-key now offers (or, with --restart, does) a full restart of the sandboxes it re-fed"
status: proposed
tier: 2
date: 2026-12-15
last_updated: 2026-12-15
decision_makers: ["Bret Mogilefsky"]
category: architecture
nist_controls: ["IA-5", "CM-3", "SI-17"]
impact_level: low
ato_relevance: no
risk_treatment: mitigate
related_files:
  - acq.backends/msb.sh
  - acq
  - py-acq/src/acq_py/commands/creds.py
  - scripts/probe-msb-rotate-live
  - docs/KNOWN_FAILURE_MODES.md
---

# ADR-0082: Offer a full restart after an msb key rotation

## Context and Problem Statement

After `acq usai-rotate-api-key`, a sandbox that was already running could keep
returning `Authentication Failed` until it was stopped and started, although acq
reported the key as applied. Reports: GSA-TTS/agentic-coding-quickstart#827.

The cause is measured, not assumed. `scripts/probe-msb-rotate-live` (live, msb
0.8.4) started a keep-alive HTTPS client in a sandbox bound to an invalid key,
rotated to a valid key through acq, and compared connections:

- msb classified the rotation as `live`, and a new connection authenticated at
  once (HTTP 200);
- the client's existing connection stayed on HTTP 401 on every poll afterwards;
- after stop/start both authenticated.

msb's own source says the same: a live rotation swaps the secrets snapshot that
the proxy loads when it sets up a connection, so "in-flight connections keep the
snapshot they started with". An agent harness keeps its HTTPS connection alive,
so a running session holds the old key until the connection ends. acq's attach
check cannot see this: it opens a new connection.

## Decision Drivers

- Never leave a rotated key silently unused by a running agent.
- Never leave a kit daemon dead: `msb start` does not replay kit startup
  (ADR-0017), so a restart must re-run it.
- Ending a running session is disruptive, so it needs consent.
- Behavior stays the same in the Bash and Python implementations.

## Considered Options

1. Reword the messages only. Rejected as the sole fix: the user still has to
   discover and run the restart.
2. Restart automatically. Rejected: it ends running agent sessions unasked.
3. Offer a restart of the re-fed sandboxes, default yes at a terminal, and
   `--restart` to do it unasked: chosen.
4. Restart without the kit heal (stop, then start). Rejected: it leaves a kit
   daemon dead until the next attach.
5. Drop the connections without a restart. No such control exists in msb today;
   it is requested upstream (see Links).

## Decision Outcome

On msb, after a rotation re-feeds running sandboxes, acq names them, says that an
open session keeps the previous key until its connection ends, and offers to
restart them.

- At a terminal the prompt is `Restart N sandbox(es) now? [Y/n]`; a bare ENTER
  restarts.
- `acq usai-rotate-api-key --restart` restarts without asking. It is refused on
  sbx, which has no restart verb.
- With no terminal, `ACQ_NO_PROMPT`, or `--json`, nothing is restarted and the
  exact `acq restart NAME` commands are printed. Under `--json` the rotation
  document gains `restart_needed` (sandboxes still on the old key), or
  `restarted` and `restart_failed` when a restart ran.
- The restart is the full `acq restart`, with kit startup re-run.
- Only sandboxes the rotation actually re-fed and that are still running are
  offered one. A sandbox with its own key, or a stopped one, is not. If msb
  cannot say what is running, every re-fed sandbox is named rather than none.
- A rotation that did not complete everywhere (some sandbox was not re-fed, or
  propagation to the other backend failed) still names the sandboxes that took
  the key (they hold open sessions on the old one), without prompting or
  restarting, even with `--restart`: nothing is restarted until the whole
  rotation has succeeded. The Bash implementation therefore decides after
  propagation, as the Python implementation does.
- If msb cannot be asked what is running (it fails, times out, or cannot be
  started), the committed rotation report is still printed and every re-fed
  sandbox is named.
- The prompt and `--restart` apply only when msb is the backend the user named.
  A rotation run on sbx also re-feeds msb sandboxes; it names them and prints
  the `acq --backend msb restart NAME` command but never prompts or restarts on
  another backend.
- Options other than `--restart` are a usage error (exit 2) on both backends and
  both implementations.
- Sandbox names printed in `acq restart NAME` commands are quoted, and a name
  that starts with `-` or holds control characters is never handed to the
  restart as an argument; the user is told to run the command themselves.
- The restart runs after the rotation's locks are released. A failed restart
  (including one that raises) exits non-zero but does not undo the rotation or
  skip the other sandboxes: the key stays stored, the rotation's own report is
  still printed, and the sandbox takes the key on its next start.
- The post-set confirmation (`Applied to N sandbox(es); no recreate needed.`)
  now adds that open connections keep the previous value.

## Consequences

A rotation can end running agent sessions, but only after an explicit yes, the
default-yes ENTER at a terminal, or `--restart`. Scripts see no change in
behavior and gain a field in the JSON.

sbx is not affected. `scripts/probe-sbx-rotate-live` rotated a custom secret
(`sbx secret set-custom --placeholder --value-stdin`, sbx 0.56.0) while a
keep-alive client held a connection open. The same TCP connection, identified by
its local port, answered HTTP 401 before the rotation and HTTP 200 on its next
request after it, with no restart. sbx's proxy replaces the placeholder on each
request, where msb replaces it once per connection, so the restart this ADR
offers is msb-only and sbx needs no equivalent.

Other credentials bound the same way on msb (a GitHub token) very likely have the
same property on rotation; this ADR does not change them, and that case is not
measured.

## Links

- Report and discussion: GSA-TTS/agentic-coding-quickstart#827.
- Upstream request to document the limit and to close open connections on a live
  rotation: superradcompany/microsandbox#2367. If msb gains a way to do that,
  the restart this ADR offers can become a narrower step.
- Related: ADR-0012 (backend-neutral rotation), ADR-0017 (kit startup replay on
  restart), ADR-0043 (explicit msb secret-update recovery).

## Verification

`scripts/probe-msb-rotate-live` is the live check (needs a host that can run
msb), and `scripts/probe-sbx-rotate-live` is its sbx counterpart (needs sbx 0.51
or newer). Offline: `test/bats/77-usai-rotate.bats`,
`py-acq/tests/test_rotation.py`, `py-acq/tests/test_start_restart.py`, and the
vector `cli/usai-rotate-ok`.
