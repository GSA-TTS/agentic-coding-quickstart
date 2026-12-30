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


def fixture_python(command):
    """Use the installed console script's interpreter, not the global driver Python."""
    launcher = Path(command[0])
    if launcher.name == 'acq-py' and launcher.is_absolute() and launcher.is_file():
        first = launcher.open('rb').readline(4096).decode('utf-8').strip()
        interpreter = first.removeprefix('#!')
        if (not first.startswith('#!') or not Path(interpreter).is_absolute()
                or any(char.isspace() for char in interpreter)
                or not os.access(interpreter, os.X_OK)):
            raise ValueError('installed console script requires an explicit Python shebang')
        return interpreter
    return sys.executable


def main():
    arguments = json.loads(sys.argv[1])
    if not isinstance(arguments, list) or not all(isinstance(arg, str) for arg in arguments):
        raise ValueError("session arguments must be a list of strings")
    command = sys.argv[2:]
    if not command or os.environ.get("ACQ_MSB_BIN") != "__stub__":
        raise ValueError("synthetic session requires a CLI and the bundled MSB fake")
    tests = Path(__file__).resolve().parents[3] / "py-acq" / "tests"
    env = dict(os.environ)
    label = env.get("ACQ_VECTOR_ADMISSION_FIXTURE")
    if label is not None and label != "historical-interactive":
        raise ValueError("unknown synthetic admission fixture label")
    env["PYTHONPATH"] = os.pathsep.join((str(tests / "subprocess_fixture"), str(tests),
                                       env.get("PYTHONPATH", "")))
    # A running catalog entry is not host authority. Supply the explicit shell
    # record for these legacy exec vectors, without executing their command argv.
    if "exec" in arguments:
        name = arguments[arguments.index("exec") + 1]
        env.setdefault("MSB_HOME", str(Path(env["HOME"]) / "synthetic-msb"))
        env["ACQ_MSB_VERSION"] = "0.8.4"
        env["ACQ_MSB_STUB_FRESH"] = "1"
        setup = ("from acq_py import state, _stub_msb; import sys; "
                 "state.record_write('msb', sys.argv[1], agent='shell', workspace='/work'); "
                 "_stub_msb._fresh_created(sys.argv[1], ['synthetic-legacy-image'])")
        subprocess.run([fixture_python(command), "-c", setup, name], env=env, check=True)
    return subprocess.run([*command, *arguments], env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
