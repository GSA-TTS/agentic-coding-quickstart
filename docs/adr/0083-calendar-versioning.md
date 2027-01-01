---
title: "ADR-0083: Name stable releases by date after 5.0.0"
description: "Use YYYY.M.PATCH for stable releases once 5.0.0 has shipped"
status: proposed
tier: 2
date: 2027-01-01
last_updated: "2027-01-01"
decision_makers: []
category: development-process
nist_controls: ["CM-2", "CM-3", "SA-10"]
impact_level: low
ato_relevance: yes-process
risk_treatment: accept
related_files: ["0002-version-management-and-release-automation.md", "0053-opt-in-python-prerelease-channel.md", "0081-github-release-pipeline.md", "../howto/calendar-versioning.md", "../../scripts/calendar_version.py"]
---

# ADR-0083: Name stable releases by date after 5.0.0

This is a proposal. If accepted, it replaces only the version format in
[ADR-0002](0002-version-management-and-release-automation.md). Conventional
Commits, the changelog and release-please stay.

## Context and Problem Statement

`acq` depends on fast-moving backends, models and kits, so the age of an install
matters. `4.3.0` doesn't show its age; `2027.3.0` does. Login.gov's identity-idp
already names its releases by date.

ADR-0002 considered calendar versions and chose semantic versions, because a major
number warns people about breaking changes. That is still a real benefit, and this
proposal gives it up.

## Decision

- Stable releases after 5.0.0 are named `YYYY.M.PATCH`, for example `2027.3.0`.
  The month is the UTC month of the release and has no leading zero. `PATCH`
  starts at 0 each month and goes up by one for each release.
- Previews add `-rc.N` to the stable version they lead to: `2027.3.0-rc.1`. If the
  month changes first, the next preview takes the new month and starts at `rc.1`.
- Breaking changes are still marked in the commit with `!` or `BREAKING CHANGE:`.
  The changelog and release notes must list them under a "Breaking changes" heading.
- 4.x and 5.0.0, including its previews, keep their names and checks.

These names are still valid semantic version syntax, so they sort after `5.0.0` and
the existing comparison code accepts them.

## Considered Options

- **Keep semantic versions.** The major number keeps its warning, and nothing
  changes. The version still doesn't show its age.
- **Switch before 5.0.0.** `2027.1.0` would sort above `5.0.0`, so 5.0.0 would look
  like a downgrade, and its release checks would have to change mid-preview.
- **Two-digit months, such as `2027.03.0`.** Leading zeros aren't valid in semantic
  versions, so npm and other tools would refuse them.

## Consequences

- People can see how old an install is from its version.
- The version number no longer warns about breaking changes. People have to read the
  release notes, and a tool that pins by major version sees a new major each January.
- The switch is one-way: a later `6.0.0` would sort below `2027.3.0`.
- release-please has no calendar strategy, so someone has to set the version for the
  first release of each month. The [how-to](../howto/calendar-versioning.md)
  explains how.
- Nothing changes when this record merges. The switch is a separate change, made
  after 5.0.0 ships.

## Open question

Is the first stable release after 5.0.0 the right time to switch?
