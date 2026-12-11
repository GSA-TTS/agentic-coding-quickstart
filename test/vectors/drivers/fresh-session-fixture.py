"""Explicit synthetic preparation for subprocess vectors, never live evidence.

The public profile, mount, CA, result and managed-job gates remain enabled.
Only the validator subprocess and guest outcome are deterministic fixtures.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def configure(root: Path, env: dict) -> None:
    home = root / "msb-home"
    ca = home / "tls/ca.crt"
    ca.parent.mkdir(parents=True)
    ca.write_text("-----BEGIN CERTIFICATE-----\nU1lOVEhFVElD\n-----END CERTIFICATE-----\n")
    ca.chmod(0o444)
    validator = root / "validator-python"
    validator.write_text(f"#!{sys.executable}\n" + VALIDATOR)
    validator.chmod(0o700)
    env.update(MSB_HOME=str(home), ACQ_MSB_VERSION="0.8.4", ACQ_MSB_STUB_FRESH="1",
               ACQ_MSB_STUB_PREPARATION_STDOUT=json.dumps(
                   {"sourceOutcome": "live", "metadataOutcome": "not-requested"}),
               ACQ_MSB_STUB_PREPARATION_EXIT="0", ACQ_PROVIDER_INPUT_PYTHON=str(validator))


VALIDATOR = '''import json
import sys
from pathlib import Path
args = sys.argv[1:]
assert args[0] == "-I"
if args[1] == "-c":
    assert "PyYAML" in args[2] and "jsonschema" in args[2]
else:
    assert Path(args[1]).is_file()
    assert "--schema-dir" in args and "--credential-bindings" in args
    bundles = [Path(args[i + 1]) for i, arg in enumerate(args) if arg == "--bundle"]
    assert len(bundles) == 1
    manifest = json.loads(bundles[0].read_text())
    assert manifest["schemaVersion"] == "acq-provider-input-bundle/v3"
    assert manifest["providerId"] == "usai" and "normalizerPath" not in manifest
    for field in ("factsPath", "snapshotPath"):
        json.loads((bundles[0].parent / manifest[field]).read_text())
'''
