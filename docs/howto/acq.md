---
title: "acq How-To Guide"
description: "Detailed how-to for acq, the pluggable-backend wrapper for agentic-coding-quickstart"
status: canonical
tier: 2
last_updated: "2026-12-07"
audience: "developers"
keywords: ["acq", "backend", "sbx", "msb", "howto", "sandbox"]
related_files:
  [
    "docs/BACKEND_GUIDE.md",
    "docs/CONCEPTS.md",
    "docs/howto/msb.md",
    "docs/howto/sbx.md",
    "docs/adr/0010-acq-pluggable-backends.md",
    "docs/adr/0011-msb-backend-and-neutral-kits.md",
  ]
load_priority: "on-demand"
review_cycle: "quarterly"
---

# acq How-To Guide

> The [README](../../README.md) is the quickstart — the fast path to a running
> sandbox. This guide is the deeper how-to for `acq`, the entry point. It
> provides a pluggable-backend architecture supporting two backends — **msb**
> (microsandbox, the default) and **sbx** (Docker Sandboxes) — sharing one
> neutral kit vocabulary. Install a backend and `acq` runs the same commands on
> either one.

---

## Choose a backend

`acq` runs the same commands on either backend; you only choose the backend
once (install one, and it auto-detects). Pick the one that fits your environment:

| Backend | Install                                     | Fits when                                                  |
| ------- | ------------------------------------------- | ---------------------------------------------------------- |
| **msb** | `brew install GSA-TTS/tap/microsandbox-acq` | You want a FOSS microVM runtime, no Docker seat, snapshots |
| **sbx** | `brew install docker/tap/sbx && sbx login`  | You have Docker and want the commercial product            |

See [docs/BACKEND_GUIDE.md](../BACKEND_GUIDE.md) for a full comparison. `acq`
auto-detects an installed backend (msb preferred when both are present); persist
a choice with `acq backend set <sbx|msb>` or `acq doctor`.

### Python MSB sessions require a running sandbox

When using the Python implementation, `acq exec NAME -- CMD...` and
`acq shell NAME` inspect MSB's sandbox and running lists before probing guest
trust or preparing a session. A stopped sandbox returns an operational failure
(exit 1; JSON code `failure`) naming `acq start NAME`. Start it explicitly, then
retry the session; these two verbs do not auto-start it or recommend recreation
just because it is stopped.

A missing sandbox remains `sandbox_not_found`. A failed or timed-out listing
reports an inspection failure (`failure` or `timeout`), not a missing or stopped
sandbox. Running sandboxes still pass the existing trust checks before any
session starts. This preflight cannot prevent a concurrent stop after inspection.
The implementation is in
[`commands/session.py`](../../py-acq/src/acq_py/commands/session.py); it does not
change SBX behavior or the attach/run lifecycle.

---

## Quick Start

> **msb is the default backend.** The steps below walk the **msb** path (what
> `acq` uses by default). If you specifically want the **sbx** backend, see
> [Prerequisites (sbx)](#step-1-alt-prerequisites-sbx) and
> [Running on the sbx backend](#running-on-the-sbx-backend). The common commands,
> secrets, and rotation subsections apply to either backend.

### Step 1: Prerequisites (msb)

Complete the standard setup in [README.md](../../README.md#5-minute-quickstart):

- Install the `msb` CLI: `brew install GSA-TTS/tap/microsandbox-acq`, or
  `./scripts/verify-msb-pin --install`. Not the upstream one-liner: it always
  installs the newest release, and `acq` refuses msb 0.7.0-0.7.2
  ([ADR-0032](../adr/0032-msb-version-policy-and-migration-recovery.md))
- Run `msb doctor` (add `--fix` to set up KVM/HVF/WHP virtualization)
- Set your network policy

Re-run `msb doctor` once more after setup — a clean `doctor` pass is the quickest
way to confirm the host is ready before your first `acq run` (and, if an
established setup later starts failing every outbound call at once, a wipe +
reinstall then `msb doctor` is the first thing to try; see
[Troubleshooting](../BACKEND_GUIDE.md#troubleshooting)).

You do **not** need to gather a USAi key or GitHub token in advance — `acq`
prompts you for the USAi key on first run and offers to scope a GitHub token
when your workspace has GitHub repos. Set them ahead of time only when
pre-seeding a machine or scripting setup (see [Secrets](#secrets) below).

<h4 id="step-1-alt-prerequisites-sbx">Step 1 (alternate): Prerequisites (sbx)</h4>

To use the **sbx** backend instead:

- Install the `sbx` CLI (>= 0.39.0)
- Run `sbx login`
- Set your network policy

See [Running on the sbx backend](#running-on-the-sbx-backend) for the full sbx
walkthrough.

### Step 2: Run a sandbox

```bash
./acq run opencode /path/to/your/project
```

`/path/to/your/project` is the folder the agent works in — an **existing
project** or a **new, empty folder** you just created. If it's a software
project, run `git init .` in it first so the agent can track its changes.

That's it. `acq run` creates the sandbox if it doesn't exist, heals any missing
kits, validates your USAi key, and attaches the agent.

> [!IMPORTANT]
> Pick a project directory, not your home directory. `acq create` and `acq run`
> refuse a workspace that contains, or lies inside, one of acq's own
> directories: the state dir (`~/.local/state/acq`), config dir
> (`~/.config/acq`), data dir and secret store (`~/.local/share/acq`), and kit
> caches (`~/.cache/acq`), or wherever `ACQ_STATE_DIR` and the `XDG_*` variables
> put them. A workspace is mounted into the sandbox, so the agent could otherwise
> read the secret store and change the trusted config acq mounts read-only. So
> `acq run opencode ~`, or `acq run opencode` with no path from your home
> directory, now fails with `workspace … contains acq's own directory`.
> Re-attaching to an existing sandbox skips this check, so if you created one on
> `~` with an older acq, recreate it on a project directory (`acq rm NAME`, then
> `acq run opencode /path/to/your/project`). See
> [Known Failure Modes](../KNOWN_FAILURE_MODES.md#81-workspace-refused-because-it-contains-acqs-own-directories).

> [!NOTE]
> The **first** run boots a microVM, applies kits, and prepares the agent — a
> minute or two, with a progress spinner and status lines so you can follow
> along. Later runs are much faster. Set `ACQ_NO_PROGRESS=1` to silence the
> animation (plain status lines still print); `ACQ_DEBUG=1` also disables it in
> favor of a timestamped trace.

### Step 3: Common commands

| Command | What it does |
|---------|-------------|
| `./acq run opencode /proj` | Create+attach (or re-attach) a sandbox |
| `./acq create opencode /proj` | Create detached (no attach) |
| `./acq ls` | List your sandboxes |
| `./acq stop NAME` | Stop a sandbox |
| `./acq rm NAME` | Remove a sandbox |
| `./acq shell NAME` | Open an interactive shell in a sandbox |
| `./acq exec NAME -- CMD` | Run a command inside a sandbox |
| `./acq cp SRC DST` | Copy files in/out (NAME:path syntax) |
| `./acq ports NAME` | Show the sandbox's published port mappings |
| `./acq ports NAME --publish HOST:GUEST` | Reach the running sandbox's GUEST port on host port HOST |
| `./acq run opencode /proj --publish HOST:GUEST` | Pin a kit's published port to a host port at create (msb only) |
| `./acq version` | Show acq version + active backend |
| `./acq doctor` | Backend health check + write default config |

### Secrets

Setting secrets up front is **optional** — `acq run` validates your USAi key and
prompts you to set or rotate it when it's missing or expired, and offers to
scope a GitHub token when your workspace has GitHub repos. Set them explicitly
when you want to pre-seed a machine, script setup, or run in CI:

```bash
# USAi key — global (available to all sandboxes)
./acq secret set -g usai

# USAi key — scoped to one sandbox only (safe for testing)
./acq secret set my-sandbox usai

# GitHub token — global
./acq secret set -g github

# Arbitrary custom endpoint — global
./acq secret set -g myservice --host api.example.com --env MY_API_KEY
```

`acq` injects secrets into the sandbox at runtime; the real values never enter
the guest.

> [!WARNING]
> A broad token — one from `gh auth token`, or a classic PAT — carries
> **account-wide** scopes (`repo`, `workflow`, `delete_repo`, …). Stored globally
> (`-g`), it is injected into **every** sandbox, so an agent working on one
> project can act as you on **all** your repositories. Prefer a per-sandbox
> fine-grained token scoped to just the mounted repos:
>
> ```bash
> ./acq github-scope <sandbox-name> /path/to/your/project
> ```
>
> This is also what `acq run` offers interactively. If you omit the path later,
> `acq github-scope <sandbox-name>` uses the workspace recorded when the sandbox
> was created. Fine-grained tokens can't contribute to public repos you're not a
> member of, call the Checks API, or span multiple owners in one token — fall back
> to a global token for those cases. See
> [ADR-0013](../adr/0013-per-sandbox-github-token-downscoping.md).

### Rotate your USAi key

USAi API keys expire every **7 days**, which is the most common cause of
authentication errors like:

```text
Unauthorized: {"detail":"Not authenticated"}
```

**Rotate on the host without restarting your sandbox.** You do not need to tear
down or re-attach a running sandbox to swap in a fresh key — run the rotation
command from the host and the new value is stored in `acq`'s secret store, ready
for the next request:

1. Open <https://gsa.usai.gov/console/key-management>.
2. Choose **Rotate** from the **Actions** menu for your key.
3. Copy the new key using the console **copy button** (selecting the displayed
   text by hand can truncate it).
4. With the key in your paste buffer, run:

   ```bash
   ./acq usai-rotate-api-key
   ```

   It prompts for the new key, then validates it in a temporary sandbox.
   Rotation runs through the active backend (msb or sbx), so it works regardless
   of which backend you use. Source checkouts also carry `scripts/rotate-apikey`,
   a thin compatibility shim that forwards to `acq usai-rotate-api-key`.

`acq` also validates your key on attach and offers to rotate it then, but the
subcommand above is the direct path — no session restart required.

If a rotated key is still rejected, it was likely truncated on copy — see
[Known Failure Modes §20](../KNOWN_FAILURE_MODES.md#20-authentication-failed-after-copying-a-new-key).

---

## Installing acq

Most users should use the one-line installer in the
[README quickstart](../../README.md#step-2-install-acq). That installer, the one
published with the upstream GSA-TTS releases, auto-selects the best method
already on your Mac or Linux host (Homebrew → npm → self-contained download),
puts `acq` on your `PATH`, and never needs administrator rights. This section
covers the manual, developer, and Windows preview paths.

### acq v1 installers

The `install.sh` and `install.ps1` checked into this repository are dual-channel
installers. With no channel option, or an explicit `bash` channel, they retain
the stable installer routes and options. Python preview installation requires
`--channel python --ref X.Y.Z-rc.N` on POSIX or
`-Channel python -Version X.Y.Z-rc.N` on Windows. The preview route downloads a per-platform release archive
(`acq-<platform>.tar.gz`, or `acq-windows-x64.zip` on Windows) and
`provenance.json`, verifies both against `SHA256SUMS`, installs them under your
home directory. During M1, the explicit preview installer publishes only
`acq-python` and does not edit `PATH`. The preview route does not
choose an acq package manager or clone, accept stable `--method`/`--sha`
options, or install Git Bash. Ordinary Windows `acq` remains Bash-default during
M1; Git Bash is needed for that route, while `acq-python` or `ACQ_IMPL=python`
selects the managed Python preview.

For an independent integrity pin, pass `--sha256 <digest>` to `install.sh` or
`-Sha256 <digest>` to `install.ps1`. This is the SHA-256 of **the SHA256SUMS file
itself**, exactly 64 hex characters (either case), not the archive's digest.
The installer verifies that pin before trusting any manifest entry; a mismatch
exits 1 without installing anything, and malformed pins are usage errors (exit
2). Obtain the digest from published release notes, or run
`sha256sum SHA256SUMS` on a trusted copy. A pin obtained through an independent
trusted channel gives cryptographic proof independent of the download host.
The pin also works with a local offline asset set:

```sh
sh install.sh --channel python --ref "$PUBLISHED_PREVIEW_PIN" --source /trusted/assets --sha256 "$TRUSTED_SUMS_SHA256" --yes
```

```powershell
.\install.ps1 -Channel python -Version $PublishedPreviewPin -Source C:\trusted\assets -Sha256 $TrustedSumsSha256 -Yes
```

For GitHub release URLs, if `gh` is on `PATH`, both installers run
`gh attestation verify <archive> --repo <owner/repo>` before extraction.
Success prints “verified attestation”. Missing `gh` or an absent attestation
prints an informational line and continues. Failed verification or another
verifier error stops installation. Local directory and `file://` installs skip
attestation. Set `ACQ_INSTALL_NO_ATTESTATION=1`, or pass `-NoAttestation` in
PowerShell, to skip it explicitly.

The M1 preview route does not probe or install sandbox backends, modify their
configuration, elevate, enable Windows features, or reboot. Existing backend
setup is preserved. Use the [backend guide](../BACKEND_GUIDE.md) for separate
setup and `msb doctor` for authoritative host-readiness checks. Stable Bash
installer routes retain their existing prerequisite and consent behavior.

On POSIX, preview updates preserve the existing tree in the staged replacement.
Publication, move-aside and rollback use `mv -n` with an existing parent-directory
operand and a matching source basename, then check that the source disappeared.
This prevents directory nesting and treats a no-clobber skip as failure. If
publication fails and the root remains absent, the previous installation is
restored. If a concurrent root blocks restoration, it is left untouched and the
previous root remains at `<install-dir>.acq-python-preview-previous/<basename>`.
Inspect that recovery directory and move it aside before reinstalling. This is
not a snapshot guarantee against malicious same-user mutation, nor an atomic
no-replace syscall guarantee on every BSD/macOS `mv` implementation.

For an offline or air-gapped install (or before the first release tag with the
acq v1 archives is published), install from a local asset set:
`sh install.sh --channel python --ref "$PUBLISHED_PREVIEW_PIN" --source DIR --install-dir DIR --bin-dir DIR`, or
`.\install.ps1 -Channel python -Version $PublishedPreviewPin -Source DIR`.
Use the exact RC pin recorded with the trusted asset set; these examples do not
claim that a preview release is already published.

### Direct package-manager install

The one-line installer detects Homebrew and npm automatically. To run the direct
command yourself:

```bash
npm install -g github:GSA-TTS/agentic-coding-quickstart   # if you use Node/npm
brew install GSA-TTS/tap/acq                              # if you use Homebrew
```

Package-manager installs give you `upgrade`/`uninstall` for free. Package removal
alone does not remove sandboxes or saved credentials. For complete local ACQ/MSB
removal, use `acq uninstall`; see [the removal guide](uninstall.md), including
the standalone Mac wizard for broken installations.

### Windows preview install

Windows support is a preview path for Windows 11 hosts using the `msb` backend.
It is installed from the GitHub release zip with PowerShell; npm remains scoped
to macOS/Linux until Windows path and secret-storage behavior are fully
validated. The acq v1 installer reports Windows Hypervisor Platform capability
after installation and prints repair guidance if it is unavailable; it does not
enable Windows features, elevate PowerShell, reboot, or fail the acq install.

<!-- x-release-please-start-version -->

```powershell
irm https://github.com/GSA-TTS/agentic-coding-quickstart/releases/download/v4.3.0/install.ps1 | iex
```

<!-- x-release-please-end -->

For an inspect-first install:

```powershell
$AcqVersion = "4.3.0" # x-release-please-version
$BaseUrl = "https://github.com/GSA-TTS/agentic-coding-quickstart/releases/download/v$AcqVersion"
Invoke-WebRequest "$BaseUrl/install.ps1" -OutFile install.ps1
Get-Content .\install.ps1
.\install.ps1 -DryRun
.\install.ps1
```

Running `.\install.ps1` (and the installed `acq`, via `acq.cmd`) requires a
PowerShell **execution policy** that permits local scripts. Windows 11 client
defaults to `Restricted`, so those steps fail with `PSSecurityException` on an
otherwise default host; allow local scripts for your user with
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (or use the `irm ... | iex`
one-liner, which is not affected because piped text is not a script file). On a
managed device the policy may be set by Group Policy. The launchers deliberately
do not pass `-ExecutionPolicy Bypass`, so this is a one-time prerequisite for
every Windows install.

### Which implementation runs on Windows

During M1, installed Windows `acq` (`acq.cmd`, which starts `acq.ps1`) runs the
Bash implementation when `ACQ_IMPL` is unset or empty. Use `acq-python` or set
`ACQ_IMPL=python` for the managed Python preview
([ADR-0053](../adr/0053-opt-in-python-prerelease-channel.md)).

Preview backout removes only the exact generated `acq-python` public command.
It preserves the preview root, receipts, modified files, unknown content, and
foreign or modified preview shims; a retained recovery backup is never restored
automatically and must be inspected and moved aside by a user.

Windows updates do not recursively copy the previous, user-writable root. The
installer checks matching incoming files, uses a native no-clobber directory
rename to retain the prior tree in a sibling backup, and publishes the trusted
staged archive. Unknown prior content remains in that backup, not in the new
root. Inspect and move the retained backup aside before a later update. If
publication fails, rollback also refuses to overwrite a concurrently created
root; both directories remain available for manual recovery.

The Windows archive bundles acq's **managed runtime**: python.org's embeddable
CPython, pinned and SHA-256 verified by the release workflow and unpacked at
`py-acq\runtime\python.exe` next to acq's source in `py-acq\src\`
(`scripts/stage-windows-runtime`). Its `._pth` file fixes the import path to its
standard library, its own directory and acq's source, so it ignores
`PYTHONPATH` and never adds the current directory. You do not need to install
Python.

When Python is explicitly selected, the launcher picks the interpreter in this order:

1. `ACQ_RUNTIME`, which must be an absolute path to `python.exe`. Use it to run
   acq with an IT-approved interpreter (for example where AppLocker blocks
   executables under `%LOCALAPPDATA%`). A relative value is refused.
2. The managed runtime at `py-acq\runtime\python.exe`.
3. The first `python.exe` in a drive-rooted or UNC `PATH` entry that passes an
   isolated "Python 3.12 or newer" check. Relative entries are never searched,
   and the Microsoft Store App Execution Alias (which only prints an install
   hint) fails the check and is skipped.

The explicit Python command runs `python.exe -P -m acq_py`, so the current directory never
joins `sys.path`. If nothing qualifies, it exits 1 with a message naming the
remedies (install acq from a release, install Python 3.12+ on `PATH`, set
`ACQ_RUNTIME`); it never falls back to Bash on its own.

Unset, empty, or explicit `ACQ_IMPL=bash` uses Bash through Git Bash during M1. `ACQ_IMPL=python` or
`acq-python` selects Python explicitly, and any other value exits 2.
`acq version` reports which one ran (`"impl": "python"` in `--json`), and
`acq doctor` reports whether the app-private runtime is present.

**Keep cmd.exe from running programs out of the current directory.** cmd.exe looks
for a typed command in the current directory before it searches `PATH`. You
usually run `acq` from inside the workspace it sandboxes, and the agent in the
sandbox can write to that workspace, so typing `acq` (or `git`, `msb`, ...) at a
cmd.exe prompt there would run an `acq.cmd`, `acq.bat` or `acq.exe` the agent left
behind, on the host and outside the sandbox. PowerShell does not do this (it runs
a program from the current directory only when you type `.\name`), and the
processes acq starts already skip the current directory. To close it for cmd.exe
as well, set `NoDefaultCurrentDirectoryInExePath` for your user once, then open a
new terminal:

```powershell
[Environment]::SetEnvironmentVariable("NoDefaultCurrentDirectoryInExePath", "1", "User")
```

With it set, cmd.exe (and any program that asks Windows whether to search the
current directory) runs a program from the current directory only when you name
it with a path, such as `.\tool.exe`. Remove the variable to undo it. The variable
does not change where Windows looks for a program's DLLs; see
[Known Failure Modes §60](../KNOWN_FAILURE_MODES.md#60-windows-dll-search-can-reach-the-workspace).

**acq finds programs on Windows only as `.exe` files.** To keep a planted file
in the workspace from running, the explicitly selected Python implementation
looks up the programs it starts (`git`, `msb`, `sbx`) itself, in the absolute
entries of `PATH`, and accepts only `NAME.exe` (see
`py-acq/src/acq_py/hostexec.py`). The qualification tooling uses the same
resolver, including for `gh`, and `acq.ps1` looks for `python.exe` the same way.
A program installed only as a `.cmd` or `.bat` shim (some package managers
install tools like that) is therefore not found. A `.cmd`-only `git` counts as
not installed, and with a `.cmd`-only `gh`, `python -m qualification.host`
prints the pull-request link for you to open instead of opening the pull
request itself. Install the program's `.exe` (the official Git for Windows and
GitHub CLI installers both provide one), or put the directory that holds its
`.exe` on `PATH`.

If WHP is disabled, stop: enable it from an **elevated** PowerShell
(`Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All`),
restart, and re-run the installer. On a managed device, ask your IT administrator
to enable "Windows Hypervisor Platform" out of band.

### Windows preview validation

Run these checks from PowerShell on a Windows 11 host with WHP already enabled.
The PowerShell path is the supported Windows preview shell; `acq.cmd` is only a
convenience shim. These checks are intentionally manual until the project has a
reliable Windows runner with local virtualization available. The first step runs
`install.ps1` directly, so the shell needs an execution policy that allows local
scripts (see the note above) — a default `Restricted` client fails with
`PSSecurityException`.

```powershell
# Explicit preview installer dry run; should print planned actions and make no changes.
.\install.ps1 -Channel python -Version $PublishedPreviewPin -DryRun

# After install, use the preview-named command directly. The installer does not
# edit PATH during M1. It should report "impl": "python", and doctor's runtime
# check should report "app-private runtime present".
$preview = Join-Path $env:LOCALAPPDATA 'Programs\acq-python-preview\bin\acq-python.cmd'
& $preview version --json
& $preview doctor

# Confirm msb is installed and the host is ready.
msb --version
msb doctor

# Smoke-test a shell sandbox against a path with spaces.
New-Item -ItemType Directory -Force "$env:TEMP\acq windows smoke" | Out-Null
& $preview --backend msb run shell "$env:TEMP\acq windows smoke"
```

If any command fails, capture the full command, output, Windows version, `msb
--version`, and whether the machine is managed by enterprise policy.

Historical Bash validation ran on a Windows 11 host (build 26200): the installer
dry-run/help, a real release-zip install (with SHA-256 verification) on a host
with no sandbox runtime preinstalled — the installer detected the missing `msb`,
prompted, and installed it via the upstream Windows installer — `acq version`
through `acq.cmd`, `msb --version` / `msb doctor`, and sandbox provisioning all
worked. Notes from that validation:

- That validation ran the pre-v1 installer and the Bash implementation. M1 keeps
  that ordinary-command default; the explicit Python preview uses `acq-python`
  or `ACQ_IMPL=python`. The acq v1 `install.ps1` installs the checksum-verified
  `msb 0.7.7` release bundle directly rather than running the upstream Windows
  install script.
- The launcher and installer resolve Git Bash from Git for Windows' standard
  install locations and deliberately ignore the WSL interop shim
  (`C:\Windows\System32\bash.exe`) that a bare `bash.exe` PATH lookup often
  returns. If `acq` still lands in WSL, run it from a Git Bash terminal or add
  Git for Windows' `bin` directory to your PATH.
- The explicit M1 preview does not probe WHP. Stable Bash installation retains
  its pre-install host checks. Treat `msb doctor` as the authoritative readiness
  check rather than interpreting a DISM feature flag as proof of capability.
- `acq run` gates on a stored USAi key and validates it against the USAi API
  before creating a sandbox, so the smoke test's last command and the full first
  run require **GSA network reachability** (e.g. the GSA VPN) plus a key
  (`acq secret set -g usai`). Off the GSA network, `acq run` stops at the key
  gate with a clear message.

### Manual install (from a clone)

If you're comfortable in a terminal and prefer to run `acq` from a clone:

```bash
git clone https://github.com/GSA-TTS/agentic-coding-quickstart.git
cd agentic-coding-quickstart
./acq run opencode ~/my-project
```

You'll also need the `msb` sandbox runtime — install it without admin via
`brew install GSA-TTS/tap/microsandbox-acq`, or `./scripts/verify-msb-pin
--install` if you have no Homebrew. Avoid
`curl -fsSL https://install.microsandbox.dev | sh`: it always installs the newest
release, and `acq` refuses msb 0.7.0-0.7.2 (see §43 of
[`KNOWN_FAILURE_MODES.md`](../KNOWN_FAILURE_MODES.md)).

> **Running `./acq` from the clone?** It only works from **inside** the
> `agentic-coding-quickstart` folder (that's where the `acq` file lives). If you
> get "no such file `./acq`", `cd` back into that folder first. The one-line
> installer avoids this entirely by putting `acq` on your `PATH`.

#### Testing a specific tagged release

After cloning, check out the tag:

```bash
git checkout v3.0.0-rc2
```

Git prints a message about a **"detached HEAD" state** — that's **normal, not an
error.** It just means you're on a specific snapshot. Run `acq` as usual; to go
back to the latest, run `git switch main`.

---

## Backend Selection

`acq` resolves the active backend in this priority order:

1. `--backend <name>` flag (per-invocation override)
2. `ACQ_BACKEND` environment variable
3. `backend:` in `~/.config/acq/config.yaml`
4. Auto-detect: first installed backend found (msb preferred, then sbx)

**Two backends ship: `msb` (default) and `sbx`.** See
[docs/BACKEND_GUIDE.md](../BACKEND_GUIDE.md) for per-backend details. A third
backend (`ppp` — Podman-Plus-Proxy) is deferred.

### Persist the default backend

```bash
# Write `backend: msb` (or sbx) to ~/.config/acq/config.yaml
./acq backend set msb
./acq backend set sbx

# Or run doctor and answer the prompt
./acq doctor
```

### Override for one invocation

```bash
./acq --backend sbx run opencode /proj
./acq --backend msb run opencode /proj
```

---

## Running on the msb backend (default)

```bash
# 1. Install msb (microsandbox) and confirm the host is ready.
#    A version-pinned channel, because acq refuses msb 0.7.0-0.7.2 and the
#    upstream one-liner always resolves to the newest release.
brew install GSA-TTS/tap/microsandbox-acq   # or: ./scripts/verify-msb-pin --install
msb doctor          # checks KVM/HVF/WHP; msb doctor --fix to set up

# 2. Provide the USAi key.
#    INTERACTIVE (recommended): skip this line — `acq run` prompts you for the
#    key on first run, or set it once with:  ./acq secret set -g usai
#    (prompts for the value; it never lands in argv or your shell history).
#
#    NON-INTERACTIVE / scripting / CI only: msb binds the key from a host env var
#    at create (the real value never enters the guest). Read it WITHOUT echoing
#    so it does not leak into shell history:
read -rs -p 'USAi API key: ' USAI_API_KEY; export USAI_API_KEY; echo

# 3. Run — acq auto-detects msb, or force it with --backend msb
./acq --backend msb run opencode /path/to/your/project
```

msb takes native shortcuts where it has a strictly-better primitive — e.g. the
Zscaler CA kit uses `--trust-host-cas` instead of the file-drop mechanism. Kit
behavior is otherwise identical across backends.

## Running on the sbx backend

```bash
# 1. Install the sbx CLI (>= 0.39.0) and authenticate
#    (see https://docs.docker.com/ai/sandboxes/ — the standalone sbx CLI,
#     NOT the deprecated `docker sandbox`)
sbx login
sbx policy set <your-network-policy>

# 2. Run — acq uses sbx when it is your only backend or you have existing sbx
#    sandboxes, or force it with --backend sbx
./acq --backend sbx run opencode /path/to/your/project
```

For sbx-specific detail (proxy secrets, network policy), see the
[full sbx guide](sbx.md). For the backend-neutral way to mount
multiple directories, see [Multiple Workspaces](../CONCEPTS.md#multiple-workspaces).

### msb host setup

msb runs each sandbox as a lightweight microVM, so the host must provide
hardware virtualization. `msb doctor` is the authoritative check (and
`msb doctor --fix` attempts supported setup changes); the per-platform
requirements below mirror the [microsandbox docs](https://microsandbox.dev):

**Linux** — a glibc-based distribution with KVM enabled.

```bash
# KVM device present?
test -e /dev/kvm && echo ok

# CPU virtualization exposed? (non-zero = vmx/svm present)
grep -Ec '(vmx|svm)' /proc/cpuinfo
```

A missing `/dev/kvm` (or a `0` from the second command) means virtualization is
disabled in firmware, unavailable on the machine, or hidden by an outer VM. If
your user lacks access to the device, add yourself to the `kvm` group once:

```bash
sudo usermod -aG kvm "$USER" && newgrp kvm
```

**macOS** — Apple Silicon (M-series). Intel Macs are **not supported**, and
Rosetta does not change that: there is no Intel release archive, and the
installer refuses an Intel Mac before it downloads anything. Nothing to enable
ahead of time: Apple Silicon Macs include the hypervisor support msb uses.

**Windows 11** — Windows support is in **preview**. Local sandboxes need the
**Windows Hypervisor Platform** feature (this is separate from the
`VirtualMachinePlatform` feature that WSL2 and Docker Desktop enable). The
acq v1 Windows installer reports WHP capability after installation and
prints repair guidance when it is unavailable. It does not elevate PowerShell,
enable the feature, reboot the machine, or fail an otherwise successful install.

Enable WHP yourself from an **elevated** PowerShell
(`Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All`),
then restart (see the [README box](../../README.md#step-1-open-a-terminal)). On a
managed device, ask your IT administrator; then re-run the installer or
`msb doctor`.

**Inside a cloud VM, CI runner, or another hypervisor** — the outer environment
must expose **nested virtualization** before `/dev/kvm` (or the equivalent) is
available to msb. Many hosted CI runners and cloud VMs do not enable it by
default.

---

## Managing kits

Kits are authored once in the neutral `hybrid/v1` vocabulary and translated to
the active backend automatically. Inspect and manage them with:

```bash
./acq kit list                    # show effective kits and registered remote kits
./acq kit ls                      # identical shorthand for kit list
./acq kit validate ./my-kit/      # validate a neutral kit dir or spec.yaml
./acq kit apply my-sandbox KITREF # apply a kit to an existing sandbox
```

`kit ls` and `kit list` share output and exit status. Python's `--json` form
reports the canonical `"command": "kit list"` for either spelling. After the
effective kit sets, **Available remote kits** lists kits discovered from registered
remote sources, including provider kits, with source-qualified identities and the
source's ref and collection directory. Availability does not mean selection or
installation. The shipped control-plane bundle stays in the pinned-kit section.

Discovery can fetch repositories into the existing kit cache, but executes no kit
commands and requires no installed backend. Unavailable sources are reported
explicitly; a successfully inspected empty collection reports no kits discovered.
Python adds `data.remote_sources`, an array of repository/ref/directory records
with `discovery_status` (`reachable` or `unreachable`), `kits` (`id`, `name`,
`provider`) and an `error` on unavailable
sources. Existing JSON fields keep their meanings. Python retains its pinned-ref
policy and uses its default MSB kit cache for this backend-independent query.

### Keeping existing sandboxes current

`acq` pins the built-in kit bundle to one commit of the patterns repo. **New**
sandboxes get the pinned bundle automatically; for an **existing** sandbox, `acq`
can tell you if it is behind and refresh it in place:

```bash
./acq kit check my-sandbox        # is this sandbox on the pinned bundle?
./acq kit update my-sandbox       # refresh the bundle in place (asks first)
```

`acq run` also offers a refresh when a sandbox is behind; it defaults to No and
never blocks a launch. Refreshes are in place (sessions, secrets, and project
files are kept). Skip the automatic check with `ACQ_UPDATE_CHECK=0` or
`./acq run --no-update-check`.

See [ADR-0016](../adr/0016-kit-bundle-provenance-and-stale-refresh.md) for the full
design and trust model.

---

## Interactive setup: `acq configure`

`acq configure` is a colorful, dependency-free interactive picker for choosing
which **opt-in** kits to enable and the default answer for per-sandbox GitHub
token scoping. Choices persist to `~/.config/acq/config.yaml`.

```bash
acq configure
```

- The four built-in kits are always applied; the picker only manages opt-in
  extras (e.g. `openchamber`, `paseo`).
- `acq` offers to run this on your first run; run it again anytime.
- `acq create` re-shows the picker pre-filled with your saved defaults, so one
  sandbox can deviate without changing the global default (the deviation is
  remembered per-sandbox and re-applied on resume).
- The token preference only pre-answers the scoping prompt — the fine-grained
  PAT is still minted per-sandbox (`acq github-scope`).
- Non-interactive/CI runs make no changes and just print the current config; set
  `ACQ_NO_PROMPT=1` to force that. See
  [ADR-0031](../adr/0031-interactive-acq-configure.md).

## Advanced: extra kits

### Which method should I use?

The comparison below describes the **Bash implementation** (`ACQ_IMPL=bash`),
including local-collection discovery and floating remote sources. Python has a
separate immutable-ref contract; do not assume these Bash extensions apply to it.

- **Choose an optional kit shipped with acq:** run `acq configure`.
- **Develop a kit on your own machine:** put it in the default local collection,
  or run `acq kit source add /path/to/collection`, then select it in configure.
- **Share kits with a team:** register their repository with `acq kit source add`,
  preferably at a full commit hash, then select kits in configure.
- **Try a remote collection for one invocation:** use `ACQ_KIT_SOURCES` with
  configure or fresh `create`/`run`.
- **Supply exact kit paths or URLs in a command/script:** use repeatable `--kit`
  or `ACQ_EXTRA_KITS`. Use `--kit "/path with spaces/kit"` for a spaced path.
- **Apply a kit once to an existing sandbox:** use `acq kit apply NAME KITREF`.

**Registration, selection, and application are separate steps.** A collection
directory or trusted source makes kits discoverable; it does not enable every
kit it contains. Configure saves selected identities in `extra_kits` as defaults
for new sandboxes. The fresh-create picker can change that sandbox's selection
without changing those defaults. One-time application does not enroll a kit for
future resume.

**Already cloned a kit repository?** Run `acq kit source add /path/to/checkout`.
The same interface accepts remote repositories such as `github.com/acme/kits`.
See [local collections](#local-personal-team-and-organization-kits)
for the directory layout and configuration example.

### Extra-kit methods matrix (Bash)

In the examples, replace `FULL_SHA` with a full 40-character commit hash,
`NAME` with a sandbox name, and `KITREF` with a local kit path or a
`git+https://HOST/REPO.git#ref=FULL_SHA&dir=PATH` reference. Local collection roots
contain immediate child kit folders with `spec.yaml`.

| Method | Example | Picker visibility | Scope and persistence | Trust and pinning | Resume and update behavior | Important limitations |
|---|---|---|---|---|---|---|
| Shipped optional catalog | `acq configure` → select `openchamber` | Configure and fresh-create pickers | Selected names saved in `extra_kits`; creation records selected refs | Shipped Patterns source and release pin | Recorded extras remain selected on resume; these are not floating-source selections | Available choices come from acq's shipped catalog; changing defaults does not edit existing sandboxes |
| Default local collection | Place `demo/spec.yaml` under `${XDG_CONFIG_HOME:-$HOME/.config}/acq/kits/` | `local/kits/demo` | Always discovered alongside custom collections; selection saved by configure; sandbox records absolute path | Explicit local selection; mutable filesystem content | Selection persists across stop/resume/restart; reuses recorded path when backend reapplies it; no remote hash tracking | Host files must remain available; no recursive collection scan |
| Custom local collections | `acq kit source add /path/team` | `local/team/demo` | Typed local entry in shared `kit_sources`; additive to default collection; paths recorded per sandbox | Mutable local content | Selections persist across stop/resume/restart and remote updates | Unique collection basenames; spaces supported; removal does not delete files |
| Persistent pinned remote source | `acq kit source add github.com/acme/kits` (or `--ref FULL_SHA`) | `source/github.com/acme/kits/demo` | Repository saved in `kit_sources`; select kits separately; creation records refs | Omitted ref pins current default-branch commit | Resume keeps recorded refs; changing registration does not repin existing sandboxes | Resolution failure saves nothing; full hashes required; directory defaults to root except Patterns |
| Persistent floating remote source | `acq kit source add github.com/acme/kits --allow-unpinned --ref main` | Source-qualified entry | Registration/consent persist; sandbox records selector, directory and commit | Repository trust plus explicit floating consent | Resume retains commit; explicit update warns on hash changes | Omit ref to follow HEAD; updates require current trust/consent; control plane cannot float |
| Invocation-only remote sources | `ACQ_KIT_SOURCES='github.com/acme/kits@FULL_SHA\|.' acq configure` | Same remote catalog, for that invocation | Replaces effective remote source list; configure may save selections but does not persist source trust | Exact repository trust for invocation; use `@~main` or `@~HEAD` for explicit floating consent | Created sandbox retains recorded commits; later creation/update requires renewed trust and, for floating updates, consent | Whitespace-separated remote entries; registered local collections remain available; unavailable saved selections remain removable |
| Explicit extra refs from environment | `ACQ_EXTRA_KITS='./kit-a ./kit-b' acq create shell /proj` | No discovery; skips fresh-create picker | Overrides configured extras for fresh creation; selected refs recorded with sandbox | User explicitly supplies paths/URLs; independent of registry discovery | Resume uses recorded refs; a later environment value does not enroll new kits | Whitespace splitting cannot represent paths with spaces; direct symbolic URLs do not gain registered-source snapshots or hash-change tracking |
| Explicit command-line refs | `acq create shell --kit "./my kit" --kit KITREF /proj` | No discovery | Repeatable flags; fresh creation records refs; existing-sandbox `run --kit` is invocation-only | User explicitly supplies paths/URLs | Fresh-create refs persist for later heals; direct refs do not gain floating-source update tracking | Quote each ref; explicit CLI kits can affect implicit agent-kit selection; use the picker for ordinary mixins |
| One-time application | `acq kit apply NAME KITREF` | No discovery | Applies to an existing sandbox; does not add to its saved kit selection | Explicitly supplied kit; existing validation and backend restrictions apply | Not enrolled for future resume or floating-source updates | Cannot add creation-only capabilities; guest effects may persist even though enrollment does not |
| Legacy owner-prefix allowance | `ACQ_EXTRA_KIT_SOURCES='github.com/acme/'` | Adds no picker entries by itself | Environment-only addition to backend source allowances | Owner-wide compatibility grant, broader than repository registration | Selects no kit and creates no snapshot | Prefer `kit source add` or `ACQ_KIT_SOURCES` for repository-level trust and discovery |

**Selection defaults:** `extra_kits` contains supported catalog identities, such
as `openchamber`, `local/team/demo`, or `source/github.com/acme/kits/demo`.
Prefer editing these through configure. Hand-editing `extra_kits` selects kits;
it does not register a repository or collection. Use `ACQ_EXTRA_KITS` or `--kit`
for literal paths and remote URLs.

**Combining methods:** local collections and registered remote sources share the
picker and can be selected together. `ACQ_KIT_SOURCES` overrides remote discovery
only. `ACQ_EXTRA_KITS` overrides configured extra selections and skips the
create-time picker; explicit `--kit` entries are additionally assembled. Distinct
picker names do not prevent two kits from modifying the same guest file or
environment variable.

**Content and lifecycle:** recording a local path is not a content snapshot, and
backend heal/reapply behavior differs. Do not assume editing a local file alone
will refresh every existing sandbox. Direct remote URLs supplied through
`ACQ_EXTRA_KITS`, `--kit`, or `kit apply` are fetched as supplied; use full commit
refs for reproducibility. The automatic snapshot and hash-change workflow is for
selected, explicitly floating **registered sources**. New selections and
creation-only capabilities require sandbox recreation.

For detailed setup, see [local collections](#local-personal-team-and-organization-kits),
[trusted remote sources](#trusted-kit-sources), and
[floating-source updates](#remote-picker-kits-and-floating-refs-bash).
[Provider kits](#provider-kits) use separate selection through `provider_kit`,
`ACQ_PROVIDER_KITS`, and `--no-provider-kits`; registered provider discovery feeds
the provider picker rather than the extra-kit toggles.

### Explicit references and existing sandboxes

```bash
# Select extra kits for new sandboxes
export ACQ_EXTRA_KITS="./my-local-kit git+https://github.com/acme/kits.git#ref=<sha>&dir=some-kit"

# Allow a new kit source prefix
export ACQ_EXTRA_KIT_SOURCES="github.com/acme/"
```

An exported `ACQ_EXTRA_KITS` takes precedence over the kits saved by
`acq configure` (env wins): the create-time picker is skipped and your env value
is used verbatim.

For an existing sandbox, the refs recorded at creation remain authoritative,
including an empty selection. `start`, `restart`, and an existing-sandbox `run`
warn when live `ACQ_EXTRA_KITS` adds refs absent from both recorded extra and
CLI kits; they do not enroll those refs. The warning reports a deduplicated count,
not refs or credential values. A legacy sandbox without a kit record retains its
existing live-env fallback. An explicit `--kit` on `run` retains its existing
invocation-only selection behavior; it does not rewrite the saved selection.

`acq kit apply NAME KITREF` is **one-time application**, not enrollment for
future restart. To make a changed kit selection persistent, remove the sandbox
and create it again with the intended kits (save needed guest work first).
Create-time capabilities, such as MSB egress rules or volume attachments, also
require recreation; neither a restart nor one-time application expands them.
`create --recreate` is the separate trusted-config security-exception recovery,
not a general kit-selection editor. SBX has no detached `start`/`restart`;
use an existing-sandbox `run` to resume/reattach there. No native backend
capability or provenance guarantee is changed by this guidance.

You can also apply an extra kit for a single `run`/`create` with `--kit`
(repeatable), instead of the env var:

```bash
# On a fresh create, these refs are recorded for later heals
acq run opencode --kit ./my-local-kit .
acq create opencode --kit ./kit-a --kit git+https://github.com/acme/kits.git#ref=<sha>&dir=some-kit /proj
```

`--kit` refs are translated by `acq` exactly like `ACQ_EXTRA_KITS` entries (a
neutral `hybrid/v1` kit is converted to the active backend's format), so they
work with any backend — they are **not** forwarded raw to the backend CLI.

A remote ref has exactly the form
`git+https://HOST/REPO.git#ref=<sha>&dir=<path>`. `acq` refuses, before it
fetches or records anything, a remote ref whose URL has a query string (`?`
before the `#`), or whose `#` part has a parameter other than `ref=` and
`dir=`, names one twice, or gives one a value outside `[A-Za-z0-9._/-]`; the
error names the problem but not the ref, since that is where a token would be.
The same applies to refs in `ACQ_PROVIDER_KITS`. A local kit path may contain `?` and `#`. Credentials never go
in a kit ref: configure a git credential helper for a source that needs
authentication. See section 91 of
[KNOWN_FAILURE_MODES.md](../KNOWN_FAILURE_MODES.md).

### Provider kits

New sandboxes include the USAi provider kit by default, unchanged from earlier
releases. To create one without any provider kit, pass `--no-provider-kits` to
`run` or `create` before `--`. This is authoritative, so `acq` does not require
or bind a USAi credential and projects an empty provider generation for the
guest. The choice is recorded with the sandbox and remains in effect when its
kits are healed or it is resumed.

```bash
acq run opencode --no-provider-kits /path/to/project
acq create shell --no-provider-kits /path/to/project
```

For scripted selection, `ACQ_PROVIDER_KITS` accepts a whitespace-separated list
of kit refs, following the same format as `ACQ_EXTRA_KITS`. `ACQ_PROVIDER_KITS=''`
also selects the empty set, but `--no-provider-kits` is the portable form when
configuration layers cannot preserve an empty environment value.

### Non-USAi provider kits

A provider kit is **data**. Once the pinned validation pipeline accepts it, its
`facts.json` names everything `acq` needs: `providerId`, `keyEnv`, `host`,
`modelsUrl`, and `apiProtocol`. That means a provider kit from **your own
repository** works without touching the pinned Patterns release:

```bash
acq create opencode --kit 'git+https://github.com/acme/kits.git#ref=<sha>&dir=acme-ai' /path/to/project
```

`acq` owns the provider → credential registry that the validator checks the kit
against, so declare where the key comes from and `acq` does the rest. The
registry is merged in this order (highest precedence last):

1. the pinned Patterns `provider-credential-bindings.json` — the trust anchor;
2. `provider_credential_bindings:` in `~/.config/acq/config.yaml` — durable;
3. `ACQ_PROVIDER_CREDENTIAL_BINDINGS` — one invocation only.

A layer entry is `providerId=KEY_ENV` or `providerId=KEY_ENV@host[,host]`.

```bash
# Durable: pin a provider to a credential env var AND the host it may use
acq provider-credential set opencode-go OPENCODE_GO_API_KEY \
  --host models.opencode-go.example
acq provider-credential ls
acq provider-credential rm opencode-go

# Per-invocation override (whitespace-separated entries)
ACQ_PROVIDER_CREDENTIAL_BINDINGS='opencode-go=OPENCODE_GO_API_KEY@models.opencode-go.example' \
  acq run opencode /path/to/project
```

**The host is the trust decision, and it is required.** A kit can claim any
`providerId` and allow-list any host, so `acq` sends your stored credential only
to hosts you pinned. `--host` is therefore mandatory for `set`, and an unpinned
provider — or a kit whose `facts.host` is not the pinned (or previously
recorded) host for that `providerId` — **fails closed** rather than quietly
moving your credential to a new destination. Changing hosts is an explicit
re-pin, never a silent overwrite.

`providerId` must match `^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$`, `KEY_ENV` must be
an upper-case env var name (`^[A-Z][A-Z0-9_]*$`), and hosts must be bare DNS
names. Built-in credential names (`USAI_API_KEY`, `GITHUB_TOKEN`, `GH_TOKEN`,
`GITLAB_TOKEN`) and process-critical names (`PATH`, `IFS`, `HOME`, `LD_PRELOAD`,
…) are refused. A malformed entry fails closed before the validator runs.

The key itself never goes in the registry; it lives in the acq secret store:

```bash
acq secret set -g opencode-go     # prompts for the value (never on argv)
```

From there the injection is generic — no provider-specific `acq` code:

- at **create**, the selected generation's `facts.json` is the facts source (the
  same data `usai` gets from `provider-facts/usai.env`), the registry decides the
  ENV var, and the credential is bound as `KEY_ENV@host` by both backends (`sbx`
  custom secret; msb `--secret ENV@HOST`). A value exported by CI is bindable on
  msb when no stored value resolves (the store takes precedence); on sbx,
  which snapshots its own proxy table, `acq` fails closed and tells
  you to store it;
- the binding (`providerId`, `keyEnv`, `host`, `modelsUrl`) is recorded in the
  sandbox's host config, so resume/heal re-injects it without re-prompting, and a
  later host change is caught and refused;
- on attach, `acq` probes `facts.modelsUrl` with
  `Authorization: Bearer $KEY_ENV` (`check_provider_key`) and fails closed on a
  rejected key (`401`/`403`) or a redirect; `429`/`5xx` are treated as transient
  and do not block the attach. **USAi is not special-cased**: it is the default
  provider kit (`provider_kit: agentic-coding-patterns/usai-provider`) and its
  `(USAI_API_KEY, api.gsa.usai.gov)` pair is the shipped trust anchor, so it is
  gated, bound, and validated like any other provider. A rejected USAi key points
  at `acq usai-rotate-api-key`, the one remaining provider-specific verb (it needs
  the USAi key-management console); there is no interactive rotation prompt.

If a provider kit is selected but no credential is available, the create fails
closed (non-interactive) or offers to store one (interactive), showing the
destination host in the prompt.

### Trusted kit sources

**`kit source add/ls/rm` manages both local collections and remote repositories.**
`kit source list` is an equivalent alias for `kit source ls`; Python JSON keeps
the canonical `kit source ls` command identifier. Bash's `kit skills ls` likewise
aliases `kit skills list`. List commands reject extra operands rather than ignore
them (skill listing accepts its documented optional sandbox).
The old `acq kit-source` spelling is deprecated in Bash and Python. It still
works, but emits one warning on stderr directing callers to `acq kit source`.
No removal date is set. JSON stdout remains a single document.
Python JSON responses retain `kit-source ...` command identifiers
only when invoked through that alias; canonical calls report `kit source ...`.
Help and recovery guidance use the canonical spelling for both invocation forms.
Use an absolute path or `./relative/path` for a local collection; remote arguments
use `host/owner/repo` (or a supported clone URL). Quote paths containing spaces.
`--dir` identifies a directory **inside that remote repository**; it does not
point at a host checkout. For user repositories it defaults to `.`: kit folders
directly under the remote repository root. Only the shipped Patterns source
defaults to `integrations/isolation/acq-kits`. An explicit `--dir` always wins.

Passing `/path/to/agentic-coding-kits` registers that
[local collection](#local-personal-team-and-organization-kits).
Registering the remote fetches remote content and does not include uncommitted
changes in your local checkout.

`acq` fetches kits only from **trusted sources**, recorded as data in
`~/.config/acq/config.yaml`:

```bash
acq kit source add github.com/acme/kits --ref <sha>   # trust a repo at a pinned commit
acq kit source ls                                    # sources + the provider kits they publish
acq kit source rm github.com/acme/kits
acq kit source add /path/to/team-kits
acq kit source rm /path/to/team-kits
```

Both source types are stored in the single `kit_sources` field, using typed
`local:` and `remote:` records. Commands encode local paths with spaces; paths
containing percent signs are rejected on registration because checked kit
materialization cannot consume them. Previously saved entries remain removable.
Use the interface rather than hand-editing these tokens. `ls` shows local
collections (including the always-available default) and remote pin status.
`rm` unregisters a source without deleting files or rewriting saved selections
or existing sandbox records. The default local collection cannot be removed;
deselect its kits in configure instead.

Legacy untyped remote registrations retain their historical
`integrations/isolation/acq-kits` directory when none was recorded. New typed
registrations use the repository-root default. Discovery rejects symlink kit
roots and bounds each fetch/scan to 60 seconds and a 128 MiB cache budget;
`ACQ_DISCOVERY_TIMEOUT` accepts 1–300 seconds (without leading zeroes). `kit list`,
`kit source ls`, and skill inspection share that timeout across their discovery
operations and reject more than 64 remote source records before fetching. Skill
catalogs also reject more than 64 local collections. `kit list` and skill catalogs
account fetched collection sizes against an aggregate 128 MiB budget; skill scans
account input bytes before hashing against a separate aggregate 128 MiB budget
and allow at most 4096 files per scan. Provider listing retains per-fetch cache
bounds, not aggregate payload accounting. Exceeding these limits reports unavailable
or incomplete discovery. These are inspection limits, not a general filesystem
quota or a guarantee against concurrent replacement of source files.

Discovery cache transfers omit Git's live `fsmonitor--daemon.ipc` sockets while
preserving repository data. They do not stop the host daemon or change global
Git settings; other special files are refused rather than silently skipped.

**Breaking configuration change:** `local_kit_dirs` has been removed. There is no
migration; register each custom local collection again with `kit source add PATH`.
Python's importer rejects the typed Bash registry explicitly; register supported
remote sources separately through the Python interface when using that implementation.

The shipped default is `github.com/GSA-TTS/agentic-coding-patterns` pinned to the
release `acq` was built against, so a fresh install needs no configuration.

#### Source and selection overrides (Bash)

`kit source add/rm` changes the persistent registry. These environment variables
have different jobs and do not replace that registry on disk:

Persistent add/remove operations ignore `ACQ_KIT_SOURCES` for registration lookup
and backend source reconciliation. An invocation-only source cannot be removed
from the saved registry unless it was independently registered there.

| Interface | What it controls | Precedence and scope |
|---|---|---|
| `acq kit source add/rm` | Registered local collections and remote repositories | Persistent sources for discovery; registering a source does not select its kits |
| `ACQ_KIT_SOURCES` | Remote discovery and repository trust for one invocation | A nonempty value replaces **all** registered remote sources for that invocation, not only colliding ones. Registered local collections and the default local collection remain available; shipped built-in trust stays pinned |
| `ACQ_EXTRA_KITS` | Exact extra-kit paths or remote URLs for fresh creation | A nonempty value replaces **all** extras saved by configure, including local and remote selections, and skips the create-time picker. It does not change source registrations |
| Repeatable `--kit` | Additional explicit kit references | Assembled alongside environment/configured extras; see the [methods matrix](#extra-kit-methods-matrix-bash) for agent-selection and persistence details |
| `ACQ_EXTRA_KIT_SOURCES` | Legacy backend owner-prefix allowance | Additive allowance only; does not discover or select kits. Prefer repository-level source registration |

For example, this invocation discovers remote kits only from `experimental`,
alongside your registered local collections. Other registered remote repositories
are excluded even when their names do not collide:

```bash
ACQ_KIT_SOURCES='github.com/acme/experimental@~main|.' acq configure
```

Entries are whitespace-separated `host/owner/repo[@ref][|dir]` values. Supply a
full commit hash or explicit `@~branch`/`@~HEAD` floating consent. Ref-less
environment entries do not automatically resolve and save a pin, unlike
`kit source add REPO`. Saving a selection through configure does not persist
the environment's source trust; provide it again for later creation or update.
Excluded saved selections remain available for deselection as unavailable kits.

This invocation instead selects exactly two extra kits and skips the picker:

```bash
ACQ_EXTRA_KITS='/absolute/path/kit-a git+https://github.com/acme/kits.git#ref=FULL_SHA&dir=kit-b' \
  acq create shell /path/to/workspace
```

`ACQ_EXTRA_KITS` is whitespace-separated, so use `--kit "/path with spaces/kit"`
for a path containing spaces. Explicit refs are user-supplied selections; the
remote registry does not choose them. Combining the two environment variables
does not select every kit from the supplied sources: the source override still
governs registry-based resolution, while the extras override supplies exact refs.
Neither extras mechanism removes built-in kits or replaces the separate
[provider-kit selection](#provider-kits).

Fresh creation records explicit extras for resume. For an existing sandbox,
recorded refs remain authoritative; a later `ACQ_EXTRA_KITS` value does not enroll
new kits. Direct refs do not gain the registered floating-source snapshot or
hash-change update workflow; use full hashes in direct remote URLs. Resume of a
registered-source selection uses its recorded commit, while explicit floating
updates require current source trust and consent.

#### Remote picker kits and floating refs (Bash)

The Bash `configure` and fresh `create`/`run` pickers discover remote kits from
the effective source registry, alongside the shipped options and local
collections. Omitted `--dir` (or omitted `|dir` in `ACQ_KIT_SOURCES`) means `.`
for other repositories; the shipped Patterns source keeps its
`integrations/isolation/acq-kits` default. Use `--dir kits` for a collection
under a `kits/` subdirectory. Discovery reads
`*/spec.yaml` without executing kit commands. Kits with `provider-input.json`
remain in the separate provider picker. Saved extra-kit identities look like
`source/github.com/acme/kits/my-kit`, so similarly named repositories do not
collide. Missing sources remain visible for deselection.

Prefer full commit refs. To deliberately follow the default branch, a named
branch (including slash names), or a tag, opt in explicitly:

```bash
acq kit source add github.com/acme/kits --allow-unpinned --dir .
acq kit source add github.com/acme/kits --ref feature/team --allow-unpinned --dir .
ACQ_KIT_SOURCES='github.com/acme/kits@~feature/team|.' acq configure
```

`@~HEAD` follows the repository's default branch. The `~` marker is per-source
consent, including in `ACQ_KIT_SOURCES`. A ref-less environment entry remains
unusable. In contrast, `acq kit source add REPO` without either `--ref` or
`--allow-unpinned` resolves the current remote default-branch commit and saves its
full hash. Resolution failure leaves the registry untouched. Only explicit
`--allow-unpinned` keeps a registration floating. Branch/tag
refs require consent too, even if their names contain only hexadecimal characters.
Pinned sources require full 40-character commit hashes; uppercase hex is normalized
before fetch verification. Replace old abbreviated refs with full hashes, or
explicitly opt in to floating refs. Saved source snapshots with abbreviated hashes
are rejected. The shipped control-plane source
cannot be floated through this mechanism.

Every floating-source use warns, including discovery and repeated invocations.
Creation resolves selected floating kits to commits and records both the source
selector and resolved commit. Normal starts and reattachments use those recorded
commits. To resolve again and apply changed content:

```bash
acq kit update SANDBOX
acq kit update SANDBOX --yes
```

Update checks floating selections even when the built-in bundle is current. A
saved sandbox keeps its original repository, branch/tag and kit directory for
updates, even if the global registration changes. The effective registry must
still trust that repository and explicitly permit floating use; removing the
registration or replacing it with a pinned-only registration blocks the update.
A changed kit prints its old and new commit before confirmation. `--yes` skips
confirmation but retains warnings. An unchanged commit does not produce a hash
change warning. A failed apply retains the previous applied-commit record; guest
changes already executed may be partial, so an update failure is not a rollback.
Backend restrictions still apply: some kit changes require recreation. In
particular, provider updates that change validated projected inputs require
recreation because provider mounts and credential bindings are creation-time
settings.

Creation with source-managed kits succeeds only after saving the source/commit
snapshot. If saving fails, `create`/fresh `run` returns an error and does not
attach an agent. The sandbox is preserved for inspection. Correct host-state
permissions or free disk space, then remove and recreate that sandbox; do not
rely on a normal resume to reconstruct the missing snapshot.

Temporary trust stays temporary: selecting a kit through `ACQ_KIT_SOURCES` does
not persist its source registration. Later creation or update requires that
source to be supplied again or registered persistently. Existing sandboxes can
resume using their recorded commits. Python retains its immutable-ref contract;
these picker and floating-source extensions target Bash. See
[ADR-0078](../adr/0078-floating-kit-sources-and-picker.md).

**Trust granularity.** Trust is recorded and checked per **repository**
(`host/owner/repo`): trusting `github.com/acme/trusted` does not authorize
`github.com/acme/other`. The one place a coarser unit appears is a backend that can
only allowlist by prefix: sbx `kit.allowedSources` is owner-granular
(`host/owner/`), so the prefix handed to sbx is derived from the registry. `acq`
therefore re-checks the repository itself before it acts on a durable
`provider_kit:` ref. `ACQ_EXTRA_KIT_SOURCES` is the only owner-wide grant, and it is
explicit.

Trust is **narrow**: a trusted source may be fetched from, and may contribute
provider kits. It does **not** extend to the validation control plane — the
provider-input validator and its schemas stay pinned to the Patterns release, so a
new source can ship kits but cannot redefine what a valid kit is. Because the
pinned release _is_ the control plane, it stays resolvable even when the registry
is overridden for a run.

`acq kit source ls` also **auto-lists** the provider kits each source publishes
(by scanning for `*/provider-input.json`). Discovery is best-effort: an
unreachable source simply lists nothing.

**What the registry does and does not gate.** The registry governs the sources
`acq` _resolves_ on your behalf — the trusted-source allowlist handed to the
backend (sbx `kit.allowedSources`, updated on `add` **and** revoked on `rm`) and
`provider_kit:` entries written in `config.yaml`, which must name a trusted
repository exactly (or an already-trusted remote ref to one). A **literal ref you supply on this invocation**
(`--kit git+https://…`, `ACQ_PROVIDER_KITS`, `ACQ_EXTRA_KITS`) is trusted by _you_,
not by the registry: `acq` fetches it as given. Local paths are always used
verbatim. In short: the registry is the durable-trust boundary, not a sandbox for
refs you type.

**Removing a source (`kit source rm`) fails closed.** `acq` first recomputes what
the backend allowlist should be from the sources that _remain_ (plus any explicit
`ACQ_EXTRA_KIT_SOURCES`), so removing one repository never revokes an owner prefix
another trusted repository still needs. If the backend allowlist cannot be read,
written, or verified (for example `jq` or `sbx` is missing, or `sbx settings set`
fails), the command exits non-zero, leaves the source registered, and prints the
exact `sbx settings set kit.allowedSources …` recovery command. Fix the cause (or
apply the printed command) and re-run `acq kit source rm`; it is safe to repeat.

GitHub ignores letter case in owners and repositories, so `kit source rm` does
too where trust is concerned. Removing the shipped-default registration is
supported: it removes optional provider discovery, **not** the immutable
control-plane trust anchor. Bash persists an empty registry as `kit_sources: none`;
Python persists `kit-sources/default-discovery-disabled` under its host state root.
The source no longer appears in discovery listings; a second removal reports
that it is not registered. The shipped provider candidate, built-in kits,
validator and schemas remain available at the shipped pin, regardless of registry
entries, repository case or a colliding source basename. Python still refuses
`kit source add` for the control-plane repository; manually deleting only the
`kit-sources/default-discovery-disabled` file under the host state root restores
its default discovery registration (there is no CLI re-enable verb).
See [ADR-0074](../adr/0074-separate-source-registration-from-builtin-trust.md).

The control plane's owner prefix always stays on the backend allowlist: removal
does not promise zero built-in fetches or revoke built-in trust. Owner prefixes compare
case-insensitively, and when one is revoked every letter-case variant that sbx
lists is dropped with it.

The provider kit `acq` uses by default is likewise data:

```yaml
provider_kit: agentic-coding-patterns/usai-provider # default
# or: agentic-coding-kits/opencode-go-provider
# or: opencode-go-provider@github.com/acme/agentic-coding-kits
```

`acq configure` offers the discovered kits in a picker, so you can select one
without hand-writing a `git+https` ref. Per-run selection is still
`ACQ_PROVIDER_KITS` / `--no-provider-kits`.

### Local personal, team, and organization kits

Use this method for an existing local Git checkout or an ordinary directory of
kits. Register them with `kit source add PATH`; no `--allow-unpinned` flag is
needed. Acq reads current filesystem content, including uncommitted edits.

Keep kit repositories where they are and register each collection separately:

```bash
acq kit source add /absolute/path/to/personal-kits
acq kit source add /absolute/path/to/org-kits
acq kit source add "/absolute/path with spaces/team-kits"
acq kit source ls
```

Each registration preserves the other sources. For a checkout with this layout:

```text
/path/to/agentic-coding-kits/
├── aliases/spec.yaml
└── tools/spec.yaml
```

use:

```bash
acq kit source add /path/to/agentic-coding-kits
```

Then run `acq configure` and select `local/agentic-coding-kits/aliases` or
`local/agentic-coding-kits/tools`. If the kit folders are inside a subdirectory,
point at that subdirectory instead. The default `local/kits/*` collection stays
available alongside these custom collections.

Each directory is a collection whose immediate child kit folders contain
`spec.yaml`. For example, `/path/to/personal-kits/aliases/spec.yaml` appears as
**`local/personal-kits/aliases`** in `acq configure`. Collection folder names must
be unique, so an `aliases` kit in each collection has its own toggle. Collection
and kit names begin with an ASCII letter or digit and otherwise use letters,
digits, dots, underscores, or hyphens. Paths cannot contain colons or control
characters. Kit directories may be symlinks.
Paths containing `..` immediately after a symlink are rejected rather than
silently registering a different collection. Use the intended target path without
parent traversal; ordinary symlink collection paths remain supported.

```text
personal-kits/
└── aliases/
    ├── spec.yaml
    └── files/
```

Acq always discovers `${XDG_CONFIG_HOME:-$HOME/.config}/acq/kits` and adds every
registered local collection. Adding custom collections keeps `local/kits/*`
available; adding default-directory kits keeps custom collections available.
Repeated paths, with trailing slashes ignored, appear once. A different directory
also named `kits` conflicts with the default collection: rename that collection
directory to keep selection identities unambiguous.
Opening `acq configure` automatically discovers available kits
without running their installation commands. Newly discovered kits start
unchecked. Use Space to toggle kits and Enter to save your choices as defaults
for new sandboxes. These choices are stored in `extra_kits`. The create-time
picker uses the same collections and defaults; `ACQ_EXTRA_KITS` still takes
precedence over saved selections.

For collections larger than the terminal, the picker scrolls to keep the cursor
visible and shows the visible row range in its header. Selections remain checked
when they scroll offscreen. Use Up/Down to navigate and Space to toggle.

Point each path at the directory **directly containing kit folders**, such as a
repository's `kits/` subdirectory when necessary. Missing saved kits remain in the
panel as unavailable so they can be deselected; applying one reports an error.
Existing sandboxes retain their recorded absolute kit paths across stops and
resumes/restarts, and when global settings change. MSB resumes with `start` or
`restart`; SBX resumes with `run`. Local kit contents are read from disk, not
snapshotted, and must remain
available on the host. See [ADR-0049](../adr/0049-local-kit-configure-toggles.md).

---

## Inspecting skills within kits (Bash)

Skill inspection is best-effort and read-only: it searches source files for
`SKILL.md` without running kit installers or skill instructions. A manifest or
frontmatter is useful evidence, not a prerequisite for inspecting the file.

```bash
acq kit skills list
acq kit skills list mine-acq-dev
acq kit skills show engineering-skills/grill-me
acq kit skills show engineering-skills/grill-me --sandbox mine-acq-dev
acq kit skills show engineering-skills/grill-me --sandbox mine-acq-dev --hashes > skill-source.sha256
```

Use the fully qualified identity printed by `list` when two sources contain the
same `KIT/SKILL`. `show` reports source/ref, manifest presence, declared file
destinations when available, supporting resources, and the Markdown text. Hashes
are SHA-256 of the original inspected bytes (before terminal sanitization).
`--hashes` prints copyable checksums and relative resource paths only on stdout.

Sandbox identities include a stable digest of the recorded path or remote ref
so same-named kits from different locations remain distinguishable. Copy the
qualified identity from the sandbox's own `list` output; `KIT/SKILL` remains a
shortcut only when unambiguous. These identity digests are not content hashes.
Filesystem scan failures return an error rather than a successful empty inventory.

Sandbox scope inspects recorded extra/local/CLI kit refs, not today's selection
defaults. Local files are current mutable contents; remote files are fetched at
the recorded commit. It neither starts nor heals the sandbox. File presence in
the guest, harness discovery, and content already loaded into a session remain
**unverified/unknown**; source hashes must not be mistaken for loaded-skill hashes.
Built-in skills and skills downloaded by install commands are not inventoried in
this initial view. Source inspection may fetch remote content into the host cache.
Skill Markdown display is capped at 256 KiB; hashes cover the full files.
Duplicate skill basenames within a single parent kit are a known limitation of
the initial identity scheme. The duplicate-identity and hash-debug/pin/checkout
follow-ups are tracked in [Known Failure Modes](../KNOWN_FAILURE_MODES.md#tracked-follow-up-duplicate-skill-names-inside-one-parent-kit).

## Progress output

During the long, quiet phases of `acq run` (booting the microVM, installing the
agent, fetching/applying kits), `acq` prints status lines and — on an
interactive terminal — an animated spinner, so you can tell work is happening.

- **Interactive terminal:** spinner + status lines.
- **Piped / redirected / CI:** plain status lines only (no animation), so logs
  stay clean.
- `ACQ_NO_PROGRESS=1` — never animate; still print the plain status lines.
- `ACQ_DEBUG=1` — disables the spinner in favor of a timestamped trace.

Progress output goes to **stderr**, so a piped stdout stays uncluttered.

---

## Exec timeout tuning

The default timeout for waiting for the backend's exec (`sbx exec` / `msb exec`,
via `acq exec`) to become ready after a sandbox starts is 60 seconds. Override:

```bash
export ACQ_EXEC_READY_TIMEOUT=120
```

---

## Removing a leftover lock

acq serializes changes with lock directories that both the Bash and the Python
acq take: one per sandbox (`create`, `run`, `rm`, `start`, ending in `.lock`
under `~/.local/state/acq/provenance/provider-input/<backend>/`) and one for
`config.yaml` (`~/.local/state/acq/locks/config.lock.d`, or under
`$ACQ_STATE_DIR/locks/`). Each holds an `owner` file naming the process that
took it. A lock whose owner has exited is recovered automatically. A
per-sandbox lock directory with **no** owner file, or a `config.yaml` lock whose
owner file is **empty**, is never removed automatically, because a running acq
command leaves it in that state for an instant; so if acq ever died in that
instant, every later command on that sandbox, or every `config.yaml` change,
waits and then fails, naming the directory. (A `config.yaml` lock directory with
no owner file at all heals itself: the next writer takes it.)

When that happens, first make sure no acq command is running. Then remove the
directory the message names (acq prints this command with the path filled in):

```bash
rm -f -- '<lock dir>/owner' && rmdir -- '<lock dir>'
```

In PowerShell (the Python acq on Windows):

```powershell
Remove-Item -LiteralPath '<lock dir>' -Recurse -Force
```

See [KNOWN_FAILURE_MODES §79](../KNOWN_FAILURE_MODES.md#79-lock-directory-without-an-owner-is-never-removed-automatically).

---

## See also

- [docs/BACKEND_GUIDE.md](../BACKEND_GUIDE.md) — per-backend strengths and tradeoffs
- [docs/howto/msb.md](msb.md) — detailed msb (microsandbox) reference (the default backend)
- [docs/howto/sbx.md](sbx.md) — detailed sbx CLI reference
- [docs/adr/0010-acq-pluggable-backends.md](../adr/0010-acq-pluggable-backends.md) — architecture decision
- [docs/KNOWN_FAILURE_MODES.md](../KNOWN_FAILURE_MODES.md) — troubleshooting
