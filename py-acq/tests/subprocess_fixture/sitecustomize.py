"""Enable the explicit offline transport fixture in CLI subprocess tests."""

import os
import sys

from synthetic_session import install

explicit = os.environ.get("ACQ_TEST_SYNTHETIC_CLI_SESSION") == "1"
backend_child = any(arg in ("acq_py._stub_msb", "acq_py._stub_sbx") for arg in sys.orig_argv)
if not backend_child and (explicit or os.environ.get("ACQ_MSB_BIN") == "__stub__"):
    install(explicit_cli_fixture=explicit)
