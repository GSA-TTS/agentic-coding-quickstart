"""Drive real configure keyboard input in a terminal smaller than its catalog."""

import fcntl
import os
from pathlib import Path
import pty
import re
import select
import struct
import subprocess
import sys
import termios
import time


def read_frame(fd, rows):
    """Read a complete header plus visible rows; bound every terminal wait."""
    data = b""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if select.select([fd], [], [], 0.2)[0]:
            data += os.read(fd, 65536)
            # The header and each row end in a newline. Ignore the initial
            # configuration summary before the first header.
            header = data.find(b"? Select kits")
            if header >= 0 and data[header:].count(b"\n") >= rows:
                return data
    raise AssertionError(f"incomplete frame: {data!r}")


def check_frame(data, expected, height, checked=False):
    plain = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", data).decode()
    rows = plain[plain.index("? Select kits"):].splitlines()
    assert len(rows) < height, rows
    cursor = [line for line in rows if line.startswith("❯")]
    assert len(cursor) == 1, cursor
    mark = "[x]" if checked else "[ ]"
    assert f"{mark} {expected}  " in cursor[0], cursor
    moves = re.findall(rb"\x1b\[(\d+)A", data)
    assert all(int(move) < height for move in moves), moves


def navigate(fd, height):
    frame_rows = height - 1
    check_frame(read_frame(fd, frame_rows), "openchamber", height)
    # Wrap to the last kit, select it, then return to the beginning. The check
    # must survive scrolling out of view while another kit is selected.
    for key, label, checked in [
        (b"\x1b[A", "local/personal/kit-29", False),
        (b" ", "local/personal/kit-29", True),
        (b"\x1b[B", "openchamber", False),
        (b"\x1b[B", "paseo", False),
        (b"\x1b[B", "oci-engine", False),
        (b"\x1b[B", "local/personal/kit-00", False),
        (b" ", "local/personal/kit-00", True),
        (b"\x1b[A", "oci-engine", False),
        (b"\x1b[A", "paseo", False),
        (b"\x1b[A", "openchamber", False),
        (b"\x1b[A", "local/personal/kit-29", True),
    ]:
        os.write(fd, key)
        check_frame(read_frame(fd, frame_rows), label, height, checked)


def finish(fd, proc):
    os.write(fd, b"\r")
    output = b""
    deadline = time.monotonic() + 15
    scope_answered = provider_answered = False
    while time.monotonic() < deadline:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                output += os.read(fd, 65536)
            except OSError:
                break
            if not scope_answered and b"Scope a per-sandbox" in output:
                os.write(fd, b"n\r")
                scope_answered = True
            if not provider_answered and b"agentic-coding-patterns/usai-provider" in output:
                os.write(fd, b"\r")
                provider_answered = True
        if proc.poll() is not None:
            break
    assert proc.wait(timeout=5) == 0, output


def exercise(repo, root, height):
    config = root / "config/acq/config.yaml"
    config.parent.mkdir(parents=True)
    for i in range(30):
        kit = root / "personal" / f"kit-{i:02}"
        kit.mkdir(parents=True)
        (kit / "spec.yaml").write_text('schemaVersion: "hybrid/v1"\n')
    encoded = str(root / "personal").replace("%", "%25").replace(" ", "%20")
    config.write_text(f"kit_sources: local:{encoded}\n")
    env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / "config"),
               ACQ_KIT_SOURCES="none", TERM="xterm", COLUMNS="120")
    for key in ("ACQ_NO_PROMPT", "ACQ_NO_PROGRESS", "ACQ_PROMPT_TEST_INPUT", "LINES"):
        env.pop(key, None)
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", height, 120, 0, 0))
    proc = subprocess.Popen(
        ["bash", "-c", 'ACQ_SOURCE_ONLY=1 . "$1/acq"; acq_configure', "_", str(repo)],
        stdin=slave, stdout=slave, stderr=slave, env=env,
    )
    os.close(slave)
    try:
        navigate(master, height)
        finish(master, proc)
        assert "extra_kits: local/personal/kit-00 local/personal/kit-29\n" in config.read_text()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
        os.close(master)


if __name__ == "__main__":
    for terminal_height in (8, 24):
        exercise(Path(sys.argv[1]), Path(sys.argv[2]) / str(terminal_height), terminal_height)
    print("PASS: viewport navigation and saved selection")
