---
title: "Private SDK payload preparation"
description: "Offline build contract, platform pins and supply-chain evidence for bundled delivery"
status: draft
tier: 2
last_updated: "2026-12-20"
related_files: ["adr/0082-bundle-private-sdk-preparation-payload.md", "sdk-preparation-packaging-proposal.md", "explorations/sdk-native-identity.md"]
---

# Private SDK payload preparation

This tool prepares bytes, not runtime selection or release authorization. Use
the installed application's authenticated manifest digest when runtime wiring is
implemented; never trust a freshly computed digest of an arbitrary payload.

## Build contract

`scripts/sdk-requirements-PLATFORM.txt` pins the complete two-package dependency
closure with wheel hashes. `scripts/sdk-payload-pins.json` also fixes filenames,
so a different compatible wheel is not silently accepted. The manifest builder
verifies both hashes before creating its new output directory; it extracts only
the loader's allowed package/metadata roots, with bounded files, no symlinks or
special files and no duplicate files or traversing paths. It imports no native SDK.

Download the wheel pair in the approved build environment using the target's
hash-locked requirements and binary-only pip download. Then build offline:

```sh
PYTHONPATH=py-acq/src python3 scripts/build_sdk_payload.py \
  --wheelhouse /absolute/reviewed-wheelhouse --platform linux-aarch64 \
  --output /absolute/new-private-sdk-directory
```

The printed SHA-256 is the `sdk-manifest.json` digest to bind to authenticated
release metadata later. The builder invokes the existing loader's file verifier
without initializing a context or importing a wheel. A failed build leaves no
approved result; any partial output must be discarded before another attempt.
The build workflow stages the SDK under `py-acq/sdk` and binds its manifest
digest and platform in the archived `_build_info.py`. Archive packing verifies
that binding again. Version-bound installers authenticate the whole archive;
their existing copying preserves the SDK and identity, so no installer-template
change is needed. Windows builds do not carry the private SDK.
SDK-enabled workflow builds require the payload; historical standalone assembly
without it remains a fixture build and installed SDK selection refuses there.
Signed release calls are explicitly blocked until redistribution review and SDK
native signing are complete. Unsigned build artifacts are not release approval.

Installed runtime selection verifies the pinned payload before a bounded worker
captures SDK native identity. Preparation compares that identity again; the
parent re-inspects it before clearing quarantine. CLI inspection supplies mount
and profile observations, not native identity. Unbuilt checkouts refuse without
ambient imports or a CLI fallback. Hardware qualification, supply-chain clearance
and foreground transport qualification remain outstanding.

## Operator rule: exclude concurrent lifecycle changes

While acq performs fresh preparation, do not use another shell, direct `msb`
command or SDK client to stop, restart, replace or change that sandbox. Acq locks
do not lock out those clients. MSB 0.8.4 can auto-start a stopped sandbox or
reconnect to a newer boot between checks and execution. Resource checks and
quarantine detect some changes, not all; unchanged boot and atomic validation
are not guaranteed. This documented hazard is accepted for supported use in
[ADR-0082](adr/0082-bundle-private-sdk-preparation-payload.md), without a
preview-only restriction. If interference is suspected, stop using the result,
inspect the target and repeat qualification under exclusive operation; do not
clear quarantine to manufacture a pass.

## Platform evidence

PyPI 0.8.4 file metadata and downloaded wheel SHA-256 hashes were compared on
2026-12-20. The package declares only `microsandbox-core==0.8.4`; core declares no
dependencies. The selected SDK wheels use CPython 3.10 `abi3`, but actual execution
under the shipped interpreter still requires native qualification.

| Target | SDK wheel compressed size | Required floor |
| --- | ---: | --- |
| macOS arm64 | 52,169,127 bytes | macOS 14 |
| Linux aarch64 | 55,802,310 bytes | glibc 2.28 |
| Linux x86_64 | 54,750,339 bytes | glibc 2.28 |

Core is a platform-independent 43,630-byte wheel. Windows, musl and Intel macOS
are not selected. Exact filenames and hashes are in the pins and requirements.

## Redistribution and security evidence

- PyPI `microsandbox` metadata declares Apache-2.0. The exact upstream
  [0.8.4 LICENSE](https://github.com/superradcompany/microsandbox/blob/v0.8.4/LICENSE)
  is Apache-2.0. Preserve its text and attribution in release notices; acq's CC0
  dedication does not replace third-party licenses.
- `microsandbox-core` wheel metadata has **no license declaration**, and neither
  selected wheel includes a standalone license file. Upstream license text is
  evidence, not a claim that every redistributed native component is cleared.
- Each SDK wheel includes
  `microsandbox-0.8.4.dist-info/sboms/microsandbox-py.cyclonedx.json` with 761
  components. Keep it in the payload. It lists permissive, dual-license and
  MPL-2.0 expressions, including alternatives involving GPL/LGPL. Component-level
  obligations and selected alternatives require review before redistribution.
- The wheels bundle the native extension, `msb` and `libkrunfw`; Linux firmware
  is `libkrunfw.so.5.6.1`. Inspect dynamic-library dependencies on each target.
  A package-level scan cannot clear these native artifacts.
- OSV package queries for both 0.8.4 packages were **BLOCKED by network errors**
  during this investigation. No vulnerability clearance is claimed. Run SCA on
  the supplier SBOM and artifact provenance before production distribution.

The payload builder and offline tests are implementable independently of these
remaining review gates. Distribution activation, native identity wiring and
hardware acceptance are deliberately separate deliverables.
