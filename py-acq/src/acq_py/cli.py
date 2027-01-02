"""CLI entrypoint for acq v1: the argparse surface and the command dispatch.

The highest seam is the subprocess boundary (ADR-0056 section 1): exit codes
0/1/2 and the structured-output envelope (``--json``) are the contract. This
module owns that surface — ``build_parser`` and ``main`` — plus the two verbs
whose handlers are small enough to live beside it (``backend`` list/check/set/unset
and ``doctor``). Every other handler lives in :mod:`acq_py.commands`
(see ADR-0064 for why the boundary falls here):

    commands/common.py     the adapter seam, failure envelopes, backend and
                           workspace resolution, secret-scope parsing
    commands/lifecycle.py  create, run, create --recreate, ls, stop, start, restart, rm
    commands/session.py    exec, attach, shell, cp, ports, verbatim passthrough
    commands/secret.py     secret set/rm/ls/has/import
    commands/creds.py      provider-credential, github-scope, usai-rotate-api-key
    commands/kit.py        kit list/validate/apply/check/update, kit-source
    commands/configure.py  configure (show the settings, or change them at a TTY)

The names those modules own that callers address are re-exported below, so
``cli.<name>`` keeps resolving. They are aliases: substituting one in a test means
patching it on its owning module, not rebinding it here.

Output contract:
    * human output -> stdout, diagnostics -> stderr (no ``--json``)
    * JSON envelope -> stdout, diagnostics -> stderr (``--json``)
    * exit 0 success, 2 usage error, 1 operational failure
    * ``main`` is the command boundary: an adapter error or host ``OSError`` a
      handler did not map itself still leaves as a stable code and envelope,
      never a traceback
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from typing import NoReturn

# ``doctor`` and ``version_info`` are deliberately NOT imported here: they are
# off the Tier-3 surface (ADR-0062), and importing them at startup would make a
# break in either one kill the lifecycle/secrets verbs the live oracle drives.
# They are imported lazily inside ``run_doctor`` and the ``version`` dispatch, so
# a break there affects only ``acq doctor``/``acq version`` — never the oracle's
# contract commands. ``test_off_surface_modules_are_not_loaded_by_cli`` asserts
# this closure.
# ``msb`` is imported for its module object alone: the Tier-2 tests patch
# ``cli.msb.<fn>``, and the adapter is reached through ``commands.common`` at
# runtime. Keeping it here preserves those addresses across the command split.
from . import (  # noqa: F401
    backends,
    config,
    envelope,
    errors,
    hostexec,
    lock,
    migration,
    msb,
    state,
    userdirs,
)
from .commands import common, configure, creds, kit, lifecycle, secret, session

# Every subcommand acq owns. An argv token that is not one of these (and is not a
# flag) is treated as an unknown verb and forwarded verbatim to the active
# backend (announced passthrough: ordinary-user story 9 in docs/spec/acq-v1.md,
# and ADR-0056 §1).
KNOWN_COMMANDS = frozenset(
    "version doctor help backend configure create run ls stop start restart rm exec attach shell cp ports "
    "secret kit kit-source provider-credential github-scope usai-rotate-api-key uninstall".split()
)

# Plain-word names for the short verbs. Without this they would be forwarded to
# the backend, so ``acq remove`` would skip acq's own removal steps.
_PLAIN_VERBS = {"list": "ls", "remove": "rm", "copy": "cp"}


# The command handlers live in ``acq_py.commands`` (see that package); this module
# owns the argparse surface and the dispatch below. These re-exports keep the
# historical ``cli.<name>`` addresses working for callers and for the Tier-2 tests
# that call them, so the split stays invisible to every existing caller. They are
# aliases, not indirections: every handler reads the name from its owning module, so
# a test that needs to substitute one must patch it THERE (or on the shared adapter
# module, as ``cli.msb`` does) — rebinding ``cli.<name>`` would have no effect. The
# adapter modules above are imported here for the same reason (``cli.msb`` is the
# module object the tests patch), and because importing them eagerly is part of the
# Tier-3 surface closure: only ``doctor`` and ``version_info`` stay lazy.
_ADAPTER_ERRORS = common._ADAPTER_ERRORS

# Bash semantics: --kit is repeatable and each value is a kit ref applied after
# the built-ins. A built-in agent kit name stands for that bundled kit.
_KIT_HELP = (
    "kit ref to apply (repeatable): a local kit directory, git+https ref, or "
    "built-in agent kit name such as opencode"
)
_PUBLISH_HELP = (
    "reach the sandbox's GUEST port on host port HOST (repeatable; msb only, create-time only; "
    "a host port in use fails the create)"
)
_NO_UPDATE_CHECK_HELP = "skip the stale-sandbox kit-bundle check on a re-attach (as ACQ_UPDATE_CHECK=0)"
_NO_PROVIDER_KITS_HELP = (
    "create without provider kits; authoritative over ACQ_PROVIDER_KITS and config.yaml provider_kit, "
    "so no provider config or credential is required"
)
_CLONE_HELP = (
    "run the agent on a disposable clone of the workspace (a git repository root) instead of the real "
    "checkout (ADR-0027); recover its branches with 'git fetch sandbox-NAME'. Env equivalent: ACQ_CLONE=1. "
    "Applies at create only"
)
KNOWN_AGENTS = common.KNOWN_AGENTS
DEFAULT_GUEST_WORKSPACE = common.DEFAULT_GUEST_WORKSPACE
OPENCODE_DEVENV_IMAGE = common.OPENCODE_DEVENV_IMAGE
SUBSTRATE_STATE_ENV = lifecycle.SUBSTRATE_STATE_ENV
_adapter = common._adapter
_supports = common._supports
_default_image_for_agent = common._default_image_for_agent
_usage_failure = common._usage_failure
_operational_failure = common._operational_failure
_resolve_active_backend = common._resolve_active_backend
_read_secret_value = common._read_secret_value
_validate_workspace = common._validate_workspace
_mount_workspace = common._mount_workspace
_sandbox_ref = common._sandbox_ref
_workspace_from_record = common._workspace_from_record
_slugify = common._slugify
_derive_name = common._derive_name
_parse_secret_scope_service = common._parse_secret_scope_service
_parse_secret_ls_scope = common._parse_secret_ls_scope
_resolve_image = lifecycle._resolve_image


class UsageError(Exception):
    """Raised for usage errors; carries the human-facing message."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse's default prints usage + exits; we raise so main() can emit a
        # consistent failure envelope/exit code instead.
        raise UsageError(message)


class _Globals:
    """acq's global flags (``--json``, ``--backend NAME``) as found on argv."""

    def __init__(self) -> None:
        self.emit_json = False
        self.backend: str | None = None
        self._backend_seen = False
        # Set when argv is malformed in a way main() reports as a usage error.
        self.backend_missing = False
        self.image: str | None = None
        self.image_missing = False
        self.misplaced: list[str] = []

    def take(self, args: list[str], i: int) -> int | None:
        """Consume a global flag at ``args[i]``; return the next index, else None."""
        if args[i] == "--json":
            self.emit_json = True
            return i + 1
        if args[i] == "--backend":
            if i + 1 >= len(args) or args[i + 1] == "--":
                self.backend_missing = True
                return i + 1
            # The first --backend wins.
            if not self._backend_seen:
                self._backend_seen = True
                self.backend = args[i + 1]
            return i + 2
        return None


def _misplaced_exec_globals(args: list[str], start: int, flags: _Globals) -> bool:
    """True when ``args[start:]`` is only acq global flags and then a ``--``.

    ``acq exec box --json -- cmd`` almost certainly meant ``--json`` for acq, not
    a guest command named ``--json``. The flags are recorded on ``flags`` (so an
    error can still honour ``--json``) and reported as a usage error.
    """
    probe = _Globals()
    i = start
    while i < len(args) and args[i] != "--":
        nxt = probe.take(args, i)
        if nxt is None:
            return False
        i = nxt  # a --backend with no value counts too: it is acq's flag
    if i == start or i >= len(args):
        return False
    flags.misplaced = args[start:i]
    flags.emit_json = flags.emit_json or probe.emit_json
    return True


def _scan_globals(args: list[str]) -> tuple[_Globals, list[str]]:
    """Separate acq's global flags from the rest of argv (ADR-0056 §4).

    Where a global flag is recognised depends on the verb:

    * before the verb, always;
    * for a verb acq does not own (passthrough), nowhere after it: the backend
      gets everything after the verb verbatim;
    * for ``exec``, between the verb and the sandbox name, but not after the
      name, so ``acq exec box grep --json f`` runs ``grep --json f``. Only acq
      flags between the name and a ``--`` are refused (see
      :func:`_misplaced_exec_globals`);
    * for every other verb, anywhere before the first bare ``--``.
    """
    flags = _Globals()
    i = 0
    while i < len(args):
        if args[i].startswith("--image="):
            flags.image = args[i].split("=", 1)[1]
            i += 1
        elif args[i] == "--image":
            if i + 1 == len(args) or args[i + 1] == "--":
                flags.image_missing = True
                i += 1
            else:
                flags.image = args[i + 1]
                i += 2
        elif (nxt := flags.take(args, i)) is not None:
            i = nxt
        else:
            break
    if i >= len(args):
        return flags, []
    verb = _PLAIN_VERBS.get(args[i], args[i])
    if not verb.startswith("-") and verb not in KNOWN_COMMANDS:
        return flags, args[i:]
    rest = [verb]
    i += 1
    while i < len(args) and args[i] != "--":
        nxt = flags.take(args, i)
        if nxt is not None:
            i = nxt
            continue
        if verb == "exec":
            # The sandbox name: everything after it is the command.
            _misplaced_exec_globals(args, i + 1, flags)
            break
        rest.append(args[i])
        i += 1
    return flags, rest + args[i:]


def build_parser() -> _Parser:
    parser = _Parser(
        prog="acq",
        description="acq v1 - run AI coding agents inside a federally-configured sandbox",
        add_help=True,
        epilog=(
            "Any subcommand acq does not own is forwarded verbatim to the active "
            "backend binary with a notice on stderr; the backend's output and exit "
            "status pass through unchanged (--json is inert for such passthrough). "
            "MSB interactive run/attach/shell remain unsupported: foreground SDK transport is unqualified. "
            "Use detached acq create or bounded noninteractive acq exec on MSB 0.8.4 with the "
            "authenticated SDK payload; exec has no interactive stdin or TTY. SBX behavior is unchanged. "
            "See docs/howto/python-interactive-limits.md."
        ),
    )
    parser.add_argument("--version", action="store_true", help="show version and exit")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("version", help="show acq version + backend info")
    doctor_p = sub.add_parser("doctor", help="diagnose the acq environment")
    doctor_p.add_argument("name", nargs="?", default=None, help="sandbox to inspect (requires a backend)")
    doctor_p.add_argument("extra_names", nargs="*", help=argparse.SUPPRESS)
    sub.add_parser("help", help="show help")
    uninstall_parser = sub.add_parser("uninstall", help="remove ACQ and all local MSB data")
    uninstall_parser.add_argument("--dry-run", action="store_true", help="preview without removing files")
    uninstall_parser.add_argument("--yes", "-y", action="store_true", help="confirm permanent removal")
    uninstall_parser.add_argument("--confirm-no-sbx-sandboxes", action="store_true",
                                  help="assert verified absence of SBX sandboxes for historical records")

    backend_parser = sub.add_parser(
        "backend", help="detect, inspect and select the sandbox backends (sbx, msb)"
    )
    backend_sub = backend_parser.add_subparsers(dest="backend_command", metavar="SUBCOMMAND")
    backend_sub.add_parser("list", help="list detected backends")
    check_parser = backend_sub.add_parser("check", help="fail closed on an unsupported backend version")
    check_parser.add_argument("name", help="backend name (sbx | msb)")
    set_parser = backend_sub.add_parser("set", help="persist the default backend in config.yaml")
    set_parser.add_argument("name", help="backend name (sbx | msb)")
    backend_sub.add_parser("unset", help="clear the persisted default (fall back to auto-detect)")

    sub.add_parser(
        "configure",
        help="show the configuration; at a terminal, choose extra kits, token scoping and the provider kit",
    )

    create_parser = sub.add_parser("create", help="create a sandbox (detached)")
    create_parser.add_argument("agent", nargs="?", help="agent to provision (e.g. opencode, shell)")
    create_parser.add_argument("path", nargs="?", help="workspace directory to mount")
    create_parser.add_argument("extra_paths", nargs="*", help="additional PATH[:ro] mounts")
    create_parser.add_argument("--name", help="explicit sandbox name (default: derived from agent+path)")
    create_parser.add_argument("--image", help="base image override (default: the devenv shell image)")
    create_parser.add_argument("--kit", action="append", help=_KIT_HELP)
    create_parser.add_argument("--no-provider-kits", action="store_true", help=_NO_PROVIDER_KITS_HELP)
    create_parser.add_argument("--clone", action="store_true", help=_CLONE_HELP)
    create_parser.add_argument("--publish", action="append", nargs="?", metavar="HOST:GUEST", help=_PUBLISH_HELP)
    create_parser.add_argument("--no-update-check", action="store_true", help=_NO_UPDATE_CHECK_HELP)
    create_parser.add_argument(
        "--recreate",
        metavar="NAME",
        default=None,
        help="recreate a sandbox missing its read-only mount (security exception; consent-gated)",
    )
    create_parser.add_argument("--yes", "-y", action="store_true", help="consent to recreation")

    run_parser = sub.add_parser("run", help="create+attach or re-attach (SBX); interactive MSB unavailable",
        description="SBX creates and attaches, or re-attaches. MSB interactive transport is unqualified; "
        "use detached acq create or bounded noninteractive acq exec instead.")
    run_parser.add_argument("target", help="AGENT (create+attach) or an existing sandbox name (re-attach)")
    run_parser.add_argument("path", nargs="?", help="workspace directory to mount (AGENT form)")
    run_parser.add_argument("extra_paths", nargs="*", help="additional PATH[:ro] mounts")
    run_parser.add_argument("--name", help="explicit sandbox name (AGENT form)")
    run_parser.add_argument("--image", help="base image override (AGENT form)")
    run_parser.add_argument("--kit", action="append", help=_KIT_HELP)
    run_parser.add_argument("--no-provider-kits", action="store_true", help=_NO_PROVIDER_KITS_HELP)
    run_parser.add_argument("--clone", action="store_true", help=_CLONE_HELP)
    run_parser.add_argument("--publish", action="append", nargs="?", metavar="HOST:GUEST", help=_PUBLISH_HELP)
    run_parser.add_argument("--no-update-check", action="store_true", help=_NO_UPDATE_CHECK_HELP)

    sub.add_parser("ls", help="list sandboxes (also: list)")

    stop_parser = sub.add_parser("stop", help="stop a sandbox without removing it")
    stop_parser.add_argument("name", help="sandbox name")

    start_parser = sub.add_parser(
        "start", help="start a stopped sandbox, rebind its secrets and re-apply its kits (msb only)"
    )
    start_parser.add_argument("name", help="sandbox name")

    restart_parser = sub.add_parser("restart", help="stop then start a sandbox, as 'start' does (msb only)")
    restart_parser.add_argument("name", help="sandbox name")

    rm_parser = sub.add_parser("rm", help="remove a sandbox (also: remove)")
    rm_parser.add_argument("name", help="sandbox name")

    exec_parser = sub.add_parser("exec", help="run a command (MSB: bounded noninteractive SDK exec; SBX unchanged)",
        description="MSB exec requires 0.8.4 and the authenticated SDK payload: bounded noninteractive "
        "execution with closed stdin and no TTY, not an interactive shell. SBX behavior is unchanged.")
    exec_parser.add_argument("name", help="sandbox name")
    exec_parser.add_argument(
        "cmd", nargs=argparse.REMAINDER, help="command to run (opaque after `--`)"
    )

    attach_parser = sub.add_parser("attach", help="attach interactively (SBX); interactive MSB unavailable",
        description="SBX attaches interactively. MSB interactive transport is unqualified; "
        "use detached acq create or bounded noninteractive acq exec instead.")
    attach_parser.add_argument("name", help="sandbox name")

    shell_parser = sub.add_parser("shell", help="open an interactive shell (SBX); interactive MSB unavailable",
        description="SBX opens an interactive shell. MSB interactive transport is unqualified; "
        "bounded noninteractive acq exec has closed stdin and no TTY, and does not enable an interactive shell.")
    shell_parser.add_argument("name", help="sandbox name")

    cp_parser = sub.add_parser("cp", help="copy files in or out of a sandbox (NAME:path syntax; also: copy)")
    cp_parser.add_argument("src", help="source (host path or NAME:/guest/path)")
    cp_parser.add_argument("dst", help="destination (host path or NAME:/guest/path)")

    ports_parser = sub.add_parser("ports", help="list a sandbox's declared port mappings, or publish one")
    ports_parser.add_argument("name", help="sandbox name")
    ports_parser.add_argument("--publish", action="append", nargs="?", metavar="HOST:GUEST",
                              help="open a tunnel from host port HOST to the sandbox's GUEST port (repeatable)")

    secret_parser = sub.add_parser(
        "secret", help="manage sandbox secrets (values are never on argv)"
    )
    secret_sub = secret_parser.add_subparsers(dest="secret_command", metavar="SUBCOMMAND")

    # The scope/service shape is ``[-g | SANDBOX] SERVICE`` (``-g``/``--global``
    # flag + one positional, or two positionals). argparse cannot express that
    # flag-vs-two-positional alternation unambiguously, so ``-g``/``--global`` is a
    # flag and the remaining tokens are captured with REMAINDER and disambiguated
    # by ``common._parse_secret_scope_service`` / ``common._parse_secret_ls_scope``.
    # ``--host``/``--env`` bind a custom endpoint; they are also accepted after
    # the positionals, where REMAINDER captures them (``common._split_host_env``).
    secret_set = secret_sub.add_parser("set", help="store a secret (value read from stdin)")
    secret_set.add_argument("--host", dest="hosts", action="append", help="custom endpoint host (repeatable)")
    secret_set.add_argument("--env", dest="env_name", help="env var the custom endpoint binds")
    common._secret_scope_args(secret_set, remainder_help="[-g | SANDBOX] SERVICE [--host HOST --env ENV]")

    secret_rm = secret_sub.add_parser("rm", help="remove a secret")
    secret_rm.add_argument(
        "--accept-unconfirmed", dest="accept_unconfirmed", action="append", metavar="NAME[,NAME]",
        help="accept these sandboxes (with no acq binding record) staying unconfirmed after a remove failure or missing mapping (msb)",
    )
    common._secret_scope_args(secret_rm, remainder_help="[-g | SANDBOX] SERVICE")

    secret_ls = secret_sub.add_parser("ls", help="list secrets (scope/service/value-state, never values)")
    common._secret_scope_args(secret_ls, remainder_help="[-g | SANDBOX]")

    secret_has = secret_sub.add_parser("has", help="silent predicate: exit 0 if the secret is present")
    common._secret_scope_args(secret_has, remainder_help="[-g | SANDBOX] SERVICE")

    # The flags are registered so they parse before the first positional, and
    # re-read from REMAINDER after it (``commands.secret._parse_import``).
    secret_import = secret_sub.add_parser(
        "import", help="store known service tokens from the host environment in the acq secret store"
    )
    secret_import.add_argument("--all", action="store_true", help="import without prompting; never overwrite")
    secret_import.add_argument("-f", "--force", action="store_true", help="import without prompting; overwrite")
    secret_import.add_argument("--dry-run", action="store_true", help="show what would be imported; write nothing")
    secret_import.add_argument("--service", help="import only this service")
    common._secret_scope_args(secret_import, remainder_help="[SERVICE] [-g | SANDBOX]")

    kit_parser = sub.add_parser("kit", help="inspect kits and the trusted-source registry")
    kit_sub = kit_parser.add_subparsers(dest="kit_command", metavar="SUBCOMMAND")
    kit_sub.add_parser("list", help="show the pinned kit bundle and effective sets")
    kit_validate_p = kit_sub.add_parser("validate", help="validate a neutral hybrid/v1 kit")
    kit_validate_p.add_argument("path", help="kit directory or spec.yaml")
    kit_apply_p = kit_sub.add_parser("apply", help="apply a kit to an existing sandbox")
    kit_apply_p.add_argument("name", help="sandbox name")
    kit_apply_p.add_argument("kitref", help="built-in agent kit name, local kit directory, or pinned git+https ref")
    kit_check_p = kit_sub.add_parser("check", help="report if a sandbox is on the pinned bundle")
    kit_check_p.add_argument("name", help="sandbox name")
    kit_update_p = kit_sub.add_parser("update", help="refresh the built-in bundle in place (consented)")
    kit_update_p.add_argument("name", help="sandbox name")
    kit_update_p.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")

    kit_source_parser = sub.add_parser("kit-source", help="manage trusted kit repositories")
    kit_source_sub = kit_source_parser.add_subparsers(dest="kit_source_command", metavar="SUBCOMMAND")
    kit_source_add = kit_source_sub.add_parser("add", help="trust a kit repository at a pinned commit")
    kit_source_add.add_argument("repo", help="host/owner/repo (clone URL or git+https ref is normalized)")
    kit_source_add.add_argument("--ref", dest="ref", default=None, help="full immutable commit SHA (required)")
    kit_source_add.add_argument("--dir", dest="dir", default=None, help="kits subdirectory (default: the neutral acq-kits path)")
    kit_source_sub.add_parser("ls", help="trusted sources + the provider kits they publish")
    kit_source_rm = kit_source_sub.add_parser("rm", help="stop trusting a kit repository")
    kit_source_rm.add_argument("repo", help="host/owner/repo")

    # provider-credential: destination-pinned credential bindings (ADR-0056
    # §provider-credential). The VALUE is never on argv — it flows on stdin only;
    # the binding (provider/key_env/hosts/source_layer) is recorded host-side.
    provider_credential_parser = sub.add_parser(
        "provider-credential", help="pin a provider kit's credential env var and destination host"
    )
    pc_sub = provider_credential_parser.add_subparsers(dest="provider_credential_command", metavar="SUBCOMMAND")
    pc_set = pc_sub.add_parser("set", help="pin a provider credential (value read from stdin)")
    pc_set.add_argument("provider", help="provider id (e.g. opencode-go)")
    pc_set.add_argument("key_env", help="credential env var (e.g. OPENCODE_GO_API_KEY)")
    pc_set.add_argument(
        "--host",
        action="append",
        default=[],
        help="destination host (repeatable, or comma-separated)",
    )
    pc_sub.add_parser("ls", help="list pinned provider bindings (provider/key_env/hosts/source_layer, never values)")
    pc_rm = pc_sub.add_parser("rm", help="remove a configured provider binding")
    pc_rm.add_argument("provider", help="provider id")
    pc_rm.add_argument(
        "--accept-unconfirmed", dest="accept_unconfirmed", action="append", metavar="NAME[,NAME]",
        help="accept these sandboxes (with no acq binding record) staying unconfirmed after a remove failure or missing mapping (msb)",
    )

    # github-scope: per-sandbox GitHub token scoping (ADR-0013). The token is on
    # stdin only and backend-bound; the scope is recorded host-side.
    github_scope_parser = sub.add_parser(
        "github-scope", help="scope a GitHub token to a workspace's sandbox (least-privilege)"
    )
    github_scope_parser.add_argument("sandbox", help="sandbox name")
    github_scope_parser.add_argument("path", nargs="?", help="workspace path (default: recorded sandbox workspace)")

    # usai-rotate-api-key: rotate the stored USAi key (ADR-0012). New key on stdin
    # only; it is stored, then every sandbox that uses it is re-fed.
    sub.add_parser("usai-rotate-api-key", help="rotate the USAi API key (new key on stdin)")

    return parser


def _backend_list_data(active_backend: str | None) -> dict:
    statuses = backends.detect_all()
    return {
        "active_backend": active_backend,
        "backends": [
            {
                "name": s.name,
                "installed": s.installed,
                "version": s.version,
            }
            for s in statuses
        ],
    }


def run_backend_list(emit_json: bool, active_backend: str | None, warnings: list[str] | None = None) -> int:
    """List the backends. A read-only report: a problem such as an unknown
    persisted backend is a warning (stderr, and ``data.warnings`` under
    ``--json``), never a failure."""
    data = _backend_list_data(active_backend)
    if warnings:
        data["warnings"] = warnings
        for warning in warnings:
            print(f"acq: warning: {warning}", file=sys.stderr)
    if emit_json:
        print(json.dumps(envelope.success("backend list", data)))
        return errors.EXIT_SUCCESS
    print("Installed backends:")
    for record in data["backends"]:
        if record["installed"]:
            ver = record["version"]
            line = f"  {record['name']}  v{ver}" if ver != "unknown" else f"  {record['name']}  {ver}"
        else:
            line = f"  {record['name']}  (not found)"
        if record["name"] == active_backend:
            line += " (active)"
        print(line)
    return errors.EXIT_SUCCESS


def run_backend_check(emit_json: bool, name: str) -> int:
    spec = backends.BACKENDS.get(name)
    if spec is None:
        return common._usage_failure(
            "backend check",
            f"unknown backend: {name!r} (expected sbx or msb)",
            emit_json,
        )
    problem = backends.check_version(spec)
    if problem is None:
        status = backends.detect(spec)
        data = {
            "name": spec.name,
            "installed": status.installed,
            "version": status.version,
        }
        if emit_json:
            print(json.dumps(envelope.success("backend check", data)))
        else:
            print(f"backend '{spec.name}': version {status.version} (supported)")
        return errors.EXIT_SUCCESS
    if emit_json:
        print(
            json.dumps(
                envelope.error(
                    "backend check",
                    problem.code,
                    problem.message,
                    remediation=problem.remediation,
                )
            )
        )
    else:
        print(f"acq: {problem.message}", file=sys.stderr)
        if problem.remediation:
            print(f"      {problem.remediation}", file=sys.stderr)
    return errors.EXIT_FAILURE


def run_backend_set(emit_json: bool, name: str) -> int:
    """Persist ``name`` as the default backend (Bash ``acq backend set``).

    Only the ``backend:`` key changes; every other config key is kept. The name
    was validated by the dispatch, so an invalid backend is never persisted.
    """
    previous = config.read_field("backend")
    try:
        path = config.write_field("backend", name)
    except OSError as exc:
        return _config_write_failure("backend set", exc, emit_json)
    data = {"backend": name, "previous": previous, "config_path": str(path)}
    if emit_json:
        print(json.dumps(envelope.success("backend set", data)))
    else:
        print(f"default backend set to '{name}' in {path}")
    return errors.EXIT_SUCCESS


def run_backend_unset(emit_json: bool) -> int:
    """Clear the persisted default backend so acq auto-detects (Bash ``acq backend
    unset``). Idempotent; other config keys are kept, and a config left holding
    nothing else is removed, as Bash does.
    """
    path = config.config_path()
    previous = config.read_field("backend")
    if previous is not None:
        try:
            config.write_field("backend", "")
            config.remove_if_only_marker()
        except OSError as exc:
            return _config_write_failure("backend unset", exc, emit_json)
    data = {"backend": None, "previous": previous, "cleared": previous is not None, "config_path": str(path)}
    if emit_json:
        print(json.dumps(envelope.success("backend unset", data)))
    elif previous is not None:
        print(f"cleared the persisted default backend ({path}); acq will auto-detect.")
    else:
        print("no persisted default backend was set; acq already auto-detects.")
    return errors.EXIT_SUCCESS


def _config_write_failure(command: str, exc: OSError, emit_json: bool) -> int:
    where = f" ({exc.filename})" if exc.filename else ""
    return common._operational_failure(
        command,
        errors.FAILURE,
        f"could not write {config.config_path()}: {exc.strerror or exc}{where}",
        "check the permissions of the acq config directory and file, then retry",
        emit_json,
    )


def _print_doctor_human(data: dict) -> None:
    print("acq: doctor")
    for check in data["checks"]:
        print(f"  [{check['status']:4}] {check['id']}: {check['message']}")
        remediation = check.get("remediation")
        if remediation:
            print(f"           {remediation}")
    print(f"overall: {data['status']}")


def run_doctor(emit_json: bool, name: str | None, backend_override: str | None = None) -> int:
    from . import doctor
    from .commands import configure

    requested = backend_override if backend_override is not None else os.environ.get("ACQ_BACKEND")
    if (requested or backend_override is not None) and requested not in backends.BACKENDS:
        return common._operational_failure("doctor", errors.FAILURE,
            f"unknown backend '{requested}' (expected sbx or msb)", None, emit_json)
    active = common._resolve_active_backend(backend_override)
    if name is not None:
        return _doctor_sandbox(active, name, emit_json, backend_override)
    data = doctor.doctor_data(active)
    if emit_json:
        print(json.dumps(envelope.success("doctor", data)))
    else:
        _print_doctor_human(data)
        if (configure.interactive(emit_json) and active
                and all(c["status"] != "fail" for c in data["checks"]
                        if c["id"] in ("state", "config-schema", "config-backend"))):
            prompt = f"Write '{active}' as the default backend to {config.config_path()}?"
            if configure.confirm(configure.Terminal(), prompt, False):
                try:
                    config.write_field("backend", active)
                except OSError as exc:
                    return _config_write_failure("doctor", exc, emit_json)
                print(f"  Wrote default backend to {config.config_path()}.", file=sys.stderr)
            else:
                print("  Not written.", file=sys.stderr)
    return errors.EXIT_SUCCESS


def _doctor_sandbox(active: str | None, name: str, emit_json: bool, override: str | None) -> int:
    from . import doctor, image_doctor

    invalid = common._invalid_persisted_backend_failure(override, "doctor", emit_json)
    if invalid is not None:
        return invalid
    dirs = _user_dirs_pre_step(emit_json, "doctor")
    if dirs is not None:
        return dirs
    if active is None:
        return common._operational_failure("doctor", errors.UNSUPPORTED,
            "doctor: backend 'unknown' cannot inspect sandboxes.", "install msb or sbx and retry", emit_json)
    adapter = common._adapter(active)
    try:
        if not adapter.exists(name):
            return common._operational_failure("doctor", errors.FAILURE,
                f"doctor: no such sandbox '{name}'.", None, emit_json)
        argv = (["exec", "-u", "agent", "-e", "HOME=/home/agent", name, "--", "sh", "-c"]
                if active == "msb" else ["exec", name, "--", "env", "HOME=/home/agent", "sh", "-c"])
        result = adapter._run([*argv, image_doctor.SCRIPT], timeout=60)
    except common._ADAPTER_ERRORS as exc:
        return common._operational_failure("doctor", exc.code, exc.message, exc.remediation, emit_json)
    except subprocess.SubprocessError:
        return common._operational_failure("doctor", errors.FAILURE,
            "doctor: sandbox diagnostics timed out.", "check the sandbox and retry", emit_json)
    if result.returncode:
        return common._operational_failure("doctor", errors.FAILURE,
            f"doctor: sandbox diagnostics failed for '{name}'.", "check the sandbox and retry",
            emit_json, exit_code=hostexec.exit_status(result.returncode))
    checks = _image_doctor_checks(result.stdout)
    data = {"status": doctor.overall_status(checks), "checks": checks}
    if emit_json:
        print(json.dumps(envelope.success("doctor", data)))
    else:
        print(f"acq: ADR-0030 image contract diagnostics for {name} (backend: {active})")
        print("  This check is non-enforcing: warnings do not change create/run behavior.")
        print(result.stdout, end="")
    return errors.EXIT_SUCCESS


def _image_doctor_checks(output: str) -> list[dict]:
    checks: list[dict] = []
    for line in output.splitlines():
        text = line.strip()
        if text.startswith(("ok: ", "warning: ")):
            warning = text.startswith("warning:")
            message = text.split(": ", 1)[1]
            checks.append({"id": _image_check_id(message), "status": "warn" if warning else "pass",
                           "message": message})
        elif text.startswith("fix: ") and checks:
            checks[-1]["remediation"] = text[5:]
    return checks


def _image_check_id(message: str) -> str:
    """Keep each capability's identity when other image capabilities are absent."""
    for prefix, key in (
        ("HOME ", "home"), ("running as ", "user"), ("diagnostic is ", "user"),
        ("/nix exists", "nix-store"), ("/nix is missing", "nix-store"),
        ("/nix is ", "nix-writable"), ("nix is ", "tool-nix"),
        ("devenv is ", "tool-devenv"), ("direnv is ", "tool-direnv"),
        ("/home/agent ", "home-writable"), ("passwordless sudo ", "sudo"),
        ("sudo ", "sudo"), ("~/.rc.d ", "rc-directory"),
        ("shell startup ", "rc-hook"), ("no shell startup ", "rc-hook"),
    ):
        if message.startswith(prefix):
            return f"image-{key}"
    return "image-diagnostic"


# ---------------------------------------------------------------------------
# Sandbox-name pre-step (parity with Bash acq_sandbox_name_check and
# acq_name_form_check).
# ---------------------------------------------------------------------------

# Verbs whose positional ``name`` names an existing sandbox.
_NAME_FORM_VERBS = ("stop", "start", "restart", "rm", "exec", "attach", "shell", "ports")
_NAME_FORM_KIT_VERBS = ("apply", "check", "update")


def _sandbox_name_pre_step(parsed, emit_json: bool) -> int | None:
    """Refuse an unusable sandbox name before any backend or state access.

    An explicit ``--name`` for a new sandbox (``create``, and ``run`` in its
    AGENT form, where Bash's ``derive_name`` reads it) must match the new-name
    charset. A name given to a verb that acts on an existing sandbox only has to
    be path-safe. Returns the emitted exit code, else ``None`` (proceed).
    """
    cmd = parsed.command
    if cmd in ("create", "run") and parsed.name is not None:
        if cmd == "create" or parsed.target in KNOWN_AGENTS:
            refused = common._new_sandbox_name_failure(cmd, parsed.name, emit_json)
            if refused is not None:
                return refused
    if cmd == "create" and parsed.recreate is not None:
        return common._name_form_failure(cmd, parsed.recreate, emit_json)
    if cmd in _NAME_FORM_VERBS:
        return common._name_form_failure(cmd, parsed.name, emit_json)
    if cmd == "kit" and parsed.kit_command in _NAME_FORM_KIT_VERBS:
        return common._name_form_failure(_command_label(parsed), parsed.name, emit_json)
    return None


# Clone mode's ``ACQ_CLONE`` predicate (kept at this address for callers and tests).
_clone_requested = common.clone_env


# ---------------------------------------------------------------------------
# Synchronized forward-migration pre-step (ADR-0059).
# ---------------------------------------------------------------------------

def _is_mutating(parsed) -> bool:
    """True for a verb that mutates acq/sandbox state and therefore needs the
    migration pre-step first. Read-only/query verbs read leniently and never
    trigger migration (ADR-0059: read-only diagnostics may report ``unknown``).
    """
    cmd = parsed.command
    if cmd == "ports":
        return bool(parsed.publish)
    if cmd in ("create", "run", "stop", "start", "restart", "rm", "exec", "attach", "shell", "cp", "ports"):
        return True
    if cmd == "secret":
        return parsed.secret_command in ("set", "rm", "import")
    if cmd == "provider-credential":
        return parsed.provider_credential_command in ("set", "rm")
    if cmd in ("github-scope", "usai-rotate-api-key"):
        return True
    if cmd == "backend":
        return parsed.backend_command in ("set", "unset")
    if cmd == "kit":
        return parsed.kit_command in ("apply", "update")
    if cmd == "kit-source":
        return parsed.kit_source_command in ("add", "rm")
    return False


def _kit_record_pre_step(parsed, explicit: str | None, names: list[str] | None) -> None:
    """Validate only the selected sandbox's replay record before migration writes."""
    cmd = parsed.command
    if cmd not in ("start", "restart", "run", "create", "kit"):
        return
    if cmd == "kit" and parsed.kit_command != "update":
        return
    backend = common._resolve_active_backend(explicit)
    if names and backend:
        from . import legacy_bash
        for name in names:
            legacy_bash.read_cli_kits(backend, name)


def _secret_mutation_scope(parsed):
    """Use the handler's token normalization, including trailing removal flags."""
    subcommand = parsed.secret_command
    if subcommand == "rm":
        positionals, _, problem = secret._split_accept(parsed)
    else:
        positionals, _, _, problem = common._split_host_env(parsed.args)
    scope, service = common._parse_secret_scope_service(parsed.global_scope, positionals)
    return scope, service, problem


def _legacy_targets_pre_step(parsed, emit_json: bool, explicit: str | None) -> int | None:
    """Validate explicit and whole-fanout targets before migration or writes.

    Only the active backend's sandboxes are changed, so another installed backend
    that cannot be listed (sbx signed out of Docker, say) is named and skipped.
    """
    names = [getattr(parsed, field, None) for field in ("name", "recreate", "sandbox")]
    cmd = parsed.command
    if cmd == "run" and parsed.target not in KNOWN_AGENTS:
        names.append(parsed.target)
    if cmd == "cp":
        names.extend(ref[0] for token in (parsed.src, parsed.dst) if (ref := common._sandbox_ref(token)))
    fanout = cmd == "provider-credential"
    if cmd == "secret":
        subcommand = getattr(parsed, "secret_command", None)
        if subcommand == "import":
            opts, problem = secret._parse_import(parsed)
            if problem:
                return common._usage_failure("secret import", problem, emit_json)
            names.append(opts.sandbox)
            fanout = False  # import stores only; no backend fanout
        else:
            scope, service, parse_problem = _secret_mutation_scope(parsed)
            if scope is not None and scope.sandbox is not None and not scope.sandbox.isascii():
                return common._operational_failure(_command_label(parsed), errors.UNSUPPORTED,
                    lock.LEGACY_NAME_REFUSAL, lock.LEGACY_NAME_REMEDIATION, emit_json)
            if parse_problem or scope is None or service is None or common._secret_names_problem(scope, service):
                return None  # the handler's existing usage refusal runs without access
            if subcommand == "set":
                hosts = list(getattr(parsed, "hosts", None) or [])
                _, extra_hosts, env_flag, flag_error = common._split_host_env(parsed.args)
                _, _, problem = secret._resolve_binding(service, hosts + extra_hosts,
                                                        env_flag or getattr(parsed, "env_name", None))
                if flag_error or problem:
                    return None
                value = common._read_secret_value(secret._prompt_for(service))
                parsed.preflight_secret_value = value
                if not value.strip() or secret.secretstore.value_problem(value):
                    return None
            names.append(scope.sandbox)
            fanout = scope.sandbox is None
    try:
        for name in names:
            if name:
                lock.legacy_mutation_name_check(name)
        if fanout:
            # Detection/listing are read-only; no credential read or write here.
            for status in backends.detect_all():
                if not status.installed:
                    continue
                targets = common._adapter(status.name).list_names()
                if targets is None:
                    if (active := common._resolve_active_backend(explicit)) not in (None, status.name):
                        print(f"acq: skipping {status.name}: its sandboxes could not be listed; continuing with "
                              f"{active}. Run '{status.name} ls' to see why.", file=sys.stderr)
                        continue
                    return common._operational_failure(_command_label(parsed), errors.FAILURE,
                        f"cannot validate the complete global sandbox target set: could not list {status.name} sandboxes",
                        "restore backend listing before retrying; nothing was changed", emit_json)
                for target in targets:
                    lock.legacy_mutation_name_check(target)
    except lock.SandboxLockUnsafe as exc:
        return common._operational_failure(_command_label(parsed), errors.UNSUPPORTED,
                                           str(exc), exc.remediation, emit_json)
    return None


def _migration_pre_step(emit_json: bool, command: str) -> int | None:
    """Run the forward migration before a mutating verb; return an emitted exit
    code on refusal, else ``None`` (proceed).
    """
    try:
        migration.migrate_tree()
    except migration.MigrationError as exc:
        return common._operational_failure(command, exc.code, exc.message, exc.remediation, emit_json)
    return None


def _raw_removal_form(parsed) -> bool:
    """The handler's single-placeholder grammar, using its existing flag parser."""
    if parsed.command != "secret" or getattr(parsed, "secret_command", None) != "rm":
        return False
    args, accept, problem = secret._split_accept(parsed)
    return (accept is None and problem is None and not parsed.global_scope
            and len(args) == 1 and not args[0].startswith("-"))


def _authority_targets(parsed) -> list[str] | None:
    """Sandbox targets of a mutation; None means global credential fanout."""
    cmd = parsed.command
    if cmd in ("provider-credential", "usai-rotate-api-key"):
        return None
    if cmd == "secret":
        subcommand = parsed.secret_command
        if subcommand == "import":
            return []  # host store only, no trusted sandbox operation
        if _raw_removal_form(parsed):
            return None  # a raw proxy placeholder may affect global credentials
        scope, service, problem = _secret_mutation_scope(parsed)
        if problem or scope is None or service is None:
            return []  # usage validation belongs to the existing handler
        return [scope.sandbox] if scope.sandbox is not None else None
    if cmd == "cp":
        return [ref[0] for token in (parsed.src, parsed.dst) if (ref := common._sandbox_ref(token))]
    if cmd in ("create", "run"):
        if cmd == "run" and parsed.target not in KNOWN_AGENTS:
            return [parsed.target]  # --name is only meaningful in the agent form
        name = getattr(parsed, "recreate", None) or parsed.name
        if not name:
            agent = parsed.target if cmd == "run" else parsed.agent
            if agent:
                workspace = common._logical_abspath((parsed.path or ".").removesuffix(":ro"))
                name = common._derive_name(agent, workspace)
        return [name] if name else []
    if cmd in ("stop", "start", "restart", "rm", "exec", "attach", "shell", "ports", "kit"):
        return [parsed.name]
    if cmd == "github-scope":
        return [parsed.sandbox]
    return []  # host config/source registry edits do not consume sandbox authority


def _authority_pre_step(parsed, emit_json: bool, backend: str | None, names: list[str] | None) -> int | None:
    if names == []:
        return None
    try:
        migration.assert_authority_complete(backend if names is not None else None, names)
    except migration.MigrationError as exc:
        return common._operational_failure(_command_label(parsed), exc.code, exc.message, exc.remediation, emit_json)
    return None


def _mutation_pre_steps(parsed, emit_json: bool, explicit: str | None) -> tuple[str | None, int | None]:
    """One normalized target/backend boundary for preflight, admission and dispatch."""
    # Backend selection and legacy kit preflight use ordinary config readers.
    # Classify the migration input first, without changing config or checkpoint.
    try:
        config.read_regular_bytes(config.config_path())
    except OSError:
        return explicit, common._operational_failure(
            _command_label(parsed), errors.MIGRATION_FAILED,
            f"could not read config.yaml at {config.config_path()}; migration was not completed",
            "restore a readable regular config file and valid parent directories, then retry", emit_json,
        )
    refused = _legacy_targets_pre_step(parsed, emit_json, explicit)
    if refused is not None:
        return explicit, refused
    names = _authority_targets(parsed)
    _kit_record_pre_step(parsed, explicit, names)
    if parsed.command == "usai-rotate-api-key":
        return explicit, None  # rotation migrates and admits under its provider/store locks
    refused = _migration_pre_step(emit_json, _command_label(parsed))
    if refused is not None or names == []:
        return explicit, refused
    try:
        complete = (migration.read_generation() >= migration.TARGET_GENERATION
                    or "sandboxes" in migration.read_import_done())
    except migration.MigrationError as exc:
        return explicit, common._operational_failure(
            _command_label(parsed), exc.code, exc.message, exc.remediation, emit_json,
        )
    if complete:
        # No admission constraint: retain normal dispatch resolution, including
        # configuration materialized by migration, validation order and probes.
        return explicit, None
    return _pending_mutation_admission(parsed, emit_json, explicit, names)


def _pending_mutation_admission(
    parsed, emit_json: bool, explicit: str | None, names: list[str] | None,
) -> tuple[str | None, int | None]:
    """Bind a post-migration selection only when pending authority requires it."""
    backend = explicit
    # Provider removal may be host-only; admission checks all backends regardless.
    optional = parsed.command == "provider-credential" and parsed.provider_credential_command == "rm"
    if not optional:
        backend, refused = common._resolve_backend_for_mutation(explicit, emit_json, _command_label(parsed))
        if refused is not None:
            return backend, refused
    if _raw_removal_form(parsed) and backend is not None and not hasattr(common._adapter(backend), "secret_rm_raw"):
        return backend, None  # preserve the handler's usage refusal for unsupported raw syntax
    return backend, _authority_pre_step(parsed, emit_json, backend, names)


def _command_label(parsed) -> str:
    """The full verb a handler reports in its envelope (``secret set``, not
    ``secret``), so a pre-step refusal names the same command."""
    sub = getattr(parsed, parsed.command.replace("-", "_") + "_command", None)
    return f"{parsed.command} {sub}" if sub else parsed.command


def _user_dirs_pre_step(emit_json: bool, command: str) -> int | None:
    """Refuse up front when the state root or config path cannot be resolved to a
    trustworthy absolute path (a relative ``ACQ_STATE_DIR``, or no absolute home
    to fall back to) or a path override is relative; return the emitted exit
    code, else ``None`` (proceed).

    Checked once here so every state-touching verb fails closed with the same
    actionable message instead of a traceback from deep inside a handler.
    """
    try:
        state.state_dir()
        config.config_path()
        userdirs.check_path_overrides()
    except userdirs.UserDirError as exc:
        return common._operational_failure(
            command, errors.VALIDATION_FAILED, exc.message, exc.remediation, emit_json
        )
    return None


class _Terminated(BaseException):
    """SIGTERM, SIGHUP or (on Windows) SIGBREAK arrived while a command ran.

    A BaseException, like KeyboardInterrupt, so it unwinds through every
    ``finally`` and ``except BaseException`` cleanup block (the create path
    discards an uncreated sandbox's provider inputs and releases its lock that
    way) and no ``except Exception`` handler swallows it.
    """

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


# When _raise_terminated first raised in the current main() call
# (time.monotonic()), or None before that.
_terminating_since: float | None = None

# How long after the first SIGTERM or SIGHUP a further one is ignored, in
# seconds. The cleanup that the first signal started runs in that window.
_SECOND_SIGNAL_GRACE_S = 10.0


def _raise_terminated(signum: int, _frame: object) -> None:
    """Raise :class:`_Terminated` for the first signal; end the process for a late one.

    A second SIGTERM soon after the first (a process group signalled twice, or
    ``kill`` repeated at once) would otherwise cut the cleanup short and leave
    the lock or the provider inputs behind, so within the grace period it is
    ignored. After it, the cleanup may be hung, and ``kill`` (or ``timeout``
    without ``-k``) must still stop acq: the signal's default disposition is
    restored and the signal raised again, so acq ends by that signal, as a
    shell reports with 128 + N.
    """
    global _terminating_since
    if _terminating_since is None:
        _terminating_since = time.monotonic()
        raise _Terminated(signum)
    if time.monotonic() - _terminating_since < _SECOND_SIGNAL_GRACE_S:
        return
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


@contextlib.contextmanager
def _terminate_raises() -> Iterator[None]:
    """Turn SIGTERM and SIGHUP (and on Windows SIGBREAK, Ctrl-Break) into :class:`_Terminated` while a command runs.

    Python's default for these signals ends the process at once, with no cleanup.
    Only a default disposition is replaced: a signal ignored on entry (``nohup``)
    stays ignored, and a handler someone else installed is left alone. Signal
    handlers can only be set from the main thread, so elsewhere nothing changes.
    The previous handlers are restored on the way out.
    """
    global _terminating_since
    _terminating_since = None
    saved: list[tuple[int, object]] = []
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):
            signum = getattr(signal, name, None)
            if signum is None or signal.getsignal(signum) is not signal.SIG_DFL:
                continue
            signal.signal(signum, _raise_terminated)
            saved.append((signum, signal.SIG_DFL))
    try:
        yield
    finally:
        for signum, handler in saved:
            signal.signal(signum, handler)  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> int:
    """Run one acq command and return its exit status.

    An interrupt ends the command quietly with the shell's status for it: 130
    for Ctrl-C (KeyboardInterrupt), 128 + N for SIGTERM or SIGHUP (149 for a
    Ctrl-Break on Windows, SIGBREAK being 21). Cleanup still
    runs first, because both unwind as exceptions through the handlers' own
    ``finally`` blocks. Nothing more is printed, as for a shell command killed
    the same way, so ``--json`` leaves no partial envelope.
    """
    try:
        with _terminate_raises():
            return _main(argv)
    except KeyboardInterrupt:
        return 130
    except _Terminated as exc:
        return 128 + exc.signum


def _main(argv: list[str] | None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    flags, args = _scan_globals(args)
    if args[:1] == ["uninstall"] and flags.image is not None:
        return common._usage_failure("uninstall", "Use uninstall without global image options.", flags.emit_json)
    emit_json = flags.emit_json
    backend_override = flags.backend
    if flags.image_missing:
        return common._usage_failure(None, "--image given with no value", emit_json)
    if flags.backend_missing:
        return common._usage_failure(None, "--backend requires a value (sbx or msb)", emit_json)
    if flags.misplaced:
        given = " ".join(flags.misplaced)
        return common._usage_failure(
            "exec",
            f"'{given}' after the sandbox name would be sent to the guest as the command; "
            f"put acq's flags before the verb (acq {given} exec NAME -- CMD...)",
            emit_json,
        )

    # Announced verbatim backend passthrough (spec ordinary-user story 9): an unknown
    # subcommand is forwarded to the active backend binary with a stderr notice,
    # preserving its exit status. Detected before argparse, which would otherwise
    # treat the unknown verb as a usage error.
    if args and not args[0].startswith("-") and args[0] not in KNOWN_COMMANDS:
        return session._passthrough(args, backend_override, emit_json)

    parser = build_parser()
    try:
        agent_args: list[str] = []
        if args[:1] == ["run"] and "--" in args:
            sep = args.index("--")
            agent_args, args = args[sep + 1:], args[:sep]
        parsed, unknown = parser.parse_known_args(args)
        if unknown:
            if parsed.command in ("run", "create") and all(not a.startswith("-") for a in unknown):
                if parsed.path is None and unknown:
                    parsed.path, unknown = unknown[0], unknown[1:]
                parsed.extra_paths.extend(unknown)
            else:
                parser.error("unrecognized arguments: " + " ".join(unknown))
        parsed.agent_args = agent_args
        if parsed.command in ("run", "create") and not parsed.image:
            parsed.image = flags.image
    except UsageError as exc:
        return common._usage_failure(None, str(exc), emit_json)

    try:
        return _dispatch(parser, parsed, emit_json, backend_override)
    except state.StateSchemaError as exc:
        return _boundary_failure(parsed, errors.STATE_SCHEMA_UNSUPPORTED, str(exc),
                                 "restore a readable record with a supported schema, or upgrade acq", emit_json)
    except common._ADAPTER_ERRORS as exc:
        # The command boundary (ADR-0056 §2): an adapter error a handler did not
        # map itself (e.g. the backend CLI vanished after detection, or detection
        # was forced) still leaves as a stable code + envelope, never a traceback.
        return _boundary_failure(parsed, exc.code, exc.message, exc.remediation, emit_json)
    except BrokenPipeError:
        raise  # stdout is gone; there is nowhere to write an envelope
    except OSError as exc:
        # Host I/O failures (an unwritable state directory, a full disk) likewise
        # keep the contract. The message carries the OS reason and path only.
        where = f" ({exc.filename})" if exc.filename else ""
        return _boundary_failure(
            parsed,
            errors.FAILURE,
            f"could not complete '{_boundary_label(parsed)}': {exc.strerror or exc}{where}",
            "check permissions and free space for the acq state and config directories, then retry",
            emit_json,
        )


def _boundary_failure(parsed, code: str, message: str, remediation: str | None, emit_json: bool) -> int:
    """Emit a failure caught at the command boundary for ``parsed``'s verb.

    ``secret has`` is a silent predicate whose stdout stays empty even under
    ``--json``, so its failure goes to stderr only (exit 1, never "absent").
    """
    label = _boundary_label(parsed)
    if label == "secret has":
        emit_json = False
    return common._operational_failure(label, code, message, remediation, emit_json)


def _boundary_label(parsed) -> str:
    return _command_label(parsed) if parsed.command else "acq"


def _dispatch(parser: _Parser, parsed, emit_json: bool, backend_override: str | None) -> int:
    """Route a parsed command line to its handler; ``main`` owns the error boundary."""
    if parsed.command == "uninstall":
        from .commands import uninstall

        return uninstall.run_uninstall(parsed, emit_json, backend_override)
    if parsed.version or parsed.command == "version":
        # The `version` command lives in version_info.py (data + output), imported
        # lazily so a break there affects only `acq version`, never the oracle's
        # contract commands (ADR-0062).
        from . import version_info

        return version_info.run_version(emit_json, backend_override)

    if parsed.command == "backend":
        if backend_override is not None and backend_override not in backends.BACKENDS:
            return common._usage_failure(
                "backend",
                f"unknown backend: {backend_override!r} (expected sbx or msb)",
                emit_json,
            )
        if parsed.backend_command == "list":
            invalid = common._invalid_persisted_backend(backend_override)
            warnings = [common._invalid_persisted_backend_message(invalid)] if invalid is not None else None
            return run_backend_list(emit_json, common._resolve_active_backend(backend_override), warnings)
        if parsed.backend_command == "check":
            return run_backend_check(emit_json, parsed.name)
        if parsed.backend_command == "set" and parsed.name not in backends.BACKENDS:
            # Refused before anything is written: an invalid backend is never
            # persisted (ADR-0056).
            return common._usage_failure(
                "backend set",
                f"unknown backend: {parsed.name!r} (expected sbx or msb)",
                emit_json,
            )
        if parsed.backend_command not in ("set", "unset"):
            return common._usage_failure(
                "backend",
                "backend requires a subcommand: list | check | set | unset",
                emit_json,
            )
        # set/unset write config.yaml, so they take the user-dirs and migration
        # pre-steps below like every other mutating verb.

    if parsed.command == "doctor":
        if parsed.extra_names:
            return common._operational_failure("doctor", errors.FAILURE,
                "doctor: expected at most one sandbox name", None, emit_json)
        return run_doctor(emit_json, parsed.name, backend_override)

    if parsed.command not in ("help", None):
        label = _command_label(parsed)
        # `secret has` is a silent predicate: its refusal goes to stderr only.
        dirs_check = _user_dirs_pre_step(emit_json and label != "secret has", label)
        if dirs_check is not None:
            return dirs_check
        name_check = _sandbox_name_pre_step(parsed, emit_json)
        if name_check is not None:
            return name_check

    if _is_mutating(parsed):
        backend_override, pre_step = _mutation_pre_steps(parsed, emit_json, backend_override)
        if pre_step is not None:
            return pre_step

    if parsed.command == "backend":
        if parsed.backend_command == "set":
            return run_backend_set(emit_json, parsed.name)
        return run_backend_unset(emit_json)

    if parsed.command == "configure":
        if backend_override is not None and backend_override not in backends.BACKENDS:
            return common._usage_failure(
                "configure", f"unknown backend: {backend_override!r} (expected sbx or msb)", emit_json
            )
        # Only the interactive form writes config.yaml, and it takes the
        # migration pre-step just before its first write, so a cancelled run
        # leaves a legacy config untouched.
        return configure.run_configure(
            emit_json, backend_override, lambda: _migration_pre_step(emit_json, "configure")
        )

    if parsed.command in (
        "create", "run", "ls", "stop", "start", "restart", "rm", "exec", "attach", "shell", "cp", "ports",
    ):
        _backend, exit_code = common._resolve_backend_for_lifecycle(backend_override, emit_json, parsed.command)
        if exit_code is not None:
            return exit_code
        assert _backend is not None  # nosec B101 # resolver contract; narrows the type for mypy
        if parsed.command == "create":
            return lifecycle.run_create(parsed, emit_json, _backend)
        if parsed.command == "run":
            return lifecycle.run_run(parsed, emit_json, _backend)
        if parsed.command == "ls":
            return lifecycle.run_ls(emit_json, _backend)
        if parsed.command == "stop":
            return lifecycle.run_stop(parsed, emit_json, _backend)
        if parsed.command == "start":
            return lifecycle.run_start(parsed, emit_json, _backend)
        if parsed.command == "restart":
            return lifecycle.run_restart(parsed, emit_json, _backend)
        if parsed.command == "rm":
            return lifecycle.run_rm(parsed, emit_json, _backend)
        if parsed.command == "exec":
            return session.run_exec(parsed, emit_json, _backend)
        if parsed.command == "attach":
            return session.run_attach(parsed, emit_json, _backend)
        if parsed.command == "shell":
            return session.run_shell(parsed, emit_json, _backend)
        if parsed.command == "cp":
            return session.run_cp(parsed, emit_json, _backend)
        if parsed.command == "ports":
            return session.run_ports(parsed, emit_json, _backend)

    if parsed.command == "secret":
        subcmd = parsed.secret_command
        if subcmd is None:
            return common._usage_failure("secret", "secret requires a subcommand: set | rm | ls | has | import", emit_json)
        command = f"secret {subcmd}"
        # `secret has` is a silent predicate: it never emits a stdout body, so it
        # resolves the backend itself with emit_json=False (failures -> stderr).
        if subcmd == "has":
            return secret.run_secret_has(parsed, backend_override)
        # `secret import` writes only the acq store, so it needs no backend.
        if subcmd == "import":
            return secret.run_secret_import(parsed, emit_json)
        # argparse already refused an unknown choice, so subcmd is set|rm|ls here.
        _backend, exit_code = common._resolve_backend_for_mutation(
            backend_override, emit_json, command, domain="secret management"
        )
        if exit_code is not None:
            return exit_code
        assert _backend is not None  # nosec B101 # resolver contract; narrows the type for mypy
        if subcmd == "set":
            return secret.run_secret_set(parsed, emit_json, _backend)
        if subcmd == "rm":
            return secret.run_secret_rm(parsed, emit_json, _backend)
        return secret.run_secret_ls(parsed, emit_json, _backend)

    if parsed.command == "kit":
        subcmd = parsed.kit_command
        if subcmd is None:
            return common._usage_failure("kit", "kit requires a subcommand: list | validate | apply | check | update", emit_json)
        if subcmd == "list":
            return kit.run_kit_list(emit_json)
        if subcmd == "validate":
            return kit.run_kit_validate(parsed, emit_json)
        if subcmd == "apply":
            return kit.run_kit_apply(parsed, emit_json, backend_override)
        if subcmd == "check":
            return kit.run_kit_check(parsed, emit_json, backend_override)
        if subcmd == "update":
            return kit.run_kit_update(parsed, emit_json, backend_override)
        return common._usage_failure(f"kit {subcmd}", f"unknown kit subcommand: {subcmd}", emit_json)

    if parsed.command == "kit-source":
        subcmd = parsed.kit_source_command
        if subcmd is None:
            return common._usage_failure("kit-source", "kit-source requires a subcommand: add | ls | rm", emit_json)
        if subcmd == "add":
            return kit.run_kit_source_add(parsed, emit_json)
        if subcmd == "ls":
            return kit.run_kit_source_ls(emit_json)
        if subcmd == "rm":
            return kit.run_kit_source_rm(parsed, emit_json, backend_override)
        return common._usage_failure(f"kit-source {subcmd}", f"unknown kit-source subcommand: {subcmd}", emit_json)

    if parsed.command == "provider-credential":
        subcmd = parsed.provider_credential_command
        if subcmd is None:
            return common._usage_failure("provider-credential", "provider-credential requires a subcommand: set | ls | rm", emit_json)
        # ls reads host-side binding records only. rm resolves a backend itself,
        # and only when a stored credential has to be unbound; set always needs one.
        if subcmd == "ls":
            return creds.run_provider_credential_ls(emit_json)
        if subcmd == "rm":
            return creds.run_provider_credential_rm(parsed, emit_json, backend_override)
        _backend, exit_code = common._resolve_backend_for_mutation(
            backend_override, emit_json, "provider-credential set", domain="provider credentials",
            capability="provider-credential-set",
        )
        if exit_code is not None:
            return exit_code
        assert _backend is not None  # nosec B101 # resolver contract; narrows the type for mypy
        return creds.run_provider_credential_set(parsed, emit_json, _backend)

    if parsed.command == "github-scope":
        _backend, exit_code = common._resolve_backend_for_mutation(
            backend_override, emit_json, "github-scope", domain="provider credentials"
        )
        if exit_code is not None:
            return exit_code
        assert _backend is not None  # nosec B101 # resolver contract; narrows the type for mypy
        return creds.run_github_scope(parsed, emit_json, _backend)

    if parsed.command == "usai-rotate-api-key":
        _backend, exit_code = common._resolve_backend_for_mutation(
            backend_override, emit_json, "usai-rotate-api-key", domain="provider credentials"
        )
        if exit_code is not None:
            return exit_code
        assert _backend is not None  # nosec B101 # resolver contract; narrows the type for mypy
        return creds.run_usai_rotate_api_key(emit_json, _backend)

    if parsed.command == "help" or parsed.command is None:
        parser.print_help()
        return errors.EXIT_SUCCESS

    return common._usage_failure(parsed.command, f"unknown command: {parsed.command}", emit_json)
