---
title: "Historical ADR identifier crosswalk"
description: "Resolve imported fork ADR identifiers to their numeric canonical records"
status: canonical
tier: 2
last_updated: "2026-11-30"
related_files: ["docs/adr/README.md"]
---

# Historical ADR identifier crosswalk

The imported fork identifiers overlapped the upstream numeric sequence. The
maintainer-approved numeric transition retains each slug tail and each record's
status, decision text and provenance. It changes identifiers, not approval:
accepted fork records remain historical accepted records, proposals remain
proposals, and historical fork permissions grant no current authorization.

The range below was checked against fresh upstream main `a9267a4f` and all open
pull-request ADR paths and body reservations on 2026-11-30. None reserved
0056–0073. Existing reservations below that range remain separate decisions.

## Link policy

Use the numeric record for all current references. This single crosswalk is the
historical alias surface; there are no duplicate ADR files or redirect stubs at
old paths. Old revision-pinned links still resolve in Git history. For an old
unversioned link, find its filename below and follow the canonical link. This
avoids two apparent records and ambiguous status/index ownership; it does not
claim to redirect GitHub URLs automatically. Original tracking URLs remain
provenance, not operative authorization.

| Historical filename | Canonical record | Preserved status |
|---|---|---|
| `0038m-portable-acq-v1-compatibility-contract.md` | [0056](0056-portable-acq-v1-compatibility-contract.md) | accepted |
| `0039m-rewrite-verification-and-test-retirement-strategy.md` | [0057](0057-rewrite-verification-and-test-retirement-strategy.md) | accepted |
| `0040m-backend-adapter-capability-contract.md` | [0058](0058-backend-adapter-capability-contract.md) | accepted |
| `0041m-configuration-and-state-migration-behavior.md` | [0059](0059-configuration-and-state-migration-behavior.md) | accepted |
| `0042m-installation-runtime-ownership-and-update-channels.md` | [0060](0060-installation-runtime-ownership-and-update-channels.md) | accepted |
| `0043m-language-neutral-test-vector-format-and-runners.md` | [0061](0061-language-neutral-test-vector-format-and-runners.md) | accepted |
| `0044m-live-cross-platform-qualification-matrix-and-transcript.md` | [0062](0062-live-cross-platform-qualification-matrix-and-transcript.md) | accepted |
| `0045m-home-agent-handoff-and-bounded-autonomy-contract.md` | [0063](0063-home-agent-handoff-and-bounded-autonomy-contract.md) | accepted |
| `0046m-cli-dispatch-and-command-modules.md` | [0064](0064-cli-dispatch-and-command-modules.md) | accepted |
| `0047m-acq-coexistence-mechanism.md` | [0065](0065-acq-coexistence-mechanism.md) | accepted |
| `0048m-windows-defaults-to-the-python-implementation.md` | [0066](0066-windows-defaults-to-the-python-implementation.md) | accepted |
| `0049m-ci-only-python-quality-tools.md` | [0067](0067-ci-only-python-quality-tools.md) | accepted |
| `0050m-release-signing-scaffolding.md` | [0068](0068-release-signing-scaffolding.md) | accepted |
| `0051m-sbx-base-kit-is-acq-owned.md` | [0069](0069-sbx-base-kit-is-acq-owned.md) | accepted |
| `0052m-msb-base-image-is-acq-owned.md` | [0070](0070-msb-base-image-is-acq-owned.md) | accepted |
| `0053m-quiescent-byte-key-transition.md` | [0071](0071-quiescent-byte-key-transition.md) | proposed |
| `0054m-python-vector-pytest-shards.md` | [0072](0072-python-vector-pytest-shards.md) | proposed |
| `0055m-parallel-python-quality-coverage.md` | [0073](0073-parallel-python-quality-coverage.md) | proposed |

The immutable qualification ledger and transcript hashes, dates and revisions
are unchanged. Renumbering is not fresh qualification evidence and never cures
expired or nonancestor evidence.
