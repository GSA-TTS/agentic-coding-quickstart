---
title: "Resolve explicitly floating kit sources into sandbox commits"
description: "Discover trusted remote mixins and refresh floating selections only on explicit update"
status: proposed
tier: 2
date: 2026-12-07
last_updated: "2026-12-10"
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
Legacy untyped persisted remote entries retain their historical collection
directory; only new typed registrations use the new default. Source mutations
hold the shared config lock across lookup, validation and publication.

Use one Bash `kit-source add/ls/rm` interface for local collections and remote
repositories. Explicit filesystem paths (and existing bare directory names)
select local management; repository addresses select remote management. Local
and remote registrations share typed `local:`/`remote:` records in `kit_sources`.
Local path spaces are encoded to preserve token boundaries. New registrations
reject percent-bearing paths to match checked materialization; old entries remain
removable. Configure and doctor diagnose the obsolete local directory field.
Remove `local_kit_dirs` entirely, without migration. Normalize paths
to absolute lexical paths while preserving symlink collection names. Removal
unregisters a collection without deleting files or rewriting sandbox selections.
The default local collection remains automatically available and cannot be removed.
This avoids a second registry; users re-register custom local collections. Python
refuses import of the new typed registry rather than interpreting it partially.

Resolve floating selections to commits at creation and preserve those commits
across resume. Retain their original source selectors for explicit `kit update`.
Registered providers are snapshotted at creation even when already pinned.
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

## Command interface and bundled skill inspection

Use `acq kit source add/ls/rm` as the canonical source interface. The legacy
`kit-source` spelling is deprecated and emits one migration warning on stderr
per invocation, including help and failures. Keep it working without a removal
date so existing scripts can migrate deliberately; JSON stdout and legacy command
identifiers remain compatible. A silent alias would not guide migration, while
immediate removal would break existing callers. Normalize only at the CLI boundary.
Bash isolates this
in `acq.backends/legacy-kit-source.sh`; Python uses `legacy_kit_source.py` and an
invocation-local envelope hook to retain old JSON command identifiers. Retiring
the alias removes those hooks and their compatibility tests, without changing
source handlers or storage. Canonical help and new examples use the nested form.
Legacy JSON command identifiers remain stable; remediation text teaches the
canonical spelling and its contract vectors assert that guidance.

Accept `acq kit ls` as a non-deprecated alias of `acq kit list` in both
implementations. Both spellings use the same handler and Python JSON command
identity (`kit list`), including pre-dispatch failures. This adds familiar shorthand
without introducing a second result schema or changing the existing effective sets.
Apply the same aliases consistently: `kit source list` maps to `kit source ls`
(including its Python JSON identity), and Bash `kit skills ls` maps to `list`.
Reject undocumented list operands with usage status 2. Existing source-discovery
status values (`reachable`/`unreachable`) also describe remote kit catalogs;
provider metadata presence is a boolean, not an inferred manifest kind.

Extend both list spellings with available kits from registered non-control-plane
remote sources. Keep the existing effective sets separate: discovery does not
select or apply a kit. Inspect immediate child directories with `spec.yaml`,
including provider kits, through the existing checked fetcher without executing
kit commands. Report repository-qualified identities, selector and collection
directory; report unavailable sources explicitly rather than as empty catalogs.
Python adds `remote_sources` to its existing JSON data, with per-source
`discovery_status`, kit records and an error on failed inspection. Its immutable-ref
policy remains in force. Discovery may fetch and populate caches; Python uses the
existing default MSB kit cache without requiring an installed backend. The shipped
control-plane bundle remains represented by the existing pinned-kit section.
Remote kit roots must be real directories physically inside the fetched
collection, not symlinks. Discovery has a 60-second per-operation deadline
(configurable through `ACQ_DISCOVERY_TIMEOUT`, from 1 to 300 seconds), a 128 MiB
cache budget and a 4096-file skill-scan budget. Refusal remains visible rather
than looking like an empty catalog. Manifest diagnostics strip control bytes.

The initial Bash `kit skills list/show` interface inspects bundled `SKILL.md`
files and sibling resources, never installation commands. Qualified identities
retain the parent kit and source. Short `KIT/SKILL` lookup fails on ambiguity.
Sandbox scope reads recorded extra/local/CLI refs rather than today's catalog;
it does not claim a complete inventory of built-in or dynamically downloaded
skills. Local refs describe current mutable contents. Declared `files[]`
destinations are distinct from verified guest presence or harness discovery,
which remain unknown. This is source introspection, not enable/disable management.
Missing kit manifests or skill frontmatter do not prevent file inspection.
Report manifest presence and source revision as concrete evidence rather than a
subjective quality score. SHA-256 output hashes original source bytes, including
supporting resources, and is explicitly not evidence of what a running session
has loaded. A hashes-only form supports copying checksums into debugging records.
Sandbox identities qualify path-only records using a digest of their full source
reference, keeping same-named kits selectable after their registration is removed.
This identity digest is separate from resource content hashes. Failed scans report
incomplete inspection and never publish partially collected inventory rows.

## References

- [Source registration and built-in trust](0074-separate-source-registration-from-builtin-trust.md)
- [Local kit selections](0049-local-kit-configure-toggles.md)
- [Kit usage](../howto/acq.md)
