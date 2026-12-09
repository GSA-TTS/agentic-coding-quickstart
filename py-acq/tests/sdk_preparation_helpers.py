"""Shared adapter-only fakes; no native transport or cancellation proof."""

import asyncio
from dataclasses import dataclass
from enum import Enum

import pytest

from acq_py import sdk_preparation as sdk
from acq_py.runtime_preparation import InvocationIdentity


class Kind(Enum):
    STARTED = "started"
    STDOUT = "stdout"
    STDERR = "stderr"
    EXITED = "exited"
    FAILED = "failed"
    STDIN_ERROR = "stdin_error"


class Stdin:
    @staticmethod
    def null():
        return NULL


NULL = object()
BLOCK = object()
SUCCESS = b'{"sourceOutcome":"live","metadataOutcome":"not-requested"}'
PATHS = dict(node="/usr/bin/node", artifact="/opt/acq/preparation.mjs",
             provider_root="/opt/providers/generation.1", global_dir="/home/agent/config",
             base_config="/opt/acq/base config.jsonc")
IDENTITY = InvocationIdentity("attempt-1", "instance-1", "generation-1",
                              "1" * 64, "2" * 64, "3" * 64)


@dataclass
class Event:
    event_type: object
    pid: object = None
    data: object = None
    code: object = None


def started(pid=42):
    return Event(Kind.STARTED, pid=pid)


def output(data=SUCCESS, kind=Kind.STDOUT):
    return Event(kind, data=data)


def exited(code=0):
    return Event(Kind.EXITED, code=code)


class Handle:
    def __init__(self, events, *, kill_events=(), kill_error=False, kill_block=False):
        self.events = list(events)
        self.kill_events = list(kill_events)
        self.kill_error = kill_error
        self.kill_block = kill_block
        self.receivers = 0
        self.max_receivers = 0
        self.recv_calls = 0
        self.kills = 0
        self.kill_completed = False
        self.blocked = asyncio.Event()
        self.kill_entered = asyncio.Event()
        self.released = asyncio.Event()
        self.control_release = asyncio.Event()

    async def recv(self):
        self.receivers += 1
        self.max_receivers = max(self.max_receivers, self.receivers)
        self.recv_calls += 1
        assert self.receivers == 1
        try:
            event = self.events.pop(0) if self.events else None
            if event is BLOCK:
                self.blocked.set()
                await self.released.wait()
                event = self.events.pop(0) if self.events else None
            if isinstance(event, Exception):
                raise event
            return event
        finally:
            self.receivers -= 1

    async def kill(self):
        self.kills += 1
        self.kill_entered.set()
        if self.kill_block:
            await self.control_release.wait()
        if self.kill_error:
            raise RuntimeError("SDK-diagnostic-canary")
        await asyncio.sleep(0)
        self.events.extend(self.kill_events)
        self.released.set()
        self.kill_completed = True


class Sandbox:
    def __init__(self, handle, *, block=False, error=False):
        self.handle = handle
        self.block = block
        self.error = error
        self.calls = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def exec_stream(self, cmd, args=None, **kwargs):
        self.calls.append((cmd, args, kwargs))
        self.entered.set()
        if self.block:
            await self.release.wait()
        if self.error:
            raise RuntimeError("SDK-diagnostic-canary")
        return self.handle


@pytest.fixture(autouse=True)
def types(monkeypatch):
    monkeypatch.setattr(sdk, "_sdk_types", lambda: (Stdin, Kind))


async def call(sandbox, state=None, **kwargs):
    return await sdk.prepare(sandbox, IDENTITY,
                             state=state if state is not None else sdk.CleanupState(),
                             **{**PATHS, "env": {"SSL_CERT_FILE": "/opt/acq/ca.pem"},
                                "timeout": 0.5, "cleanup_timeout": 0.05, **kwargs})
