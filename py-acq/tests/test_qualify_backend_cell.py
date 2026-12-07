"""Tier-2 tests for the committed cell oracle, ``scripts/qualify-backend-cell`` (ADR-0062).

Offline. The oracle's checks run against an injected fake backend that is fully
compliant by default and breaks one control per test; the script itself also runs
end to end against the bundled stub backends, in a throwaway HOME/XDG tree, to show
that it leaves the caller's acq configuration and state untouched and that a
backend which does not really run guest commands cannot pass.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
ORACLE_PATH = REPO_ROOT / "scripts" / "qualify-backend-cell"


def _load():
    loader = SourceFileLoader("qualify_backend_cell", str(ORACLE_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module  # dataclasses resolve annotations through sys.modules
    loader.exec_module(module)
    return module


qbc = _load()
NONCE = "0a1b2c3d"


def _needs_free_tmp():
    free = shutil.disk_usage(qbc.MSB_HOME_PARENT).free if os.path.isdir(qbc.MSB_HOME_PARENT) else 0
    # With a gigabyte of margin: the oracle checks again when it runs, and a test that
    # starts just above the limit must not fail if the free space dips under it.
    return pytest.mark.skipif(free < qbc.MSB_HOME_MIN_FREE_BYTES + (1 << 30),
                              reason=f"the oracle needs {qbc.MSB_HOME_MIN_FREE_BYTES >> 30} GiB (and a margin) free under {qbc.MSB_HOME_PARENT}")


# ---- names and isolation ------------------------------------------------------


@pytest.mark.platform_shared
@pytest.mark.parametrize("backend", ["msb", "sbx"])
@pytest.mark.parametrize("nonce", ["00000000", "0a1b2c3d", "ffffffff"])
def test_generated_credential_names_pass_real_backend_validators(backend, nonce):
    from acq_py import msb, provider_creds, sbx

    names = qbc.make_names(backend, nonce)
    for name in (names.key_env, names.secret_env):
        assert provider_creds.key_env_ok(name)
        assert provider_creds.key_env_owner(name) is None
        assert provider_creds.validate_binding(names.provider, name, [qbc.CRED_HOST]) is None
        assert msb._binding_ok(name, qbc.CRED_HOST)
        assert sbx._env_name_ok(name)
    assert names.key_env != names.secret_env


def test_every_backend_side_identifier_is_nonce_scoped():
    # Fixed names (provider 'opencode-go', env 'KEY', service 'SVC') overwrote and then
    # removed an operator's real binding of the same name.
    names = qbc.make_names("sbx", NONCE)
    for ident in (names.sandbox, names.service, names.provider, names.key_env.lower(), names.value):
        assert NONCE in ident.lower()
    assert names.provider != "opencode-go" and names.key_env != "KEY" and names.service != "SVC"
    assert qbc.make_names("sbx").nonce != qbc.make_names("sbx").nonce


def test_isolated_env_redirects_acq_state_and_drops_caller_seams(tmp_path):
    base = {
        "HOME": "/home/operator", "PATH": "/usr/bin", "PYTHONPATH": "/somewhere/else",
        "XDG_STATE_HOME": "/home/operator/.local/state", "XDG_CONFIG_HOME": "/home/operator/.config",
        "ACQ_STATE_DIR": "/home/operator/acq-state", "ACQ_MSB_BIN": "__stub__",
        "ACQ_SECURITY_MOUNT_STATE": '"ok"', "ACQ_PROVIDER_CREDENTIAL_BINDINGS": "{}",
        "ACQ_MSB_READY_TIMEOUT": "90",
    }
    env = qbc.isolated_env(tmp_path, base)
    for var in qbc.ISOLATED_DIRS:
        assert Path(env[var]).is_dir() and Path(env[var]).is_relative_to(tmp_path), var
    assert "ACQ_MSB_BIN" not in env  # a stub seam would turn a live run into a stubbed one
    assert "ACQ_SECURITY_MOUNT_STATE" not in env and "ACQ_PROVIDER_CREDENTIAL_BINDINGS" not in env
    assert env["ACQ_MSB_READY_TIMEOUT"] == "90"  # timing knobs pass through
    assert env["HOME"] == "/home/operator"  # the backend CLIs keep their login and image cache
    assert env["PYTHONPATH"] == str(REPO_ROOT / "py-acq" / "src")


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable bit")
def test_which_ignores_relative_path_entries(tmp_path, monkeypatch):
    planted = tmp_path / "msb"
    planted.write_text("#!/bin/sh\n")
    planted.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    assert qbc.which("msb", path=os.pathsep.join(["", ".", "rel"])) is None
    assert qbc.which("msb", path=str(tmp_path)) == str(planted)


def test_the_oracle_resolves_programs_with_acqs_own_resolver():
    # One rule for acq and its qualification oracle: acq_py.hostexec, loaded from
    # this checkout (the oracle runs as a script, without py-acq/src on sys.path).
    assert Path(qbc.hostexec.__file__) == REPO_ROOT / "py-acq" / "src" / "acq_py" / "hostexec.py"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows current-directory search")
def test_which_never_finds_a_program_in_the_current_directory_on_windows(tmp_path, monkeypatch):
    # shutil.which searches the current directory first on Windows even when given
    # an explicit path, and accepts batch files through PATHEXT.
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("msb.exe", "sbx.exe", "bash.exe"):
        (ws / name).write_bytes(b"MZ")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "msb.cmd").write_text("@echo off\n")
    monkeypatch.chdir(ws)
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    for name in ("msb", "sbx"):
        assert qbc.which(name, path=str(bin_dir)) is None
    assert qbc.find_bash(str(bin_dir), os_name="nt", environ={}) is None


# ---- the checks, against a fake backend --------------------------------------


class FakeBackend:
    """``acq`` as a compliant backend would answer; each knob breaks one control."""

    EROFS = "denied:sh: 1: cannot create /var/lib/acq/host/.acq-qual-x: Read-only file system"

    def __init__(self, backend, names, state_dir, **knobs):
        self.backend, self.names, self.state_dir = backend, names, state_dir
        self.knobs = {"bind": True, "leak": None, "guest_value": False, "placeholder": True, "kit": True,
                      "ro": True, "echo_only": False, "secrets": True, "create": True, "pid1": True,
                      "mount_opts": "ro,relatime", "write": self.EROFS, "host_dir": True, "host_changes": False,
                      **knobs}
        self.calls: list[list[str]] = []
        self.stdin: list[str | None] = []

    @staticmethod
    def done(rc=0, out=""):
        return SimpleNamespace(returncode=rc, stdout=out, stderr="")

    @property
    def host_dir(self):
        # acq's provenance root is $XDG_STATE_HOME/acq/provenance, not under ACQ_STATE_DIR.
        return self.state_dir.parent / "xdg-state" / "acq" / "provenance" / self.backend / f"{self.names.sandbox}.abc123.config"

    def secret(self, verb):
        if verb[1:4] == ["set", "-g", "usai"] and "--host" not in verb:
            return self.done(0)  # the throwaway key the msb create gate needs (a built-in provider)
        if verb[1] == "set":
            # Both backends bind a non-built-in service only with --host/--env (AGENTS.md).
            if "--host" not in verb or "--env" not in verb:
                return self.done(2)
            if (verb[verb.index("--host") + 1], verb[verb.index("--env") + 1]) != (qbc.CRED_HOST, self.names.secret_env):
                return self.done(2)
        return self.done(0 if self.knobs["secrets"] else 1)

    def __call__(self, argv, *, stdin=None, timeout=None):
        self.calls.append(argv)
        self.stdin.append(stdin)
        k, n = self.knobs, self.names
        verb = argv[2:]
        leak = n.value if k["leak"] == " ".join(verb[:2]) else ""
        if verb[0] == "provider-credential":
            return self.done(0 if k["bind"] or verb[1] != "set" else 1, leak)
        if verb[0] == "secret":
            proc = self.secret(verb)
            return self.done(proc.returncode, leak)
        if verb[0] == "create":
            if k["create"] == "timeout":
                return None  # run_process reports a timed-out step as None
            if k["create"]:
                record = {"name": n.sandbox, **({"ro_host_config": True} if k["ro"] else {})}
                (self.state_dir / self.backend).mkdir(parents=True, exist_ok=True)
                (self.state_dir / self.backend / f"{n.sandbox}.abc123.json").write_text(json.dumps(record))
                if k["host_dir"]:
                    self.host_dir.mkdir(parents=True)
                    (self.host_dir / "agent").write_bytes(b"shell")
            return self.done(0 if k["create"] else 1)
        if verb[0] == "ls":
            return self.done(0, json.dumps({"data": {"sandboxes": [{"name": n.sandbox}]}}))
        if verb[0] == "rm":
            return self.done()
        if verb[0] == "exec":
            return self.guest(verb[-1], " ".join(verb[3:]))
        raise AssertionError(f"unexpected acq call {argv}")

    def guest(self, script, echoed):
        k, n = self.knobs, self.names
        if k["echo_only"]:
            return self.done(0, "[stub exec] " + echoed)
        if "boot=" in script:
            return self.done(0, f"boot={n.seed + 3}\n")
        if "cred=" in script:
            env = f"{n.key_env}=sbx-cs-placeholder" if k["placeholder"] and k["bind"] else ""
            if k["guest_value"]:
                env = f"{n.key_env}={n.value}"
            ph = env.split("=", 1)[1] if env else ""
            pid1 = "pid1=readable" if k["pid1"] else "pid1=unreadable"
            return self.done(0, f"cred={n.seed + 1}\nplaceholder={ph}\nPATH=/usr/bin\n{env}\n{pid1}\n")
        if "kit=" in script:
            return self.done(0, f"kit={n.seed + 2}\n" if k["kit"] else "")
        if "ro=" in script:
            assert qbc.HOST_CONFIG_GUEST_DIR in script and "/proc/mounts" in script
            if k["host_changes"]:
                (self.host_dir / f".acq-qual-{n.nonce}").write_text("x\n")
            opts = f"opts={k['mount_opts']}\n" if k["mount_opts"] else ""
            return self.done(0, f"ro={n.seed + 4}\n{opts}as=root\nwrite={k['write']}\n")
        raise AssertionError(f"unexpected guest script {script}")


class FakeRaw:
    """``sbx secret ls/rm`` for the teardown: one custom secret is ours, the others are the operator's."""

    def __init__(self, names):
        self.removed: list[str] = []
        self.msb_removed: list[str] = []
        self.table = [
            {"scope": "global", "env": "KEY", "placeholder": "sbx-cs-operator", "secret": "<masked>"},
            {"scope": "global", "env": "OPENCODE_GO_API_KEY", "placeholder": "sbx-cs-op2", "secret": "<masked>"},
            "not-an-object", 5, None,  # a malformed table must not crash the teardown
            {"scope": "global", "env": names.key_env, "placeholder": "sbx-cs-ours", "secret": "<masked>"},
        ]

    def __call__(self, argv, *, stdin=None, timeout=None):
        if argv[:3] == ["sbx", "secret", "ls"]:
            return SimpleNamespace(returncode=0, stdout=json.dumps({"custom_secrets": self.table}), stderr="")
        if argv[:4] == ["sbx", "secret", "rm", "--placeholder"]:
            self.removed.append(argv[4])
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if argv[:3] == ["msb", "remove", "--force"]:
            self.msb_removed.append(argv[3])
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected raw call {argv}")


CANARY_LINES = {0: "RESULT: PASS\nRESULT PASS msb=0.7.7 image=i host=Linux x86_64 rev=r dir=d\n",
                1: "RESULT: FAIL\nRESULT FAIL msb=0.7.7 image=i host=Linux x86_64 rev=r dir=d\n"}


def cell(tmp_path, backend="msb", canary=0, deadline=None, windows=False, **knobs):
    """``canary`` is an exit status (0 and 1 come with the canary's RESULT line) or ``(status, stdout)``."""
    names = qbc.make_names(backend, NONCE)
    state = tmp_path / "state"
    fake = FakeBackend(backend, names, state, **knobs)
    raw = FakeRaw(names)
    result = canary if isinstance(canary, tuple) else (canary, CANARY_LINES.get(canary, ""))
    c = qbc.Cell(backend, names, str(tmp_path / "ws"), state, fake, raw, lambda timeout: result,
                 *([deadline] if deadline is not None else []),
                 provenance_dir=tmp_path / "xdg-state" / "acq" / "provenance", windows=windows)
    return c, fake, raw


def teardown_calls(c, fake):
    n = c.names
    return [["--backend", c.backend, "rm", n.sandbox, "--json"],
            ["--backend", c.backend, "secret", "rm", "-g", n.service, "--json"],
            ["--backend", c.backend, "provider-credential", "rm", n.provider, "--json"]]


@pytest.mark.parametrize("backend", ["msb", "sbx"])
def test_a_compliant_backend_passes(tmp_path, backend, capsys):
    c, fake, raw = cell(tmp_path, backend)
    assert c.run() == 0, capsys.readouterr().err
    assert c.failures == [] and c.blocked == []
    verbs = [" ".join(call[2:4]) for call in fake.calls]
    # the credential is bound BEFORE create, so the guest can be checked for it
    assert verbs.index("provider-credential set") < verbs.index("create shell")
    assert all(s in (None, fake.names.value + "\n") for s in fake.stdin)  # the value only ever goes to stdin
    assert all(fake.names.value not in " ".join(call) for call in fake.calls)  # ...never into argv
    assert fake.calls[-3:] == teardown_calls(c, fake)  # teardown always tries every nonce-named removal
    if backend == "sbx":
        assert raw.removed == ["sbx-cs-ours"]  # never the operator's KEY or OPENCODE_GO_API_KEY secret
    else:
        assert raw.msb_removed == [c.names.canary_sandbox]  # in case the canary was killed before cleanup
    secret_set = next(call for call in fake.calls if call[2:4] == ["secret", "set"] and "--host" in call)
    assert secret_set[secret_set.index("--host") + 1] == "qualify.invalid"
    assert secret_set[secret_set.index("--env") + 1] == c.names.secret_env


@pytest.mark.parametrize("backend", ["msb", "sbx"])
def test_the_cell_does_not_pin_an_image_so_acq_uses_its_default(tmp_path, backend, capsys):
    """No ``--image``: the cell creates from acq's own default base image (ADR-0069)."""
    c, fake, _raw = cell(tmp_path, backend)
    assert c.run() == 0, capsys.readouterr().err
    create = next(call for call in fake.calls if call[2] == "create")
    assert "--image" not in create


def test_the_nonce_names_are_printed_first(tmp_path, capsys):
    c, _fake, _raw = cell(tmp_path, "sbx")
    c.run()
    first = capsys.readouterr().err.splitlines()[0]
    for name in (c.names.sandbox, c.names.service, c.names.provider, c.names.key_env, c.names.secret_env):
        assert name in first
    assert c.names.value not in first


ROFS_EACCES = "denied:sh: 1: cannot create /var/lib/acq/host/.acq-qual-x: Permission denied"


@pytest.mark.parametrize(
    "backend,knobs,canary,failed",
    [
        ("msb", {"bind": False}, 0, ["provider-credential set", "guest credential"]),  # msb today
        ("sbx", {"leak": "provider-credential ls"}, 0, ["provider-credential ls"]),
        ("sbx", {"leak": "secret set"}, 0, ["secret set"]),
        ("sbx", {"guest_value": True}, 0, ["guest credential"]),  # the real value reached the guest
        ("msb", {"placeholder": False}, 0, ["guest credential"]),  # bound on the host, absent in the guest
        ("sbx", {"kit": False}, 0, ["kit apply"]),
        ("msb", {"ro": False}, 0, ["ro mount record"]),  # acq does not record the read-only mount
        ("msb", {"mount_opts": ""}, 0, ["ro mount"]),  # nothing mounted at the trusted-config path
        ("msb", {"mount_opts": "rw,relatime"}, 0, ["ro mount"]),
        ("msb", {"write": "ok"}, 0, ["ro mount"]),  # the guest wrote to it
        ("msb", {"write": ROFS_EACCES}, 0, ["ro mount"]),  # denied, but not by a read-only mount
        ("msb", {"host_dir": False}, 0, ["ro mount"]),  # no host directory behind the mount
        ("msb", {"host_changes": True}, 0, ["ro mount"]),  # the host saw the write
        ("msb", {}, 1, ["ro-mount canary"]),  # msb does not enforce :ro
        ("msb", {"secrets": False}, 0, ["secret set"]),  # no host-side secret path
    ],
)
def test_each_missing_control_fails_the_cell_and_is_named(tmp_path, backend, knobs, canary, failed, capsys):
    c, _fake, _raw = cell(tmp_path, backend, canary, **knobs)
    assert c.run() == 1
    assert c.failures == failed
    err = capsys.readouterr().err
    assert all(f"FAIL: {step}" in err for step in failed)
    assert c.names.value not in err  # a failure report never carries the value


@pytest.mark.parametrize("backend", ["msb", "sbx"])
def test_a_secret_set_without_host_and_env_is_what_a_correct_backend_refuses(tmp_path, backend):
    # The fake refuses a non-built-in service without --host/--env, as AGENTS.md says
    # both backends do (sbx would store it and never inject it); the oracle must
    # pass them, so a correct backend is not failed.
    c, fake, _raw = cell(tmp_path, backend)
    assert fake.secret(["secret", "set", "-g", c.names.service, "--json"]).returncode == 2
    assert c.run() == 0


def test_every_control_failure_is_reported_in_one_run(tmp_path):
    # Python msb today: no credential path, no kits, no read-only mount, no secret store.
    c, _fake, _raw = cell(tmp_path, "msb", 0, bind=False, kit=False, ro=False, mount_opts="", write="ok",
                          host_dir=False, secrets=False)
    assert c.run() == 1
    assert c.failures == ["provider-credential set", "guest credential", "kit apply", "ro mount record",
                          "ro mount", "ro mount", "ro mount", "secret set"]


def test_a_backend_that_only_echoes_the_command_cannot_pass(tmp_path):
    c, fake, _raw = cell(tmp_path, "msb", echo_only=True)
    assert c.run() == 1
    assert c.failures == ["exec"]
    assert not any(call[2] == "exec" and "kit=" in call[-1] for call in fake.calls)  # the run stopped


@pytest.mark.parametrize("status", [None, 2, 3, 127, -9, 130, (1, ""), (1, "RESULT PASS msb=x\n"),
                                    (0, ""), (0, "RESULT FAIL msb=x\n"), (None, "RESULT FAIL msb=x\n")])
def test_only_canary_exit_1_with_its_result_fail_line_is_a_failure(tmp_path, status):
    # A FAIL needs the canary's own verdict line, so a bash that died with status 1
    # (a crash, a missing tool) is not reported as msb failing to enforce :ro.
    c, _fake, _raw = cell(tmp_path, "msb", status)
    assert c.run() == 2
    assert c.failures == [] and c.blocked == ["ro-mount canary"]


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("status,out,exit_code", [
    (0, CANARY_LINES[0] + CANARY_LINES[1], 2),
    (0, CANARY_LINES[1] + CANARY_LINES[0], 2),
    (0, CANARY_LINES[0] + CANARY_LINES[0], 2),
    (0, "RESULT PASS extra\n", 2),
    (0, CANARY_LINES[0] + "RESULT PASS extra\n", 2),
    (0, "RESULT PASS msb=x image=i host=Linux x86_64 rev=r\n", 2),
    (0, "RESULT PASS msb= image=i host=Linux x86_64 rev=r dir=d\n", 2),
    (0, "RESULT MAYBE msb=x image=i host=Linux x86_64 rev=r dir=d\n", 2),
    (1, "RESULT FAIL extra\n", 2),
    (1, CANARY_LINES[0] + CANARY_LINES[1], 1),
    (1, CANARY_LINES[1] + CANARY_LINES[0], 1),
    (1, "RESULT PASS extra\n" + CANARY_LINES[1], 1),
    (1, CANARY_LINES[1], 1),
    (0, CANARY_LINES[0].replace("host=Linux x86_64", "host=MINGW64_NT-10.0 x86_64")
        .replace("dir=d", "dir=C:/Users/Test User/evidence"), 0),
    (0, CANARY_LINES[0].replace("host=Linux x86_64", "host=unknown"), 0),
    (0, CANARY_LINES[0].replace("msb=0.7.7", "msb=version not parsed"), 0),
    (0, CANARY_LINES[0].replace("msb=0.7.7", "msb=0.9.0-rc.1"), 0),
])
def test_canary_requires_one_well_formed_result_unless_exit_1_confirms_a_failure(
        tmp_path, windows, status, out, exit_code):
    c, _fake, _raw = cell(tmp_path, canary=(status, out), windows=windows)
    assert c.run() == exit_code
    assert c.failures == (["ro-mount canary"] if exit_code == 1 else [])
    assert c.blocked == (["ro-mount canary"] if exit_code == 2 else [])


def test_windows_qualification_docs_carry_scope_in_transcript_and_pr():
    for name in ("docs/howto/qualification.md",
                 "docs/adr/0066-windows-defaults-to-the-python-implementation.md"):
        text = (REPO_ROOT / name).read_text()
        assert "transcript" in text and "PR text" in text
        assert "ro_host_config" in text and "ro_effect" in text
    assert "ledger PR text" in qbc.__doc__
    assert "QUALIFY-SCOPE skipped=ro_host_config,ro_effect basis=canary" in qbc.__doc__


def test_an_unreadable_pid1_environment_is_a_reported_gap(tmp_path, capsys):
    c, _fake, _raw = cell(tmp_path, "sbx", pid1=False)
    assert c.run() == 2
    assert c.blocked == ["guest credential"]
    assert "/proc/1/environ is unreadable" in capsys.readouterr().err


@pytest.mark.parametrize("canary,exit_code,report", [
    (0, 0, "PASS"),
    (1, 1, "FAIL"),
    (None, 2, "BLOCKED"),
    (2, 2, "BLOCKED"),
    ((0, ""), 2, "BLOCKED"),
    ((1, ""), 2, "BLOCKED"),
    ((0, CANARY_LINES[1]), 2, "BLOCKED"),
    ((1, CANARY_LINES[0]), 2, "BLOCKED"),
    ((2, "detail      : sandbox never became exec-ready\nRESULT BLOCKED msb=x\n"), 2, "BLOCKED"),
])
def test_windows_msb_reports_the_ro_mount_canary_result(tmp_path, capsys, canary, exit_code, report):
    # Windows has no acq-requested mount: qualify msb's :ro enforcement only.
    c, fake, raw = cell(tmp_path, "msb", canary, windows=True, ro=False, mount_opts="", host_dir=False)
    calls = []
    run_canary = c.canary
    c.canary = lambda timeout: calls.append(timeout) or run_canary(timeout)
    assert c.run() == exit_code
    assert calls == [qbc.CANARY_TIMEOUT]
    assert c.failures == (["ro-mount canary"] if report == "FAIL" else [])
    assert c.blocked == (["ro-mount canary"] if report == "BLOCKED" else [])
    assert not any(call[2] == "exec" and "ro=" in call[-1] for call in fake.calls)
    assert raw.msb_removed == [c.names.canary_sandbox]
    err = capsys.readouterr().err
    assert err.splitlines().count("QUALIFY-SCOPE skipped=ro_host_config,ro_effect basis=canary") == 1
    assert f"{report}: ro-mount canary:" in err
    assert "scripts/qualify-msb-ro-mount" in err
    assert "msb's :ro host enforcement, not acq's mount request" in err
    assert "skipped ro_host_config record check and ro_effect guest/host-directory check" in err
    assert "acq does not request the read-only trusted-config mount on Windows" in err
    assert c.names.value not in err
    if report == "PASS":
        assert "proves msb's :ro host enforcement" in err
    if isinstance(canary, tuple) and "sandbox never" in canary[1]:
        assert "sandbox never became exec-ready" in err
    if canary is None:
        assert "no usable bash, or it timed out" in err


def test_windows_canary_blocked_reason_masks_the_secret(tmp_path, capsys):
    c, _fake, _raw = cell(tmp_path, windows=True)
    c.canary = lambda timeout: (2, f"detail      : cannot run {c.names.value}\nRESULT BLOCKED msb=x\n")
    assert c.run() == 2
    err = capsys.readouterr().err
    assert "cannot run <masked>" in err
    assert c.names.value not in err


def test_canary_runner_uses_resolved_bash_and_the_isolated_pinned_environment(tmp_path, monkeypatch):
    names = qbc.make_names("msb", NONCE)
    env = {"PATH": "/absolute/bin", "ACQ_SECRET_NO_LIVE_REFEED": "1", "QUALIFY_IMAGE": "ignored"}
    calls = []
    monkeypatch.setattr(qbc, "find_bash", lambda path: "/git/bin/bash.exe")

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return FakeBackend.done(0, CANARY_LINES[0])

    monkeypatch.setattr(qbc, "run_process", run)
    _acq, _raw, canary = qbc._step_runners(env, tmp_path, names)
    assert canary(42) == (0, CANARY_LINES[0])
    assert calls == [(["/git/bin/bash.exe", str(REPO_ROOT / "scripts/qualify-msb-ro-mount")], {
        "env": qbc.canary_env(env, names), "timeout": 42,
        "cwd": str(REPO_ROOT), "grace": qbc.CANARY_GRACE,
    })]
    monkeypatch.setattr(qbc, "find_bash", lambda path: None)
    assert canary(42) == (None, "")
    assert len(calls) == 1


def test_provenance_root_matches_where_the_isolated_acq_keeps_it(tmp_path):
    env = qbc.isolated_env(tmp_path, {"HOME": "/home/operator", "PATH": "/usr/bin",
                                      "ACQ_PROVENANCE_DIR": "/elsewhere"})
    assert "ACQ_PROVENANCE_DIR" not in env
    root = qbc.provenance_root(env)
    assert root == Path(env["XDG_STATE_HOME"]) / "acq" / "provenance"
    assert root.is_relative_to(tmp_path)


def test_sbx_does_not_run_the_msb_ro_mount_checks(tmp_path):
    c, _fake, _raw = cell(tmp_path, "sbx", 1, ro=False, mount_opts="", host_dir=False)
    assert c.run() == 0


def test_teardown_removes_what_the_run_may_have_created_even_when_create_fails(tmp_path):
    c, fake, raw = cell(tmp_path, "sbx", create=False)
    assert c.run() == 1 and c.failures == ["create"]
    # the sandbox was never reported created, but an abort can land after the
    # backend made it: teardown still tries to remove it
    assert fake.calls[-3:] == teardown_calls(c, fake)
    assert raw.removed == ["sbx-cs-ours"]


@pytest.mark.parametrize("backend", ["msb", "sbx"])
def test_a_stop_signal_during_teardown_does_not_cut_the_removals_short(tmp_path, backend):
    # The harness's timeout SIGTERM, a second Ctrl+C or a SIGBREAK lands while the
    # first removal runs: every removal still runs, and the handlers come back after.
    import signal

    c, fake, raw = cell(tmp_path, backend)
    stops = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGBREAK") if hasattr(signal, n)]
    saved = {sig: signal.getsignal(sig) for sig in stops}

    def signalled(argv, **kwargs):
        if argv[2:3] == ["rm"]:
            for sig in stops:
                signal.raise_signal(sig)
        return fake(argv, **kwargs)

    c.acq = signalled
    try:
        signal.signal(signal.SIGTERM, qbc._terminate)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, qbc._terminate)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        c.teardown()
        assert signal.getsignal(signal.SIGTERM) is qbc._terminate
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)
    assert fake.calls == teardown_calls(c, fake)
    if backend == "sbx":
        assert raw.removed == ["sbx-cs-ours"]
    else:
        assert raw.msb_removed == [c.names.canary_sandbox]


def test_a_spent_deadline_stops_the_run_blocks_it_and_still_tears_down(tmp_path, capsys):
    import time

    c, fake, _raw = cell(tmp_path, "msb", deadline=time.time() - 5)
    assert c.run() == 2
    assert c.blocked == ["deadline"] and c.failures == []
    assert fake.calls == teardown_calls(c, fake)  # no step started; every removal attempted
    assert "BLOCKED: deadline" in capsys.readouterr().err


def test_steps_never_get_more_time_than_the_deadline_leaves(tmp_path):
    import time

    c, fake, _raw = cell(tmp_path, "sbx", deadline=time.time() + 30)
    seen = []
    real = fake.__call__

    def spy(argv, *, stdin=None, timeout=None):
        seen.append(timeout)
        return real(argv, stdin=stdin, timeout=timeout)

    c.acq = spy
    assert c.run() == 0
    steps = seen[:-3]
    assert steps and all(t <= 30 for t in steps)  # create would otherwise get 600 s


def test_find_bash_skips_the_wsl_launcher_and_prefers_git_bash(tmp_path):
    # The PATH search uses shutil.which, which on a real Windows host only finds
    # names with a PATHEXT suffix (and may report it as .EXE), so the fakes found
    # through PATH get .exe there and paths compare case-insensitively.
    suffix = ".exe" if sys.platform == "win32" else ""

    def exe(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return path

    def same(found, expected):
        return found is not None and os.path.normcase(found) == os.path.normcase(str(expected))

    wsl = exe(tmp_path / "Windows" / "System32" / f"bash{suffix}")
    apps = exe(tmp_path / "Users" / "j" / "AppData" / "Local" / "Microsoft" / "WindowsApps" / f"bash{suffix}")
    path = os.pathsep.join([str(wsl.parent), str(apps.parent)])
    assert qbc.find_bash(path, os_name="nt", environ={}) is None
    git = exe(tmp_path / "Program Files" / "Git" / "bin" / "bash.exe")
    assert qbc.find_bash(path, os_name="nt", environ={"ProgramFiles": str(tmp_path / "Program Files")}) == str(git)
    other = exe(tmp_path / "msys64" / "usr" / "bin" / f"bash{suffix}")
    assert same(qbc.find_bash(os.pathsep.join([path, str(other.parent)]), os_name="nt", environ={}), other)
    assert same(qbc.find_bash(str(wsl.parent), os_name="posix"), wsl)  # elsewhere bash is just bash


# ---- the script end to end, against the bundled stubs --------------------------


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.mark.skipif(os.name == "nt", reason="the stub shim is a POSIX shell script")
@pytest.mark.skipif(sys.version_info < (3, 11), reason="the oracle runs the CLI under python -P")
def test_sbx_without_a_usai_key_in_its_table_is_blocked_before_create(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "sbx"
    shim.write_text(
        f"#!/bin/sh\nACQ_SBX_STUB_VERSION=0.51.0 PYTHONPATH={REPO_ROOT / 'py-acq' / 'src'} "
        f"exec {sys.executable} -P -m acq_py._stub_sbx \"$@\"\n"
    )
    shim.chmod(0o755)
    env = {"PATH": os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"]), "HOME": str(home), "TMPDIR": str(tmp_path)}
    proc = subprocess.run([sys.executable, str(ORACLE_PATH), "--backend", "sbx"], env=env,
                          capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "BLOCKED: usai key: sbx holds no global USAI_API_KEY secret" in proc.stderr
    assert not (home / ".docker-sbx" / "catalog.json").exists() or "acq-qual" not in (
        home / ".docker-sbx" / "catalog.json").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="the stub shims are POSIX shell scripts")
@pytest.mark.skipif(sys.version_info < (3, 11), reason="the oracle runs the CLI under python -P")
@pytest.mark.parametrize("backend,version", [pytest.param("msb", "0.8.4", marks=_needs_free_tmp()), ("sbx", "0.51.0")])
def test_the_script_leaves_the_callers_acq_state_alone_and_a_stub_cannot_pass(tmp_path, backend, version):
    caller = tmp_path / "caller"
    dirs = {v: caller / v.lower() for v in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME",
                                             "XDG_CACHE_HOME", "ACQ_STATE_DIR", "ACQ_SECRET_STORE_DIR", "TMPDIR")}
    for path in dirs.values():
        path.mkdir(parents=True)
    # The operator's own state: a binding the docs use as the example, and config.
    binding = dirs["ACQ_STATE_DIR"] / "provider-credentials" / "opencode-go.json"
    binding.parent.mkdir()
    binding.write_text('{"provider": "opencode-go", "key_env": "OPENCODE_GO_API_KEY"}')
    (dirs["XDG_CONFIG_HOME"] / "acq").mkdir()
    (dirs["XDG_CONFIG_HOME"] / "acq" / "config.yaml").write_text("schema: 1\n")
    before = {v: _snapshot(p) for v, p in dirs.items() if v not in ("HOME", "TMPDIR")}

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / backend
    shim.write_text(
        f"#!/bin/sh\nACQ_{backend.upper()}_STUB_VERSION={version} PYTHONPATH={REPO_ROOT / 'py-acq' / 'src'} "
        f"exec {sys.executable} -P -m acq_py._stub_{backend} \"$@\"\n"
    )
    shim.chmod(0o755)
    env = {"PATH": os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"]), **{v: str(p) for v, p in dirs.items()}}
    if backend == "sbx":  # the operator's sbx already holds a usai key (the create gate checks sbx's table)
        table = dirs["HOME"] / ".docker-sbx" / "custom-secrets.json"
        table.parent.mkdir()
        table.write_text(json.dumps(
            [{"scope": "global", "env": "USAI_API_KEY", "placeholder": "sbx-cs-usai", "targets": ["api.gsa.usai.gov"]}]
        ), encoding="utf-8")
    driver = Path(__file__).parent / "subprocess_fixture" / "qualify_stub.py"
    proc = subprocess.run([sys.executable, str(driver), str(ORACLE_PATH), "--backend", backend], env=env,
                          capture_output=True, text=True, timeout=300, cwd=tmp_path)

    # The stub echoes a command instead of running it in a guest: never a pass.
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "FAIL: exec: the guest did not run the probe" in proc.stderr
    after = {v: _snapshot(p) for v, p in dirs.items() if v not in ("HOME", "TMPDIR")}
    assert after == before  # nothing written, replaced or removed in the caller's acq dirs
    assert list(dirs["TMPDIR"].iterdir()) == []  # the private tree is cleaned up


@pytest.mark.skipif(os.name == "nt", reason="the stub shims are POSIX shell scripts")
@pytest.mark.skipif(sys.version_info < (3, 11), reason="the oracle runs the CLI under python -P")
@_needs_free_tmp()
def test_sigterm_mid_create_still_tears_the_sandbox_down(tmp_path):
    # The harness sends SIGTERM when a run outlives its timeout. The oracle must turn
    # it into SystemExit and run teardown, which removes the nonce-named sandbox even
    # though acq never reported it created (the backend made it, then hung).
    import signal
    import time

    home, tmp = tmp_path / "home", tmp_path / "tmp"
    home.mkdir(), tmp.mkdir()
    log, mark = tmp_path / "msb.log", tmp_path / "hung"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "msb"
    shim.write_text(
        "#!/bin/sh\n"
        f"echo \"$*\" >> {log}\n"
        f"if [ \"$1\" = exec ] && [ ! -e {mark} ]; then touch {mark}; exec sleep 20; fi\n"
        f"ACQ_MSB_STUB_VERSION=0.7.7 PYTHONPATH={REPO_ROOT / 'py-acq' / 'src'} "
        f"exec {sys.executable} -P -m acq_py._stub_msb \"$@\"\n"
    )
    shim.chmod(0o755)
    env = {"PATH": os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"]), "HOME": str(home), "TMPDIR": str(tmp),
           "XDG_STATE_HOME": str(tmp_path / "state"), "XDG_CONFIG_HOME": str(tmp_path / "cfg")}
    proc = subprocess.Popen([sys.executable, str(ORACLE_PATH), "--backend", "msb"], env=env, cwd=tmp_path,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(600):
            if mark.exists() or proc.poll() is not None:
                break
            time.sleep(0.1)
        assert mark.exists(), "create never reached the backend's readiness exec"
        proc.send_signal(signal.SIGTERM)
        _out, err = proc.communicate(timeout=120)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 128 + signal.SIGTERM
    sandbox = next(x for x in err.splitlines() if "sandbox=" in x).split("sandbox=")[1].split()[0]
    calls = log.read_text().splitlines()
    assert any(c.startswith("create") and sandbox in c for c in calls)
    after = calls[calls.index(next(c for c in calls if c.startswith("exec"))) + 1:]
    assert any(c.startswith("remove") and sandbox in c for c in after), calls
    catalog = home / ".microsandbox" / "catalog.json"
    assert sandbox not in (catalog.read_text() if catalog.exists() else "")
    assert list(tmp.iterdir()) == []  # the private state tree is gone too



@pytest.mark.skipif(os.name == "nt", reason="MSB_HOME is not redirected on Windows")
def test_private_msb_home_is_short_empty_and_real():
    home = qbc.private_msb_home("/tmp", min_free=0)  # pytest's own tmp_path is already too long for msb
    try:
        assert home is not None and home.is_dir() and list(home.iterdir()) == []
        assert home == home.resolve() and home.parent == Path("/tmp").resolve()
        assert len(os.fsencode(home)) <= qbc.MSB_HOME_MAX_BYTES
    finally:
        if home is not None:
            shutil.rmtree(home, ignore_errors=True)


@pytest.mark.skipif(os.name == "nt", reason="MSB_HOME is not redirected on Windows")
def test_private_msb_home_refuses_a_path_too_long_or_a_missing_parent(tmp_path):
    deep = tmp_path / ("d" * 60)
    deep.mkdir()
    assert qbc.private_msb_home(str(deep), min_free=0) is None
    assert list(deep.iterdir()) == []  # the too-long directory is not left behind
    assert qbc.private_msb_home(str(tmp_path / "missing"), min_free=0) is None


@pytest.fixture
def restore_stop_signals():
    # main() installs the oracle's stop handlers, which would outlive the test.
    import signal

    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)


@pytest.mark.skipif(os.name == "nt", reason="MSB_HOME is not redirected on Windows")
def test_msb_run_without_a_usable_private_home_is_blocked_not_run_against_the_real_one(
        monkeypatch, capsys, restore_stop_signals):
    calls = []
    monkeypatch.setattr(qbc, "which", lambda name, path=None: "/usr/bin/msb")
    monkeypatch.setattr(qbc, "private_msb_home", lambda *a: None)
    monkeypatch.setattr(qbc, "_run_cell", lambda *a, **k: calls.append(a) or 0)
    assert qbc.main(["--backend", "msb"]) == 2
    assert "BLOCKED: msb state" in capsys.readouterr().err
    assert calls == []


@pytest.mark.skipif(os.name == "nt", reason="MSB_HOME is not redirected on Windows")
def test_private_msb_home_needs_free_space_for_the_image(tmp_path):
    assert qbc.private_msb_home(str(tmp_path), min_free=2**62) is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_remove_tree_deletes_read_only_layers(tmp_path):
    layer = tmp_path / "root" / "layer"
    layer.mkdir(parents=True)
    (layer / "f").write_text("x")
    layer.chmod(0o500)
    qbc.remove_tree(tmp_path / "root")
    assert not (tmp_path / "root").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_remove_tree_never_chmods_through_a_layer_symlink(tmp_path):
    # A read-only layer holding a symlink to an operator-owned sentinel outside the tree:
    # unlinking must repair the layer directory, never follow the link to the sentinel.
    sentinel = tmp_path / "sentinel"
    sentinel.write_text("keep", encoding="utf-8")
    sentinel.chmod(0o600)
    layer = tmp_path / "root" / "layer"
    layer.mkdir(parents=True)
    (layer / "link").symlink_to(sentinel)
    layer.chmod(0o500)
    qbc.remove_tree(tmp_path / "root")
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert stat.S_IMODE(sentinel.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_remove_tree_leaves_unreadable_layers_without_raising(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses directory read permissions")
    root = tmp_path / "root"
    layer = root / "layer"
    layer.mkdir(parents=True)
    (layer / "file").write_text("keep", encoding="utf-8")
    layer.chmod(0)
    try:
        qbc.remove_tree(root)
        assert layer.exists()  # best effort: caller reports the retained state
    finally:
        layer.chmod(0o700)
        shutil.rmtree(root)


def test_remove_tree_does_not_retry_directory_open_with_missing_flags(tmp_path):
    # Also cover hosts whose rmtree does not use the fd-based implementation.
    qbc._make_writable(os.open, str(tmp_path), None, root=tmp_path)


def test_remove_tree_does_not_repair_the_shared_parent(tmp_path, monkeypatch):
    root = tmp_path / "private"
    root.mkdir()
    calls = []
    monkeypatch.setattr(os, "chmod", lambda *a, **kw: calls.append(a))
    qbc._make_writable(os.rmdir, str(root), None, root=root)
    assert calls == []
    assert root.exists()


@pytest.mark.skipif(os.name == "nt", reason="MSB_HOME is not redirected on Windows")
def test_a_stop_signal_after_the_directory_is_made_does_not_leave_it_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "resolve", lambda self, *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        qbc.private_msb_home(str(tmp_path), min_free=0)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="the stub shims are POSIX shell scripts")
@pytest.mark.skipif(sys.version_info < (3, 11), reason="the oracle runs the CLI under python -P")
@_needs_free_tmp()
def test_an_msb_run_never_touches_the_callers_running_sandboxes_and_removes_its_own_state(tmp_path):
    # A caller whose own msb already has a running sandbox: msb keeps its catalog under
    # MSB_HOME, and acq's credential steps re-feed every running sandbox in it.
    caller_msb = tmp_path / "caller-msb"
    catalog = caller_msb / ".microsandbox" / "catalog.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({"operators-box": "running"}), encoding="utf-8")
    before = catalog.read_text(encoding="utf-8")
    home, tmp, log = tmp_path / "home", tmp_path / "tmp", tmp_path / "msb.log"
    home.mkdir(), tmp.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "msb"
    shim.write_text(
        "#!/bin/sh\n"
        f"echo \"MSB_HOME=$MSB_HOME NO_REFEED=$ACQ_SECRET_NO_LIVE_REFEED $*\" >> {log}\n"
        f"ACQ_MSB_STUB_VERSION=0.7.7 PYTHONPATH={REPO_ROOT / 'py-acq' / 'src'} "
        f"exec {sys.executable} -P -m acq_py._stub_msb \"$@\"\n"
    )
    shim.chmod(0o755)
    env = {"PATH": os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"]), "HOME": str(home), "TMPDIR": str(tmp),
           "MSB_HOME": str(caller_msb)}
    proc = subprocess.run([sys.executable, str(ORACLE_PATH), "--backend", "msb"], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=300)

    assert catalog.read_text(encoding="utf-8") == before
    text = log.read_text(encoding="utf-8")
    calls = [c for c in text.splitlines() if c.startswith("MSB_HOME=")]  # a call's argv may span lines
    assert calls and "operators-box" not in text, text
    assert not any(c.startswith(f"MSB_HOME={caller_msb} ") for c in calls), calls
    assert all(" NO_REFEED=1 " in c for c in calls), calls  # the only protection where MSB_HOME is not redirected
    private = {c.split()[0] for c in calls}
    assert len(private) == 1, private  # one private MSB_HOME for every call, the canary's included
    path = Path(private.pop().removeprefix("MSB_HOME="))
    assert path != caller_msb and len(os.fsencode(path)) <= qbc.MSB_HOME_MAX_BYTES
    assert f"msb-home={path}" in proc.stderr  # printed up front, for a hand cleanup after a hard kill
    assert not path.exists()  # removed with the run
    assert list(tmp.iterdir()) == []


def test_a_timed_out_msb_create_is_blocked_not_failed(tmp_path, capsys):
    c, _fake, _raw = cell(tmp_path, "msb", create="timeout")
    assert c.boot() is False
    assert c.blocked == ["create"] and c.failures == []
    # Through run(): a blocked-only boot is BLOCKED (exit 2), not FAIL, and teardown still ran.
    grown = tmp_path / "run"
    grown.mkdir()
    c2, fake2, _raw2 = cell(grown, "msb", create="timeout")
    assert c2.run() == 2, capsys.readouterr().err
    assert fake2.calls[-3:] == teardown_calls(c2, fake2)


def test_a_timed_out_sbx_create_is_still_a_failure(tmp_path):
    c, _fake, _raw = cell(tmp_path, "sbx", create="timeout")
    assert c.boot() is False
    assert c.failures == ["create"]


def test_canary_env_pins_the_image_and_names_the_sandbox_after_the_run(tmp_path):
    names = qbc.make_names("msb", NONCE)
    env = qbc.canary_env({"PATH": "/usr/bin", "QUALIFY_IMAGE": "evil:latest", "EXPECT_SHA": "x",
                          "QUALIFY_SANDBOX_NAME": "acq-qual-ro-someone-elses", "STEP_TIMEOUT": "900"}, names)
    assert env == {"PATH": "/usr/bin", "STEP_TIMEOUT": "900", "QUALIFY_SANDBOX_NAME": f"acq-qual-ro-{NONCE}"}


def test_a_step_cut_short_by_the_deadline_is_blocked_not_failed(tmp_path):
    import time

    c, fake, _raw = cell(tmp_path, "msb", deadline=time.time() + 600)
    real = fake.__call__

    def slow_create(argv, *, stdin=None, timeout=None):
        if argv[2] == "create":
            c.deadline = time.time() - 1  # the step used up the budget and came back with nothing
            return None
        return real(argv, stdin=stdin, timeout=timeout)

    c.acq = slow_create
    assert c.run() == 2
    assert c.failures == [] and c.blocked == ["deadline"]


def test_a_canary_cut_short_by_the_deadline_is_blocked_not_failed(tmp_path):
    import time

    c, _fake, _raw = cell(tmp_path, "msb", deadline=time.time() + 600)

    def canary(timeout):
        c.deadline = time.time() - 1
        return None, ""

    c.canary = canary
    assert c.run() == 2
    assert c.failures == [] and c.blocked == ["deadline"]


# ---- run_process: a stopped subprocess's whole group gets SIGTERM, then a grace ----


def _trapping_script(tmp_path):
    """A shell that starts a grandchild and records whether its TERM trap ran."""
    script = tmp_path / "child.sh"
    script.write_text(
        "#!/bin/sh\n"
        f"trap 'echo cleaned > {tmp_path}/trap; exit 143' TERM\n"
        f"sleep 60 & echo $! > {tmp_path}/grandchild\n"
        "wait\n"
    )
    return script


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie still answers kill(0); it is not running
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return True


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")
def test_run_process_stops_the_whole_group_on_timeout_and_lets_its_cleanup_run(tmp_path):
    import time

    script = _trapping_script(tmp_path)
    assert qbc.run_process(["/bin/sh", str(script)], env=dict(os.environ), timeout=1.0, grace=10.0) is None
    assert (tmp_path / "trap").read_text().strip() == "cleaned"  # not SIGKILLed: its trap ran
    pid = int((tmp_path / "grandchild").read_text())
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    assert not _alive(pid)  # the grandchild (think: msb create) was stopped too


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_run_process_stops_the_group_when_the_oracle_is_interrupted(tmp_path):
    # SIGTERM to the oracle (or Ctrl+C) arrives while it waits on a child: the child
    # group still gets SIGTERM and its grace before the oracle tears down.
    import signal

    script = _trapping_script(tmp_path)

    def interrupt(*_):
        raise SystemExit(143)

    old = signal.signal(signal.SIGALRM, interrupt)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    try:
        with pytest.raises(SystemExit):
            qbc.run_process(["/bin/sh", str(script)], env=dict(os.environ), timeout=60.0, grace=10.0)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    assert (tmp_path / "trap").read_text().strip() == "cleaned"


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_run_process_kills_a_group_that_ignores_sigterm_after_the_grace(tmp_path):
    import time

    started = time.monotonic()
    proc = qbc.run_process(["/bin/sh", "-c", "trap '' TERM; sleep 60"], env=dict(os.environ), timeout=0.5, grace=0.5)
    assert proc is None and time.monotonic() - started < 30


def test_run_process_honours_its_timeout_while_waiting_in_slices(monkeypatch):
    # Each wait returns within WAIT_SLICE (so a SIGBREAK handler runs promptly on
    # Windows), yet the step as a whole still gets exactly its timeout.
    import time

    waits = []

    class Spy(subprocess.Popen):
        def communicate(self, input=None, timeout=None):
            waits.append(timeout)
            return super().communicate(input, timeout=timeout)

    monkeypatch.setattr(qbc.subprocess, "Popen", Spy)
    started = time.monotonic()
    proc = qbc.run_process([sys.executable, "-c", "import time; time.sleep(30)"], env=dict(os.environ),
                           timeout=2.5, grace=1.0)
    elapsed = time.monotonic() - started
    assert proc is None
    assert 2.5 <= elapsed < 2.5 + 1.0 + 3.0  # the timeout, then at most the grace and a reap
    assert len(waits) >= 3 and all(w is not None and w <= qbc.WAIT_SLICE for w in waits)


def test_run_process_captures_all_output_of_a_child_slower_than_one_slice():
    script = (
        "import sys, time\n"
        "data = sys.stdin.read()\n"
        "for i in range(4):\n"
        "    print(f'line {i} ' + 'x' * 50000, flush=True)\n"
        "    print(f'err {i}', file=sys.stderr, flush=True)\n"
        "    time.sleep(0.6)\n"
        "print('got ' + data.strip(), flush=True)\n"
    )
    proc = qbc.run_process([sys.executable, "-c", script], env=dict(os.environ), stdin="value\n", timeout=30.0)
    assert proc is not None and proc.returncode == 0
    assert proc.stdout.splitlines() == [f"line {i} " + "x" * 50000 for i in range(4)] + ["got value"]
    assert proc.stderr.splitlines() == [f"err {i}" for i in range(4)]


@pytest.mark.skipif(os.name == "nt", reason="POSIX sessions")
def test_run_process_does_not_wait_on_a_process_that_left_the_group():
    # ``setsid`` puts the sleeper outside the killed group, still holding the pipes.
    import shutil
    import time

    if shutil.which("setsid") is None:
        pytest.skip("setsid is not available")
    started = time.monotonic()
    proc = qbc.run_process(["sh", "-c", "setsid sleep 8 & sleep 30"], env=dict(os.environ), timeout=1, grace=1)
    assert proc is None and time.monotonic() - started < 6


class _FakeStep:
    """A stand-in for a step's ``Popen``: no real process, every call recorded."""

    def __init__(self, events, *, exits=True, ignores_stop=False, interrupt=False):
        self.events, self.exits, self.ignores_stop, self.interrupt = events, exits, ignores_stop, interrupt
        self.pid, self.returncode, self.dead = 4242, None, False
        self.stdin = self.stdout = self.stderr = None

    def communicate(self, input=None, timeout=None):
        self.events.append("wait")
        if self.interrupt:
            self.interrupt = False
            raise KeyboardInterrupt  # the operator's Ctrl+C lands while the oracle waits
        if self.exits or self.dead:
            self.returncode = 0 if self.exits else 1
            return "", ""
        raise subprocess.TimeoutExpired("step", timeout)

    def send_signal(self, sig):
        self.events.append(("signal", sig))
        self.dead = self.dead or not self.ignores_stop

    def kill(self):
        self.events.append("kill")
        self.dead = True

    def wait(self, timeout=None):
        return self.returncode


def test_a_second_stop_signal_does_not_cut_a_steps_stop_short(monkeypatch):
    # A terminal's Ctrl+C reaches the oracle as SIGINT, and the harness forwards a
    # SIGTERM as well. That second signal lands while the oracle is stopping the
    # step it was waiting on; the step must still get its stop and, as it ignores
    # it, the kill, and the first interrupt is the one that propagates.
    import signal

    events = []
    step = _FakeStep(events, exits=False, ignores_stop=True, interrupt=True)

    def signal_group(proc, kill, job=None):
        # Recorded only: the fake's pid must never reach a real killpg.
        events.append("group kill" if kill else "group stop")
        if kill:
            step.dead = True
        else:
            signal.raise_signal(signal.SIGTERM)  # the harness's forwarded stop

    monkeypatch.setattr(qbc, "_spawn", lambda argv, **kwargs: (step, None))
    monkeypatch.setattr(qbc, "_signal_group", signal_group)
    saved = signal.signal(signal.SIGTERM, qbc._terminate)
    try:
        with pytest.raises(KeyboardInterrupt):
            qbc.run_process(["step"], env={}, timeout=5.0, grace=0.05)
        assert signal.getsignal(signal.SIGTERM) is qbc._terminate
    finally:
        signal.signal(signal.SIGTERM, saved)
    assert events[:4] == ["wait", "group stop", "wait", "group kill"]  # the stop ran to the end


def _stop_handlers():
    import signal

    return {s: signal.getsignal(s) for s in qbc._stop_signals()}


def _restore_handlers(saved):
    import signal

    for sig, handler in saved.items():
        signal.signal(sig, handler)


def test_a_sigterm_that_lands_while_ctrl_c_is_still_unwinding_does_not_leave_the_step_running(monkeypatch):
    # A terminal's Ctrl+C reaches the oracle as SIGINT and the harness forwards a
    # SIGTERM as well. Here the SIGTERM lands at the worst moment: the
    # KeyboardInterrupt is still unwinding and run_process has just entered its
    # handler, before any guard of its own is in place. The oracle's SIGINT
    # handler must already have closed that window, so the step is still stopped.
    import signal

    events = []
    step = _FakeStep(events, exits=False, ignores_stop=True)
    unwinding = SimpleNamespace(now=False)
    waits = []

    def communicate(input=None, timeout=None):
        events.append("wait")
        if not waits:
            waits.append(timeout)
            try:
                signal.raise_signal(signal.SIGINT)  # the terminal's Ctrl+C
            finally:
                unwinding.now = True
        if step.dead:
            step.returncode = 1
            return "", ""
        raise subprocess.TimeoutExpired("step", timeout)

    guard = qbc._ignore_stop_signals

    def guard_with_a_late_sigterm():
        if unwinding.now:
            unwinding.now = False
            signal.raise_signal(signal.SIGTERM)  # the harness's forwarded stop
        return guard()

    def signal_group(proc, kill, job=None):
        # Recorded only: the fake's pid must never reach a real killpg.
        events.append("group kill" if kill else "group stop")
        step.dead = step.dead or kill

    step.communicate = communicate
    monkeypatch.setattr(qbc, "_spawn", lambda argv, **kwargs: (step, None))
    monkeypatch.setattr(qbc, "_signal_group", signal_group)
    monkeypatch.setattr(qbc, "_ignore_stop_signals", guard_with_a_late_sigterm)
    saved = _stop_handlers()
    try:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        qbc._install_stop_handlers()  # as main() does
        with pytest.raises(KeyboardInterrupt):
            qbc.run_process(["step"], env={}, timeout=5.0, grace=0.05)
    finally:
        _restore_handlers(saved)
    assert events == ["wait", "group stop", "wait", "group kill", "wait"]  # stopped, then killed


def test_the_first_stop_signal_swallows_every_later_one():
    import signal

    saved = _stop_handlers()
    stops = qbc._stop_signals()
    try:
        for first, raised in ((signal.SIGINT, KeyboardInterrupt), (signal.SIGTERM, SystemExit)):
            signal.signal(signal.SIGINT, signal.default_int_handler)
            qbc._install_stop_handlers()
            assert signal.getsignal(signal.SIGINT) is qbc._interrupt
            assert signal.getsignal(signal.SIGTERM) is qbc._terminate
            with pytest.raises(raised):
                signal.raise_signal(first)
            assert all(signal.getsignal(s) is qbc._swallow for s in stops)
            for later in stops:
                signal.raise_signal(later)  # swallowed: nothing is raised
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # e.g. started as a background job
        qbc._install_stop_handlers()
        assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    finally:
        _restore_handlers(saved)


# ---- Windows: each step runs in a Job object, which the forced kill terminates ----


@pytest.fixture
def windows(monkeypatch):
    """Drive the oracle's process handling down its Windows path, with fakes for the OS."""
    state = SimpleNamespace(events=[], exits=True, ignores_stop=False, adopt_error=None, step=None)

    class Job:
        def terminate(self):
            state.events.append("terminate")
            state.step.dead = True

        def release(self):
            state.events.append("release")

    def popen(argv, **kwargs):
        state.events.append(("spawn", kwargs.get("creationflags")))
        state.step = _FakeStep(state.events, exits=state.exits, ignores_stop=state.ignores_stop)
        return state.step

    def adopt(pid):
        state.events.append(("adopt", pid))
        if state.adopt_error is not None:
            raise state.adopt_error
        return Job()

    def no_run(*args, **kwargs):
        raise AssertionError(f"unexpected subprocess.run{args}")  # e.g. a taskkill

    monkeypatch.setattr(qbc.subprocess, "Popen", popen)
    monkeypatch.setattr(qbc.subprocess, "run", no_run)
    monkeypatch.setattr(qbc.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(qbc.signal, "CTRL_BREAK_EVENT", 1, raising=False)
    monkeypatch.setattr(qbc.StepJob, "adopt", staticmethod(adopt))
    monkeypatch.setattr(qbc, "_is_windows", lambda: True)
    return state


def test_on_windows_a_step_starts_suspended_in_its_own_job_which_is_released_after(windows):
    proc = qbc.run_process(["step"], env={}, timeout=5.0)
    assert proc is not None and proc.returncode == 0
    assert windows.events == [("spawn", 0x200 | qbc.CREATE_SUSPENDED), ("adopt", 4242), "wait", "release"]


def test_on_windows_the_forced_kill_terminates_the_steps_job(windows):
    windows.exits, windows.ignores_stop = False, True
    assert qbc.run_process(["step"], env={}, timeout=0.05, grace=0.05) is None
    events = windows.events
    assert events[:3] == [("spawn", 0x200 | qbc.CREATE_SUSPENDED), ("adopt", 4242), "wait"]
    # CTRL_BREAK first, and only after the grace the job; nothing is looked up by pid.
    assert events.index(("signal", 1)) < events.index("terminate")
    assert "kill" not in events


def test_on_windows_a_step_that_honours_ctrl_break_is_not_killed(windows):
    windows.exits = False
    assert qbc.run_process(["step"], env={}, timeout=0.05, grace=0.05) is None
    assert ("signal", 1) in windows.events and windows.events[-1] == "release"
    assert "terminate" not in windows.events and "kill" not in windows.events


def test_on_windows_a_step_that_cannot_join_a_job_is_killed_before_it_runs(windows):
    windows.adopt_error = OSError("no job")
    assert qbc.run_process(["step"], env={}, timeout=5.0) is None
    assert windows.events[:3] == [("spawn", 0x200 | qbc.CREATE_SUSPENDED), ("adopt", 4242), "kill"]


def test_on_windows_a_stop_before_the_step_joins_its_job_kills_the_suspended_step(windows):
    windows.adopt_error = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        qbc.run_process(["step"], env={}, timeout=5.0)
    assert windows.events[:3] == [("spawn", 0x200 | qbc.CREATE_SUSPENDED), ("adopt", 4242), "kill"]


def test_step_job_drives_the_job_object_api(monkeypatch):
    import ctypes

    calls = []

    def api(name, result=1):
        def call(*args):
            if name == "SetInformationJobObject":
                info = args[2]._obj  # the structure passed by reference
                calls.append((name, args[0], args[1], info.BasicLimitInformation.LimitFlags, args[3]))
            else:
                calls.append((name, *args))
            return result
        return call

    fake = SimpleNamespace(
        CreateJobObjectW=api("CreateJobObjectW", 77), SetInformationJobObject=api("SetInformationJobObject"),
        OpenProcess=api("OpenProcess", 88), AssignProcessToJobObject=api("AssignProcessToJobObject"),
        NtResumeProcess=api("NtResumeProcess", 0), TerminateJobObject=api("TerminateJobObject"),
        CloseHandle=api("CloseHandle"),
    )
    # The job code is acq's own (acq_py.hostexec), which the oracle loads by path.
    monkeypatch.setattr(qbc.hostexec, "_win32", lambda: fake)
    monkeypatch.setattr(qbc.hostexec, "_win_error", lambda: OSError("win32 failure"))
    size = ctypes.sizeof(qbc._ExtendedLimits)

    job = qbc.StepJob.adopt(4242)
    assert calls == [
        ("CreateJobObjectW", None, None),
        ("SetInformationJobObject", 77, 9, 0x2000 | 0x800, size),  # kill on job close; breakaway allowed
        ("OpenProcess", 0x0901, False, 4242),  # terminate, set quota, suspend/resume
        ("AssignProcessToJobObject", 77, 88),
        ("NtResumeProcess", 88),  # resumed only once it is in the job
        ("CloseHandle", 88),
    ]
    calls.clear()
    job.release()  # the limit is lifted before the handle closes
    assert calls == [("SetInformationJobObject", 77, 9, 0x800, size), ("CloseHandle", 77)]
    calls.clear()
    job.release()
    job.terminate()
    assert calls == []  # closed once

    job = qbc.StepJob.adopt(4242)
    calls.clear()
    job.terminate()
    job.release()
    assert calls == [("TerminateJobObject", 77, 1), ("CloseHandle", 77)]

    fake.NtResumeProcess = api("NtResumeProcess", -1073741790)
    calls.clear()
    with pytest.raises(OSError, match="NtResumeProcess"):
        qbc.StepJob.adopt(4242)
    assert calls[-2:] == [("CloseHandle", 88), ("CloseHandle", 77)]  # nothing is left open

    fake.AssignProcessToJobObject = api("AssignProcessToJobObject", 0)
    calls.clear()
    with pytest.raises(OSError):
        qbc.StepJob.adopt(4242)
    assert ("NtResumeProcess", 88) not in calls  # a process outside the job is never resumed
    assert calls[-2:] == [("CloseHandle", 88), ("CloseHandle", 77)]


def test_the_job_limit_structure_has_the_windows_layout():
    import ctypes

    if ctypes.sizeof(ctypes.c_void_p) != 8:
        pytest.skip("the expected sizes are the 64-bit ones")
    assert ctypes.sizeof(qbc._BasicLimits) == 64
    assert qbc._BasicLimits.LimitFlags.offset == 16
    assert ctypes.sizeof(qbc._ExtendedLimits) == 144


# Live Windows checks: real processes, a real Job object.

_STUBBORN_STEP = """\
import os, signal, subprocess, sys, time
pidfile, log = sys.argv[1], sys.argv[2]
def note(*_):
    with open(log, 'a') as f:
        f.write(f'{os.getpid()} break\\n')
signal.signal(signal.SIGBREAK, note)  # CTRL_BREAK is noted, then ignored
with open(log, 'a') as f:
    f.write(f'{os.getpid()} ready\\n')
if pidfile != '-':
    # A venv's python.exe is a launcher that runs the interpreter as its own child,
    # so the grandchild's pid is the one it logs, not necessarily child.pid.
    child = subprocess.Popen([sys.executable, __file__, '-', log])
    ready = []
    for _ in range(600):
        with open(log) as f:
            ready = [line.split()[0] for line in f if line.endswith(' ready\\n')]
        if len(ready) >= 2:
            break
        time.sleep(0.05)
    with open(pidfile + '.tmp', 'w') as f:
        f.write(' '.join(sorted({*ready, str(child.pid)})))
    os.replace(pidfile + '.tmp', pidfile)
for _ in range(1200):
    time.sleep(0.1)
"""

_DRIVER = """\
import importlib.util, os, sys
from importlib.machinery import SourceFileLoader
loader = SourceFileLoader('qualify_backend_cell_driver', sys.argv[1])
spec = importlib.util.spec_from_loader(loader.name, loader)
module = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = module
loader.exec_module(module)
module.run_process([sys.executable, *sys.argv[2:]], env=dict(os.environ), timeout=120.0)
"""


class _Win:
    """Process handles for the live Windows checks (a handle pins its pid)."""

    def __init__(self):
        import ctypes

        self.ctypes = ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        h = ctypes.c_void_p
        for name, args, res in (("OpenProcess", [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32], h),
                                ("WaitForSingleObject", [h, ctypes.c_uint32], ctypes.c_uint32),
                                ("TerminateProcess", [h, ctypes.c_uint], ctypes.c_int),
                                ("CloseHandle", [h], ctypes.c_int),
                                ("GetCurrentProcess", [], h),
                                ("GetProcessHandleCount", [h, ctypes.POINTER(ctypes.c_uint32)], ctypes.c_int)):
            getattr(k, name).argtypes, getattr(k, name).restype = args, res
        self.k = k

    def open(self, pid):
        # SYNCHRONIZE | PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION
        handle = self.k.OpenProcess(0x00100000 | 0x0001 | 0x1000, False, pid)
        assert handle, f"process {pid} is already gone"
        return handle

    def ended(self, handle, seconds=0.0):
        return self.k.WaitForSingleObject(handle, int(seconds * 1000)) == 0

    def kill(self, handle):
        self.k.TerminateProcess(handle, 1)
        self.k.CloseHandle(handle)

    def handle_count(self):
        count = self.ctypes.c_uint32()
        assert self.k.GetProcessHandleCount(self.k.GetCurrentProcess(), self.ctypes.byref(count))
        return count.value


def _wait_for(path, seconds=60.0):
    import time

    end = time.monotonic() + seconds
    while not path.exists():
        assert time.monotonic() < end, f"{path.name} never appeared"
        time.sleep(0.05)
    return [int(x) for x in path.read_text().split()]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job objects")
def test_on_windows_the_forced_kill_ends_a_grandchild_that_ignores_ctrl_break_and_nothing_else(tmp_path):
    import threading

    win = _Win()
    step, pids, log = tmp_path / "step.py", tmp_path / "pids", tmp_path / "log"
    step.write_text(_STUBBORN_STEP)
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    result = []
    # The timeout leaves room for two interpreter start-ups on a slow host.
    runner = threading.Thread(target=lambda: result.append(qbc.run_process(
        [sys.executable, str(step), str(pids), str(log)], env=dict(os.environ), timeout=20.0, grace=2.0)))
    runner.start()
    handles = []
    try:
        handles = [win.open(pid) for pid in _wait_for(pids)]
        runner.join(60)
        assert not runner.is_alive() and result == [None]
        assert all(win.ended(h, 10.0) for h in handles)  # the step and its grandchild
        assert bystander.poll() is None  # a process outside the job is untouched
        # Both were sent CTRL_BREAK and ignored it; only the job's termination ended them.
        noted = log.read_text().split("\n")
        ready = [line.split()[0] for line in noted if line.endswith(" ready")]
        assert len(ready) == 2 and all(f"{pid} break" in noted for pid in ready), noted
    finally:
        for h in handles:
            win.kill(h)
        bystander.kill()
        bystander.wait()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job objects")
def test_on_windows_a_step_that_exits_leaves_no_job_handle_and_its_daemon_running():
    win = _Win()
    leaver = ("import subprocess, sys\n"
              "d = subprocess.DEVNULL\n"
              # the interpreter itself, not a venv launcher, so its pid is the process to check
              "exe = getattr(sys, '_base_executable', sys.executable)\n"
              "child = subprocess.Popen([exe, '-c', 'import time; time.sleep(60)'],"
              " stdin=d, stdout=d, stderr=d)\n"
              "print(child.pid)\n")
    # The interpreter itself as the step, not a venv launcher with a job of its own.
    step = getattr(sys, "_base_executable", sys.executable)
    proc = qbc.run_process([step, "-c", leaver], env=dict(os.environ), timeout=60.0)
    assert proc is not None and proc.returncode == 0
    daemon = win.open(int(proc.stdout))
    try:
        assert not win.ended(daemon, 1.0)  # closing the job did not kill what the step left running
    finally:
        win.kill(daemon)
    qbc.run_process([sys.executable, "-c", "pass"], env=dict(os.environ))  # warm up
    before = win.handle_count()
    for _ in range(5):
        assert qbc.run_process([sys.executable, "-c", "pass"], env=dict(os.environ)).returncode == 0
    assert win.handle_count() <= before + 2  # no job (or process) handle is left behind


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job objects")
def test_on_windows_a_step_may_start_a_process_that_breaks_away_from_its_job():
    # A backend that detaches its daemon with CREATE_BREAKAWAY_FROM_JOB must not be
    # refused under the oracle (it would be, with ERROR_ACCESS_DENIED, if the job
    # did not allow breakaway).
    win = _Win()
    detacher = ("import subprocess, sys\n"
                "d = subprocess.DEVNULL\n"
                "exe = getattr(sys, '_base_executable', sys.executable)\n"
                "child = subprocess.Popen([exe, '-c', 'import time; time.sleep(60)'],"
                " stdin=d, stdout=d, stderr=d, creationflags=0x01000000)\n"
                "print(child.pid)\n")
    # The interpreter itself as the step: a venv's python.exe launcher puts the
    # interpreter in a job of its own, which would decide the breakaway instead.
    step = getattr(sys, "_base_executable", sys.executable)
    proc = qbc.run_process([step, "-c", detacher], env=dict(os.environ), timeout=60.0)
    assert proc is not None and proc.returncode == 0, proc and proc.stderr
    win.kill(win.open(int(proc.stdout)))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job objects")
def test_on_windows_a_step_dies_with_an_oracle_that_is_killed_outright(tmp_path):
    win = _Win()
    step, driver, pids, log = tmp_path / "step.py", tmp_path / "driver.py", tmp_path / "pids", tmp_path / "log"
    step.write_text(_STUBBORN_STEP)
    driver.write_text(_DRIVER)
    oracle = subprocess.Popen([sys.executable, str(driver), str(ORACLE_PATH), str(step), str(pids), str(log)])
    handles = []
    try:
        handles = [win.open(pid) for pid in _wait_for(pids)]
        oracle.kill()  # TerminateProcess: no cleanup runs in the oracle
        oracle.wait(30)
        assert all(win.ended(h, 10.0) for h in handles)  # the job closed with it, and killed them
    finally:
        for h in handles:
            win.kill(h)
        if oracle.poll() is None:
            oracle.kill()
