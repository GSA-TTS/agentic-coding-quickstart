"""Adapter-only deadlines and cancellation; not native cancellation proof."""

import asyncio

import pytest

from acq_py import sdk_preparation as sdk
from sdk_preparation_helpers import (BLOCK, Handle, Sandbox, call, exited, output, started, types)


def test_deadline_preserves_blocked_reader_for_kill_and_drain():
    async def scenario():
        handle = Handle([started(), BLOCK], kill_events=[exited(-9)])
        state = sdk.CleanupState()
        with pytest.raises(sdk.TransportError, match="deadline"):
            await call(Sandbox(handle), state, timeout=0.01)
        assert handle.kill_completed and handle.max_receivers == 1
        assert state.confirmed_terminal and state.closed and not state.uncertain
    asyncio.run(scenario())


def test_exit_requires_eof_not_just_a_valid_success_document():
    async def scenario():
        handle = Handle([started(), output(), exited(), BLOCK])
        state = sdk.CleanupState()
        with pytest.raises(sdk.UncertainExecution):
            await call(Sandbox(handle), state, timeout=0.01, cleanup_timeout=0.01)
        assert state.confirmed_terminal and not state.closed and state.uncertain
        assert handle.kills == 0
    asyncio.run(scenario())


@pytest.mark.parametrize("kill_error,kill_block,kill_events", [
    (True, False, []), (False, True, []), (False, False, []),
])
def test_failed_control_or_no_exit_is_bounded_uncertainty(kill_error, kill_block, kill_events):
    async def scenario():
        handle = Handle([started(), BLOCK], kill_error=kill_error,
                        kill_block=kill_block, kill_events=kill_events)
        state = sdk.CleanupState()
        start = asyncio.get_running_loop().time()
        with pytest.raises(sdk.UncertainExecution):
            await call(Sandbox(handle), state, timeout=0.01, cleanup_timeout=0.01)
        assert asyncio.get_running_loop().time() - start < 0.5
        assert state.uncertain and not state.confirmed_terminal
        assert handle.max_receivers == 1 and handle.kills == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("kill_error", [False, True])
def test_cancel_preserves_primary_and_exposes_caller_disposition(kill_error):
    async def scenario():
        handle = Handle([started(), BLOCK], kill_events=[exited(-9)], kill_error=kill_error)
        state = sdk.CleanupState()
        task = asyncio.create_task(call(Sandbox(handle), state))
        await handle.blocked.wait()
        task.cancel("original cancellation")
        with pytest.raises(asyncio.CancelledError) as error:
            await task
        assert error.value.args == ("original cancellation",)
        assert state.uncertain is kill_error
        assert isinstance(error.value.__cause__, sdk.UncertainExecution) is kill_error
        assert state.confirmed_terminal is (not kill_error)
        assert handle.max_receivers == 1
    asyncio.run(scenario())


def test_repeated_cancellation_keeps_first_error_and_original_cleanup_deadline():
    async def scenario():
        handle = Handle([started(), BLOCK], kill_block=True)
        state = sdk.CleanupState()
        task = asyncio.create_task(call(Sandbox(handle), state, cleanup_timeout=0.02))
        await handle.blocked.wait()
        task.cancel("first")
        await handle.kill_entered.wait()
        start = asyncio.get_running_loop().time()
        for _ in range(100):
            if task.done():
                break
            task.cancel("later")
            await asyncio.sleep(0)
        with pytest.raises(asyncio.CancelledError) as error:
            await task
        assert error.value.args == ("first",)
        assert state.uncertain and handle.kills == 1
        assert asyncio.get_running_loop().time() - start < 0.5
        await asyncio.sleep(0)
        assert handle.receivers == 0
    asyncio.run(scenario())


@pytest.mark.parametrize("eventually_opens", [False, True])
def test_cancellation_during_dispatch_never_redispatches(eventually_opens):
    async def scenario():
        handle = Handle([started(), exited(-9)])
        sandbox, state = Sandbox(handle, block=True), sdk.CleanupState()
        # The budget only has to outlast the fake's immediate kill; the False case
        # still expects the dispatch never to open, whatever the budget.
        task = asyncio.create_task(call(sandbox, state, cleanup_timeout=0.5 if eventually_opens else 0.02))
        await sandbox.entered.wait()
        task.cancel("dispatch cancellation")
        if eventually_opens:
            sandbox.release.set()
        with pytest.raises(asyncio.CancelledError) as error:
            await task
        assert error.value.args == ("dispatch cancellation",)
        assert len(sandbox.calls) == 1
        assert state.uncertain is (not eventually_opens)
        assert handle.kills == int(eventually_opens)
    asyncio.run(scenario())


def test_dispatch_exception_is_uncertain_not_retryable_no_spawn():
    async def scenario():
        sandbox, state = Sandbox(None, error=True), sdk.CleanupState()
        with pytest.raises(sdk.UncertainExecution):
            await call(sandbox, state)
        assert state.dispatched and state.uncertain
        assert len(sandbox.calls) == 1
    asyncio.run(scenario())


def test_dispatch_deadline_is_uncertain_without_a_handle():
    async def scenario():
        sandbox, state = Sandbox(None, block=True), sdk.CleanupState()
        with pytest.raises(sdk.UncertainExecution):
            await call(sandbox, state, timeout=0.01, cleanup_timeout=0.01)
        assert state.dispatched and state.uncertain and len(sandbox.calls) == 1
    asyncio.run(scenario())


def test_cancel_first_arriving_during_cleanup_is_primary():
    async def scenario():
        handle = Handle([started(), output(b"x" * 1025)], kill_block=True,
                        kill_events=[exited(-9)])
        state = sdk.CleanupState()
        task = asyncio.create_task(call(Sandbox(handle), state))
        await handle.kill_entered.wait()
        task.cancel("cleanup cancellation")
        handle.control_release.set()
        with pytest.raises(asyncio.CancelledError) as error:
            await task
        assert error.value.args == ("cleanup cancellation",)
        assert handle.kill_completed and state.confirmed_terminal
        assert not state.uncertain
    asyncio.run(scenario())


def test_cancellation_exception_identity_is_preserved(monkeypatch):
    original_until = sdk._until
    observed = []

    async def watch(future, deadline, cancellations=None):
        try:
            return await original_until(future, deadline, cancellations)
        except asyncio.CancelledError as error:
            observed.append(error)
            raise

    monkeypatch.setattr(sdk, "_until", watch)

    async def scenario():
        handle = Handle([started(), BLOCK], kill_events=[exited(-9)])
        task = asyncio.create_task(call(Sandbox(handle)))
        await handle.blocked.wait()
        task.cancel("same object")
        with pytest.raises(asyncio.CancelledError) as error:
            await task
        assert observed and error.value is observed[0]
    asyncio.run(scenario())
