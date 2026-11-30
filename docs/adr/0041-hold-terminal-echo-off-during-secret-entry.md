---
title: "Hold terminal echo off throughout secret entry"
description: "Fail closed on terminal setup failure and restore settings across input exit paths"
status: proposed
tier: 2
date: 2026-11-17
last_updated: 2026-11-30
decision_makers: ["Bret Mogilefsky"]
category: security
nist_controls: ["IA-5", "SC-28", "SI-17"]
impact_level: moderate
ato_relevance: no
risk_treatment: mitigate
related_files: ["acq.backends/secret-store.sh", "docs/KNOWN_FAILURE_MODES.md"]
---

# ADR-0041: Hold terminal echo off throughout secret entry

## Context and Problem Statement

Per-character silent reads restore echo between reads, allowing a fast paste to
echo at the terminal. The old helper also fell back to visible input on failure.
Pipe-only tests cannot observe this terminal behavior.

The first whole-entry reader left Bash 3.2 reads unbounded because that version
reports both timeout and EOF as status 1. Unsynchronized Ctrl-C reproduced a
second defect: terminal restoration sometimes waited for another input byte.
Waiting for a sleeping reader in tests excluded that schedule rather than fixing
production cancellation.

## Decision Drivers

- Secret input must not become visible when secure input setup fails.
- The ready prompt must follow successful echo suppression.
- Preserve the user's terminal settings on completion and interruption.

## Considered Options

1. Keep per-character silent reads: rejected because echo toggles between reads.
2. Use a single silent line read: safe but loses masked feedback and editing.
3. Hold echo off around masked input in a cleanup-owning subshell: chosen.

## Decision Outcome

Save terminal state, install subshell-local cleanup and signal traps, then disable
echo and canonical editing before displaying the prompt. Read characters without
toggling echo; preserve signal handling, backspace editing and masked feedback.
Abort on EOF, Ctrl-D or setup failure; never fall back to visible input. Restore
the exact saved settings before returning to the caller. Piped secret input
continues through the existing non-interactive path.

Bound TTY reads to one second on all supported Bash versions. On Bash 3.2, retry
status 1 only while the saved terminal descriptor still responds to `stty`;
Ctrl-D on the live noncanonical terminal remains an explicit cancellation byte.
Do not apply timeout/EOF ambiguity handling to pipes. The bound lets pending
signal cleanup run even when cancellation precedes the blocking read, without
requiring another keypress. Terminal loss fails closed.

The private helper must run through its caller's command substitution, which
owns cleanup traps. Do not add another subshell around its body: unsynchronized
group-signal stress exposed Bash 3.2 trap corruption and restoration failures
with the extra layer even after reads were bounded. All repository call sites
already use command substitution; the caller's traps remain isolated.

## Consequences

The helper needs the host's existing `stty` utility. Failure is explicit rather
than accepting a credential insecurely. Pseudo-terminal regressions use synthetic
text and exercise paste, typing, editing, signals and setup failure. SIGKILL and
terminal destruction cannot be trapped; a terminal left altered may require
`stty sane`. No new runtime dependency or credential storage mechanism is added.

The regression retains the sleeping-reader schedule and also sends real Ctrl-C
immediately after masked input, without waiting for a favorable process state.
This is probabilistic scheduling stress, not proof of a precise Bash-internal
instruction window. Actual Bash 3.2 must also reject a narrowly unbounded-read
mutant specifically for failure to restore the exact saved terminal state within
two seconds; transcript failures do not count as that mutation evidence. Exact
output and handler-witness controls remain required. Linux PTY execution does
not qualify native macOS terminal behavior, nor sandbox backend integration.
