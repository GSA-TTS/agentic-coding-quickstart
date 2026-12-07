---
title: "Use saved local kit directories for configure toggles"
description: "Discover personal kits in place and persist explicit opt-in selections."
status: proposed
tier: 2
date: 2026-11-30
last_updated: "2026-12-07"
decision_makers: ["Repository maintainers"]
category: development-process
nist_controls: ["CM-6", "SA-11", "SR-3"]
impact_level: low
ato_relevance: no
risk_treatment: n/a
supersedes: []
related_files: ["docs/howto/acq.md", "acq.backends/local-kits.sh"]
---

# ADR-0049: Use saved local kit directories for configure toggles

## Context and Problem Statement

Personal kits already work through explicit local references, but the configure
picker offers only shipped community extras. Users need to keep personal kit
repositories in place and select their kits without exporting a variable each
session.

## Decision Drivers

- Discoverability and durable, explicit opt-in selection.
- Compatibility with Bash 3.2 and both sandbox backends.
- Preserve paths containing spaces and existing environment precedence.
- No additional runtime dependencies or recursive repository scanning.

## Considered Options

1. Continue requiring `--kit` or `ACQ_EXTRA_KITS` on each invocation.
2. Require copying personal kits into a fixed directory.
3. Discover kits from saved local directories, with a conventional default.

## Decision Outcome

Choose option 3, amended by [ADR-0078](0078-floating-kit-sources-and-picker.md):
`acq kit-source add PATH` registers local collections in the shared typed source
registry. The former `local_kit_dirs` field is removed without migration.
Registered paths are added to the always-discovered default collection at
`${XDG_CONFIG_HOME:-$HOME/.config}/acq/kits`. Neither default nor configured
collections replace the other. Repeated paths (after removing trailing slashes)
are discovered once; different directories with the same collection name are
rejected. Spaces in paths are supported;
colons and control characters are not. Each directory basename is its collection
name and must be unique across the list; ambiguous collections fail explicitly.
Immediate child directories containing a readable `spec.yaml` appear as
`local/<collection>/<directory-name>` toggles, initially unchecked. Names use ASCII letters,
digits, dots, underscores, and hyphens, beginning with a letter or digit.
Discovery does not execute kit content. Directory symlinks are supported so
users can assemble a collection without copying kits.
Resolved physical paths are also checked for control characters before use,
including trailing newlines preserved during canonicalization.

Persist selected names in `extra_kits`, alongside the existing community names.
Both configure and create-time pickers use the same catalog. Missing saved local
selections remain visible as unavailable so configure can remove them; applying
a missing selected kit fails with a diagnostic. Environment-supplied extras
retain precedence. Resolve selected local kits to absolute paths in an array,
then use a distinct per-sandbox `local=` record to preserve paths containing
spaces on resume. Reload restores local mixins into `ACQ_LOCAL_KITS`, preserving
automatic agent-kit selection. Existing `kit=` records remain explicit CLI
overrides; they cannot be unambiguously reclassified. Sandboxes created with the
initial POC's `kit=` local records should be recreated. Records capture paths,
not snapshots of mutable kit content.

The additive discovery amendment preserves selected paths across stops and
resumes/restarts. Discovery of a new kit does not select it automatically, and
changing collection settings does not rewrite an existing sandbox's paths.

The configure and create-time picker uses a terminal-height-bounded viewport.
The header shows the visible row range; arrow-key movement scrolls the window
and retains selections outside it. Locked rows remain non-toggleable even when
they scroll offscreen.

### Positive Consequences

- Personal repositories stay in place and selections survive invocations.
- The existing translation and per-sandbox persistence paths are reused.

### Negative Consequences

- Users must point the setting at directories directly containing kit folders.
- Moving or removing a selected kit requires repairing its path or deselecting it.
- Local kit contents remain mutable and must exist on the invoking host.

### Compliance Consequences

- CM-6: choices are explicit and persisted in user-owned configuration.
- SA-11: offline tests cover selection, resolution, and persistence.
- SR-3: no new dependency or remote discovery source is introduced.

## Links

- [Interactive configuration](0031-interactive-acq-configure.md)
- [Per-sandbox kit persistence](0017-msb-create-time-startup-script-staging.md)
- [User guide](../howto/acq.md#interactive-setup-acq-configure)
