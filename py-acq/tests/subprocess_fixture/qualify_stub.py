"""Run the real qualification oracle with an explicit offline foreground seam."""

import os
import runpy
import sys
from pathlib import Path

oracle = runpy.run_path(sys.argv[1])
original = oracle["isolated_env"]
tests = Path(__file__).resolve().parent.parent


def isolated_env(*args, **kwargs):
    env = original(*args, **kwargs)
    env["PYTHONPATH"] = os.pathsep.join((str(tests / "subprocess_fixture"), str(tests), env["PYTHONPATH"]))
    env["ACQ_TEST_SYNTHETIC_CLI_SESSION"] = "1"
    return env


oracle["main"].__globals__["isolated_env"] = isolated_env
sys.argv = sys.argv[1:]
raise SystemExit(oracle["main"]())
