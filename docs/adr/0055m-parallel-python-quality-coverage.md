---
title: "Combine four whole-file coverage shards behind the existing quality gate"
description: "Reduce serial CI latency without changing the measured suite or coverage floor"
status: proposed
tier: 2
date: 2026-11-29
decision_makers: ["Bret Mogilefsky"]
category: deployment
nist_controls: ["CM-3", "SA-11", "SR-3", "SI-17"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
related_files: [".github/workflows/python-quality.yml", "scripts/coverage_shards.py", "py-acq/tests/test_coverage_shards.py"]
---

# ADR-0055m: Parallel Python quality coverage

## Context and Decision

The serial quality suite takes roughly fourteen minutes. Use the existing
whole-file partitioner from ADR-0054m for four coverage workers, and run the
unchanged static checks independently. Retain the required check name
`ruff, mypy, bandit and coverage`, the Linux-neutral marker selection, shipped
Python 3.14.10, hash-locked tools, measured source, omissions and branch floor
from ADR-0049m. One shared runner owns static checks, worker invocation, bounded
local fan-out and aggregation; CI only sets up workers and transports evidence.

Only successful workers upload coverage. The final gate runs even after failed,
cancelled or skipped prerequisites and requires both jobs to succeed before
downloading artifacts. Each worker binds its database to its shard, workflow run,
attempt and checkout head with a hash manifest. The public CI-only aggregation
seam rejects missing, duplicate, unexpected, invalid or mismatched evidence,
requires branch data, combines all four databases and enforces the existing
configured floor once. Individual shards cannot meet the complete-suite floor;
their reporting alone disables that floor, not the final gate.

Workers also seal the full and selected node IDs from actual collection. The
gate requires identical full collections and a complete disjoint selected union,
so environment-dependent collection drift cannot silently lose tests. Hosted
workers use the same checkout path; changed paths fail source reporting rather
than ignoring missing source. Same-attempt evidence deliberately requires
"Re-run all jobs", not "Re-run failed jobs", after a failed attempt.

## Alternatives and Consequences

Serial execution is simpler but retains the latency. pytest-xdist adds a
dependency and changes fixture isolation. Whole-file workers preserve module
fixtures without new dependencies, but repeat collection and setup, and cannot
split a slow file. Scheduling may erase the speedup; hosted timing remains
authoritative. No runtime or main-branch policy changes are involved.

## Verification and Rollback

The real small-suite serial-versus-combined coverage test compares executable
lines and branches, not rounded percentages. Negative aggregation and workflow
tests exercise incomplete evidence, wrong identity, failed prerequisites and the
floor. See `py-acq/tests/test_coverage_shards.py`. Revert this CI change to restore
serial execution. Human review is required before integration.
