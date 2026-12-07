"""Deterministic offline fake ``msb`` for contract vectors (internal test seam).

Models the pinned msb 0.8.4 surface and legacy lifecycle operations: ``--version``, ``list``/
``ls`` (with ``-q``/``--running``), ``create --name N [--secret ENV@HOST]... [IMAGE]``,
``modify NAME [--secret ENV@HOST]... [--secret-rm ENV]...``, ``exec -u USER NAME
-- CMD``, ``stop``, ``start``, ``remove -f``, ``copy``, and ``inspect NAME --format json`` —
against a JSON catalog at ``$MSB_HOME/.microsandbox/catalog.json`` (or
``$HOME/.microsandbox/...``), which the vector runner redirects to a throwaway
directory. An initial catalog can be seeded in-memory via ``ACQ_MSB_STUB_CATALOG``
(JSON ``{name: state}``).

``--secret ENV@HOST`` is checked the way it must work against the real msb, which
reads ENV from its own environment: the variable must be set, an inline
``ENV=VALUE`` form is refused, and the bound value must not appear inside any
argv element (a ``--flag=VALUE`` embedding included). The stub records each
sandbox's bindings in ``secrets.json`` next to the catalog as ``{name: {ENV:
{host, env_present}}}``: whether the variable was present, never its value.
``start NAME`` checks the same way that every variable the sandbox has bound is
set in its environment (msb keeps no value across a stop) and absent from argv.

``create`` records each ``-p HOST:GUEST`` in ``ports.json``, and ``inspect``
reports them at ``active_config.network.ports`` unless ``ACQ_MSB_STUB_PORTS``
declares the sandbox's ports itself.

``create`` also records each ``--volume HOST:GUEST[:ro]`` in ``mounts.json``,
and ``inspect`` reports them as ``active_config.mounts`` (``{guest, host, type:
"Bind", options: {readonly}}``), which is what acq reads to confirm a read-only
mount. ``ACQ_MSB_STUB_MOUNT_RW`` names sandboxes (comma separated) whose mounts
inspect reports as writable, and ``ACQ_MSB_STUB_RO_WRITABLE`` names sandboxes
whose guest write probe (an ``exec`` whose command mentions ``.acq-ro-probe``)
reports the read-only mount writable (exit 2). ``ACQ_MSB_STUB_NO_AGENT_USER``
names sandboxes whose image has no ``agent`` user: ``exec -u agent`` fails there.
``ACQ_MSB_STUB_PROBE`` answers acq's in-guest provider key probe (an ``exec``
whose command carries curl's ``%{http_code}``): ``<code>|<curl exit>``, default
``200|0``.

``create`` records each ``--vsock HOST:PORT[/KIND]`` route in ``vsock.json``, and
``inspect`` reports them as ``active_config.vsock.routes`` (``{host_socket,
port}``, the shape msb 0.6.12 prints). ``ACQ_MSB_STUB_INSPECT_FAIL_TIMES=N`` fails
the next N ``inspect`` calls (counted in ``inspect-fails`` next to the catalog).
The host ssh-agent forward's guest probes are answered too: ``command -v socat``
and ``command -v ssh-add`` fail in the sandboxes named (comma separated) by
``ACQ_MSB_STUB_NO_SOCAT`` / ``ACQ_MSB_STUB_NO_SSH_ADD``, and ``ssh-add -l`` answers
per ``ACQ_MSB_STUB_AGENT``: ``keys`` (the default, exit 0), ``empty`` ("no
identities", exit 1), ``unreachable`` ("communication with agent failed", exit 1)
or ``nosocket`` (exit 2).

``modify`` models the conservative reading of msb's "add or rotate": ``--secret
ENV@HOST`` for a variable already bound to the SAME hosts rotates it, but one
bound to OTHER hosts is an error (no assumption that it is replaced), and
``--secret-rm`` of an absent variable succeeds (verified with msb 0.7.11).
``ACQ_MSB_STUB_REQUIRE_RESTART`` models running additions requiring a restart.
``ACQ_MSB_STUB_FAIL_ADD`` / ``ACQ_MSB_STUB_FAIL_RM`` name sandboxes (comma
separated) whose ``modify --secret`` / ``--secret-rm`` fails.

msb has NO ``secret``/``kit-apply``/``substrate-provision``/
``provider-credential``/``github-scope``/``rotate`` subcommands, so the stub models
none of them: any such token is an "unrecognized subcommand" (exit 1), matching the
real CLI. The catalog is backend-native state, not acq authority: acq never reads
it as configuration (ADR-0058 §trust ownership). It is never a secret and never
written to acq output.

The default models the pinned 0.8.4 session control surface and managed jobs.
``ACQ_MSB_STUB_FRESH=0`` opts out for legacy-version fixtures; an explicit
``ACQ_MSB_STUB_FRESH=1`` keeps fresh-profile metadata strictly create-derived.
Default-mode seeded legacy instances get synthetic session identity only, not
trusted mounts or a preparation result. Preparation requires explicit synthetic
``ACQ_MSB_STUB_PREPARATION_STDOUT`` and ``ACQ_MSB_STUB_PREPARATION_EXIT``;
no guest program, validator, TLS handshake or provider service is executed.
Job records contain commands and synthetic outcomes, never credential values.
The fixture's ``jobs --limit`` accepts only 1 through 100; native 0.8.4
acknowledgment remains unverified. A truncated
fixture inventory has a non-null synthetic cursor, never a false complete page.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

CATALOG_ENV = "ACQ_MSB_STUB_CATALOG"
VERSION_ENV = "ACQ_MSB_STUB_VERSION"
PORTS_ENV = "ACQ_MSB_STUB_PORTS"
INSPECT_RAW_ENV = "ACQ_MSB_STUB_INSPECT_RAW"
FRESH_ENV = "ACQ_MSB_STUB_FRESH"

# ``exec`` prints this marker to its own stdout to simulate a real agent writing
# to stdout; the adapter's json-mode launch must route it to acq's stderr so the
# CLI stdout stays a single JSON document (ADR-0056 §2).
EXEC_MARKER = "[stub exec]"
COPY_MARKER = "[stub copy]"

# When ``ACQ_MSB_STUB_FAIL`` names a command, that command fails with a
# distinctive raw stderr line (simulating a backend-native failure) so a vector
# can assert the raw text never reaches the structured output.
FAIL_ENV = "ACQ_MSB_STUB_FAIL"
RAW_FAIL_STDERR = "raw backend failure detail: 7f3a2c1"

# Per-subcommand exit-status knobs so contract vectors can assert child/backend
# status propagation (ADR-0056 §1) without a real guest. Each defaults to 0.
EXEC_EXIT_ENV = "ACQ_MSB_STUB_EXEC_EXIT"
# The answer to acq's in-guest provider key probe: ``<http code>|<curl exit>``
# (e.g. ``401|0``, ``000|7``, ``|6``). Defaults to an accepted key.
PROBE_ENV = "ACQ_MSB_STUB_PROBE"
COPY_EXIT_ENV = "ACQ_MSB_STUB_COPY_EXIT"
ECHO_EXIT_ENV = "ACQ_MSB_STUB_EXIT_CODE"


def _exit_code(env_name: str) -> int:
    raw = os.environ.get(env_name, "0")
    try:
        return int(raw)
    except ValueError:
        return 0


def _should_fail(cmd: str) -> bool:
    return os.environ.get(FAIL_ENV) == cmd


def _catalog_path() -> Path:
    base = os.environ.get("MSB_HOME") or os.environ.get("HOME") or "."
    return Path(base) / ".microsandbox" / "catalog.json"


def _load() -> dict[str, str]:
    seed = os.environ.get(CATALOG_ENV)
    if seed:
        try:
            loaded = json.loads(seed)
        except json.JSONDecodeError:
            return {}
        if isinstance(loaded, dict):
            return {k: v for k, v in loaded.items() if isinstance(v, str)}
        return {}
    try:
        doc = json.loads(_catalog_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(doc, dict):
        return {k: v for k, v in doc.items() if isinstance(v, str)}
    return {}


def _save(catalog: dict[str, str]) -> None:
    path = _catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, sort_keys=True), encoding="utf-8")


def _secrets_path() -> Path:
    return _catalog_path().with_name("secrets.json")


def _load_secrets() -> dict[str, dict]:
    try:
        doc = json.loads(_secrets_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: v for k, v in doc.items() if isinstance(v, dict)} if isinstance(doc, dict) else {}


def _save_secrets(records: dict[str, dict]) -> None:
    path = _secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, sort_keys=True), encoding="utf-8")


MOUNT_RW_ENV = "ACQ_MSB_STUB_MOUNT_RW"
NO_AGENT_USER_ENV = "ACQ_MSB_STUB_NO_AGENT_USER"
RO_WRITABLE_ENV = "ACQ_MSB_STUB_RO_WRITABLE"


def _named(env_name: str, name: str | None) -> bool:
    return name is not None and name in os.environ.get(env_name, "").split(",")


def _mounts_path() -> Path:
    return _catalog_path().with_name("mounts.json")


def _load_mounts() -> dict[str, list]:
    try:
        doc = json.loads(_mounts_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: v for k, v in doc.items() if isinstance(v, list)} if isinstance(doc, dict) else {}


def _save_mounts(records: dict[str, list]) -> None:
    path = _mounts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, sort_keys=True), encoding="utf-8")


def _ports_path() -> Path:
    return _catalog_path().with_name("ports.json")


def _load_ports() -> dict[str, list]:
    try:
        data = json.loads(_ports_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_ports(records: dict[str, list]) -> None:
    _ports_path().parent.mkdir(parents=True, exist_ok=True)
    _ports_path().write_text(json.dumps(records), encoding="utf-8")


def _published(args: list[str]) -> list[dict]:
    """``-p HOST:GUEST`` as msb records it (``PublishedPort``)."""
    out = []
    for spec in _flag_values(args, "-p"):
        host, _, guest = spec.partition(":")
        if host.isdigit() and guest.isdigit():
            out.append({"host_port": int(host), "guest_port": int(guest), "protocol": "tcp",
                        "host_bind": "127.0.0.1"})
    return out


def _vsock_path() -> Path:
    return _catalog_path().with_name("vsock.json")


def _load_vsock() -> dict[str, list]:
    try:
        doc = json.loads(_vsock_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: v for k, v in doc.items() if isinstance(v, list)} if isinstance(doc, dict) else {}


def _save_vsock(records: dict[str, list]) -> None:
    path = _vsock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, sort_keys=True), encoding="utf-8")


def _vsock_routes(args: list[str]) -> list[dict]:
    """``--vsock HOST:PORT[/KIND]`` flags as msb inspect route records."""
    out = []
    for spec in _flag_values(args, "--vsock"):
        host, _, rest = spec.rpartition(":")
        port = rest.split("/", 1)[0]
        out.append({"host_socket": host, "port": int(port) if port.isdigit() else port})
    return out


def _inspect_fails() -> bool:
    """Consume one of the ``ACQ_MSB_STUB_INSPECT_FAIL_TIMES`` failures; True when this call fails."""
    try:
        budget = int(os.environ.get("ACQ_MSB_STUB_INSPECT_FAIL_TIMES", "0"))
    except ValueError:
        return False
    counter = _catalog_path().with_name("inspect-fails")
    try:
        used = int(counter.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        used = 0
    if used >= budget:
        return False
    counter.parent.mkdir(parents=True, exist_ok=True)
    counter.write_text(str(used + 1), encoding="utf-8")
    return True


_AGENT_ANSWERS = {
    "keys": ("256 SHA256:stubkey stub@host (ED25519)", 0),
    "empty": ("The agent has no identities.", 1),
    "unreachable": ("error fetching identities: communication with agent failed", 1),
    "nosocket": ("Error connecting to agent: No such file or directory", 2),
}


def _answer_forward_probe(name: str, command: list[str]) -> int | None:
    """The host ssh-agent forward's guest probes (``sh -c SCRIPT``); ``None`` for any other command."""
    script = command[2] if command[:2] == ["sh", "-c"] and len(command) > 2 else ""
    if "command -v socat" in script:
        return 1 if _named("ACQ_MSB_STUB_NO_SOCAT", name) else 0
    if "command -v ssh-add" in script:
        return 1 if _named("ACQ_MSB_STUB_NO_SSH_ADD", name) else 0
    if "ssh-add -l" in script:
        text, code = _AGENT_ANSWERS.get(os.environ.get("ACQ_MSB_STUB_AGENT", "keys"), _AGENT_ANSWERS["keys"])
        print(text)
        return code
    return None


def _volume_mounts(args: list[str]) -> list[dict]:
    """``--volume HOST:GUEST[:ro]`` flags as msb inspect mount records."""
    out = []
    for spec in _flag_values(args, "--volume"):
        readonly = spec.endswith(":ro")
        host, _, guest = (spec[:-3] if readonly else spec).rpartition(":")
        out.append({"guest": guest, "host": host, "type": "Bind", "options": {"readonly": readonly}})
    return out


def _inspect_mounts(name: str) -> list[dict]:
    mounts = _load_mounts().get(name, [])
    if _named(MOUNT_RW_ENV, name):
        mounts = [{**m, "options": {"readonly": False}} for m in mounts]
    return mounts


def _flag_values(args: list[str], flag: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == flag and i + 1 < len(args)]


def _apply_secrets(args: list[str], bindings: dict) -> str | None:
    """Apply ``--secret``/``--secret-rm`` flags to ``bindings``; return an error.

    Records only the host and whether the variable was present. A value is read
    solely to prove it is absent from argv and is never stored or printed.
    """
    for spec in _flag_values(args, "--secret"):
        env, sep, host = spec.partition("@")
        if not sep or not env or not host or "=" in env:
            return "invalid --secret: expected ENV@HOST (inline values are rejected)"
        value = os.environ.get(env)
        if value is None:
            return f"host environment variable {env} is not set"
        if value and any(value in a for a in args):
            return f"the value of {env} was found on the command line"
        if env in bindings and bindings[env].get("host") != host:
            return f"secret {env} is already bound to other hosts; remove it first"
        bindings[env] = {"host": host, "env_present": True}
    for env in _flag_values(args, "--secret-rm"):
        bindings.pop(env, None)
    return None


def _answer_probe() -> int:
    """acq's in-guest provider key probe: curl's status code, then ``|<curl exit>``.

    Answered from ``ACQ_MSB_STUB_PROBE`` (default ``200|0``); never a network call.
    """
    print(os.environ.get(PROBE_ENV, "200|0"))
    return 0


def _arg_after(args: list[str], flag: str) -> str | None:
    for i, a in enumerate(args):
        if a == flag and i + 1 < len(args):
            return args[i + 1]
    return None


def _start(args: list[str], catalog: dict[str, str]) -> int:
    """``start NAME``: every bound variable must be in the environment, never in argv."""
    if _should_fail("start"):
        print(RAW_FAIL_STDERR, file=sys.stderr)
        return 1
    name = args[1] if len(args) > 1 else None
    if name is None or name not in catalog:
        print(f"msb: no such sandbox '{name}'", file=sys.stderr)
        return 1
    for env in _load_secrets().get(name, {}):
        value = os.environ.get(env)
        if value is None:
            print(f"msb: host environment variable {env} is not set", file=sys.stderr)
            return 1
        if value and any(value in a for a in args):
            print(f"msb: the value of {env} was found on the command line", file=sys.stderr)
            return 1
    catalog[name] = "running"
    _save(catalog)
    return 0


def _fresh() -> bool:
    return os.environ.get(FRESH_ENV, "1") == "1"


def _fixture_read(kind: str) -> dict:
    try:
        return json.loads(_catalog_path().with_name(kind + ".json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _fixture_write(kind: str, records: dict) -> None:
    path = _catalog_path().with_name(kind + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex)
    temporary.write_text(json.dumps(records), encoding="utf-8")
    temporary.replace(path)  # inventory polling must not see a partial write


def _fresh_created(name: str, args: list[str]) -> None:
    records = _fixture_read("fresh-instances")
    records[name] = {
        "created_at": uuid.uuid4().hex, "boot": "boot_" + uuid.uuid4().hex,
        "image": args[-1],
        "env": [{"key": key, "value": value} for key, _, value in
                (entry.partition("=") for entry in _flag_values(args, "--env"))],
        "tls": "--tls-intercept" in args,
    }
    _fixture_write("fresh-instances", records)


def _fresh_inspect(name: str, status: str, active: dict) -> dict:
    instance = _fixture_read("fresh-instances").get(name)
    if instance is None:
        # A seeded orphan has no create metadata; never invent trusted mounts.
        return {"active_config": active}
    bindings = _load_secrets().get(name, {})
    active.update(image={"Oci": {"reference": instance["image"]}},
                  deployment_profile="single_tenant", env=instance["env"])
    active["network"].update(
        tls={"enabled": instance["tls"], "verify_upstream": True, "bypass": [],
             "scoped_verify_upstream": [], "intercept_ca": {"cert_path": None}},
        secrets={"secrets": [
            {"env_var": env, "allowed_hosts": [{"exact": host} for host in binding["host"].split(",")],
             "require_tls_identity": True, "placeholder": "$MSB_" + env,
             "source": {"kind": "env", "var": env}, "passthrough_hosts": [],
             "substitution": {"headers": True, "body": False, "query": False}}
            for env, binding in bindings.items()]},
    )
    home = _catalog_path().parent.parent
    return {"name": name, "status": status.title(), "pending_changes": [],
            "created_at": instance["created_at"], "active_config": active,
            "storage": {"path": str(home / "sandboxes" / name)}}


_FRESH_HELP = {
    "exec": "--detach --stream --no-stdin --timeout --user --tty --no-tty",
    "attach": "--job --read-only", "jobs": "--all --format --limit",
    "inspect": "--job --format", "signal": "--job --signal", "kill": "--job",
}


def _fresh_control(args: list[str], catalog: dict[str, str]) -> int | None:
    cmd = args[0]
    if args[1:] == ["--help"] and cmd in _FRESH_HELP:
        print(_FRESH_HELP[cmd])
        return 0
    if cmd not in ("jobs", "attach", "signal", "kill") and not (cmd == "inspect" and "--job" in args):
        return None
    if _should_fail(cmd) or args[-1] not in catalog:
        return 1
    records = _fixture_read("fresh-jobs")
    jobs = records.get(args[-1], {})
    if cmd == "jobs":
        raw_limit = _arg_after(args, "--limit")
        try:
            limit = int(raw_limit) if raw_limit is not None else 100
        except ValueError:
            limit = 0
        if not 1 <= limit <= 100:
            print("job page size must be between 1 and 100", file=sys.stderr)
            return 1
        items = [entry["status"] for entry in jobs.values()]
        print(json.dumps({"items": items[:limit],
                          "next_cursor": "synthetic-next-page" if len(items) > limit else None}))
        return 0
    entry = jobs.get(_arg_after(args, "--job"))
    if entry is None:
        return 1
    if cmd == "inspect":
        print(json.dumps(entry["status"]))
    elif cmd == "attach":
        if "--read-only" not in args:
            return 1
        print(entry["stdout"], end="")
        return entry["status"]["exit_code"]
    elif cmd in ("signal", "kill"):
        # A session fixture may hold a synthetic running acknowledgment. Model
        # cancellation in job metadata only; never signal a host PID from here.
        entry["status"].update(state="exited", exit_code=143 if cmd == "signal" else 137,
                               finished_at=2)
        _fixture_write("fresh-jobs", records)
    return 0


def _fresh_exec(name: str, head: list[str], command: list[str]) -> int | None:
    detached = "--detach" in head
    preparation = (len(command) > 3 and command[:3] == ["/bin/sh", "-c", 'exec "$@"']
                   and command[3].startswith("acq-preparation-"))
    foreground = (len(command) > 3 and command[:3] == ["/bin/sh", "-c", 'exec "$@"']
                  and command[3].startswith("acq-launch-"))
    if not preparation and not foreground:
        return None
    # Qualified native ExecArgs rejects this combination before creating a job.
    if "--stream" in head and os.isatty(0) and "--no-stdin" not in head:
        print("msb: --stream with terminal stdin requires --no-stdin", file=sys.stderr)
        return 1
    instance = _fixture_read("fresh-instances").get(name)
    if instance is None:
        return 1
    if preparation:
        if (detached or "--stream" not in head or "--no-stdin" not in head
                or _arg_after(head, "--user") != "agent"
                or _arg_after(head, "--timeout") is None or len(command) < 8
                or command[7] != "acq-preparation"
                or "ACQ_MSB_STUB_PREPARATION_STDOUT" not in os.environ
                or "ACQ_MSB_STUB_PREPARATION_EXIT" not in os.environ):
            return 1  # no implicit claim that live preparation succeeded
        output = os.environ["ACQ_MSB_STUB_PREPARATION_STDOUT"]
        try:
            code = int(os.environ["ACQ_MSB_STUB_PREPARATION_EXIT"])
        except ValueError:
            return 1
        if not 0 <= code <= 255:
            return 1
    else:
        output, code = EXEC_MARKER + " " + " ".join(command[4:]) + "\n", _exit_code(EXEC_EXIT_ENV)
    job = "job_" + uuid.uuid4().hex
    status = {"version": 1, "id": job, "runtime_boot_id": instance["boot"],
              "command": command, "state": "exited", "tty": "--tty" in head,
              "stdin_closed": "--no-stdin" in head, "pid": 1, "created_at": 1,
              "started_at": 1, "finished_at": 2, "exit_code": code,
              "failure": None, "error": None, "timed_out": False}
    records = _fixture_read("fresh-jobs")
    records.setdefault(name, {})[job] = {"status": status, "stdout": output,
                                       "workspace": _arg_after(head, "-w")}
    _fixture_write("fresh-jobs", records)
    print(output, end="")
    return code


def main(argv: list[str]) -> int:
    args = argv[1:]
    if not args:
        return 1
    cmd = args[0]

    if cmd in ("--version", "-V"):
        print(f"msb {os.environ.get(VERSION_ENV, '0.8.4' if _fresh() else '0.7.7')}")
        return 0

    catalog = _load()
    if _fresh():
        # Ordinary legacy-session fixtures may seed backend-native instances
        # without create. Give those instances job identity, never preparation
        # evidence; explicit fresh fixtures retain the orphan-metadata guard.
        if FRESH_ENV not in os.environ:
            instances = _fixture_read("fresh-instances")
            for legacy_name in catalog:
                if legacy_name not in instances:
                    _fresh_created(legacy_name, ["synthetic-legacy-image"])
        handled = _fresh_control(args, catalog)
        if handled is not None:
            return handled

    if cmd in ("list", "ls"):
        if _should_fail("list"):
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        running_only = "--running" in args
        for sandbox_name, state in catalog.items():
            if running_only and state != "running":
                continue
            print(sandbox_name)
        return 0

    if cmd == "create":
        if _should_fail("create"):
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        name = _arg_after(args, "--name")
        if name is None:
            print("msb: create requires --name", file=sys.stderr)
            return 1
        if name in catalog:
            print(f"msb: sandbox '{name}' already exists", file=sys.stderr)
            return 1
        bindings: dict = {}
        problem = _apply_secrets(args, bindings)
        if problem is not None:
            print(f"msb: {problem}", file=sys.stderr)
            return 1
        catalog[name] = "running"
        _save(catalog)
        records = _load_secrets()
        records[name] = bindings
        _save_secrets(records)
        mounts = _load_mounts()
        mounts[name] = _volume_mounts(args)
        _save_mounts(mounts)
        if _fresh():
            _fresh_created(name, args)
        published = _load_ports()
        published[name] = _published(args)
        _save_ports(published)
        routes = _vsock_routes(args)
        if routes:
            vsock = _load_vsock()
            vsock[name] = routes
            _save_vsock(vsock)
        return 0

    if cmd == "modify":
        if _should_fail("modify"):
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        name = args[1] if len(args) > 1 else None
        if name is None or name not in catalog:
            print(f"msb: no such sandbox '{name}'", file=sys.stderr)
            return 1
        for knob, flag in (("ACQ_MSB_STUB_FAIL_ADD", "--secret"), ("ACQ_MSB_STUB_FAIL_RM", "--secret-rm")):
            if flag in args and name in os.environ.get(knob, "").split(","):
                print(RAW_FAIL_STDERR, file=sys.stderr)
                return 1
        records = _load_secrets()
        bindings = records.get(name, {})
        if os.environ.get("ACQ_MSB_STUB_REQUIRE_RESTART") and catalog[name] == "running":
            for spec in _flag_values(args, "--secret"):
                if spec.partition("@")[0] not in bindings:
                    print("msb: new secret requires restart; no changes were applied", file=sys.stderr)
                    return 1
        problem = _apply_secrets(args, bindings)
        if problem is not None:
            print(f"msb: {problem}", file=sys.stderr)
            return 1
        records[name] = bindings
        _save_secrets(records)
        return 0

    if cmd == "doctor":
        return 1 if os.environ.get("ACQ_MSB_STUB_DOCTOR_UNFIT") else 0

    if cmd == "exec":
        if _should_fail("exec"):
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        # `msb exec [-u USER] [-w DIR] [-e K=V] [-t] NAME -- CMD...` — exit 0 when
        # NAME is running (exec-ready), else 1. Flags may precede or follow NAME; the
        # command after `--` is echoed to stdout so a vector can assert verbatim
        # forwarding, and the exit status is driven by ``ACQ_MSB_STUB_EXEC_EXIT``.
        try:
            sep = args.index("--")
        except ValueError:
            sep = len(args)
        head = args[1:sep]
        command = args[sep + 1 :] if sep < len(args) else []
        name = None
        i = 0
        while i < len(head):
            token = head[i]
            if token in ("-u", "-w", "-e", "--user", "--timeout") and i + 1 < len(head):
                i += 2
                continue
            if token.startswith("-"):
                i += 1
                continue
            name = token
            i += 1
        if name is None or name not in catalog:
            print(f"msb: no such sandbox '{name}'", file=sys.stderr)
            return 1
        if catalog[name] != "running":
            print(f"msb: sandbox '{name}' is stopped", file=sys.stderr)
            return 1
        if any(".acq-ro-probe" in token for token in command) and _named(RO_WRITABLE_ENV, name):
            return 2
        if (_arg_after(head, "-u") or _arg_after(head, "--user")) == "agent" and _named(NO_AGENT_USER_ENV, name):
            print("msb: unable to find user agent", file=sys.stderr)
            return 1
        if _fresh():
            handled = _fresh_exec(name, head, command)
            if handled is not None:
                return handled
        if any("%{http_code}" in token for token in command):
            return _answer_probe()
        forward = _answer_forward_probe(name, command)
        if forward is not None:
            return forward
        if any("ACQ_ADR0030_IMAGE_DIAGNOSTIC=1" in token for token in command):
            from .image_doctor import stub_output

            print(stub_output(os.environ.get("ACQ_MSB_STUB_IMAGE_CONTRACT") == "missing"), end="")
            return _exit_code(EXEC_EXIT_ENV)
        marker = EXEC_MARKER
        if command:
            marker += " " + " ".join(command)
        print(marker)
        return _exit_code(EXEC_EXIT_ENV)

    if cmd in ("copy", "cp"):
        src = args[1] if len(args) > 1 else ""
        dst = args[2] if len(args) > 2 else ""
        print(f"{COPY_MARKER} {src} -> {dst}", file=sys.stderr)
        return _exit_code(COPY_EXIT_ENV)

    if cmd == "inspect":
        if _should_fail("inspect") or _inspect_fails():
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        name = args[1] if len(args) > 1 else None
        if name is None or name not in catalog:
            print(f"msb: no such sandbox '{name}'", file=sys.stderr)
            return 1
        raw = os.environ.get(INSPECT_RAW_ENV)
        if raw is not None:
            # A raw inspect payload (a vector feeds a wrong-shape document here so
            # the adapter's shape guard is exercised end to end).
            print(raw)
            return 0
        ports_env = os.environ.get(PORTS_ENV, "")
        try:
            declared = json.loads(ports_env) if ports_env else {}
        except json.JSONDecodeError:
            declared = {}
        if not isinstance(declared, dict):
            declared = {}
        port_list = declared.get(name, []) if ports_env else _load_ports().get(name, [])
        # msb 0.6.7 `inspect --format json` shape (ADR-0014): published ports live
        # at active_config.network.ports[] as {host_port, guest_port, protocol,
        # host_bind}.
        active: dict = {"network": {"ports": port_list}, "mounts": _inspect_mounts(name)}
        declared_routes = _load_vsock().get(name)
        if declared_routes:
            active["vsock"] = {"routes": declared_routes}
        document = _fresh_inspect(name, catalog[name], active) if _fresh() else {"active_config": active}
        print(json.dumps(document))
        return 0

    if cmd == "ssh" and args[1:2] == ["authorize"]:
        # ``msb ssh authorize --file PUB``: succeeds when the key file exists.
        pub = _arg_after(args, "--file")
        return 0 if pub and Path(pub).is_file() else 1

    if cmd == "echo":
        # Used only to exercise verbatim passthrough: prints its args and returns
        # ``ACQ_MSB_STUB_EXIT_CODE`` so a vector can assert forwarding + status.
        print(" ".join(args[1:]))
        return _exit_code(ECHO_EXIT_ENV)

    if cmd == "stop":
        if _should_fail("stop"):
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        name = args[1] if len(args) > 1 else None
        if name is None or name not in catalog:
            print(f"msb: no such sandbox '{name}'", file=sys.stderr)
            return 1
        catalog[name] = "stopped"
        _save(catalog)
        return 0

    if cmd == "start":
        return _start(args, catalog)

    if cmd == "remove":
        if _should_fail("remove"):
            print(RAW_FAIL_STDERR, file=sys.stderr)
            return 1
        name = _arg_after(args, "--name")
        if name is None:
            for a in args[1:]:
                if not a.startswith("-"):
                    name = a
                    break
        if name is None or name not in catalog:
            print(f"msb: no such sandbox '{name}'", file=sys.stderr)
            return 1
        del catalog[name]
        _save(catalog)
        records = _load_secrets()
        if records.pop(name, None) is not None:
            _save_secrets(records)
        mounts = _load_mounts()
        if mounts.pop(name, None) is not None:
            _save_mounts(mounts)
        published = _load_ports()
        if published.pop(name, None) is not None:
            _save_ports(published)
        vsock = _load_vsock()
        if vsock.pop(name, None) is not None:
            _save_vsock(vsock)
        if _fresh():
            for kind in ("fresh-instances", "fresh-jobs"):
                records = _fixture_read(kind)
                records.pop(name, None)
                _fixture_write(kind, records)
        return 0

    print(f"msb: unrecognized subcommand '{cmd}'", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
