---
title: "Calendar versioning"
description: "Work out the next YYYY.M.PATCH version and switch to it after 5.0.0"
status: draft
tier: 3
last_updated: "2027-01-01"
related_files: ["../adr/0083-calendar-versioning.md", "../../scripts/calendar_version.py", "../../release-please-config.json", "../../.github/workflows/release.yml", "../../scripts/release_candidate.py"]
---

# Calendar versioning

[ADR-0083](../adr/0083-calendar-versioning.md) proposes `YYYY.M.PATCH` for stable
releases after 5.0.0. **It isn't in use yet.** Until the switch, releases keep their
current names.

## Find the next version

Give the script the latest stable version. It uses today's date in UTC:

```bash
python3 scripts/calendar_version.py 2027.3.1
```

| Latest | Release date | Next |
| --- | --- | --- |
| `5.0.0` | March 9, 2027 | `2027.3.0` |
| `2027.3.0` | March 31, 2027 | `2027.3.1` |
| `2027.3.1` | April 1, 2027 | `2027.4.0` |

For a preview, add `-rc.1` to the result.

## Set the version

**Python pipeline:** enter the version when you start the release, as you do now.

**release-please:** it has no calendar strategy. Two features it already has cover it:

- During a month, the `always-bump-patch` strategy raises only the last number, even
  for a breaking change.
- For the first release of a month, add a `Release-As` line to the body of a commit
  that lands on `main`:

  ```text
  Release-As: 2027.4.0
  ```

If the month changes while a release PR is open, set the new version the same way
before you merge it.

## Flag a breaking change

The version no longer shows it, so the release notes must:

- **release-please** adds a "BREAKING CHANGES" heading for commits marked with `!` or
  `BREAKING CHANGE:`.
- **GitHub-generated notes**, which the Python pipeline uses, add a "Breaking Changes"
  heading only for PRs labeled `breaking-change`. That label doesn't exist in this
  repository yet, so create it as part of the switch, then add it to those PRs before
  each release.

## Make the switch

Do this in one PR, after 5.0.0 has shipped:

1. Add `"versioning": "always-bump-patch"` to the package in
   `release-please-config.json`. Without it, a breaking change in 2027 would produce
   `2028.0.0`.
2. In `.github/workflows/release.yml`, update the 4.x version check and the two `v4.`
   tag checks.
3. In `scripts/release_candidate.py`, update the check that accepts only
   `5.0.0-rc.N`.
4. Create the `breaking-change` label.
5. Update the tests for those checks, and the version tables in `CONTRIBUTING.md` and
   `AGENTS.md`.
6. Put the first `Release-As` line in that PR's description, so the squashed commit
   keeps it.
