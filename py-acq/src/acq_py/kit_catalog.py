"""Read-only discovery of kits in registered remote collections (ADR-0078)."""

from __future__ import annotations

import re

from . import kit_fetch, kits

_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


def remote_sources() -> list[dict]:
    """Inspect checked source trees without applying kits or requiring a backend."""
    sources = []
    for source in kits.discovery_sources():
        repo = source["repository"]
        if kits.is_control_plane(repo):
            continue
        row = {**source, "discovery_status": "reachable", "kits": []}
        ref = f"git+https://{repo}.git#ref={source['ref']}&dir={source['directory']}"
        try:
            root = kit_fetch.fetch(ref, "msb").resolve()
            row["kits"] = [
                {"id": f"source/{repo}/{path.name}", "name": path.name,
                 "provider": (path / "provider-input.json").is_file()}
                for path in sorted(root.iterdir())
                if _NAME.fullmatch(path.name) and not path.is_symlink() and path.is_dir()
                and not (path / "spec.yaml").is_symlink() and (path / "spec.yaml").is_file()
                and path.resolve().is_relative_to(root)
            ]
        except kit_fetch.KitFetchError as exc:
            row.update(discovery_status="unreachable",
                       error={"code": exc.code, "message": exc.message, "remediation": exc.remediation})
        except OSError:
            row.update(discovery_status="unreachable",
                       error={"code": "failure", "message": "could not read the remote kit collection"})
        sources.append(row)
    return sources
