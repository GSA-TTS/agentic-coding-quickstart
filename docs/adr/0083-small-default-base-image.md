---
title: "Small default base image, devenv image by choice"
status: proposed
date: 2027-01-01
decision_makers: []
category: architecture
nist_controls: ["CM-2", "CM-6", "CM-7", "SR-3"]
impact_level: low
ato_relevance: no
risk_treatment: accept
supersedes: []
---

# ADR-0083: Small default base image, devenv image by choice

## Context and Problem Statement

ADR-0030 made one agent-less image, with Nix, devenv and direnv, the base for every
agent. That image is a 1.16 GB download and takes 3.9 GB of disk. A first-time user
waits for all of it, and most projects use none of Nix, devenv, Docker, Go or Java.

The built-in kits need much less: git, curl, Node, CA tools, sudo, and socat with an
SSH client for commit signing.

## Decision

- The default for every agent acq provisions is `slim-shell`, a small Debian image
  from the patterns repository. It is pinned by digest, as before.
- The devenv image stays pinned and supported. `--image devenv` or
  `ACQ_IMAGE=devenv` selects it, and acq treats it as its own image, not as a custom
  one: the pinned OpenCode kit still applies and is still required.
- `acq doctor NAME` reports missing Nix, devenv and direnv as information when all of
  them are missing. Having only some of them is still a warning.
- When acq finds devenv or direnv files in a workspace, its notice names
  `--image devenv`.

This changes the default in ADR-0030 and ADR-0070. The rest of both still holds: the
image is agent-less, agents come from kits, and both backends use the same image.

## Consequences

- The first download is about a tenth of the size.
- **Breaking for some projects.** A new sandbox no longer has Nix, devenv, direnv, a
  Docker engine, Go, Java, uv or compilers unless the user asks for the devenv
  image. Existing sandboxes keep the image they were created with.
- acq now pins two images, and both need the quarterly review.
- Live qualification has to run against the new default before release.

## Alternatives considered

- **Shrink the devenv image.** Nix and devenv alone are about 470 MB of the download,
  so it cannot get close to this size while it includes them.
- **Pick the image from the files in the workspace.** It would be convenient, but the
  contents of a repository would then decide what acq downloads and runs. A notice
  leaves that choice with the user.
