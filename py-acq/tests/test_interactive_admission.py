"""Interactive refusal must precede provisioning, resume and guest delivery.

These are offline implementation regressions, not native transport qualification.
Each catalog is seeded independently: stopped coverage must survive fixing the
absent-sandbox creation bug. Migration is completed before the observation window
because CLI migration ordering is a separate concern (ADR-0059).
"""

import json
import stat

import pytest

from acq_py import _stub_msb, cli, errors, fresh_launch, migration, msb, state
from acq_py.commands import lifecycle

ROUTES = [
    pytest.param("typed-run", id="typed-run"),
    pytest.param("named-run", id="named-run"),
    pytest.param("attach", id="attach"),
    pytest.param("shell", id="shell"),
]


@pytest.fixture
def shell_profile(monkeypatch, tmp_path, synthetic_msb_session):
    monkeypatch.setenv("ACQ_MSB_BIN", "__stub__")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.8.4")
    monkeypatch.setenv("ACQ_MSB_STUB_VERSION", "0.8.4")
    monkeypatch.setenv("ACQ_MSB_INSTALLED", "1")
    monkeypatch.setenv("ACQ_SBX_INSTALLED", "0")
    monkeypatch.setenv("MSB_HOME", str(tmp_path / "msb"))
    monkeypatch.setenv("ACQ_NO_PROMPT", "1")
    # Undo only the historical foreground opt-in, not the synthetic SDK exec.
    monkeypatch.setattr(fresh_launch, "_acknowledge_foreground", synthetic_msb_session)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    migration.migrate_tree()

    def seed(status):
        _stub_msb._save({} if status == "absent" else {"box": status})
        if status != "absent":
            _stub_msb._fresh_created("box", ["synthetic-legacy-image"])
            state.record_write("msb", "box", agent="shell", workspace=str(workspace))
        return workspace

    return seed


def _snapshot(*roots):
    """Compare all fixture state bytes and modes, including additions/removals."""
    result = {}
    for root in roots:
        for path in (root, *root.rglob("*")):
            mode = path.lstat().st_mode
            value = path.read_bytes() if stat.S_ISREG(mode) else None
            result[str(path)] = (mode, value)
    return result


@pytest.fixture
def backend_calls(monkeypatch, shell_profile):
    """Observe actual stub subprocesses, including setup exec and copy delivery."""
    calls = []
    prefix = msb.msb_command()
    original = fresh_launch.subprocess.Popen

    def spawn(argv, *args, **kwargs):
        if isinstance(argv, (list, tuple)) and list(argv[:len(prefix)]) == prefix:
            calls.append(list(argv[len(prefix):]))
        return original(argv, *args, **kwargs)

    monkeypatch.setattr(fresh_launch.subprocess, "Popen", spawn)
    return calls


def _command(route, workspace):
    if route == "typed-run":
        return ["run", "shell", str(workspace), "--name", "box", "--no-provider-kits"]
    return ["run" if route == "named-run" else route, "box"]


def _assert_no_backend_effects(calls):
    # Only read-only diagnostics are permitted. In particular exec --help is
    # not guest exec, while copy/exec/modify/start/create must all be caught.
    effects = [args for args in calls if args != ["--version"]
               and args[1:] != ["--help"] and args[0] not in ("list", "inspect", "jobs")]
    assert effects == [], f"backend calls before interactive refusal: {effects}"


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("status", ["absent", "running", "stopped"])
@pytest.mark.parametrize("emit_json", [False, True], ids=["human", "json"])
def test_interactive_refuses_before_effects(
    monkeypatch, tmp_path, isolate_user_dirs, capsys, shell_profile, backend_calls,
    route, status, emit_json,
):
    workspace = shell_profile(status)
    onboarding = []
    original = lifecycle._onboarding

    def onboard(*args, **kwargs):
        onboarding.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(lifecycle, "_onboarding", onboard)
    before = _snapshot(tmp_path, isolate_user_dirs)
    backend_calls.clear()  # exclude fixture setup from the observation window
    rc = cli.main(["--backend", "msb", *(["--json"] if emit_json else []),
                   *_command(route, workspace)])
    captured = capsys.readouterr()
    _assert_no_backend_effects(backend_calls)
    assert onboarding == [], "unsupported interactive run reached onboarding"
    assert _snapshot(tmp_path, isolate_user_dirs) == before
    assert _stub_msb._load() == ({} if status == "absent" else {"box": status})
    assert not fresh_launch._attempts("box").exists()
    assert rc == 1
    if emit_json:
        result = json.loads(captured.out)  # exactly one envelope, no prior success
        assert result["command"] == _command(route, workspace)[0]
        assert "data" not in result
        assert result["error"]["code"] == errors.UNSUPPORTED
        message = result["error"]["message"]
        guidance = result["error"]["remediation"]
    else:
        assert captured.out == ""
        message = captured.err
        guidance = captured.err
    assert "foreground SDK transport is unqualified" in message
    assert "acq create" in guidance and "acq exec" in guidance
    assert "acq run" not in guidance and "acq attach" not in guidance
    assert "acq shell" not in guidance


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("emit_json", [False, True], ids=["human", "json"])
def test_older_lifecycle_version_has_distinct_session_refusal(
    monkeypatch, capsys, shell_profile, backend_calls, route, emit_json,
):
    workspace = shell_profile("running")
    monkeypatch.setenv("ACQ_MSB_VERSION", "0.7.7")
    # Host detection and the subprocess --version response have distinct seams.
    monkeypatch.setenv("ACQ_MSB_STUB_VERSION", "0.7.7")
    backend_calls.clear()
    assert cli.main(["--backend", "msb", *(["--json"] if emit_json else []),
                     *_command(route, workspace)]) == 1
    captured = capsys.readouterr()
    _assert_no_backend_effects(backend_calls)
    assert ["--version"] in backend_calls
    assert not any(args[1:] == ["--help"] for args in backend_calls)
    if emit_json:
        error = json.loads(captured.out)["error"]
        assert error["code"] == errors.UNSUPPORTED
        text = error["message"]
    else:
        text = captured.err
    assert "0.8.4" in text
    assert "session" in text.lower()
    assert "foreground SDK transport is unqualified" not in text


@pytest.mark.parametrize("version", ["0.7.7", "0.8.4"])
@pytest.mark.parametrize("emit_json", [False, True], ids=["human", "json"])
def test_detached_shell_create_remains_available(
    monkeypatch, capsys, shell_profile, version, emit_json,
):
    workspace = shell_profile("absent")
    monkeypatch.setenv("ACQ_MSB_VERSION", version)
    monkeypatch.setenv("ACQ_MSB_STUB_VERSION", version)
    assert cli.main(["--backend", "msb", *(["--json"] if emit_json else []),
                     "create", "shell", str(workspace), "--name", "box",
                     "--no-provider-kits"]) == 0
    captured = capsys.readouterr()
    if emit_json:
        result = json.loads(captured.out)
        assert result["command"] == "create"
        assert result["data"]["state"] == "running"
    assert _stub_msb._load() == {"box": "running"}
    assert state.record_read("msb", "box")["agent"] == "shell"
    assert not fresh_launch._attempts("box").exists()


def test_shared_session_version_check_still_admits_sdk_version(shell_profile):
    shell_profile("running")
    # Interactive refusal must not be added to this shared SDK exec prerequisite.
    fresh_launch.require_session_backend()


def test_help_explains_interactive_limits_without_hiding_exec(capsys):
    assert cli.main(["help"]) == 0
    text = capsys.readouterr().out.lower()
    assert "msb" in text
    assert "interactive" in text
    assert "unqualified" in text or "unsupported" in text
    for operation in ("run", "attach", "shell", "create", "exec"):
        assert operation in text
    assert "noninteractive" in text or "non-interactive" in text


@pytest.mark.parametrize("verb", ["run", "attach", "shell", "exec"])
def test_subcommand_help_distinguishes_msb_and_sbx(capsys, verb):
    with pytest.raises(SystemExit) as caught:
        cli.build_parser().parse_args([verb, "--help"])
    assert caught.value.code == 0
    text = capsys.readouterr().out.lower()
    assert "msb" in text and "sbx" in text
    assert "noninteractive" in text
    if verb == "exec":
        assert "sdk" in text and "0.8.4" in text
        assert "closed stdin" in text and "no tty" in text
    else:
        assert "unqualified" in text


@pytest.mark.parametrize("version", ["0.7.7", "0.8.4"])
def test_explicit_synthetic_admission_retains_real_version_gate(monkeypatch, shell_profile, version):
    from synthetic_session import allow_interactive_admission

    shell_profile("running")
    monkeypatch.setenv("ACQ_MSB_VERSION", version)
    monkeypatch.setenv("ACQ_MSB_STUB_VERSION", version)
    original = fresh_launch.require_interactive_backend
    with monkeypatch.context() as scoped:
        allow_interactive_admission(scoped)
        if version == "0.8.4":
            fresh_launch.require_interactive_backend()
        else:
            with pytest.raises(msb.MsbError, match="MSB sessions require"):
                fresh_launch.require_interactive_backend()
    assert fresh_launch.require_interactive_backend is original
    if version == "0.8.4":
        with pytest.raises(fresh_launch.ForegroundTransportUnqualified):
            fresh_launch.require_interactive_backend()


def test_synthetic_transport_install_does_not_implicitly_admit_interactive(monkeypatch, shell_profile):
    from synthetic_session import install

    shell_profile("running")
    original = fresh_launch.require_interactive_backend
    # Register every transport seam for teardown, as conftest does. Installing
    # the historical transport alone must never opt into early admission.
    with monkeypatch.context() as scoped:
        scoped.setattr(fresh_launch, "_acknowledge_foreground", fresh_launch._acknowledge_foreground)
        for name in ("run_preparation", "runtime_config", "inspect_identity", "_child"):
            scoped.setattr(fresh_launch.sdk_guest_preparation, name,
                           getattr(fresh_launch.sdk_guest_preparation, name))
        install(explicit_cli_fixture=True)
        assert fresh_launch.require_interactive_backend is original
        with pytest.raises(fresh_launch.ForegroundTransportUnqualified):
            fresh_launch.require_interactive_backend()
