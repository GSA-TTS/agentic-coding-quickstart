---
title: "Recover incomplete Python state imports"
description: "Diagnose pending Bash imports and select recovery for earlier omissions without replaying completed history"
status: canonical
tier: 2
last_updated: "2026-12-31"
---

# Recover incomplete Python state imports

The Python preview imports host-held Bash configuration and sandbox records once.
It does not migrate backend-native catalogs or guest files. See
[ADR-0059](../adr/0059-configuration-and-state-migration-behavior.md).

Use the Python launcher (`acq-python` below), not the stable Bash launcher, for
these diagnostics. Keep the same user and directory overrides used during the
original migration. Do not run as root to work around file access failures.

## Protect the original state

Before any recovery write, stop concurrent acq commands and make a private backup
of the config file, both state/provenance roots, and the generation marker. Keep
permissions, symlinks, and their targets; do not publish these files or diagnostic
contents. Preserve the backup unchanged for comparison and rollback.

Locate the actual paths rather than assuming both implementations used defaults:

- Config: `XDG_CONFIG_HOME/acq/config.yaml`, normally
  `~/.config/acq/config.yaml`.
- Python state: `ACQ_STATE_DIR`, otherwise `XDG_STATE_HOME/acq`, normally
  `~/.local/state/acq`. Its `generation` file records completion, not record data.
- Bash provenance: `ACQ_PROVENANCE_DIR`, otherwise
  `XDG_STATE_HOME/acq/provenance`, normally `~/.local/state/acq/provenance`.
  This root does **not** follow `ACQ_STATE_DIR`.

Do not delete or reset `generation`, clear completion marks, copy the whole Bash
tree over Python state, or modify a backend's native catalog. Those actions can
resurrect deliberately removed records or misattribute old metadata to a newer
sandbox of the same name.

## Pending import: repair the named input and retry

Run `acq-python doctor --json`. An unreadable config is a config failure; a
partially imported tree reports a pending `bash-import` check and retained
warnings. Identical warnings need not print on every subsequent mutation.

Repair only the named input: check the owning user, parent-directory access,
file permissions, symlink target, and (for sandbox text) UTF-8 encoding. Do not
make the whole tree world-readable. A missing optional input is not a read
failure. A malformed config list remains pending until the entire list is
valid; unrelated non-UTF-8 config bytes need not be rewritten.

Consumed migration inputs must be regular files, at most 16 MiB each. This
includes an existing Python sandbox record checked before importing Bash state.
That record must contain readable UTF-8 JSON with a supported schema; an invalid
record is refused without replacing it or marking that sandbox complete. Repair
the named record, not the generation checkpoint, then retry.
Symlinks to regular files are supported; FIFOs, devices, directories in place of
files, and dangling links
(including parent-directory links) are refused. Restore the intended regular
file or link target rather than feeding a FIFO or removing a checkpoint. The
nonblocking open prevents a FIFO from waiting for a writer while migration
holds its lock; it is not a timeout guarantee for a stalled filesystem.
The provenance root and backend directories must also be actual directories
(or links to directories). A file or dangling directory link is not evidence
that there were no sandboxes to import. Config readability is checked before
mutating-command backend selection and kit preflight, not only inside migration.

Only consumed inputs are checked: a valid native Python record needs no read of
obsolete Bash inputs for that sandbox. During Bash import, the `.config/agent`
file is a fallback and is not read when `.env` already supplies the agent. An
unreadable unused fallback does not make that import pending.

After repair, retry the original intended mutating command, then run doctor
again. Do not invoke a destructive command just to trigger migration. Read-only
commands do not perform migration. Completed sandboxes, backends, and config
parts are not reimported, even if their Python records were subsequently removed.
A config that is readable but cannot be rewritten can still be imported; its
schema-marker warning is separate from import completion.

While sandbox authority is pending, mutations targeting that sandbox are refused
with `migration_failed` before their operation handler. Global credential
mutations must also refuse when a possible target's authority is incomplete.
Completed sandboxes and host-only config changes can still be used. After repair,
the imported read-only mount requirement still applies: completing migration
does not establish that the actual mount is present or trustworthy.
USAi rotation performs its admission check after its own migration and before
storing or re-feeding the credential; retrying rotation after input repair can
complete that migration without a separate state-changing command.

Older Python previews do not understand the new per-sandbox completion marks
and will refuse a partially completed checkpoint containing them. Continue with
the repaired newer version rather than deleting those marks to downgrade. Once
the import completes, the marker again contains only the completed generation.

## Generation 2 already recorded: compare before restoring anything

Earlier Python previews could declare generation 2 while a Bash input was
unreadable. Fixing access does not replay that completed import, and a passing
doctor check cannot establish that no earlier omission occurred. There is no
automatic way to distinguish an omission from an intentional deletion.

Compare locally, selecting each candidate explicitly:

1. Compare Bash `kit_sources` with `acq-python kit-source ls --json`. The immutable
   built-in control-plane trust anchor remains available, but the discovery listing
   respects an explicit opt-out. An omitted default source is not by itself a
   migration omission; see [source removal and discovery recovery](acq.md#trusted-kit-sources).
   Only additional sources pinned to full immutable commit SHAs qualify. Preserve
   newer Python refs, directories and deliberate discovery opt-outs.
2. Compare Bash `provider_credential_bindings` with
   `acq-python provider-credential ls --json`. Compare provider IDs, environment
   variable **names**, and destination hosts, never credential values. Preserve
   newer bindings and deliberate removals.
3. Compare each selected Bash backend/name's `.env` and consumed `.config` keys
   against the corresponding Python sandbox and kit-provenance JSON records.
   Python filenames use different keys: do not rename Bash files to `.json`.
   Verify the actual sandbox identity, workspace, agent, read-only mount
   requirement, SSH socket, bundle ref, and provider selection. Old provenance
   alone is not proof that the backend still has the same sandbox or mount.

Record a private decision for each candidate: leave absent, keep the newer Python
record, or recover a verified omission. If its history is unclear, stop rather
than guessing.

## Recover only the selected omission

For an explicitly approved missing external kit source, use the existing
`acq-python kit-source add REPOSITORY --ref FULL_SHA --dir DIRECTORY` command with
the verified original values. It can update an existing entry: compare first and
do not overwrite a newer entry merely because Bash still lists an older one.

For a selected provider binding, the existing command is
`acq-python provider-credential set PROVIDER KEY_ENV --host HOSTS`. This is **not**
a metadata-only repair: it requires a credential value on stdin and changes the
credential store/backend as well as the binding. Use your approved secret-input
workflow, never a literal secret in shell history or documentation. If only
metadata restoration is desired, obtain a maintainer-reviewed per-record repair
instead of pretending this command has a binding-only option.

There is no public selected-sandbox import command. For a missing sandbox record,
restore only individually verified Python sandbox/provenance records from a
matching backup, or ask a maintainer for a reviewed, version-specific per-record
repair. Such a repair must verify identity and host authority, retain existing
records, include applicable provenance/provider selection, and leave the global
generation marker unchanged. Do not call the whole-tree importer or use sandbox
creation/recreation as a lossless metadata recovery procedure. The internal
reader/importer in `legacy_bash.py` and `migration.py` are implementation details,
not a supported repair CLI.

After each recovery, compare the selected records and registries with the
approved values, verify unrelated records and the generation marker stayed
unchanged, and rerun doctor. Retain the private backup until verified. If a repair
was wrong, stop concurrent commands and restore only the files that repair
changed from the backup; do not roll back unrelated newer state. Credential or
backend changes need their own separately reviewed rollback.
