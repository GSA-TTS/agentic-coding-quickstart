"""Explicit offline foreground opt-in, not native SDK qualification evidence.

The selected CLI remains a subprocess with inherited streams and exact argv.
Only Python's bundled MSB fake activates the test-only startup fixture; Bash
commands receive the same arguments and ignore Python's import-path setting.
"""

import json
import os
import subprocess
import sys
from pathlib import Path


def main():
    arguments = json.loads(sys.argv[1])
    if not isinstance(arguments, list) or not all(isinstance(arg, str) for arg in arguments):
        raise ValueError("session arguments must be a list of strings")
    command = sys.argv[2:]
    if not command or os.environ.get("ACQ_MSB_BIN") != "__stub__":
        raise ValueError("synthetic session requires a CLI and the bundled MSB fake")
    tests = Path(__file__).resolve().parents[3] / "py-acq" / "tests"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(tests / "subprocess_fixture"), str(tests),
                                       env.get("PYTHONPATH", "")))
    return subprocess.run([*command, *arguments], env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
