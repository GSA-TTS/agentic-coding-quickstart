"""Production refusal subprocess with independent catalog/state preservation.

No synthetic interactive admission is installed. This is offline fake-backend
evidence, not native transport qualification.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def seed_existing(catalog, records):
    """Seed host and native identity without create/start/stop CLI calls."""
    records.mkdir(parents=True, exist_ok=True)
    checksum = hashlib.sha256(b"run-test").hexdigest()[:8]
    (records / f"run-test.{checksum}.json").write_text(json.dumps({
        "schema": 1, "name": "run-test", "backend": "msb", "agent": "shell",
        "workspace": str(Path.cwd()),
    }))
    catalog.with_name("fresh-instances.json").write_text(json.dumps({
        "run-test": {"created_at": "synthetic-instance", "boot": "synthetic-boot",
                     "image": "synthetic-legacy-image", "env": [], "tls": False},
    }))


def main():
    status, raw, *command = sys.argv[1:]
    arguments = json.loads(raw)
    if (status not in ("absent", "running", "stopped") or not command
            or not isinstance(arguments, list) or not all(isinstance(arg, str) for arg in arguments)):
        raise ValueError("expected fixture state, command arguments and CLI")
    if os.environ.get("ACQ_MSB_BIN") != "__stub__":
        raise ValueError("refusal state fixture requires the bundled MSB fake")
    env = dict(os.environ)
    env.pop("ACQ_VECTOR_ADMISSION_FIXTURE", None)
    env.pop("ACQ_MSB_STUB_CATALOG", None)
    env["ACQ_MSB_VERSION"] = env["ACQ_MSB_STUB_VERSION"] = "0.8.4"
    home = Path(env["HOME"])
    catalog = home / ".microsandbox" / "catalog.json"
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(json.dumps({} if status == "absent" else {"run-test": status}))
    # The named stopped fixture is seeded directly, never by a failing run.
    env["MSB_HOME"] = str(home)
    records = Path(env["XDG_STATE_HOME"]) / "acq" / "msb"
    if status != "absent":
        seed_existing(catalog, records)
    before_catalog = catalog.read_bytes()
    before_records = {str(p): p.read_bytes() for p in records.rglob("*.json")}
    result = subprocess.run([*command, *arguments], env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, check=False)
    after_records = {str(p): p.read_bytes() for p in records.rglob("*.json")}
    if catalog.read_bytes() != before_catalog or after_records != before_records:
        raise AssertionError("refused interactive request changed catalog or host records")
    sys.stdout.buffer.write(result.stdout)
    sys.stderr.buffer.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
