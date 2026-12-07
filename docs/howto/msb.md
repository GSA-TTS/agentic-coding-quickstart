---
title: "msb How-To Guide"
description: "Detailed how-to for the msb (microsandbox) backend behind acq"
status: canonical
tier: 2
last_updated: "2026-10-03"
audience: "developers"
keywords: ["msb", "microsandbox", "backend", "acq", "howto", "sandbox"]
related_files: ["docs/BACKEND_GUIDE.md", "docs/CONCEPTS.md", "docs/howto/acq.md", "docs/howto/sbx.md", "docs/adr/0011-msb-backend-and-neutral-kits.md", "docs/adr/0024-neutral-user-facing-docs-vs-backend-specific.md"]
load_priority: "on-demand"
review_cycle: "quarterly"
---

# msb How-To Guide

> The [README](../../README.md) is the quickstart. This is the detailed msb
> how-to.
>
> **Note:** `msb` (microsandbox) is `acq`'s **default** backend, so most readers
> reach it simply by running `acq run opencode .` (see the
> [acq How-To](acq.md)). This guide collects the msb-specific mechanics the
> neutral docs deliberately do not abstract. For the sbx alternative, see the
> [sbx How-To](sbx.md); to choose between backends, see the
> [Backend Guide](../BACKEND_GUIDE.md). This is the symmetric msb peer to the sbx
> guide per the neutral-first documentation convention
> ([ADR-0024](../adr/0024-neutral-user-facing-docs-vs-backend-specific.md)).

This guide walks you through the [microsandbox](https://github.com/superradcompany/microsandbox)
(`msb`) backend, driven through `acq`, to run AI coding agents with USAi.

## What is microsandbox?

[microsandbox](https://github.com/superradcompany/microsandbox) is an
open-source (Apache-2.0) microVM runtime (libkrun). Each sandbox is a real
microVM with its own kernel, filesystem, and per-sandbox network policy. It runs
standard OCI images, needs no Docker account/seat, and supports snapshot/restore
and detached long-running sandboxes.

## Why msb?

| Property | msb (microsandbox) |
|----------|--------------------|
| Runtime | microVM (libkrun) |
| Account required | None — FOSS binary |
| Base images | Any OCI registry (Docker Hub, GHCR, …) |
| Secret handling | Host-env binding `--secret ENV@HOST` (values never enter the guest) |
| Host CA trust | Native `--trust-host-cas` (Zscaler shortcut) |

`msb` is `acq`'s default. Prefer it unless you specifically need Docker
Sandboxes — see the [Backend Guide](../BACKEND_GUIDE.md) for the full
strengths/tradeoffs comparison.

## Prerequisites

| Requirement | Version | Notes |
|-------------|---------|-------|
| `msb` CLI | Final 0.6.9–0.7.7, except 0.7.0–0.7.2; exact 0.8.4 | The default pin is exact 0.8.4, not all 0.8.x. Untested versions fail before catalog access. Native 0.8.4 behavior remains **unverified**; see [ADR-0077](../adr/0077-exact-msb-admission-before-catalog-access.md). |
| Host virtualization | — | Linux: KVM (`/dev/kvm`); macOS: HVF (Apple Silicon); Windows: WHP |

Run `msb doctor` to check host readiness (`msb doctor --fix` attempts setup).
`acq` runs this check automatically before create; set `ACQ_SKIP_MSB_DOCTOR=1`
to skip it.

## Step 1: Install msb

Install through a channel that can express a **version**:

```bash
brew install GSA-TTS/tap/microsandbox-acq    # version-pinned formula
./scripts/verify-msb-pin --install           # verified pinned release bundle
```

The upstream release installer (the README one-liner) does this for you and
also repairs a blocked, too-old, unparseable, or PATH-shadowed `msb`. After
installing `acq`, the in-repo acq v1 `install.sh` and `install.ps1` also check
`msb` against the version policy and, when `msb` is missing in an interactive
terminal without `--yes`/`-Yes`, offer to install the pinned `msb` (defaulting
to No; see [acq v1 installers](acq.md#acq-v1-installers)).

> Upstream installers support exact version selection since 0.7.15; a
> versioned script URL alone still does not select the installed version.
> acq uses checksum-verified bundles instead of executing downloaded scripts.
> Before upgrading, stop all writers and take a consistent MSB-home backup:
> 0.7.11 changes the catalog and 0.7.12 adds protected-state downgrade refusals.
> A binary rollback is not a state rollback. For an untested migrated home,
> use `msb --version` as a non-catalog diagnostic, then restore a consistent
> pre-upgrade backup with its matching binary or use the migrating binary's
> upstream-supported recovery. Do not auto-downgrade. Native 0.8.4 remains unverified.

```bash
# Verify
msb --version
```

If you have both Homebrew and a prior manual/curl install, verify which binary is
active with `command -v msb`. Multiple `msb` copies on PATH can create or migrate
sandbox state with different versions depending on shell PATH order; keep only
one intended version active.

If a 0.7.0-0.7.2 `msb` has already touched your sandbox state, do **not** just
swap the binary — the catalog was migrated. Stop writers and take a consistent
backup before installing exact 0.8.4. Do not use floating latest as exact
recovery.

**Upgrading existing sandboxes to 0.8.4 on macOS.** After 0.8.4 opens a home
created by 0.7.x, `msb start` on an existing sandbox is refused until you run
`msb self repair --sandbox NAME` in an interactive terminal (it asks you to
confirm twice, including that every VM in every msb home is stopped, and needs
free disk space, about 4 GiB was estimated for one small sandbox), then start the
sandbox again. New sandboxes do not need this. To undo the upgrade instead,
restore the backup you took and use the 0.7.x binary that wrote it. Observed on
one macOS arm64 host; Linux and Windows layouts are unverified. See §43 of
[`KNOWN_FAILURE_MODES.md`](../KNOWN_FAILURE_MODES.md) for every symptom and
recovery, including the wedge a mis-ordered `msb self downgrade` leaves behind.

<a id="msb-host-setup"></a>

### Host setup

If `msb doctor` reports the host is not ready, follow its guidance. Common
items: enabling KVM on Linux (`/dev/kvm` present and accessible), Apple
Virtualization on macOS, or Windows Hypervisor Platform on Windows 11. The `acq`
Windows preview installer does not elevate, enable WHP, or reboot; it stops when
WHP is not usable so the user or enterprise administrator can handle that setup
out of band (enable it from an **elevated** PowerShell with
`Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All`,
then restart — see the [README box](../../README.md#step-1-open-a-terminal)).
`acq` surfaces the doctor output before it provisions a sandbox.

## Step 2: Select the backend

`msb` is the default, so no selection is needed for a fresh setup. To be
explicit or to switch back from sbx:

```bash
# Persist msb as the default backend
./acq backend set msb

# Or per-invocation
./acq --backend msb run opencode /proj

# Or via environment
export ACQ_BACKEND=msb
```

## Step 3: Store your secrets

On msb, secrets are **bound from host environment variables at create time**
(`--secret ENV@HOST`); the real values never enter the guest. Drive this through
`acq secret`:

```bash
# USAi API key (bound as USAI_API_KEY@api.gsa.usai.gov)
acq secret set usai

# GitHub token (bound per-sandbox, scoped to the GitHub hosts)
acq secret set github

# Any custom endpoint (generic host/env binding)
acq secret set gitlab --host workshop.cloud.gov --env GITLAB_TOKEN
```

`acq secret set <svc>` reads the value from your host environment (or prompts)
and records the `ENV@HOST` binding msb applies at create. See
[Credential Injection Methods](../../AGENTS.md#credential-injection-methods) and
the [Backend Guide](../BACKEND_GUIDE.md) for the full per-backend secret model.

> [!NOTE]
> msb binds new credentials **at create time or while stopped**. `acq run` /
> `acq create` gate on the USAi key on a fresh create and offer to
> scope a GitHub token **before** provisioning, so a token you supply binds to the
> new sandbox. Rotating an existing binding with `acq secret set` /
> `acq github-scope` applies live via `msb modify`. msb cannot add a new
> credential to a running sandbox: run `acq stop NAME`, then set it (it binds to
> the stopped sandbox) and `acq start NAME`. With `ACQ_IMPL=python`, `acq start`
> also binds a credential that was stored while the sandbox was stopped.
>
> Because msb swaps the real value in on the wire, inspecting the guest
> environment is not automatically a leak — but never deliberately dump secret
> values (`echo $SECRET`, piping `env` to a log). See `AGENTS.md`.

## Step 4: Create your first sandbox

```bash
# Navigate to your project
cd /path/to/your/project

# Create and run a sandbox with OpenCode (msb is the default backend)
acq run opencode .
```

The sandbox boots and you land in the agent environment.

### Other supported agents

```bash
acq run claude .        # Claude Code
acq run codex .         # OpenAI Codex
acq run copilot .       # GitHub Copilot
acq run cursor .        # Cursor
acq run docker-agent .  # Docker agent
acq run droid .         # Droid
acq run gemini .        # Google Gemini
acq run kiro .          # Kiro
acq run shell .         # Just a shell (no agent)
```

The supported agent tokens are defined in `acq.backends/agents.sh`;
`prime-agent` is intentionally omitted from that catalog.

### Create with a custom name

```bash
acq create --name my-feature opencode .
acq run my-feature          # re-attach by name
```

### Multiple workspaces

Mounting extra directories works identically on both backends via `acq`; see the
canonical [Multiple Workspaces](../CONCEPTS.md#multiple-workspaces) concept. The
only msb-specific caveats: each host workspace path must already exist (msb does
not create the mount path), and symlinked host paths (notably macOS `$TMPDIR`)
are canonicalized to their real path before mounting.

## Step 5: Managing sandboxes

```bash
acq ls                      # list sandboxes
acq stop my-sandbox         # stop (preserves state)
acq run my-sandbox          # resume / re-attach by name
acq rm my-sandbox           # remove permanently
acq run my-sandbox          # interactive attach (relaunches the recorded agent)
acq shell my-sandbox        # interactive human shell (acq exec runs a command, not a TTY)
acq exec my-sandbox -- <cmd>   # run a one-off command in the sandbox
```

Unlike sbx, msb **can** stop and resume detached long-running sandboxes and
supports snapshot/restore natively (`msb snapshot …`); `acq` does not yet
surface a neutral `acq snapshot` verb (see the Backend Guide's
known-limitations note).

## Common commands reference

| Task | acq command | Raw msb equivalent |
|------|-------------|--------------------|
| List sandboxes | `acq ls` | `msb list` |
| Create sandbox | `acq run <agent> .` | `msb run …` |
| Stop sandbox | `acq stop <name>` | `msb stop <name>` |
| Resume sandbox | `acq run <name>` | `msb run <name>` |
| Remove sandbox | `acq rm <name>` | `msb remove <name>` |
| Run a command | `acq exec <name> -- <cmd>` | `msb exec <name> -- <cmd>` |
| Interactive shell | `acq shell <name>` | `msb exec -it <name> -- bash` |

The following are genuinely msb-specific mechanics the wrapper does not
abstract — use the raw `msb` command:

| Task | Command |
|------|---------|
| Check host readiness | `msb doctor` (`msb doctor --fix`) |
| Check version | `msb --version` |
| Self-update | `msb self update` |
| Import a local image | `msb image load -i <tar> -t <ref>` |
| Snapshots | `msb snapshot …` |

## msb-specific configuration

msb exposes a large set of `ACQ_MSB_*` (and neutral `ACQ_*`) tunables — base
image and pull policy, network egress tier, memory/CPU, DNS, host ssh-agent
forwarding, post-hoc port publishing, and opt-in OCI-engine support. Rather than
duplicate them here, the authoritative reference is the
[Backend Guide → msb Backend](../BACKEND_GUIDE.md#msb-backend-microsandbox-default),
including:

- [Network egress tiers (`ACQ_NETWORK_TIER`)](../BACKEND_GUIDE.md#network-egress-tiers-acq_network_tier)
- [Custom base image (`--image` / `ACQ_IMAGE`)](../BACKEND_GUIDE.md#custom-base-image---image--acq_image)
- [Running OCI images inside the sandbox (podman)](../BACKEND_GUIDE.md#running-oci-images-inside-the-sandbox-podman)
- [Host ssh-agent forwarding (git signing)](../BACKEND_GUIDE.md#host-ssh-agent-forwarding-git-signing)

## Troubleshooting

For symptom-driven fixes (DNS, egress, image pulls, port publishing, git
signing, kit services after a resume, host virtualization), see
[`KNOWN_FAILURE_MODES.md`](../KNOWN_FAILURE_MODES.md) — the msb-tagged entries
cover the backend-specific failures.

A few quick msb pointers:

```bash
# Host not ready / boot fails
msb doctor            # then msb doctor --fix

# Guest can't resolve allow-listed hosts (the guest follows the host's
# resolvers by default; force one only if those cannot be used):
export ACQ_MSB_DNS_NAMESERVER=<reachable-resolver>

# Tunnel-only names (ZPA) fail in a sandbox created while the tunnel was down:
# acq relaxes msb's DNS rebind protection only when it sees 100.64/10 resolvers
# at create time. Recreate with it forced off:
ACQ_MSB_DNS_REBIND_PROTECTION=0 acq run opencode .

# A locally-built image won't pull (registry-less reference)
msb image load -i image.tar -t localhost/my-image:tag
ACQ_MSB_PULL=never acq run --image localhost/my-image:tag opencode .
```
