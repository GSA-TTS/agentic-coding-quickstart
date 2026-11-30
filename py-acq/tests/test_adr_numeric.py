"""Numeric ADR identity, complete consumers, and historical-link policy."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CROSSWALK = "docs/adr/HISTORICAL-IDS.md"


def tracked_text(root):
    names = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
    ).decode().split("\0")
    for name in sorted(set(names)):
        path = root / name
        if not name or name.startswith("test/vendor/") or not path.is_file():
            continue
        try:
            yield name, path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue


def stale_consumers(texts):
    # Build the historical spelling so this guard is not itself an old consumer.
    old = re.compile(r"(?<![0-9])(?:003[89]|004[0-9]|005[0-5])" + "m")
    return [name for name, text in texts if name != CROSSWALK and old.search(text)]


def test_no_stale_consumer_anywhere_in_tracked_text():
    assert stale_consumers(tracked_text(ROOT)) == []


def test_missing_consumer_negative_control():
    name = ".github/workflows/example.yml"
    assert stale_consumers([(name, "# ADR-" + f"{38:04d}" + "m")]) == [name]


def test_complete_crosswalk_status_and_index():
    adr = ROOT / "docs/adr"
    text = (ROOT / CROSSWALK).read_text()
    rows = re.findall(r"\| `([^`]+)` \| \[([0-9]{4})\]\(([^)]+)\) \| (\w+) \|", text)
    assert len(rows) == 18
    index = (adr / "README.md").read_text()
    for offset, (old, new, target, status) in enumerate(rows):
        assert old.startswith(f"{38 + offset:04d}" + "m-")
        assert new == f"{56 + offset:04d}"
        assert target == new + old[5:]
        assert not (adr / old).exists()
        canonical = (adr / target).read_text()
        assert f"# ADR-{new}:" in canonical
        assert re.search(r"^status: (.+)$", canonical, re.M).group(1) == status
        assert status == ("accepted" if offset < 15 else "proposed")
        assert index.count(f"]({target})") == 1
        assert len(list(adr.glob(f"{new}-*.md"))) == 1


def test_numeric_adr_paths_resolve_in_all_consumers():
    adr = ROOT / "docs/adr"
    missing = []
    for name, text in tracked_text(ROOT):
        for target in re.findall(r"(?<![\w-])(00(?:5[6-9]|6[0-9]|7[0-3])-[\w.-]+\.md)", text):
            if not (adr / target).is_file():
                missing.append((name, target))
    assert missing == []


def test_signing_gitattribute_matches_actual_record():
    path = "docs/adr/0068-release-signing-scaffolding.md"
    assert (ROOT / path).is_file()
    result = subprocess.check_output(
        ["git", "check-attr", "eol", "--", path], cwd=ROOT, text=True
    )
    assert result.strip() == f"{path}: eol: lf"


@pytest.mark.parametrize("number", range(56, 74))
def test_index_status_matches_record(number):
    adr = ROOT / "docs/adr"
    (record,) = list(adr.glob(f"{number:04d}-*.md"))
    status = re.search(r"^status: (.+)$", record.read_text(), re.M).group(1)
    row, = [line for line in (adr / "README.md").read_text().splitlines()
            if f"]({record.name})" in line]
    assert row.endswith(f"| {status} |")
