---
title: "acq-py — Python implementation of acq v1"
description: "Implementation, usage, and verification of the Python acq wrapper"
status: canonical
tier: 2
last_updated: "2026-12-10"
---

# acq-py — Python implementation of acq v1

This directory is the Python implementation of the `acq` wrapper (ADR-0056).
It implements the shared subcommands and all documented
`run`/`create` flags (`--clone` among them) on both backends (msb and sbx).
Some intentional security and UX differences from Bash are documented; for
example, bundled `kit skills` inspection and floating-source lifecycle are
currently Bash-only. Python requires explicit immutable remote pins. For
example, a kit outside the pinned built-in bundle is applied only when its ref
is pinned to a full commit, and a local kit directory is copied into acq's
private cache and checked there before it is applied. ADR-0065 and ADR-0066
record the remaining non-CLI behavioural differences and historical platform
qualification evidence, not a current Tier-3 verdict. A historical
`msb/linux-x86_64` pass does not establish qualification at the current revision:
evidence can be invalidated by source changes, age or backend-version changes.
For the evaluated status, run `python3 -m qualification.gate check` from the
repository root; workflow trust and publication policy are in
[ADR-0062](../docs/adr/0062-live-cross-platform-qualification-matrix-and-transcript.md). See
[qualification](../docs/howto/qualification.md). A waiver is not a qualified pass; this README claims no current platform pass. On macOS and
Linux and ordinary Windows `acq` stay Bash-default during M1 (`ACQ_IMPL` unset
or empty). On Windows, `ACQ_IMPL=python` or the preview-named `acq-python`
launchers select this implementation with the managed runtime the archive
bundles; `ACQ_RUNTIME` names another interpreter (see
[`docs/howto/acq.md`](../docs/howto/acq.md#which-implementation-runs-on-windows)).

> AI-assisted; owner: Bret Mogilefsky.

## Support boundaries

* **Python SBX fresh creation supports the owned `shell` and `opencode` paths.**
  They use acq's v2 base kit and translated mixins. Other agents (including
  `claude` and `codex`) are refused before `sbx create`: their floating built-in
  v3 bases cannot compose with those mixins. A custom image, extra kit or CLI
  downgrade does not bypass that refusal. Existing-sandbox reattach is unchanged.
  This is an implementation boundary, not a live qualification claim; see
  [backend support](../docs/BACKEND_GUIDE.md#known-limitations) and
  [the owned SBX base-kit decision](../docs/adr/0069-sbx-base-kit-is-acq-owned.md).
* **MSB does not install an unbundled agent for you.** Use an image that already
  supplies that agent; selecting MSB alone is not an agent-installation remedy.
* **Legacy/Unicode support is limited, not unrestricted parity.** Updated Bash
  and Python refuse non-ASCII sandbox mutations before target locks or writes.
  Global credential operations that enumerate candidate sandboxes refuse an
  ambiguous candidate set rather than partially processing it. Existing ASCII
  behavior remains supported. Legacy path spellings are retained: there is no
  automatic key migration, alias rename, generation relocation or recreation.
  Read-only diagnostics retain their existing unknown/missing reports; exhaustive
  Unicode state lookup is not claimed. This is not a blanket ban on Unicode
  workspace paths. See
  [the limited legacy transition](../docs/adr/0071-quiescent-byte-key-transition.md)
  for the operation-specific boundaries and operator-managed maintenance policy.

## Layout decision and coexistence plan

The new code lives under `py-acq/` (package `acq_py`, console script `acq-py`);
the language-neutral test corpus lives under `test/vectors/`; the Bash vector
runner is `scripts/run-vectors`. The Python code keeps out of the legacy tree.
The Bash implementation is still maintained beside it, and the `ACQ_IMPL` switch
in `acq` (ADR-0065, described below) selects between the two:

| Path | Legacy | New (Python v1) |
|------|--------|-----------------|
| `acq`, `acq.backends/`, `scripts/*` (except `run-vectors`), `test/bats/` | shipped Bash CLI + suite, still maintained | none, apart from the `ACQ_IMPL` switch in `acq` |
| `py-acq/` | — | Python package + pytest runner |
| `test/vectors/` | — | language-neutral corpus + manifest |
| `scripts/run-vectors` | — | Bash vector runner |
| `.github/workflows/python-vectors.yml` | — | vectors CI lane |

The Python console script is named `acq-py` during coexistence. When the Python
implementation reaches feature parity, the `acq` name transfers to it and the
Bash wrapper is retired (the "cutover" slice). ADR-0059 is explicit that v1
replaces Bash and maintains no coexistence guarantee; this naming defers that
rename so the two can never collide on a user's `PATH`.

The coexistence mechanism (ADR-0065) adds a runtime switch on the repo-root
Bash `acq`: `ACQ_IMPL=python` resolves and execs this Python implementation, so
the two can coexist behind one `acq` name. The Python implementation also has a
distinct, installer-linked identity — an `acq-python` launcher that runs the
managed runtime `python -m acq_py` against `py-acq/src` — so it is resolvable
without ever taking the `acq` name. `version` reports `"impl": "python"` for
unambiguous bug reports.

## Quick start

```text
python -m pip install ./py-acq          # no runtime dependencies
acq-py version --json
```

```text
{"schema_version": 1, "command": "version", "data": {"acq_version": "0.1.0", ...}}
```

Or run from source without installing:

```text
PYTHONPATH=py-acq/src python -m acq_py version --json
```

## The CLI

* `acq-py version` — human version/identity output (ADR-0060): the acq
  version and source revision, the active backend (resolved as for every other
  verb, `--backend` included) with its detected version, and the pinned
  control-plane ref. Read-only: it never applies the version floor, and an
  unknown backend pinned in config.yaml is a warning.
* `acq-py doctor` — human diagnostic output (ADR-0056 §doctor): an overall
  `status` plus a check list, each with a stable `id`, `status`, `message`, and
  optional `remediation`. Checks cover runtime, active adapter, both installed
  backend versions and accepted floors (including MSB's blocked releases),
  MSB host readiness, state and configuration. `ACQ_SKIP_MSB_DOCTOR=1` skips
  readiness. Failed checks remain diagnostic: the command exits zero.
  At a terminal, without `--json` or `ACQ_NO_PROMPT`, doctor offers to save
  the active backend as the default, defaulting to No. MSB repair
  (`msb doctor --fix`) is advice only because it may install software;
  Python never runs that repair or installs software from doctor.
* `acq-py doctor NAME [--json]` — ADR-0030 image diagnostics as the agent user,
  with `HOME=/home/agent`, without secret injection. Reports Nix, devenv,
  direnv, writable directories, sudo and shell startup hooks. Warnings are
  nonfatal; missing sandboxes and failed guest execution return failure.
  JSON retains the same status/check-record envelope.
* `acq-py version --json` and `acq-py doctor --json` (and `acq-py --json version`
  / `acq-py --json doctor`) — the structured-output envelope (ADR-0056 §2):
  `{"schema_version", "command", "data"}` on success,
  `{"schema_version", "command", "error": {"code", "message", "remediation?"}}`
  on failure. One document on stdout; diagnostics on stderr.
* `acq-py backend list [--json]` — detected backends (sbx/msb) with
  `active_backend` plus per-backend `name`/`installed`/`version` records
  (ADR-0056 §2). Read-only: an unknown/unparseable version reports `"unknown"`
  and never fails the query.
* `acq-py backend check NAME [--json]` — the version floor, fail closed
  (ADR-0058): exit `0` when `NAME` is installed and supported, else exit `1`
  with `backend_not_found`, `backend_version_unsupported`, or
  `backend_version_unknown`. No mutation occurs.
* `acq-py create AGENT PATH[:ro] [PATH[:ro]...] [--name N] [--image REF] [--json]` — create a sandbox
  (detached) through the MSB adapter, wait for exec-readiness, and record a
  host-authoritative state record carrying `schema=N` (ADR-0059).
* `acq-py create --recreate NAME [--yes] [--json]` — the security-exception
  recreation (ADR-0035/0059): recreate a sandbox whose read-only trusted-config
  mount is missing. Explicit and consent-gated — a non-interactive run without
  `--yes` refuses with `consent_required`; host records and secrets are
  preserved, only the guest filesystem is lost.
* On msb, `create` applies the same deny-by-default egress policy as the Bash
  acq (`ACQ_NETWORK_TIER`, see `docs/BACKEND_GUIDE.md`). **Upgrade note:** msb
  fixes a sandbox's network rules at create, so a sandbox the Python acq created
  before it applied this policy keeps unrestricted egress through `start`,
  `restart` and `run NAME`. Remove it with `acq-py rm NAME` and create it again
  to apply the policy (`create --recreate` does not cover this case). See
  KNOWN_FAILURE_MODES, "Python acq on msb: Egress Policy Requires Recreation".
* The read-only trusted-config mount (ADR-0035) is msb-only, and POSIX-only. On
  Linux and macOS with msb 0.7.7 or later, create mounts the sandbox's
  host-config directory `:ro` and records `ro_host_config` once `msb inspect`
  and a guest probe confirm it; with an older msb, recreate refuses until msb
  is upgraded. On Windows, msb's filesystem backend was not reviewed for
  read-only enforcement, so acq never asks for the mount there: sandboxes are
  created without it, and `create --recreate` rebuilds a sandbox the same way
  a fresh create would (`"ro_host_config": false`) instead of refusing or
  looping. See KNOWN_FAILURE_MODES §54.
* `acq-py run AGENT PATH[:ro] [PATH[:ro]...] [--name N] [--image REF] [--json] [-- AGENT_ARGS...]` — create (if missing)
  then launch the agent in the foreground; `acq-py run NAME` re-attaches to an
   existing sandbox by name. On MSB, either re-attach form resumes a stopped
   guest under the lifecycle lock, using the same host-mount, credential-bind,
   exec-readiness and guest-mount gates as `start`, before healing, checking
   provider keys or reporting a running state. A failed resume does not launch.
* Stale-sandbox check (ADR-0016, Bash `maybe_offer_bundle_refresh`): when `run`
  re-attaches, acq compares the kit bundle the sandbox recorded (read before
  the re-attach heal) with the pinned one. Exact-ref, local only: no network.
  A `stale` or `unknown` bundle gets a note on stderr. Without a terminal on
  stdin, or under `--json`, the note says how to refresh later (`acq kit update
  NAME`) and the launch goes on. At a terminal acq asks `[y/N]`; only `y`/`yes`
  refreshes (the `kit update` reapply, under the lifecycle lock, after the
  question), and a failed refresh is a warning, never a failed launch.
  `--no-update-check` (on `run`, and accepted on `create` as in Bash) or
  `ACQ_UPDATE_CHECK=0` skips the check; only the value `0` turns it off. This
  question keeps Bash's own gate, which differs from the `configure`,
  first-run and kit-picker prompts: it is asked when stdin is a terminal and
  `--json` is not given, and `ACQ_NO_PROMPT`/`ACQ_NO_PROGRESS` do not suppress
  it (set `ACQ_UPDATE_CHECK=0` for that).
* Clone mode (ADR-0027): `acq-py create|run AGENT PATH --clone`, or
  `ACQ_CLONE=1` (only the exact value `1`, as in Bash), runs the agent on a
  disposable clone of PATH, which must be a git repository root. On msb it is
  the Bash adapter's host-side scratch clone (`msb_clone.py`): the same git
  isolation, the same refusals and messages, the same layout under
  `ACQ_MSB_CLONES_DIR` (else `<state dir>/clones`), so either implementation
  can remove a clone sandbox the other created. On sbx it is
  `sbx create --clone`. Both set `ACQ_WORKSPACE` on every create and
  `ACQ_CLONE=1` under clone mode, the kit contract in BACKEND_GUIDE. The
  result data carries `"clone": true`; `rm` adds `"clone_unfetched": true`
  when it discarded commits the checkout never fetched. A re-attach notes that
  the flag applies only at create; `create --recreate` (Python only) rebuilds
  a clone sandbox, including one Bash created, on its existing scratch clone,
  and refuses when that scratch is missing or damaged. The uncommitted-changes
  note covers staged changes and untracked files only: it never compares file
  content, so no filter can run. Flags can appear between workspace positionals
  on every supported Python version (KNOWN_FAILURE_MODES §95).
* Sandbox names and workspace paths follow the Bash `acq` rules
  (`commands/common.py`). Without `--name`, the name is `AGENT-<slug>`, where the
  slug is the lowercased ASCII letters and digits of the workspace's last path
  component (the root gives `workspace`). An explicit `--name` must match
  `[A-Za-z0-9_-]+` and not start with `-`. Verbs that act on an existing sandbox
  (`stop`, `start`, `restart`, `rm`, `exec`, `attach`, `shell`, `ports`,
  `kit apply|check|update`, `create --recreate`) refuse an empty name, `.`,
  `..`, and names containing `/`, `\` or control characters. A workspace path,
  and the path its symlinks resolve to, must not contain control characters or
  `:` outside the optional trailing `:ro` mount marker. Every extra workspace
  receives the same path and trusted-directory containment checks as the primary.
  Mounts use absolute host paths in the guest (canonicalized on msb); the agent
  starts in the primary. Clone mode applies only to the primary; on msb it
  requires a writable primary. Extra mounts and read-only markers are recorded
  for recreation; re-attach uses the recorded mounts, and removal leaves the
  original directories alone.
  On Windows the colon of a drive letter (`C:\...`) is allowed, because msb's
  `--volume` source accepts it.
* `acq-py ls [--json]` — list sandboxes with `name`/`backend`/`state`
  (ADR-0056 §2). A backend listing that fails makes `ls` fail (`failure`);
  only a successful empty listing reports no sandboxes.
* `acq-py stop NAME [--json]` and `acq-py rm NAME [--json]` — stop (state
   preserved) or remove a sandbox and its record. Both hold the sandbox's
   lifecycle lock before backend checks and teardown, so neither interrupts an
   in-flight create, restart or port publication. Stop retains the existing
   teardown-before-backend-stop ordering, including when the backend stop fails.
* `acq-py start NAME [--json]` and `acq-py restart NAME [--json]` (msb only) —
  resume a stopped sandbox (`restart` stops it first; a failed stop only warns),
  under the sandbox's lifecycle lock. `msb start` gets the sandbox's bound
  secrets from the acq store in its environment only (msb keeps no value across a
  stop); a recorded binding with no readable value is refused before anything
  starts. While the sandbox is stopped, the host-side read-only trusted-config
  mount record is checked when the record requires it, and a secret stored while
  stopped is bound with `msb modify` before `msb start` runs. Once the guest is
  exec-ready, the guest read-only probe runs (revoking newly added bindings on
  contradiction) and the kit set (the recorded agent, image and `.kits`
  refs) is re-applied so kit startup runs again (ADR-0017). Any failure after
  the start says the sandbox is running and exits 1. On sbx both fail with
  `unsupported_capability` and point to `acq run NAME`.
* `acq-py [--json] exec NAME -- CMD...` — run a command non-interactively inside
  a sandbox as the unprivileged `agent` user; the child's exit status is acq's
  exit status (ADR-0056 §1). In `--json` mode the child's stdout is routed to
  stderr and one success envelope carrying `exit_code` is emitted on stdout.
  acq's own flags go before `NAME`: everything after it, including `--json` or
  `--backend`, is the guest command.
* `acq-py attach NAME [--json]` — attach to an existing sandbox, launching the
  recorded agent. The agent is read from host-authoritative state only; there is
  no agent-to-shell fallback (ADR-0056 §48). The non-interactive contract is
  deterministic: fail closed on a missing sandbox or a missing/unreadable host
  record, propagate status.
* `acq-py shell NAME [--json]` — open a shell in a sandbox: on msb the agent
  user's passwd shell as a login shell, on sbx `bash`.
* Sessions: when stdin is a terminal, `attach`, `shell` and `run` give the
  session a PTY (`msb exec -t`, `sbx exec -it`) and pass the host's `TERM` and
  `COLORTERM`; without one there is no PTY. Every session (`exec` too) gets
  `HOME=/home/agent` and the host git identity (`GIT_AUTHOR_*`,
  `GIT_COMMITTER_*`, and `EMAIL` or the global `user.email`). The host global
  identity helper (`src/acq_py/commands/session.py`) reads Git config with
  `--global --includes`: unconditional includes in `~/.gitconfig` or
  `$XDG_CONFIG_HOME/git/config` (or the file named by `GIT_CONFIG_GLOBAL`) are
  followed; the legacy Bash helper still omits includes. Git evaluates repository
  conditions such as `includeIf gitdir` and `onbranch` in **acq's host current
  working directory**, not the sandbox's target workspace. A `gitdir` condition
  can therefore match when acq is invoked inside that host repository, but not
  when invoked elsewhere. Repository-local config is still excluded, so
  `hasconfig:remote.*.url` cannot match a remote held only in `.git/config`.
  Clone mode separately preserves the source checkout's effective
  repo-local identity in the scratch clone (see
  [clone mode](../docs/BACKEND_GUIDE.md#disposable-primary---clone)); this global
  read does not replace that behavior. On msb, `attach`,
  `shell` and `run` also get `SHELL`, with or without a PTY; sbx templates set
  their own. `SSH_AUTH_SOCK` is passed only when the sandbox records a forwarded
  ssh-agent socket, never the host's own (see "Host ssh-agent forwarding" below). A child killed by signal N gives exit
  status `128+N`. Ctrl-C goes to the child rather than killing it; when the
  child dies of a Ctrl-C that acq received too, acq dies of SIGINT as well, so a
  calling shell loop stops, and under `--json` no envelope is printed. A SIGINT
  sent only to the child gives an ordinary `130` with the envelope. A SIGTERM
  or SIGHUP sent to acq during a session is passed on to the child, which has
  ten seconds to exit before acq kills it; acq then exits `128+N` with no
  envelope, so the session never outlives acq holding the terminal. On Windows
  a Ctrl-Break reaches the child from the console itself; acq gives it the same
  ten seconds and exits `149` (SIGBREAK is 21), again with no envelope. A
  forced kill of acq on Windows (`taskkill /F`, End task) runs no handler, but
  the session runs in a Job object that closes with acq, so the session and
  what it started end too (KNOWN_FAILURE_MODES §85).
* Flag position: acq's own flags (`--json`, `--backend NAME`) may go anywhere
  before `--` for most verbs, so `acq ls --json` and `acq attach box --json`
  work. Only two places are strict: after the `exec` sandbox name, where tokens
  are the guest command (and `acq exec NAME --json -- CMD`, with nothing but
  acq flags before `--`, is refused as a usage error), and after a passthrough
  verb, where everything is forwarded to the backend.
* `acq-py cp SRC DST [--json]` — copy between a native host path and a POSIX
  guest path. Exactly one side is a `NAME:/guest/path` reference; host and guest
  types stay distinct (ADR-0056 §4). The host side is forwarded verbatim to the
  backend, which resolves it natively on the host, so a UNC/network host path
  (`\\server\share\...` / `//server/share/...`) is accepted the same way a
  plain-drive path is — consistent with the UNC workspace mount (ADR-0029).
  The `msb copy` status is preserved.
* `acq-py ports NAME [--json]` — report a sandbox's *declared* host/guest port
  mappings with origin (`create` for a create-time `-p` mapping, `post-hoc` for
  a tunnel `ports --publish` opened), never listener health (ADR-0056 §2). A
  failed or unreadable `msb inspect` fails closed rather than reporting an empty
  list (ADR-0056 §48).
* Published ports (ADR-0014, ADR-0034, `acq_py/publish.py`). On msb, every
  kit's `publishedPorts` become `msb create -p HOST:GUEST` flags, unioned by
  guest port (last wins). A kit port with no `host:` gets a free loopback port
  chosen per sandbox (20000-59999, probed by connecting to `127.0.0.1`), so two
  sandboxes from one kit do not collide. `create`/`run` `--publish HOST:GUEST`
  (repeatable, `--publish=HOST:GUEST` too) overrides a kit's host port for that
  guest port, or publishes a guest port no kit declares, with a note. Values
  follow the Bash rules: both sides, digits only, no leading zero, 1..65535,
  one host port per guest port; a bad value is `validation_failed` (exit 1)
  and creates nothing. A requested host port that is in use, or requested
  twice, fails the create: acq never substitutes another port. When the probe
  cannot tell (neither a connection nor a refusal), the port is published with
  one note. On sbx, `--publish` is refused with `unsupported_capability`,
  because sbx picks the host port itself. It is create-time only: a re-attach
  (`run AGENT` on an existing sandbox, `run NAME`) notes that it is ignored, and
  `create --recreate --publish` is a usage error. A recreate prefers the host
  ports the old guest had, for guest ports an applied kit still declares with
  its host side open; a preferred port that is busy by then (the old guest is
  removed first) gets a free one with a warning, a kit-pinned host port is
  never overridden, and a mapping no kit declares any more is dropped. A recreate
  returns to a kit-pinned host port even if the original create overrode it
  with `--publish`. The create/run JSON carries `ports`.
* `acq-py ports NAME --publish HOST:GUEST [--json]` (ADR-0015) — on msb, open a
  tunnel to a running sandbox: an acq-managed ed25519 key under
  `ACQ_STATE_DIR/ssh` (made with `ssh-keygen` once, authorized with `msb ssh
  authorize` on every publish), `msb ssh serve` on a loopback port, and an
  OpenSSH `-L` forward with Bash's options (only the acq key, no user ssh
  config, no interactive auth), plus a host key pinned per sandbox
  (`HostKeyAlias=acq-msb-NAME`) rather than per ephemeral serve port. A host
  port already in use, or asked for twice, is refused before anything starts.
  Both run in the background; acq checks that each stayed up and that the host
  port listens, and records them in `ACQ_STATE_DIR/ports/NAME.pids` in the
  Bash format, so either implementation lists and tears down what the other
  opened. `stop`, `restart` and `rm` stop them, but only a recorded process
  whose command matches its serve port or forwarding mapping (Linux:
  `/proc/PID/cmdline`; macOS: `ps -o command=`; Windows checks only the process
  image name), so a process id reused by an unrelated program is left alone.
  A live process that fails the check is left running with a note that it is
  no longer tracked; one acq cannot check is skipped with a note. Each repeated `--publish` is opened, all or nothing (Bash kept only the
  last); values are checked first, and a `--publish` with no value is refused
  rather than read as a listing. On sbx the values go to `sbx ports NAME
  --publish=V` verbatim and its status is kept, except that a value binding a
  non-loopback host address is refused. Needs the OpenSSH client (`ssh`,
  `ssh-keygen`) on the host.
* `acq-py secret set (-g | SANDBOX) SERVICE [--host HOST --env ENV] [--json]` —
  store a secret in the acq secret store, which is shared byte for byte with the
  Bash `acq` (`acq_py/secretstore.py`: macOS keychain, `secret-tool`, Windows
  DPAPI, or a 0600 file that is never used on Windows), then feed it to the
  backend on its stdin. The value never appears in argv or output; the success
  envelope reports `scope`/`scope_kind`/`service`/`value_state` only (ADR-0056
  §secret set; `scope_kind` is described below).
  A scope-less `secret set` is a usage error (ADR-0056 §48 drops scope-less
  secret set). An empty or whitespace-only value, a value with a newline or tab
  (after one terminal newline, plus a CRLF `\r`, is stripped), or input that is
  not valid UTF-8 is a `validation_failed` failure (exit 1) and nothing is
  stored. Service and sandbox names must match `[A-Za-z0-9_-]+` and not start
  with `-`; a sandbox named `global` is a sandbox scope. `--host`/`--env` record
  a custom endpoint and must be given together (`--host` alone works for a
   service with a known env var).
   Credential env names are uppercase identifiers (`[A-Z][A-Z0-9_]*`), but must
   not configure the host process that reads the credential. The `ACQ_`, `MSB_`,
   `SBX_`, `XDG_`, `LD_`, `DYLD_`, `PYTHON`, `GIT_`, `BASH_`, and `LC_` namespaces
   are reserved, as are standard shell, identity, locale, temporary-directory,
   Windows process-path, proxy, and certificate-trust controls (for example
   `PATH`, `HOME`, `SHELL`, `LANG`, `COMSPEC`, and `HTTPS_PROXY`). This policy
   also covers provider-credential pins and inherited MSB binding records.
   Safe custom names such as `API_KEY` and `OPENCODE_GO_API_KEY` remain valid;
   `USAI_API_KEY`, `GITHUB_TOKEN`/`GH_TOKEN`, and `GITLAB_TOKEN` remain valid for
   their respective services. Invalid credential names fail before injection;
   ordinary inherited host configuration is not removed or rewritten.
  **On sbx:** only sbx's built-in services (`anthropic`, `github`, `gitlab`,
  `google-cloud`, `openai`, `aws`, `azure`) go through `sbx secret set
  [--sandbox S] SERVICE`. Every other endpoint is a custom secret bound to its
  hosts and env var with `sbx secret set-custom [--sandbox S] --host H… --env E
  --value-stdin`, which needs sbx 0.51.0 or newer (older fails with
  `backend_version_unsupported` before anything is stored): `usai` (bound to
  `api.gsa.usai.gov` as `USAI_API_KEY`), a provider pinned with `acq
  provider-credential set` (every pinned host), and any explicit `--host`, built-in
  names included. A service that is neither is refused with `validation_failed`,
  since sbx would store it and never inject it. An entry sbx already holds for that
  scope is refused too (sbx would prompt to overwrite and eat the piped value).
  **Typing a secret:** on a terminal the value is read with echo off after a
  prompt on stderr. Under Git Bash/mintty, native Windows Python sees a pipe
  rather than a console, so typed input cannot be hidden: acq refuses with
  `validation_failed` before prompting, reading, storing, or feeding the value.
  Use a native Windows console (PowerShell or cmd, including in Windows Terminal;
  a Git Bash tab is still mintty), or explicitly pipe the value from a trusted
  source or redirect a protected UTF-8 input file on stdin. Do not put a literal
  secret in a command or shell history. Ordinary input pipes/files remain
  accepted when positively classified, even when launched from Git Bash; failed
  handle or pipe-name inspection refuses before reading. The stdin handle
  identifies the terminal, not the shell name. Simulated Windows tests are not live native
  Windows qualification; native-console input still needs live verification.
* `acq-py secret import [SERVICE] [-g | SANDBOX] [--all] [--force] [--dry-run]
  [--json]` — copy known tokens from the host environment (`USAI_API_KEY`,
  `GITHUB_TOKEN`/`GH_TOKEN`, `GITLAB_TOKEN`, registered provider KEY_ENVs) into the
  acq secret store, as Bash `acq secret import` does. Needs no backend.
  Interactive by default (asks per service on a terminal, skips otherwise);
  `--all` never overwrites, `--force` does, `--dry-run` writes nothing.
* `acq-py secret rm (-g | SANDBOX) SERVICE [--accept-unconfirmed NAME[,NAME]]
  [--json]` — remove a secret. An absent secret fails closed with the
  `secret_missing` code; a backend that cannot answer fails closed with its
  accurate code (`backend_not_found`/`failure`) and never deletes (ADR-0058).
  On msb the secret is first unbound from every sandbox acq recorded as holding
  it, and swept best-effort from sandboxes acq has no record for (created by the
  Bash `acq` or by `msb` directly). If a binding cannot be removed, or an
  unrecorded sandbox cannot be confirmed unbound, the secret is kept and the
  command fails with `unbind_failed`, naming the sandboxes.
  `--accept-unconfirmed NAME[,NAME]` (msb only) accepts the named unrecorded
  sandboxes staying unconfirmed after a real remove failure or an unresolved
  endpoint mapping (removing an absent variable succeeds in msb): the removal
  then succeeds, the JSON data lists them under `unconfirmed`, and a note on
  stderr says they may still hold the binding. It never covers a recorded
  binding that failed.
  On sbx a built-in is removed by name and a custom secret by the placeholder
  found for its env var (`sbx secret rm --placeholder P -f`); a single bare token
  is a raw placeholder. Every sbx removal passes `-f` with stdin closed, so sbx's
  confirm prompt never waits unseen.
* `acq-py secret ls [(-g | SANDBOX)] [--json]` — list secrets with
  `scope`/`scope_kind`/`service`/`value_state` (set/unset) only, never a value
  (ADR-0056 §2 secret ls required data). On sbx a custom secret is listed by its
  env var. An unreadable, wrong-shape document, or wrong-shape *entry* fails closed
  with `secret_unreadable` — never silently dropped (ADR-0058, ADR-0056 §48).
* **`scope_kind`** (added alongside `scope` in the `secret set`/`rm`/`ls`/`import`
  JSON; `scope` itself is unchanged): `scope` reads `global` both for the global
  scope and for a sandbox named `global`, so `scope_kind` says which: `global` or
  `sandbox`. `secret ls` can also report `unknown` where the backend's own listing
  cannot tell: sbx's `secret ls --json` labels both scopes `global`, so once sbx
  has a sandbox named `global` such an entry is `unknown`; a legacy dotted
  acq-store key (`scope` `?`) is `unknown` too. On sbx, `secret has`/`rm` and
  `secret set`'s existence check fail closed where they would need to tell those
  two scopes apart (a native entry is still removed, by an argv that names the
  scope). Rename such a sandbox to avoid the ambiguity.
* `acq-py secret has (-g | SANDBOX) SERVICE` — a silent predicate (ADR-0056):
  exit `0` when the secret is present, `1` when absent, `2` on a usage error. On
  sbx "present" means sbx can inject it: a built-in by its native entry, any other
  service by its custom secret's env var (`usai` by `USAI_API_KEY`), and a sandbox
  scope falls back to the global entry sbx also injects there. It
  prints nothing on stdout, even with `--json`. A backend that cannot answer (an
  unsupported backend, or a query failure) still exits `1` with stdout silent but
  announces a diagnostic on stderr so "cannot check" is not a silent false
  "absent".
* Any other subcommand is forwarded verbatim to the active backend binary with an
  announced stderr notice, preserving its exit status (ordinary-user story 9 in
  `docs/spec/acq-v1.md`).
  Everything after the verb is forwarded, so acq's `--json`/`--backend` must
  come before it.
* Exit codes (ADR-0056 §1): `0` success, `2` usage, `1` operational. A
  well-formed command acq cannot carry out (for example `doctor NAME` while no
  backend adapter is present) fails closed with exit `1` and the
  `unsupported_capability` code (ADR-0058). The lifecycle verbs add
  `sandbox_not_found`, `sandbox_exists`, `validation_failed`, and `timeout`; the
  secret verbs add `secret_missing`, `secret_unreadable` and `unbind_failed`; the state-migration
  slice adds `state_schema_unsupported` (a newer/unparseable/`min_reader`
  record), `migration_locked` (the migration lock was held by a concurrent
  invocation), `migration_failed` (an atomic record migration could not verify),
  and `security_exception` (a sandbox missing its read-only mount).
  `exec`, `attach`, `shell`, `cp`, and passthrough preserve the child/backend
  exit status rather than acq's own `0`/`1`.

## configure (ADR-0031)

`acq-py configure` ports the Bash `acq configure`. It first prints the current
settings (to stderr, in the Bash layout). At a terminal it then asks the Bash
questions with the Bash defaults (opt-in kits, the GitHub-token scoping default,
the provider kit) and writes the same three `config.yaml` keys through
`acq_py/config.py`: `extra_kits`, `scope_github_token` and `provider_kit`. Other
keys, including unknown ones, are kept. Without a terminal (or with
`ACQ_NO_PROMPT`, `ACQ_NO_PROGRESS` or `--json`) nothing is written; `--json`
lists each setting as `key`, `value`, `source` and `honoured_by_python`.

The Python acq reads all three keys at `create` and `run`, with Bash's
precedence, so `--json` reports `"honoured_by_python": true` for each:

* **`extra_kits`** is used unless `ACQ_EXTRA_KITS` is set and non-empty, or the
  create-time picker (below) changes it for one sandbox; `--kit` refs are added
  after any of them. An unknown name in `extra_kits` stops the create.
* **`provider_kit`** is the provider kit unless `--no-provider-kits` is given or
  `ACQ_PROVIDER_KITS` is set (an empty value selects no provider kit). The flag
  wins over both and needs no provider credential. The create records which of
  these applied (`provider_selection` and `provider_kits`, as Bash records them),
  and `start`, `create --recreate` and `kit update` use that record instead of
  the selection current at the time, so a sandbox created without provider kits
  never gains a provider key or kit later. A sandbox with no recorded selection
  (one from before acq recorded it) uses the current selection; Bash uses the
  default selection there. Records the Bash acq wrote are carried over by the
  state migration.
* A kit the built-in bundle does not hold (every catalog extra kit, a provider
  kit from a registered source) is fetched at its pinned commit (see "Kits
  outside the bundle" below), and a local kit directory is copied and checked
  first. A ref not pinned to a full commit is refused at create and needs the
  Bash acq (`ACQ_IMPL=bash`). `--json` marks these two settings
  `"python_applies": "pinned-only"`.
* **`scope_github_token`** is the default answer (`yes`, `y` or `Y` mean yes)
  to the per-sandbox GitHub-token prompt (ADR-0013). Before a new sandbox is
  provisioned, and when `run` re-attaches, acq checks the workspace for GitHub
  repositories. If it finds some and the sandbox has no token of its own, it
  says so on stderr and asks "Scope a GitHub token for this sandbox now?". A
  yes runs the `github-scope` steps; it stores the token before the create, so
  msb binds it. Declining, an empty token or a multi-owner workspace never stops
  the create.

  Without a terminal on stdin, both implementations print only the
  `acq github-scope SANDBOX PATH` command to run later. Python also does that
  under `--json` (stdout stays one document), and at a terminal when
  `ACQ_NO_PROMPT` or `ACQ_NO_PROGRESS` is set. That last case is the one
  difference from Bash, which then takes the configured answer without asking
  and, on `yes`, reads a token from the terminal. Python never reads a token
  while prompts are off.

Deliberate differences from Bash:

* **Schema marker.** A `config.yaml` that Python creates starts with `schema: 1`
  (ADR-0059); Bash's writer never adds it. An existing file is changed only in
  the keys written, and only after the forward migration, which runs just before
  the first write (so cancelling leaves a legacy file untouched) and refuses a
  newer schema up front.
* **Offline provider list.** The provider-kit picker offers the shipped default
  and the provider kits Python already knows about (the control plane's, and any
  a registered source is known to publish). It never fetches a kit source, so it
  can list fewer kits than Bash, which fetches every trusted source.
* **Layer reporting.** The report shows the value Python would use, with its
  layer: `--backend` (flag), `ACQ_BACKEND`, `ACQ_EXTRA_KITS`, `ACQ_PROVIDER_KITS`
  and `ACQ_PROVIDER_CREDENTIAL_BINDINGS` (env), the config, or the default. Bash
  shows only `config.yaml`. Kit sources and provider-credential bindings come
  from Python's own registries, and each binding carries its own layer. The
  human report marks a flag or env value with `[from X]`. Shared settings match
  Bash line for line, plus a Python note that extra and provider kits apply only
   from the built-in bundle or pinned to a commit. Bash local collections now use
   the unified typed source registry; Python does not import this format and
   reports that sources require explicit Python registration. Userinfo in a kit ref
  (`https://user:token@host`) is shown as `***@host`.
* **Stricter failures.** A `config.yaml` write that fails exits 1 (Bash ignores
  it), a malformed `ACQ_PROVIDER_CREDENTIAL_BINDINGS` is `validation_failed`, and
  an unknown `--backend` is a usage error. Ctrl-C exits 130; SIGTERM and SIGHUP
  restore the terminal and exit 128 plus the signal number.
**First-run offer** (Bash `maybe_first_run_configure`). Before a new sandbox is
created (`create`, or `run` creating one) and while there is no `config.yaml`,
acq says it looks like a first run and asks "Configure extra kits and token
scoping now? [Y/n]". Yes (or Enter) runs the `configure` flow above and the
create goes on; no writes `backend: <the resolved backend>`, so the offer is
not repeated. It is asked only where configure's prompts are: stdin a terminal
(a real console on Windows), `ACQ_NO_PROMPT` and `ACQ_NO_PROGRESS` unset, and
never under `--json`. Unlike Bash, `create` of a sandbox that already exists
does not ask (it is refused anyway), and an interrupted configure (Ctrl-C, or
SIGTERM in key mode) stops the create.

**Create-time kit picker** (Bash `create_time_kit_picker`). Right after that
offer, a new sandbox gets the checkbox list of `configure` ("acq: extra kits
for this sandbox (defaults from 'acq configure'):"): the built-in kits frozen,
the opt-in kits checked as `extra_kits` says. The choice replaces the
configured extra kits for this sandbox only: nothing is written to
`config.yaml`, and the sandbox records the kits it got, so `start`, `restart`,
`kit update` and a re-attach heal keep them. Unchecking everything creates it
with no extra kits; `q` (or Esc) keeps the configured ones. Same conditions as
the offer, and also not when `ACQ_EXTRA_KITS` is set (it wins, as in Bash), nor
when `extra_kits` names an unknown kit (the create then refuses it, as Bash
does before its picker). `--kit` refs are added either way. Unlike Bash, it is
not shown for a `create` of a sandbox that already exists.

## State migration (ADR-0059)

acq owns migration of acq-hosted state records; backend-native state is never
migrated, and guest-writable state is never trusted. Before any mutating verb,
acq runs a synchronized forward-migration pre-step under an exclusive OS advisory
lock (`flock`/`fcntl` on POSIX, `msvcrt.locking` on Windows) that auto-releases on
crash: legacy v0 records migrate forward in place, a single tree-level generation
marker is written LAST so a partial migration is resumable, and a newer or
unparseable record (or a reader below a record's `min_reader`) is refused with a
stable code. Each record migrates atomically and non-destructively until
verified. Read-only diagnostics (`ls`, `doctor`) report rather than migrate.

The version floor is checked against the program the adapter actually runs, so
an `ACQ_MSB_BIN`/`ACQ_SBX_BIN` override is probed with `--version`/`version` and
refused before any mutation when it is below the floor. Detection and the
reported version are overridable for reproducible, offline tests:
`ACQ_SBX_INSTALLED`/`ACQ_MSB_INSTALLED` (`"0"`/`"1"`) and
`ACQ_SBX_VERSION`/`ACQ_MSB_VERSION` (a forced version string). `"0"` (force
absent) is honoured everywhere; `"1"` and a forced version are honoured only
while that backend's `ACQ_*_BIN` is `__stub__`, so they can never skip the floor
for a real binary.

## Managed runtime (ADR-0060)

**Supplier (settled):** Python.org embedded on Windows; python-build-standalone
install-only archives on macOS and Linux. An IT-approved base interpreter is the
optional per-fleet fallback. `acq_py/runtime.py` resolves the runtime to use and
never downloads one; acquisition (download + checksum + provenance) belongs to
release automation. `scripts/stage-posix-runtime` and
`scripts/stage-windows-runtime` verify pinned supplier archives and retain their
notices. `scripts/assemble-release` adds source, launchers, backend files and the
wheelhouse, and bakes the version and source revision into `_build_info.py`.

`.github/workflows/build-assets.yml` builds four nonpublishing fixture archives,
wheelhouses, `provenance.json` and `SHA256SUMS`, and verifies offline installs
on Linux and Windows (macOS arm64 on dispatched or reusable workflow runs).
It uploads workflow artifacts only; the package-version-plus-`rc.0` identity
is not a publishable Python RC. Stable Bash jobs in
`.github/workflows/release.yml` do not call the Python builder, and there is no
integrated Python signing/publication path through that workflow. The optional
signing scaffold remains inactive. Real preview publication requires separate
maintainer approval of source, bytes, signing and native evidence; see
[release gate setup](../docs/howto/release-gate-setup.md).

**Patch cadence (PROPOSAL — pending developer decision, not yet settled):**
re-verify and re-pin the managed runtime and dependency wheelhouse on the
existing quarterly review cadence (the same cadence that governs re-verifying
backend patterns and Tier-3 transcripts), with an immediate out-of-band patch
for any critical/high CVE affecting the bundled CPython or wheelhouse. The
developer is the decider here; this proposal is flagged rather than adopted.

## Built-in kit bundle

The built-in kits (the four support kits and the `opencode` agent kit) ship as
package data in `src/acq_py/kitbundle/`, a byte-exact copy of the Patterns
control plane at `CONTROL_PLANE_REF` (`src/acq_py/kits.py`, equal to
`PATTERNS_KIT_REF` in `acq.backends/common.sh`). `kitbundle/MANIFEST.json`
records the ref and each file's git blob id and size; `upstream_mode` is
informational. `src/acq_py/kitspec.py` parses and selects kits from it, so acq
never fetches a built-in kit during ordinary operation (ADR-0060).

On msb, acq applies each kit itself (`src/acq_py/kit_msb.py`). On sbx,
`src/acq_py/kit_sbx.py` translates each kit into an sbx-v2 kit directory under
`<state>/sbx-kits/` exactly as Bash `kit_translate_to_sbx` does, adds the host
git identity kit and a startup-barrier kit, and passes them all to
`sbx create --kit`; create then waits for the barrier. Until it is seen the
state record says `kits_unconfirmed`, and every verb that attaches refuses the
sandbox, so a create that times out or is interrupted and cannot remove the
sandbox never leaves it attachable. Translated kits are named by content and
shared between creates; unused ones are pruned after a week. `acq kit apply` and
`acq kit update` on sbx use `sbx kit add`, which sbx 0.38 and later refuse for
kits with startup commands, so those report that the sandbox must be recreated.
`py-acq/tests/test_kit_sbx.py` compares the translator's output with Bash's,
file by file.

### Kits outside the bundle

A kit the bundle does not hold (an opt-in catalog kit from config `extra_kits`,
a remote `ACQ_EXTRA_KITS` or `--kit` ref, a provider kit from a registered kit
source, or `acq-py kit apply NAME KITREF`) is fetched by
`src/acq_py/kit_fetch.py`, a port of Bash `kit_translate_fetch` with the same refusals and some stricter ones:

* Only `git+https://HOST/PATH#ref=SHA&dir=DIR` is fetched, and `SHA` must be a
  full 40-hex commit id. A branch or tag name is refused with
  `kit_ref_not_pinned` (Bash fetches it unverified). So are URL userinfo
  (`credential-bearing kit URLs are not allowed`), plain `http`, percent
  escapes, and a `dir=` that is absolute, contains `..` or uses a character
  outside `[A-Za-z0-9._/-]`. Like Bash, it refuses first, without naming the
  ref, a query string before the `#` and a `#` part other than one `ref=` and
  one `dir=` with values in `[A-Za-z0-9._/-]`, at input (`--kit`,
  `ACQ_EXTRA_KITS`, `ACQ_PROVIDER_KITS`, `kit apply`) as well as at the fetch.
* A local kit directory (Bash reads it in place) is copied into the same
  private cache first, and every check runs on the copy, so a change to the
  directory during the checks cannot reach the sandbox. The copy follows no
  link: a link in the kit is copied as a link and must resolve inside the copy
  (on Windows a link or junction in a local kit is refused outright), and
  anything but files, directories and links is refused, as is a tree of more
  than 10000 entries, 256 MiB or 64 levels of directories. On Windows each
  copied file's real path (`GetFinalPathNameByHandleW`) must lie under the kit.
  A regular file with more than one hard link is refused, as in Bash (make a
  plain copy of the kit, for example with `cp -R`). A directory that does not
  exist is `validation_failed`. The copy is named by its content.
* The commit is fetched into a bare repository and must be exactly the pinned
  one; the kit is checked out from that commit's tree with a private index, and
  no symlink in it may resolve outside the kit. Only a neutral `hybrid/v1` kit
  with a plain `name:` is applied. **Accepted gap:** sbx-native kits are
  refused with `unsupported_capability`; use `ACQ_IMPL=bash` for those. The
  checked loader and translator validate neutral fields only. Passing an
  arbitrary native spec through that path would leave its native payload
  references unchecked; a separate native validation path is needed before
  supporting passthrough without weakening neutral-kit validation.
* `kit apply NAME KITREF` accepts local directories and pinned remote refs on
  both backends, using the same checked private copy as create. It performs no
  create and stages no create-time startup script on msb. External applies leave
  the built-in agent selection record intact and can be repeated; install
  markers still belong to the adapter. The JSON success envelope retains
  `sandbox`, `backend`, `kit` (the input ref), `entrypoint` (empty if undeclared),
  `applied: true` and `action: applied`. Sbx retains its recreate refusal for
  startup-bearing kits.
* On msb, neutral `volumes:` entries become `--mount-named` disk flags or
  `--tmpfs` flags at create, as in Bash (ADR-0023). The existing neutral parser
  drops unsafe or non-normalized guest paths, invalid types, missing sizes,
  nonportable sizes and zero sizes. Disk names combine the sandbox name, guest
  path slug and POSIX CRC; disks live in msb's own volume store, with no
  arbitrary host bind path from the kit. The last declaration for each guest
  path wins, in its final position. After confirmed sandbox removal, cleanup
  removes derived volumes by the same prefix as Bash, with the same documented
  prefix overlap for sandbox names such as `web` and `web-2`. Mid-life apply
  emits Bash's two-line CREATE-time-only notice and skips the volume mounts.
* An existing `.kits` record is authoritative even when its extras list is
  empty: later heals and updates ignore live `ACQ_EXTRA_KITS` and configured
  extras. With no record, live extras still apply. The current Bash loader
  retains live extras for an empty record, despite its authoritative-record
  comment; Python clears them so an explicit empty selection stays empty.
  Python also keeps recording **configured** extras alongside env/CLI extras.
  This preserves the complete create-time selection across restarts and config
  changes, preventing an installed kit's startup or environment from silently
  disappearing. Python records the resolved selection rather than only the
  env/CLI input variables. Bash's writer serializes `ACQ_EXTRA_KITS` and
  `ACQ_CLI_KITS`; its config/picker path may fold configured refs into those
  variables before writing. Python deliberately keeps configured refs explicit
  in the record regardless of that input path.
* git is resolved to an absolute path, runs with `GIT_DIR` and the other
  redirecting variables removed, without prompts, with stdin closed and under
  `ACQ_KIT_FETCH_TIMEOUT` (default 120 s). The first attempt reads no git
  config files and may use only https (`GIT_ALLOW_PROTOCOL`, never wider than
  one the user set); only if it fails is it retried with the user's config (for
  a credential helper or a URL rewrite, which may lead to another transport such
  as an ssh mirror; the commit is still checked against the pin). Neither
  attempt runs a git hook from the user's config. git's own messages are never
  shown.
* Any failure, including a network failure, refuses the create (or the heal)
  before anything is created, on both backends; sbx is only ever given acq's
  translation of the kit, never the ref.
* A verified commit is kept under the backend's kit cache (`ACQ_MSB_KIT_CACHE`,
  `ACQ_SBX_KIT_CACHE`; by default `$XDG_CACHE_HOME/acq/kits` and
  `.../acq/sbx-kits`) in a private `py-fetch/` directory, so later commands,
  such as the heal on `start`, reuse it offline. Bash fetches again in every
  process.

A fetched kit's egress allowlist on msb is read from its own spec, as Bash
reads every kit's; the built-in kits keep the vetted table in `kits.py`. A
fetched provider kit's facts face the same pin check as the bundled one's, so a
kit cannot choose where a stored key is sent. Tests never use the network: the
test configuration lets git use only its `file` transport, and
`py-acq/tests/test_kit_fetch.py` fetches from a local bare repository.

Provider-role kits (`usai-provider`) are handled by `src/acq_py/provider_input.py`.
Before any create (and before `create --recreate` removes the old guest) acq
checks each selected provider's facts against its pin and checks that a key is
available: on `msb`, a key exported in the host environment is accepted and
bound when no stored value resolves (the store takes precedence, matching
Bash), while on `sbx` (which snapshots its own proxy table) a key must be
stored (on a terminal acq prompts and stores one; otherwise it fails closed
with `secret_missing`, naming `acq secret set -g <providerId>`). Python remains
stricter than Bash on host pinning: a provider with no pin (other than the
shipped `usai` trust anchor) is refused even if a host was recorded earlier
(see `docs/KNOWN_FAILURE_MODES.md`, sections 56 and 97). The provider-input generation is
staged before the create, mounted read-only and named by `ACQ_PROVIDER_INPUT_ROOT`
for OpenCode's renderer, and published as `current` only once the create
succeeded. On msb it is mounted with `--volume HOST:GUEST:ro` where msb can
enforce a read-only mount. On sbx it is an extra workspace `PATH:ro` placed after
the primary workspace (sbx mounts it at the same path in the guest), as Bash
does; a generation for a create that failed is discarded only once `sbx ls`
confirms no sandbox can be mounting it. Neither backend stages or mounts it on
Windows yet (sections 54 and 55); the facts are still recorded for the key check.
Where a generation is published on Windows, `current` is written as the pointer
file the Bash acq writes there, not a symlink (section 61). Before
`run` attaches, each recorded provider's key is probed from inside the guest
(`provider_auth_failed`, `provider_unreachable`). Tests that create msb
sandboxes use the `provider_key` pytest marker, which stores a throwaway usai
key; the stubs answer the probe from `ACQ_MSB_STUB_PROBE` / `ACQ_SBX_STUB_PROBE`.

To bump the pin, change both refs, then regenerate the bundle and commit it
with the bump:

```sh
scripts/refresh-kitbundle                    # reads the pinned tree through `gh api`
scripts/refresh-kitbundle --checkout DIR     # or from a Patterns clone that has the pin
python -m pytest py-acq/tests/test_kitspec.py -q
```

The tests check the bundled files against the manifest and the refs against
each other. The networked pre-commit job (`.github/workflows/pre-commit.yml`)
also runs `scripts/refresh-kitbundle --check` against its checkout of Patterns
at the pin, which fails when any manifest blob id differs from
`git ls-tree -r <ref>`.

## Host ssh-agent forwarding (ADR-0021)

On msb the host ssh-agent is forwarded into the guest whenever the host
`SSH_AUTH_SOCK` names a socket, as in Bash (unset it to opt out; there is no
flag). `src/acq_py/ssh_agent.py` ports the Bash pieces:

* at create, `msb create --vsock LINK:3552/stream`, where `LINK` is
  `$ACQ_STATE_DIR/msb/ssh-agent/<name>.sock` (or `h<cksum>.sock` when the path
  would not fit a socket address), a symlink to the agent socket's real path; a
  name outside `[A-Za-z0-9_-]` routes the raw path with a warning.
  `ACQ_FORWARD_HOST_SOCKETS` adds other host sockets by their real path. msb
  older than 0.6.9 gets a warning and no route;
* agent-user kit commands get `SSH_AUTH_SOCK=/home/agent/.acq/ssh-agent.sock`
  while the forward is wired; after the kits, the in-guest `socat` bridge starts
  (a guest without `socat` gets a warning), the guest path is recorded in the
  `ssh-auth-sock` host-config key that every session reads, and `ssh-add -l`
  in the guest checks that the agent answers;
* `start` and `restart` restart the bridge from that key after resuming; their
  heal, a `run` re-attach to a running sandbox and `kit update` re-drive the
  forward when the host requests one and `msb inspect` shows the route. The link
  is re-pointed at the current `SSH_AUTH_SOCK` before each bridge start, so a
  route survives the host agent moving;
* with `SSH_AUTH_SOCK` unset, `start`, `restart` and a `run` re-attach
  disconnect the forward (the link and the recorded guest socket go, no bridge
  starts); setting it and re-running reconnects;
* a socket inside the writable workspace is refused, a socket owned by another
  user is forwarded with a warning, a link whose target is no longer this user's
  socket is removed, and the link directory is kept 0700;
* `rm` removes the link, never the agent socket.

sbx forwards the agent itself; acq prints only the one-time trust-boundary
notice. Nothing is forwarded from a Windows host. The differences from Bash and
the live checks still owed are in `docs/KNOWN_FAILURE_MODES.md` §93.

## Timeouts

The waits in the table below are bounded. Other backend calls run without a
time limit, among them `create`, `stop` and `rm` on both backends and `msb
start` (an image pull or a guest boot can legitimately take long), as well as
copies, port and inspect queries and sbx settings changes. Each bound is a
number of seconds read from the environment when it is needed.
A value that is not a finite number, or is negative, is ignored with a warning
on stderr, and the default is used. Where the table says "more than 0", a value
of 0 is also ignored, because it would fail the call at once instead of meaning
"no limit".

| Env var | Default | Bounds |
|---------|---------|--------|
| `ACQ_LIST_TIMEOUT` | `60` (more than 0) | One backend sandbox listing (`msb list`, `sbx ls`), behind `acq ls` and every existence or running check in create, run, start, rm and the secret re-feeds. A listing that does not answer in time fails the command with `timeout`. On Windows the listing runs in a Job object, and a timeout ends it and every process it started, such as an msb server it started itself (as every bounded backend call does there). |
| `ACQ_ROTATE_TIMEOUT` | `120` (more than 0) | Each backend call `acq usai-rotate-api-key` makes while it holds the usai provider lock. |
| `ACQ_SBX_KIT_ADD_TIMEOUT` | `240` (more than 0) | One `sbx kit add` (the kit heal before an attach, `kit apply`, `kit update`), which runs with the sandbox's lifecycle lock held. A heal that times out warns and the attach goes on. The default stays below `ACQ_SANDBOX_LOCK_TIMEOUT`, so a command waiting for the lock outlasts one hung kit add; if you raise this one, raise that one above it. |
| `ACQ_KIT_FETCH_TIMEOUT` | `120` (more than 0) | Each git step of fetching a pinned remote kit. |
| `ACQ_MSB_KIT_TIMEOUT` | `1800` | One in-guest kit-install or substrate step on msb. |
| `ACQ_MSB_READY_TIMEOUT`, `ACQ_SBX_READY_TIMEOUT` | `30` | The wait for a new sandbox to accept `exec`. |
| `ACQ_SBX_STARTUP_BARRIER_TIMEOUT` | `60` | The wait for an sbx sandbox's kit startup commands to finish. |
| `ACQ_SANDBOX_LOCK_TIMEOUT` | `300` | The wait for a sandbox's lifecycle lock, a provider-credential lock, the secret-store lock that secret changes and creates share, or a sandbox's binding-record lock. |
| `ACQ_MIGRATION_LOCK_TIMEOUT` | `5` | The wait for the state-migration lock and the config lock. |

A command that has waited about two seconds for any of these locks prints one
line on stderr, `acq: waiting for <the lock>, held by another acq command...`,
and keeps waiting. It never writes that line to stdout, so `--json` output is
unchanged. While a global secret change waits for the secret-store lock, new
creates and starts wait behind it, so a steady stream of them cannot keep it
out until it times out.

## Credential revisions and the apply record (ADR-0076)

Every credential write the Python acq makes (`secret set`/`rm`/`import`,
`provider-credential set`/`rm`, `github-scope`, `usai-rotate-api-key`, and a
key stored at the create prompt) is a transaction with the store's own
non-secret revision: `<state>/secret-rev/<key>.json` holds `schema`, `committed`,
`pending` and `authority`. A fresh random `r:` token is written as `pending`
before the value or endpoint changes and promoted to `committed` only after both
are confirmed, so a crash leaves it pending, which reads as unknown. A removal
leaves a tombstone, and remove-then-re-add of an identical value is a new
revision. Tokens are random, never derived from a value, and no state file holds
a value or anything computed from one.

A revision only means something for the store it was written for. `authority` is
a random token kept in a marker beside the value store
(`.acq-authority-file.json` or `-dpapi.json`) and the endpoint metadata
(`secret-meta`), bound to the store's kind and real path. Selecting another store,
backend, or metadata directory, copying a marker elsewhere, or deleting it reads
as unknown, never as unchanged. A keychain backend (macOS `security`, Linux
`secret-tool`) cannot be identified by acq, so its revisions are always unknown;
so is a value read from a legacy fallback file, and an endpoint that comes from a
provider pin. Unknown is safe: it can only make a consumer prepare again.

On msb the per-sandbox record `msb-secret-bindings/<name>.json` is schema 2: it
adds an `instance` token (a recreate of a name starts a new one) and, per service,
an `apply` entry naming the source, scope, authority, ENV@HOST, revision, attempt
and status of the last delivery attempt. An attempt is written as `pending`
before msb is asked to create, start, add or remove the binding, settles as
`failed` when msb refuses, and becomes `applied` only after a created or started
guest is exec-ready and trusted and the store still holds the revision the
attempt captured. A modify against a running guest never promotes (a new binding
needs a restart), and a timeout or interruption stays pending. Removing a binding
drops its evidence first. Schema 1 records still read, as unknown; a malformed
`apply` entry is `state_schema_unsupported`, with no reader-side repair.

`msb.held_apply_snapshot(name)` is the read-only view: per service it compares
the persisted evidence with the current committed revision (so a global change
invalidates inheriting sandboxes and leaves scoped bindings alone) and reports
`applied`, `pending`, `failed` or `unknown`. `reuse_eligible` is always `False`:
Bash and older builds write the shared store without these revisions, so nothing
here proves a credential is unchanged across invocations. `status_at` is for
display and never decides anything.

Lock order is lifecycle, provider-credential, secret-store, then one
binding-record lock, taken last and never across an msb call. Every Python store
change, scoped or global, holds the store lock exclusively through its re-feed.
Uninstall treats `secret-rev/`, `msb-secret-bindings/` and the authority markers
beside a store as acq-owned state; removing a marker or sidecar makes revisions
unknown and never deletes a credential.

## Testing

Two runners consume the same `test/vectors/` corpus and must agree on the
sentinel golden set (ADR-0061):

```text
python -m pytest py-acq/tests -q      # pytest runner + coverage manifest
scripts/run-vectors --acq "python -m acq_py"   # Bash runner (jq)
```

On Windows, a global `commit.gpgsign` (for example 1Password's `op-ssh-sign`)
makes `git commit` fail inside the tests' temporary repos. Neutralize the
inherited config for a hermetic run:

```sh
# GIT_CONFIG_GLOBAL="" does not help: git falls back to ~/.gitconfig.
GIT_CONFIG_GLOBAL=NUL GIT_CONFIG_NOSYSTEM=1 python -m pytest py-acq/tests -q
```

With the override, the suite is expected to pass on Windows; the Windows CI job
(`.github/workflows/windows.yml`) runs it on every relevant pull request. The
`install.sh` tests that need a supported platform are skipped there, because
`install.sh` refuses Windows hosts and `install.ps1` is the Windows installer.
Without the override, roughly 30 failures in `test_qualification_host.py` and
`test_qualification_gate.py` come from that signing hook, not the code under
test.

See `../test/vectors/README.md` for the vector schema, assertion modes, and
normalisation transforms. Contract evidence is subprocess-only (ADR-0057);
the sentinel set covers every assertion mode (`exact`/`contains`/`json`) and
every normalisation transform (`abspath`/`tmpdir`/`crlf`/`timing`/`order`/`json`).

### Quality gates

`.github/workflows/python-quality.yml` runs ruff, mypy and bandit on `src/`
and fails when pytest's in-process branch coverage drops below the
`fail_under` floor in `pyproject.toml` after combining four whole-file workers
(ADR-0073). The tools are CI-only, pinned with hashes in
`requirements-quality.txt` (policy: ADR-0067). To run the same gates locally,
use a throwaway virtual environment and run from the repository root:

```sh
python -m pip install --require-hashes --no-deps --only-binary :all: -r py-acq/requirements-quality.txt
python -m scripts.coverage_shards static
python -m scripts.coverage_shards local tmp/local-coverage --jobs 4
```

Use a fresh output directory for each run. The shared runner prints the actual
interpreter; `--require-shipped-runtime` requires exactly Python 3.14.10 as in CI.
See `CONTRIBUTING.md`, "Python quality and coverage", for concurrency options.

The gates started at zero findings, so there is no baseline. A finding that
is a false positive gets a targeted suppression with its reason on the same
line, such as `# nosec B105 # an error code`. Do not widen the skip lists in
`pyproject.toml` to clear one.

### Windows

`.github/workflows/windows.yml` runs on a Windows runner when a pull request
touches Windows-relevant paths. It runs pytest, smoke tests of `acq.cmd` and
`acq.ps1` with explicit `ACQ_IMPL=python`, and with Bash-default unset/empty behavior,
`install.ps1 -DryRun` under PowerShell 7
and Windows PowerShell 5.1, the release job's managed-runtime staging and
smoke check (the staged layout run through `acq-python.cmd`), and a Git Bash run of `55-version.bats` and
`06-windows-install.bats`.

### msb tuning and tracing

Python honours `ACQ_MSB_MEMORY` and `ACQ_MSB_CPUS` (defaults `4G` and `2`);
an explicitly empty value omits that flag. The Bash character-class validators
are preserved: memory permits digits, dots and `G/g/M/m`; CPUs permit digits
except the literal `0`. Invalid values warn and omit the flag.
`ACQ_MSB_PULL` accepts `always`, `if-missing` or `never`; empty keeps msb's
default, and other values warn and are ignored.

`ACQ_MSB_DNS_NAMESERVER` supplies an explicit resolver when nonempty.
`ACQ_MSB_DNS_REBIND_PROTECTION` accepts `1/true/yes/on` or `0/false/no/off`,
case-insensitively. Empty or invalid (with a warning) selects auto: rebind
protection is disabled only when `/etc/resolv.conf` contains a resolver in
`100.64.0.0/10`. These controls apply when creating a sandbox.

`ACQ_MSB_UPSTREAM_CA_CERT` lists absolute PEM paths separated by colons or
whitespace. Relative and drive-letter entries are refused during preflight;
use POSIX paths in the list. Readable, nonempty regular files are passed as
`--tls-upstream-ca-cert`; symlink files or ancestors are rejected. If none are
usable, macOS exports the keychain search list with
`security find-certificate -a -p`, atomically publishing a bundle only when
export succeeds and contains `BEGIN CERTIFICATE`. The default output is
`$ACQ_STATE_DIR/msb/host-upstream-cas.pem`; `ACQ_MSB_UPSTREAM_CA_FILE` overrides
it and must be absolute. `ACQ_MSB_UPSTREAM_CA_AUTODETECT` defaults on; empty,
`0/false/no/off` disables it. A nonempty `ACQ_MSB_NO_UPSTREAM_CA` suppresses
both sources. CA flags are emitted only with TLS interception enabled;
`ACQ_MSB_NO_TLS_INTERCEPT` disables both. Export failures leave the previous
bundle intact and use msb's native trust fallback.

`ACQ_MSB_WORKSPACE` overrides the canonical guest start directory at create
and attach, without changing mount destinations or the `ACQ_WORKSPACE` marker.
Any nonempty `ACQ_DEBUG` enables timestamped `acq[debug HH:MM:SS]:` command
traces on stderr. Traces redact URL userinfo and queries, environment values,
known credential values and guest scripts; stdin and child output are never
traced. JSON stdout remains unchanged.

CLI forms shared with Bash: `--image REF` and `--image=REF` also work before
the verb. A run/create image flag overrides the global flag, which overrides
`ACQ_IMAGE`; a set `ACQ_MSB_IMAGE` wins on msb with a notice. Re-attach keeps
the existing image. Arguments after the first `run ... --` are opaque and
invocation-specific, including on re-attach by name or agent. On msb they are
appended to the agent (a shell ignores them). On sbx they replace the template
command; generic OpenCode prepends `opencode` when the first argument starts
with `-`, and runs the command through `bash -lc 'exec "$@"' sh ...`, preserving
argument boundaries without evaluating their contents.
