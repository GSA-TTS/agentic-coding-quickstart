"""Every repository input to the offline asset build must trigger PR checks."""

import json
import re
from fnmatch import fnmatchcase
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _packaged_inputs():
    # assemble-release copies manifest launchers, notices and the backend tree;
    # both stage scripts copy src. Include metadata and the workflow's helpers.
    manifest = json.loads((ROOT / "installer/assets.json").read_text())
    inputs = {"LICENSE", "README.md", "package.json", "install.sh", "install.ps1",
              ".github/workflows/build-assets.yml"}
    for spec in manifest["platforms"].values():
        inputs.update(spec["components"]["launchers"])
    # Read literal repository paths from the assembler and both stage programs,
    # rather than maintain a second list of the source trees they copy.
    programs = ("assemble-release", "stage-posix-runtime", "stage-windows-runtime")
    trees = {"installer"}
    for program in programs:
        source = (ROOT / "scripts" / program).read_text()
        for literal in re.findall(r"repo / ['\"]([^'\"]+)['\"]", source):
            if literal == "scripts":
                continue  # Selected stage programs are included below.
            if literal == "py-acq":
                # The recovery generator is handed the package root but reads only its own
                # packaging inputs; the runtime source tree is covered through py-acq/src below.
                inputs.update(("py-acq/recovery_build.py", "py-acq/setup.py", "py-acq/MANIFEST.in"))
                continue
            if (ROOT / literal).is_dir():
                trees.add(literal)
            else:
                inputs.add(literal)
        trees.update(re.findall(r'\$repo_root/(py-acq/src)', source))
    for tree in trees:
        inputs.update(p.relative_to(ROOT).as_posix() for p in (ROOT / tree).rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts
                      and not p.name.startswith("_stub_") and p.name != "_build_info.py")
    inputs.update(f"scripts/{name}" for name in (
        "assemble-release", "gen-install-assets", "gen-provenance",
        "stage-posix-runtime", "stage-windows-runtime"))
    inputs.update(p.relative_to(ROOT).as_posix() for p in
                  (ROOT / "scripts").glob("provider-input-validator-requirements-*.txt"))
    inputs.update({'scripts/build_sdk_payload.py', 'scripts/sdk-payload-pins.json'})
    inputs.update(p.relative_to(ROOT).as_posix() for p in
                  (ROOT / 'scripts').glob('sdk-requirements-*.txt'))
    return inputs


def _paths():
    # BaseLoader keeps the YAML 1.1 word 'on' a string, like GitHub's YAML 1.2.
    workflow = yaml.load((ROOT / ".github/workflows/build-assets.yml").read_text(), Loader=yaml.BaseLoader)
    return workflow["on"]["pull_request"]["paths"]


def _assert_covered(paths):
    missing = sorted(p for p in _packaged_inputs() if not any(fnmatchcase(p, glob) for glob in paths))
    assert not missing, f"Asset inputs missing PR trigger coverage: {missing}"


def test_every_asset_input_triggers_archive_verification():
    _assert_covered(_paths())


def test_removing_backend_trigger_is_detected():
    with pytest.raises(AssertionError, match="acq.backends/"):
        _assert_covered([p for p in _paths() if not fnmatchcase("acq.backends/msb.sh", p)])


def test_runtime_readme_describes_builder_not_python_publication():
    readme = (ROOT / "py-acq/README.md").read_text().split("## Managed runtime", 1)[1].split("## Built-in", 1)[0]
    assert "four nonpublishing fixture archives" in readme
    assert "do not call the Python builder" in readme
    assert "no\nintegrated Python signing/publication path" in readme
    assert "release-gate-setup.md" in readme
    assert "five archives" not in readme
