"""Test-only SDK event source in a supervised child. Never executes user argv."""

import asyncio
import json
import os
import signal
import subprocess
import sys
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

from acq_py import sdk_guest_preparation as parent
from acq_py import sdk_preparation as transport
from acq_py.sdk_exec_worker import execute_context


class Kind(Enum):
    STARTED = 'started'
    STDOUT = 'stdout'
    STDERR = 'stderr'
    EXITED = 'exited'
    FAILED = 'failed'
    STDIN_ERROR = 'stdin_error'


class Stdin:
    @staticmethod
    def null():
        return None


def event(kind, *, pid=None, data=None, code=None):
    return SimpleNamespace(event_type=kind, pid=pid, data=data, code=code)


def started():
    return event(Kind.STARTED, pid=42)


def output(data):
    return event(Kind.STDOUT, data=data)


def exited(code=0):
    return event(Kind.EXITED, code=code)


def supervised(request, timeout, **kwargs):
    # Explicit synthetic fixture controls only; never inherit credential values.
    env = {key: value for key, value in os.environ.items()
           if key.startswith(('FAKE_', 'ACQ_MSB_STUB_')) or key in ('MSB_HOME', 'PYTHONPATH', 'ACQ_MSB_BIN')}
    entry = "from synthetic_sdk_worker import main; import os; os._exit(main())"
    from acq_py import msb_preparation
    with msb_preparation._defer_spawn_termination(include_interrupt=True):
        proc = subprocess.Popen([sys.executable, '-B', '-c', entry], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True)
    try:
        return parent._exchange(proc, request, timeout, **kwargs)
    finally:
        parent._terminate_worker_group(proc)
        proc.stdin.close()
        proc.stdout.close()


def record(**fields):
    log = os.environ.get('FAKE_LOG')
    if log:
        with open(log, 'a') as handle:
            handle.write(json.dumps(fields) + '\n')


class Handle:
    def __init__(self):
        self.events = [started()]
        self.generated = False

    async def recv(self):
        if self.events:
            return self.events.pop(0)
        if self.generated:
            return None
        self.generated = True
        mode = os.environ.get('FAKE_MODE')
        if mode == 'early-output':
            record(event='guest-input', data_hex='')
            record(event='output-buffered')
            release = Path(os.environ['FAKE_OUTPUT_RELEASE'])
            while not release.exists():
                await asyncio.sleep(.005)
            self.events.extend([output(b'before-completion\n'), exited()])
        elif mode == 'sigterm':
            self.events.append(exited(-signal.SIGTERM))
        elif mode == 'die-on-int':
            record(event='ready', pid=os.getpid())
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            await asyncio.sleep(20)
        elif mode == 'cancel':
            record(event='ready', pid=os.getpid())
            await asyncio.sleep(20)
        else:
            if os.environ.get('ACQ_MSB_BIN') == '__stub__':
                text = '[stub exec] ' + ' '.join(self.argv) + '\n'
            else:
                text = '[synthetic SDK exec]\n'
            self.events.extend([output(text.encode()),
                exited(int(os.environ.get('ACQ_MSB_STUB_EXEC_EXIT', '0')))])
        return await self.recv()

    async def kill(self):
        self.events.extend([exited(-9), None])


def main():
    request = json.loads(sys.stdin.buffer.read())
    record(transport='sdk', argv=request['argv'], cwd=request['cwd'], env=request['env'],
           tty=False, stdin='eof', timeout=request['timeout'])
    sandbox = SimpleNamespace(id=request['target_id'], name=request['name'])
    async def get(name):
        return sandbox
    async def ping():
        return None
    async def exec_stream(cmd, args, **kwargs):
        handle = Handle()
        handle.argv = [cmd, *args]
        return handle
    sandbox.ping, sandbox.exec_stream = ping, exec_stream
    loaded = SimpleNamespace(config=SimpleNamespace(home=request['target_home']),
        context=SimpleNamespace(sandboxes=SimpleNamespace(get=get)))
    import acq_py.sdk_exec_worker as worker
    worker.require_loaded_context = lambda loaded: None
    transport._sdk_types = lambda: (Stdin, Kind)
    result = asyncio.run(execute_context(loaded, request['name'], request['target_id'],
        request['target_home'], request['argv'], request['cwd'], request['env'],
        transport.CleanupState(), timeout=request['timeout']))
    print(json.dumps(result), flush=True)
    return 0
