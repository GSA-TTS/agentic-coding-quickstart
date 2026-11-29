"""Deterministic Windows handle classification, not live Windows qualification."""

from __future__ import annotations

import ctypes
import io
import sys
from types import SimpleNamespace

import pytest

from acq_py.commands import common


@pytest.mark.parametrize("name, terminal", [
    ("\\msys-1888ae32e00d56aa-pty0-from-master", True),
    ("\\cygwin-e022582115c10879-pty3-from-master", True),
    ("\\msys-1888ae32e00d56aa-pipe-0x1", False),
    ("\\Win32Pipes.0000123c.00000002", False),
    ("\\Win32Pipes.0000123c.00000002\U0001f642", False),
])
def test_windows_stdin_handle_distinguishes_terminal_from_explicit_pipe(monkeypatch, capsys, name, terminal):
    """Inspect the input handle, not the launching shell or output terminal."""
    stream = io.StringIO("PIPE-INPUT\r\n")
    monkeypatch.setattr(stream, "fileno", lambda: 0)
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(common, "_stdin_is_terminal", lambda: False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: 123))

    def pipe_name(handle, iosb, buf, size, info_class):
        assert (handle, info_class) == (123, 9)
        encoded = name.encode("utf-16-le")
        # FILE_NAME_INFORMATION is counted, not terminated. Garbage after the
        # counted bytes must not be interpreted as name or missing terminator.
        buf.raw = len(encoded).to_bytes(4, "little") + encoded + b"\xaa" * (size - 4 - len(encoded))
        iosb._obj.information = 4 + len(encoded)
        return 0

    def unsupported(*_a):
        pytest.fail("GetFileInformationByHandleEx does not support pipe handles")

    kernel32 = SimpleNamespace(GetFileType=lambda handle: 3, GetFileInformationByHandleEx=unsupported)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel32,
                        ntdll=SimpleNamespace(NtQueryInformationFile=pipe_name)), raising=False)
    assert common._stdin_is_mintty() is terminal
    assert kernel32.GetFileType.argtypes == [ctypes.wintypes.HANDLE]
    assert pipe_name.argtypes[0] is ctypes.wintypes.HANDLE
    if terminal:
        with pytest.raises(common.SecretInputError):
            common._read_secret_value()
        assert stream.tell() == 0
    else:
        assert common._read_secret_value() == "PIPE-INPUT"
    assert capsys.readouterr() == ("", "")


def test_explicit_redirected_file_keeps_input_semantics(monkeypatch, tmp_path, capsys):
    path = tmp_path / "input"
    path.write_bytes(b"FILE-INPUT\r\n")
    with path.open(encoding="utf-8", newline="") as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        assert common._read_secret_value() == "FILE-INPUT"
    assert capsys.readouterr() == ("", "")


def test_windows_confirmed_disk_does_not_inspect_pipe_name(monkeypatch):
    stream = io.StringIO("FILE-INPUT\r\n")
    monkeypatch.setattr(stream, "fileno", lambda: 0)
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: 0x100000123))

    def file_type(handle):
        assert handle == 0x100000123
        return 1

    def forbidden(*_a, **_k):
        pytest.fail("disk input must not require pipe inspection")

    kernel32 = SimpleNamespace(GetFileType=file_type, GetFileInformationByHandleEx=forbidden)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel32), raising=False)
    assert common._read_secret_value() == "FILE-INPUT"


def test_confirmed_terminal_uses_secure_reader_not_pipe_inspection(monkeypatch):
    def forbidden(*_a, **_k):
        pytest.fail("confirmed terminal must not use pipe input")

    monkeypatch.setattr(common, "_stdin_is_terminal", lambda: True)
    monkeypatch.setattr(common, "_stdin_is_mintty", forbidden)
    monkeypatch.setattr(common, "_read_piped_secret", forbidden)
    monkeypatch.setattr(common, "_read_secret_tty", lambda prompt: "TTY-INPUT")
    assert common._read_secret_value() == "TTY-INPUT"


@pytest.mark.parametrize("information,status,iosb_status,accepted", [
    (4, 0, 0, True),  # real native CreatePipe: success, exact unnamed header
    (0, 0, 0, False), (3, 0, 0, False), (5, 0, 0, False),
    (2053, 0, 0, False), (4, -1, 0, False), (4, 0x103, 0, False),
    (4, 0, 0xC0000001, False),
])
def test_windows_unnamed_pipe_requires_exact_success_header(monkeypatch, capsys, information, status, iosb_status, accepted):
    stream = io.StringIO("ANONYMOUS-INPUT\r\n")
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(stream, "fileno", lambda: 0)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: 123))

    def forbidden(*_a):
        pytest.fail("invalid unnamed-pipe metadata must not read stdin")

    if not accepted:
        monkeypatch.setattr(stream, "read", forbidden)
        monkeypatch.setattr(stream, "readline", forbidden)
        monkeypatch.setattr(stream, "buffer", SimpleNamespace(read=forbidden, readline=forbidden), raising=False)

    def query(handle, iosb, buf, size, info_class):
        assert info_class == 9
        buf.raw = bytes(4) + b"\xaa" * (size - 4)
        iosb._obj.information = information
        iosb._obj.status = iosb_status or None
        return status

    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(
        kernel32=SimpleNamespace(GetFileType=lambda h: 3),
        ntdll=SimpleNamespace(NtQueryInformationFile=query)), raising=False)
    if accepted:
        assert common._read_secret_value() == "ANONYMOUS-INPUT"
    else:
        with pytest.raises(common.SecretInputError, match="cannot classify"):
            common._read_secret_value()
        assert stream.tell() == 0
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("failure", [
    "handle", "invalid-handle", "type", "character", "name", "exception",
    "empty", "odd", "oversized", "invalid-utf16", "nul", "short-result", "large-result", "pending",
    "iosb-failure", "overflow",
])
def test_windows_failed_inspection_refuses_before_any_stdin_read(monkeypatch, capsys, failure):
    stream = io.StringIO("UNREAD-INPUT\n")
    monkeypatch.setattr(stream, "fileno", lambda: 0)
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(common, "_stdin_is_terminal", lambda: False)
    monkeypatch.setattr(sys, "platform", "win32")

    def forbidden(*_a, **_k):
        pytest.fail("unclassified input must not be read")

    monkeypatch.setattr(stream, "read", forbidden)
    monkeypatch.setattr(stream, "readline", forbidden)
    monkeypatch.setattr(stream, "buffer", SimpleNamespace(read=forbidden, readline=forbidden), raising=False)

    def handle(fd):
        if failure == "handle":
            raise OSError("inspection failed")
        return -1 if failure == "invalid-handle" else 123

    def pipe_name(handle, iosb, buf, size, info_class):
        if failure == "exception":
            raise OSError("inspection failed")
        if failure == "name":
            return -1
        raw = {"empty": b"", "odd": b"x", "invalid-utf16": b"\x00\xd8", "nul": b"\x00\x00"}.get(failure, b"x\x00")
        length = size if failure == "oversized" else len(raw)
        buf.raw = length.to_bytes(4, "little") + raw + bytes(size - 4 - len(raw))
        iosb._obj.information = {"empty": 5, "short-result": 4, "large-result": size + 1}.get(failure, 4 + len(raw))
        iosb._obj.status = 0xC0000001 if failure == "iosb-failure" else None
        return {"pending": 0x103, "overflow": 0x80000005}.get(failure, 0)

    kernel32 = SimpleNamespace(GetFileType=lambda h: {"type": 0, "character": 2}.get(failure, 3),
                               GetFileInformationByHandleEx=pipe_name)
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=handle))
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel32,
                        ntdll=SimpleNamespace(NtQueryInformationFile=pipe_name)), raising=False)
    with pytest.raises(common.SecretInputError, match="cannot classify"):
        common._read_secret_value()
    assert stream.tell() == 0
    assert capsys.readouterr() == ("", "")


@pytest.mark.platform_windows
@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows pipe/file handles")
@pytest.mark.parametrize("source", ["pipe", "file"])
def test_native_windows_redirected_secret_input(source, tmp_path):
    """Real Windows handle inspection; not live interactive mintty qualification."""
    import subprocess

    from pathlib import Path

    probe = Path(__file__).with_name("windows_pipe_metadata.py")
    code = f"""
from acq_py.commands.common import _read_secret_value, SecretInputError
try:
    value = _read_secret_value()
except SecretInputError:
    import runpy
    runpy.run_path({str(probe)!r}, run_name="__main__")
    raise SystemExit(1)
assert value == 'NATIVE-INPUT'
"""
    if source == "pipe":
        result = subprocess.run([sys.executable, "-c", code], input=b"NATIVE-INPUT\r\n", capture_output=True, timeout=10)
    else:
        path = tmp_path / "input"
        path.write_bytes(b"NATIVE-INPUT\r\n")
        with path.open("rb") as stream:
            result = subprocess.run([sys.executable, "-c", code], stdin=stream, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == b""


@pytest.mark.platform_windows
@pytest.mark.skipif(sys.platform != "win32", reason="requires native Windows handle failure")
def test_native_windows_invalid_handle_refuses_before_read(monkeypatch, tmp_path):
    """An actual closed Windows descriptor must fail without consuming input."""
    path = tmp_path / "input"
    path.write_bytes(b"UNREAD-INPUT\n")
    stream = path.open("rb")
    fd = stream.fileno()
    stream.close()

    def forbidden(*_a, **_k):
        pytest.fail("invalid Windows handle must not be read")

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(
        isatty=lambda: False, fileno=lambda: fd, read=forbidden, readline=forbidden,
        buffer=SimpleNamespace(read=forbidden, readline=forbidden),
    ))
    with pytest.raises(common.SecretInputError, match="cannot classify"):
        common._read_secret_value()


def test_metadata_probe_never_reads_or_emits_pipe_name(monkeypatch, capsys):
    import json
    import runpy
    from pathlib import Path

    def forbidden(*_a):
        pytest.fail("metadata probe must not read stdin")

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(fileno=lambda: 0, read=forbidden, readline=forbidden,
                        buffer=SimpleNamespace(read=forbidden, readline=forbidden)))
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: 123))

    def query(handle, iosb, buf, size, info_class):
        assert info_class == 9
        raw = "\\Win32Pipes.PRIVATE-METADATA".encode("utf-16-le")
        buf.raw = len(raw).to_bytes(4, "little") + raw + bytes(size - 4 - len(raw))
        iosb._obj.information = 4 + len(raw)
        return 0

    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(
        kernel32=SimpleNamespace(GetFileType=lambda h: 3),
        ntdll=SimpleNamespace(NtQueryInformationFile=query)), raising=False)
    runpy.run_path(str(Path(__file__).with_name("windows_pipe_metadata.py")), run_name="__main__")
    out, err = capsys.readouterr()
    assert out == ""
    assert "PRIVATE-METADATA" not in err
    doc = json.loads(err)
    assert doc["ntstatus"] == doc["iosb_status"] == 0
    assert doc["file_type"] == 3 and doc["decode_ok"]
    assert doc["information_offset"] == doc["pointer_bytes"]
    assert doc["iosb_bytes"] == 2 * doc["pointer_bytes"]


_PTY_DRIVER = """
import sys
from acq_py import cli
from acq_py.commands import common
def read(*_a, **_k):
    value = common._read_secret_value("SAFE-PROMPT: ")
    assert value == ("" if sys.argv[1] == "eof" else "PTY-INPUT")
    return 0
cli._dispatch = read
raise SystemExit(cli.main(["ls"]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="real POSIX PTY, not Windows evidence")
@pytest.mark.parametrize("action, status", [("paste", 0), ("eof", 0), ("int", 130), ("term", 143), ("hup", 129)])
def test_real_pty_secret_input_restores_echo_after_paste_eof_or_signal(action, status):
    import os
    import pty
    import select
    import signal
    import subprocess
    import termios
    import time

    master, slave = pty.openpty()
    original = termios.tcgetattr(slave)
    proc = subprocess.Popen([sys.executable, "-c", _PTY_DRIVER, action], stdin=slave, stdout=slave,
                            stderr=slave, start_new_session=True)
    output = b""
    try:
        deadline = time.monotonic() + 10
        while b"SAFE-PROMPT: " not in output and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output += os.read(master, 4096)
        assert b"SAFE-PROMPT: " in output
        assert not termios.tcgetattr(slave)[3] & termios.ECHO
        if action == "paste":
            os.write(master, b"PTY-INPUT\n")
        elif action == "eof":
            os.write(master, b"\x04")
        else:
            proc.send_signal({"int": signal.SIGINT, "term": signal.SIGTERM, "hup": signal.SIGHUP}[action])
        assert proc.wait(timeout=10) == status
        while select.select([master], [], [], 0.1)[0]:
            output += os.read(master, 4096)
        assert termios.tcgetattr(slave) == original
        assert b"PTY-INPUT" not in output
        assert b"Traceback" not in output
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        os.close(master)
        os.close(slave)
