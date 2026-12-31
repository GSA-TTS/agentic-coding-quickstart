"""Enable the explicit offline transport fixture in CLI subprocess tests."""

import os
import sys

from synthetic_session import install

explicit = os.environ.get("ACQ_TEST_SYNTHETIC_CLI_SESSION") == "1"
# Only individually labelled downstream vectors model admission. Neither the
# bundled stub nor the existing transport opt-in grants admission by itself.
historical = (os.environ.get("ACQ_VECTOR_ADMISSION_FIXTURE") == "historical-interactive"
              and os.environ.get("ACQ_MSB_BIN") == "__stub__")
backend_child = any(arg in ("acq_py._stub_msb", "acq_py._stub_sbx") for arg in sys.orig_argv)
if not backend_child and (explicit or os.environ.get("ACQ_MSB_BIN") == "__stub__"):
    install(explicit_cli_fixture=explicit or historical, explicit_interactive_admission=historical)
