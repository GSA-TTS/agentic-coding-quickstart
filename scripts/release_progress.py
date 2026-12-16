"""Bounded commands with a visible heartbeat, without streaming secret output."""

from __future__ import annotations

import subprocess
import time
import os
import signal

from .release_oracle import load


def run(argv: list[str], *, label: str, timeout: float = 1800,
        env: dict | None = None, cwd=None) -> subprocess.CompletedProcess:
    start = time.monotonic()
    print(f'{label}: starting', flush=True)
    oracle = load()
    started = oracle._spawn(argv, env=env or dict(os.environ), cwd=cwd, stdin=False)
    if started is None:
        raise ValueError(f'{label}: command could not start')
    process, job = started
    previous = {}

    def interrupted(signum, frame):
        raise KeyboardInterrupt('host command interrupted')

    stops = [signal.SIGTERM]
    if hasattr(signal, 'SIGBREAK'):
        stops.append(signal.SIGBREAK)
    for sig in stops:
        previous[sig] = signal.signal(sig, interrupted)
    try:
        while True:
            elapsed = time.monotonic() - start
            remaining = timeout - elapsed
            if remaining <= 0:
                oracle.stop_process(process, min(30, timeout / 4), job)
                raise TimeoutError(f'{label}: timed out after {timeout:g}s; inspect host state before retry')
            try:
                out, err = process.communicate(timeout=min(25, remaining))
                break
            except subprocess.TimeoutExpired:
                print(f'{label}: running, {time.monotonic() - start:.0f}s elapsed', flush=True)
        print(f'{label}: exit {process.returncode}, {time.monotonic() - start:.0f}s elapsed', flush=True)
        return subprocess.CompletedProcess(argv, process.returncode, out, err)
    except BaseException:
        handlers = oracle._ignore_stop_signals()
        try:
            oracle.stop_process(process, min(30, timeout / 4), job)
        finally:
            oracle._restore_signals(handlers)
        raise
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if job is not None:
            job.release()
