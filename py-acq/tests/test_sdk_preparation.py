"""Adapter-only fakes; NOT PyO3 cancellation, native transport or guest proof."""

import asyncio
from types import SimpleNamespace

import pytest

from acq_py import sdk_preparation as sdk
from acq_py.runtime_preparation import PreparationError, build_argv
from sdk_preparation_helpers import (
    IDENTITY,
    NULL,
    PATHS,
    SUCCESS,
    Event,
    Handle,
    Kind,
    Sandbox,
    Stdin,
    call,
    exited,
    output,
    started,
)
from sdk_preparation_helpers import (
    types as types,  # Registers the synthetic SDK fixture.
)


def test_fast_output_real_shaped_bytes_and_fixed_invocation():
    async def scenario():
        handle = Handle([started(), output(list(SUCCESS[:17])),
                         output(b"\xff\x00", Kind.STDERR), output(SUCCESS[17:]), exited(), None])
        sandbox, state = Sandbox(handle), sdk.CleanupState()
        env = {"SSL_CERT_FILE": "/opt/acq/ca.pem", "PLACEHOLDER": "not-a-real-credential"}
        result = await call(sandbox, state, env=env)
        assert result.identity is IDENTITY
        assert result.metadata_outcome == "not-requested"
        assert state == sdk.CleanupState(True, True, True, True, False)
        argv = build_argv(**PATHS)
        assert sandbox.calls == [(argv[0], list(argv[1:]), dict(
            user="agent", env=env, timeout=0.5, stdin=NULL, tty=False))]
        assert sandbox.calls[0][2]["env"] is not env
        assert handle.max_receivers == 1 and handle.kills == 0
    asyncio.run(scenario())


def test_context_observes_running_before_dispatch_without_explicit_start(monkeypatch):
    async def scenario():
        sandbox = Sandbox(Handle([started(), output(), exited()]))
        sandbox.name, sandbox.id = "test-vm", "native-instance"
        observed = []

        async def get(name):
            observed.append(("get", name))
            return sandbox

        async def ping():
            observed.append(("ping",))

        sandbox.ping = ping
        loaded = SimpleNamespace(config=SimpleNamespace(home="/trusted/msb"),
            context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
        monkeypatch.setattr(sdk, "require_loaded_context", lambda value: None)
        result = await sdk.prepare_context(loaded, "test-vm", IDENTITY,
            target_home="/trusted/msb", target_id="native-instance",
            recheck=lambda: observed.append(("recheck",)), state=sdk.CleanupState(),
            **PATHS, env={}, timeout=0.5)
        assert result.identity == IDENTITY
        assert observed == [("recheck",), ("get", "test-vm"), ("ping",),
                            ("recheck",), ("recheck",)]
        assert len(sandbox.calls) == 1
    asyncio.run(scenario())


def test_restart_after_ping_is_an_accepted_unobservable_hazard(monkeypatch):
    """Synthetic contract example, not proof of native run identity or exclusion."""
    async def scenario():
        sandbox = Sandbox(Handle([started(), output(), exited()]))
        sandbox.name, sandbox.id = 'test-vm', 'native-instance'
        sandbox.boot = 'validated-boot'

        async def get(name):
            return sandbox

        async def ping():
            # Another client restarts the same resource after the observation.
            sandbox.boot = 'new-boot'

        sandbox.ping = ping
        loaded = SimpleNamespace(config=SimpleNamespace(home='/trusted/msb'),
            context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
        monkeypatch.setattr(sdk, 'require_loaded_context', lambda value: None)
        result = await sdk.prepare_context(loaded, 'test-vm', IDENTITY,
            target_home='/trusted/msb', target_id='native-instance', recheck=lambda: None,
            state=sdk.CleanupState(), **PATHS, env={}, timeout=0.5)
        assert result.identity == IDENTITY and sandbox.boot == 'new-boot'
        assert len(sandbox.calls) == 1  # No observable generation fence is promised.
    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["SandboxNotRunningError", "SandboxReplacedError"])
def test_context_stopped_or_replaced_never_dispatches_or_reconnects(monkeypatch, failure):
    async def scenario():
        sandbox = Sandbox(Handle([]))
        sandbox.name, sandbox.id = "test-vm", "native-id"
        calls = []

        async def get(name):
            calls.append(name)
            return sandbox

        async def ping():
            raise type(failure, (Exception,), {})("private-native-diagnostic")

        sandbox.ping = ping
        loaded = SimpleNamespace(config=SimpleNamespace(home="/trusted/msb"),
            context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
        monkeypatch.setattr(sdk, "require_loaded_context", lambda value: None)
        disposition = sdk.CleanupState()
        with pytest.raises(sdk.TransportError) as caught:
            await sdk.prepare_context(loaded, "test-vm", IDENTITY, recheck=lambda: None,
                target_home="/trusted/msb", target_id="native-id",
                state=disposition, **PATHS, env={}, timeout=0.5)
        assert calls == ["test-vm"] and sandbox.calls == []
        assert not disposition.dispatched
        assert "diagnostic" not in str(caught.value)
        if failure == "SandboxReplacedError":
            assert isinstance(caught.value, sdk.ChangedInstance)
            assert disposition.uncertain
    asyncio.run(scenario())


@pytest.mark.parametrize("home,native_id", [("/other/msb", "native-instance"),
                                         ("/trusted/msb", "replacement"),
                                         ("/trusted/msb", "")])
def test_context_refuses_home_or_native_identity_mismatch(monkeypatch, home, native_id):
    async def scenario():
        sandbox = Sandbox(Handle([]))
        sandbox.name, sandbox.id = "test-vm", "native-instance"

        async def get(name):
            return sandbox

        loaded = SimpleNamespace(config=SimpleNamespace(home="/trusted/msb"),
            context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
        monkeypatch.setattr(sdk, "require_loaded_context", lambda value: None)
        disposition = sdk.CleanupState()
        with pytest.raises(sdk.ChangedInstance):
            await sdk.prepare_context(loaded, "test-vm", IDENTITY, recheck=lambda: None,
                target_home=home, target_id=native_id, state=disposition, **PATHS, env={})
        assert disposition.uncertain and not sandbox.calls
    asyncio.run(scenario())


@pytest.mark.parametrize("events", [
    [output(), started(), exited()],
    [exited(), started(), exited()],
    [started(), started(), exited()],
    [started(), output(), exited(), exited()],
    [started(), output(), exited(), output(b"late")],
    [started(), Event("stdout", data=SUCCESS), exited()],
    [started(True), exited()],
    [started(0), exited()],
    [started(2**32), exited()],
    [started(), exited(False)],
    [started(), exited(2**31)],
    [Event(Kind.STARTED, pid=3, data=b"unexpected")],
    [started(), Event(Kind.STDOUT, data=SUCCESS, pid=4)],
    [started(), Event(Kind.EXITED, code=0, data=b"unexpected")],
    [started(), output([True])],
    [started(), output([256])],
    [started(), output([-1])],
    [started(), output("guest-diagnostic-canary")],
    [started(), output(bytearray(SUCCESS))],
    [started(), object()],
    [started(), Event(Kind.STDIN_ERROR, data=b"guest-diagnostic-canary", code=32), exited()],
])
def test_malformed_duplicate_and_out_of_order_refuse(events):
    async def scenario():
        handle, state = Handle(events), sdk.CleanupState()
        with pytest.raises(sdk.TransportError) as error:
            await call(Sandbox(handle), state)
        assert "diagnostic-canary" not in str(error.value)
        assert handle.max_receivers == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("events", [
    [], [started()], [Event(Kind.FAILED, data=b"guest-diagnostic-canary", code=2)],
    [started(), Event(Kind.FAILED, data=b"guest-diagnostic-canary", code=5)],
    [started(), RuntimeError("SDK-diagnostic-canary")],
])
def test_missing_exit_is_uncertain_never_no_spawn(events):
    async def scenario():
        state, handle = sdk.CleanupState(), Handle(events)
        with pytest.raises(sdk.UncertainExecution) as error:
            await call(Sandbox(handle), state)
        assert state.dispatched and state.uncertain and not state.confirmed_terminal
        assert handle.kill_completed
        assert error.value.__cause__ is None
        assert "canary" not in str(error.value)
    asyncio.run(scenario())


@pytest.mark.parametrize("payload,code", [(b"\xff", 0), (b"{}", 0),
                                         (SUCCESS, 1), (SUCCESS, -9)])
def test_only_closed_protocol_and_success_exit_returns(payload, code):
    async def scenario():
        state, handle = sdk.CleanupState(), Handle([started(), output(payload), exited(code)])
        with pytest.raises(PreparationError):
            await call(Sandbox(handle), state)
        assert state.confirmed_terminal and state.closed and not state.uncertain
        assert handle.kills == 0
    asyncio.run(scenario())


def test_combined_cap_boundary_and_overflow_never_truncates_to_success():
    async def scenario():
        for extra, succeeds in [(0, True), (1, False)]:
            handle = Handle([started(), output(), output(b"x" * (3 + extra), Kind.STDERR), exited()])
            if succeeds:
                await call(Sandbox(handle), max_output_bytes=len(SUCCESS) + 3)
                assert handle.kills == 0
            else:
                with pytest.raises(sdk.TransportError, match="output limit"):
                    await call(Sandbox(handle), max_output_bytes=len(SUCCESS) + 3)
                assert handle.kill_completed
    asyncio.run(scenario())


@pytest.mark.parametrize("kwargs", [
    {"timeout": True}, {"timeout": 0}, {"timeout": float("inf")}, {"timeout": float("nan")},
    {"timeout": 301}, {"timeout": 10**1000},
    {"cleanup_timeout": False}, {"cleanup_timeout": -1},
    {"max_output_bytes": True}, {"max_output_bytes": 0}, {"max_output_bytes": 1025},
    {"env": None}, {"env": {"A": True}}, {"env": {"BAD=NAME": "value"}},
    {"env": {"A": "\x00"}}, {"env": {"A": "\ud800"}}, {"env": {"A": "x" * 32769}},
    {"node": "node"}, {"artifact": "/opt/../file"},
])
def test_invalid_inputs_never_dispatch(kwargs):
    async def scenario():
        sandbox, state = Sandbox(None), sdk.CleanupState()
        with pytest.raises(PreparationError):
            await call(sandbox, state, **kwargs)
        assert sandbox.calls == [] and state == sdk.CleanupState()
    asyncio.run(scenario())


def test_fresh_state_and_host_identity_required():
    async def scenario():
        sandbox = Sandbox(None)
        for state in (None, {}, sdk.CleanupState(dispatched=True)):
            with pytest.raises(sdk.TransportError):
                await sdk.prepare(sandbox, IDENTITY, state=state, **PATHS, env={})
        with pytest.raises(sdk.TransportError):
            await sdk.prepare(sandbox, {}, state=sdk.CleanupState(), **PATHS, env={})
        assert sandbox.calls == []
    asyncio.run(scenario())


def test_loader_is_lazy_version_pinned_and_does_not_resolve_sandbox(monkeypatch):
    # Exercise the real loader definition without loading a native extension.
    monkeypatch.undo()
    imports = []

    def load(name):
        imports.append(name)
        return SimpleNamespace(Stdin=Stdin, ExecEventType=Kind)

    monkeypatch.setattr(sdk.importlib, "import_module", load)
    monkeypatch.setattr(sdk.importlib.metadata, "version", lambda name: "0.8.4")
    assert sdk._sdk_types() == (Stdin, Kind)
    assert imports == ["microsandbox"]
    monkeypatch.setattr(sdk.importlib.metadata, "version", lambda name: "0.8.1")
    with pytest.raises(sdk.TransportError, match="0.8.4"):
        sdk._sdk_types()


def test_sdk_types_refuses_previous_082_runtime(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(sdk.importlib, "import_module",
                        lambda name: SimpleNamespace(Stdin=Stdin, ExecEventType=Kind))
    monkeypatch.setattr(sdk.importlib.metadata, "version", lambda name: "0.8.2")
    with pytest.raises(sdk.TransportError, match=r"0\.8\.4"):
        sdk._sdk_types()


def test_installed_sdk_types_with_fake_execution(monkeypatch):
    """Optional real native-package seam, never a native VM execution test."""
    monkeypatch.undo()
    package = pytest.importorskip("microsandbox")
    if sdk.importlib.metadata.version("microsandbox") != "0.8.4":
        pytest.skip("requires the pinned isolated SDK installation")

    async def scenario():
        kinds = package.ExecEventType
        events = iter([
            Event(kinds.STARTED, pid=42),
            Event(kinds.STDOUT, data=list(SUCCESS)),
            Event(kinds.EXITED, code=0), None,
        ])

        class RealTypeHandle:
            async def recv(self):
                return next(events)

            async def kill(self):
                pytest.fail("successful fake execution must not be killed")

        class RealTypeSandbox:
            async def exec_stream(self, *args, **kwargs):
                assert isinstance(kwargs["stdin"], package.Stdin)
                return RealTypeHandle()

        state = sdk.CleanupState()
        result = await call(RealTypeSandbox(), state)
        assert result.source_outcome == "live"
        assert state.confirmed_terminal and state.closed and not state.uncertain

    asyncio.run(scenario())
