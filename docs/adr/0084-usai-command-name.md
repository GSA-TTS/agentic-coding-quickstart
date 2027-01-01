---
title: "ADR-0084: Name the command `usai`"
description: "Teach USAi Code (`usai`) as the command's name and keep `acq` as an alias"
status: proposed
tier: 2
date: 2027-01-01
last_updated: "2027-01-01"
decision_makers: ["pending maintainer review"]
category: architecture
nist_controls: ["CM-3"]
impact_level: low
ato_relevance: no
related_files: ["../../README.md", "../howto/acq.md", "0065-acq-coexistence-mechanism.md"]
---

# ADR-0084: Name the command `usai`

## Context and Problem Statement

`acq` stands for "agentic coding quickstart". People can't guess that, can't
guess what the command does from it, and at GSA it reads as "acquisition". The
README tells readers they do not need to be a developer, and this is the first
word they type.

## Decision Drivers

- It should say what people get: help using code and building things with agents.
- It should be recognizable to federal staff, who know USAi.
- It should be easy to say, spell and type.

## Considered Options

1. **USAi Code** (`usai`).
2. **Safebox** (`safebox`).
3. Keep `acq`.

## Decision Outcome

Option 1. The tool helps people use code and build things with agents, and USAi is what
powers it. The name says both, and the command is four letters.

- `usai` is a second link to the same `acq` file. The program sees which name was
  typed and uses it in its own help. Nothing else about it changes.
- `acq` keeps working. Nobody has to reinstall or edit a script.
- Files, `ACQ_*` variables, `~/.config/acq`, stored secrets, kit names and the
  Python package keep their names. Renaming those would put existing sandboxes and
  credentials at risk and teach users nothing.

## Consequences

- Good: the name says whose AI it is and what it is for, and matches the USAi key that
  setup asks for.
- Bad: two names exist. Most messages still begin with `acq:`, and most of the
  documentation still says `acq`; both can move over time.
- Bad: USAi is already the name of the gateway, the `usai` secret service and the
  `usai-rotate-api-key` subcommand, so `usai secret set usai` is correct but reads
  twice. Whoever owns the USAi name needs to agree to this use.
- Homebrew installs get `usai` only when the tap's formula links it too.
- An installer that finds an unrelated `usai` leaves it alone and says to use `acq`.
