---
title: "Use quote-aware scalar comments and refuse flow argv in Python kits"
description: "Bound the Python kit grammar without inheriting silent Bash data loss"
status: proposed
tier: 2
date: 2026-11-29
category: architecture
nist_controls: ["SI-10", "SA-11", "CM-3"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
related_files: ["py-acq/src/acq_py/kitspec.py", "py-acq/src/acq_py/kits.py", "py-acq/tests/test_kit_scalar_comments.py"]
---

# ADR-0054: Quote-aware Python kit scalar comments

## Context

The Python kit parser copied Bash's treatment of hashes and command metadata.
That loses quoted hashes and URL fragments, leaves comments in argv and metadata,
and silently turns flow-style argv into an empty command. ADR-0038m preserves
deliberate behavior, not those accidents.

## Proposed decision

Use shared, bounded scalar handling for top-level fields, command metadata,
scalar argv items and environment values. Only an unquoted hash separated from
the scalar by whitespace starts a comment (a hash at the start is a comment).
Matching outer quotes protect hashes; escaped double quotes and doubled single
quotes do not close the quoted span. Block bodies remain untouched. This is not
general YAML decoding: no new escape expansion or implicit scalar typing.

Refuse flow collections in command argv at parsing and validation, with guidance
to use an indented block list. Both backends consume this same parser before
application; neither may silently apply a command-less translation of flow argv.
Validation uses these parsed top-level fields instead of a second regex grammar.

## Alternatives and consequences

- Preserving exact Bash behavior retains silent data loss and false success.
- Adding a general YAML framework expands dependencies and the accepted grammar
  beyond this repair's scope.
- Supporting flow argv would need its own collection grammar and qualification.

The bounded repair adds no dependency and retains the existing block-list format.
Python intentionally diverges from Bash on these cases; independent literal
expectations cover them, while parity remains required for unchanged behavior.
Existing flow argv authors must rewrite it as `command:` followed by indented
`- argument` items. These tests do not qualify live sandbox enforcement.

## Evidence

See `py-acq/tests/test_kit_scalar_comments.py` for independent parser, validation
and backend-selection checks, and `py-acq/tests/test_kitspec.py` for parity checks.
