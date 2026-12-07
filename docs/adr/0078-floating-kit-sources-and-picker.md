---
title: "Resolve explicitly floating kit sources into sandbox commits"
description: "Discover trusted remote mixins and refresh floating selections only on explicit update"
status: proposed
tier: 2
date: 2026-12-07
decision_makers: ["Tyler Burton"]
nist_controls: ["AC-6", "CM-3", "SI-10", "SA-11"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
related_files: ["docs/howto/acq.md", "acq.backends/common.sh", "acq.backends/local-kits.sh"]
---

# ADR-0078: Resolve floating sources into sandbox commits

## Context and decision

Teams need to select remote kits through the same Bash pickers as local kits,
and sometimes deliberately follow a repository's default branch, named branch
or tag. Permanent rejection prevents that workflow; silently accepting missing
refs makes reproducibility depend on accidental configuration.

Require explicit, repository-scoped consent for floating sources. Persistent
registration uses `--allow-unpinned`; the source-entry syntax uses `@~REF`
(`@~HEAD` follows the default branch). Ref-less environment entries remain
unusable. Persistent `add REPO` without either flag resolves and saves the current
default-branch commit; failure leaves registrations untouched. The shipped source
keeps its authoritative release pin rather than following upstream HEAD.
Pinned sources require full 40-character commit IDs, normalized to lowercase and
verified against fetched commits. Abbreviated hexadecimal strings are ambiguous
with branch/tag names and therefore require floating consent instead. Existing
abbreviated registrations must be replaced; abbreviated snapshots are rejected.
The effective source registry supplies both configure and create-time pickers.
Selections use repository-qualified identities to avoid basename collisions.
Remote collection directories default to repository root (`.`), except the
shipped Patterns source's known `integrations/isolation/acq-kits` layout. Store
resolved directories explicitly so registry rewrites preserve the chosen path.

Use one Bash `kit-source add/ls/rm` interface for local collections and remote
repositories. Explicit filesystem paths (and existing bare directory names)
select local management; repository addresses select remote management. Local
and remote registrations share typed `local:`/`remote:` records in `kit_sources`.
Local path spaces and percent signs are encoded to preserve token boundaries.
Remove `local_kit_dirs` entirely, without migration. Normalize paths
to absolute lexical paths while preserving symlink collection names. Removal
unregisters a collection without deleting files or rewriting sandbox selections.
The default local collection remains automatically available and cannot be removed.
This avoids a second registry; users re-register custom local collections. Python
refuses import of the new typed registry rather than interpreting it partially.

Resolve floating selections to commits at creation and preserve those commits
across resume. Retain their original source selectors for explicit `kit update`.
The current registry authorizes the repository and floating use, but does not
replace a sandbox's recorded branch/tag or directory. Revoked trust or floating
consent blocks updates. Source-managed creation requires successful snapshot
persistence; failure returns an error before attach and preserves the sandbox
for inspection and deliberate recreation after fixing host storage.
Warn on every floating-source use and, before updating, report old and new
commits when they differ. Failed updates retain the previous applied-commit
record; guest-side changes already executed cannot generally be rolled back.

Selecting a temporarily trusted source does not register it permanently. Later
creation and update require renewed source trust; resume uses recorded commits.
Built-in kits and validators continue to use the immutable shipped control plane.
This Bash decision remains proposed pending maintainer review; Python retains its
separate immutable-ref contract.

## Alternatives and consequences

Always following a branch on resume would make a normal attach an implicit
upgrade. Pinning once without retaining the selector would lose the requested
update workflow. Recording both values makes drift visible and updates deliberate,
at the cost of additional host-side provenance and lifecycle tests.

Discovery reads kit metadata without executing it. Backend validation and apply
restrictions still apply, including kits whose changes require sandbox recreation.
Provider inputs remain validated by the shipped control plane; a provider update
that changes mounted input data requires recreation rather than leaving stale
mounts or credential bindings in place.

## Links

- [Source registration and built-in trust](0074-separate-source-registration-from-builtin-trust.md)
- [Local kit selections](0049-local-kit-configure-toggles.md)
- [Kit usage](../howto/acq.md)
