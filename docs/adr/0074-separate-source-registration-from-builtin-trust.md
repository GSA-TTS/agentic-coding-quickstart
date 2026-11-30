---
title: "Separate removable source registration from immutable built-in trust"
description: "Preserve shipped-default removal without making built-in resolution registry-controlled"
status: proposed
tier: 2
date: 2026-11-30
decision_makers: ["Bret Mogilefsky"]
nist_controls: ["AC-6", "CM-3", "SI-10", "SA-11"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/howto/acq.md", "acq.backends/common.sh", "py-acq/src/acq_py/kits.py", "test/bats/149-kit-source.bats", "py-acq/tests/test_kits.py"]
---

# ADR-0074: Source registration is not built-in trust

## Context and proposed decision

The supported Bash interface permits removing the shipped source registration.
Refusing that command conflates optional provider discovery with the immutable
Patterns control plane. Retain removal of discovery registration, while resolving
built-ins from the shipped repository, ref and directory before consulting any
registry data. The maintainer authorized this bounded compatibility fix; this
record remains proposed pending human review.

The default repository and its reserved basename, in any letter case, cannot
redirect authoritative built-in selection. Removing its registration leaves the
pinned validator, schemas, built-in kits, shipped provider candidate and required
backend owner grant intact. Python records an atomic discovery opt-out in its
existing host state directory; Bash retains its existing `kit_sources: none`
representation. Optional discovery and listing honor the opt-out.

## Alternatives and consequences

Refusing removal is simpler but breaks the supported management interface.
Blindly deleting the refusal is insufficient: Bash's registry-first lookup can
select a registry pin instead of the shipped pin, and a case-variant basename
can select another repository. Separating those lookups preserves both contracts.

Removal is not a promise of zero built-in fetches or owner-prefix revocation.
Built-in trust remains immutable and required. No new destination, dependency,
trust-verification bypass, publication authority or release-default change is
introduced. Python still refuses re-adding the control-plane repository to
repin it; restoring discovery requires removing its host discovery opt-out.
Tests exercise removal, persisted discovery/backend state, repeated removal and
case/alias resistance through the CLI and provider selection boundaries.

## Links

- [Source management semantics](../howto/acq.md)
- [Verification strategy](0057-rewrite-verification-and-test-retirement-strategy.md)
- [Portable compatibility contract](0056-portable-acq-v1-compatibility-contract.md)
