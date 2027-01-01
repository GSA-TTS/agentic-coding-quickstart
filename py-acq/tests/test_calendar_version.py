"""Calendar versions (ADR-0083) against the repository's own version code."""
import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from acq_py import backends
from scripts import calendar_version as calendar
from scripts import release_candidate as candidate

# Oldest to newest. Each pair must compare this way everywhere.
ORDER = ['4.3.0', '5.0.0', '2027.1.0', '2027.1.1', '2027.1.10', '2027.2.0', '2027.10.0', '2028.1.0']
PAIRS = list(zip(ORDER, ORDER[1:], strict=False))


@pytest.mark.parametrize(('current', 'date', 'expected'), [
    ('5.0.0', '2027-03-09', '2027.3.0'),       # the switch
    ('2027.3.0', '2027-03-31', '2027.3.1'),    # same month
    ('2027.3.9', '2027-03-31', '2027.3.10'),
    ('2027.3.4', '2027-04-01', '2027.4.0'),    # new month starts at 0
    ('2027.3.4', '2027-10-01', '2027.10.0'),   # skipped months, two digits
    ('2027.12.2', '2028-01-01', '2028.1.0'),   # new year
])
def test_next_version(current, date, expected):
    assert calendar.next_version(current, dt.date.fromisoformat(date)) == expected


@pytest.mark.parametrize('bad', ['2027.01.0', '2027.1', 'v2027.1.0', '2027.1.0-rc.1', '2027.1.0\n', ''])
def test_malformed_versions_are_refused(bad):
    with pytest.raises(ValueError, match='expected a stable'):
        calendar.next_version(bad, dt.date(2027, 1, 1))


def test_a_version_from_the_future_is_refused():
    with pytest.raises(ValueError, match='later than'):
        calendar.next_version('2027.2.0', dt.date(2027, 1, 31))


def test_calendar_versions_are_told_apart_from_earlier_ones():
    assert [v for v in ORDER if not calendar.is_calendar(v)] == ['4.3.0', '5.0.0']
    assert not calendar.is_calendar('2027.0.0')
    assert not calendar.is_calendar('2027.13.0')


def test_command_prints_only_the_version():
    command = [sys.executable, '-I', str(ROOT / 'scripts/calendar_version.py')]
    good = subprocess.run([*command, '2027.1.0', '--date', '2027-01-20'], capture_output=True, text=True)
    assert (good.returncode, good.stdout) == (0, '2027.1.1\n'), good.stderr
    bad = subprocess.run([*command, '2027.01.0'], capture_output=True, text=True)
    assert bad.returncode == 1 and bad.stdout == ''


@pytest.mark.parametrize(('older', 'newer'), PAIRS)
def test_python_comparison_orders_calendar_versions(older, newer):
    old, new = backends.parse_version(older), backends.parse_version(newer)
    assert backends.version_ge(new, old) and not backends.version_ge(old, new)


@pytest.mark.skipif(shutil.which('sh') is None, reason='needs a POSIX shell')
@pytest.mark.parametrize(('older', 'newer'), PAIRS)
def test_install_sh_comparison_orders_calendar_versions(older, newer):
    source = (ROOT / 'install.sh').read_text(encoding='utf-8')
    function = re.search(r'^version_ge\(\) \{\n.*?^\}\n', source, re.M | re.S).group(0)
    script = function + 'version_ge "$2" "$1" && ! version_ge "$1" "$2"\n'
    result = subprocess.run(['sh', '-c', script, 'sh', older, newer], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which('pwsh') is None, reason='needs PowerShell')
def test_install_ps1_comparison_orders_calendar_versions():
    source = (ROOT / 'install.ps1').read_text(encoding='utf-8-sig')
    function = re.search(r'^function Compare-MsbVersion \{\n.*?^\}\n', source, re.M | re.S).group(0)
    checks = ''.join(
        f"if ((Compare-MsbVersion -Left '{new}' -Right '{old}') -ne 1) {{ throw '{new} is not after {old}' }}\n"
        for old, new in PAIRS)
    result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', function + checks],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_preview_pins_accept_calendar_previews():
    """Use the patterns the installers apply to --ref and -Version."""
    shell = re.search(r"grep -Eq '(\^\[0-9\][^']*-rc[^']*\$)'", (ROOT / 'install.sh').read_text(encoding='utf-8'))
    power = re.search(r"-cnotmatch '\\A([^']*-rc[^']*)\\z'", (ROOT / 'install.ps1').read_text(encoding='utf-8-sig'))
    for pattern in (shell.group(1), power.group(1)):
        assert re.fullmatch(pattern, '2027.2.0-rc.1')


def test_the_5_0_0_preview_pipeline_still_takes_only_5_0_0():
    """Agreeing on the scheme must not widen the release that is under way."""
    candidate.identity('5.0.0-rc.4', 'a' * 40)
    with pytest.raises(ValueError, match='5.0.0-rc.N'):
        candidate.identity('2027.2.0-rc.1', 'a' * 40)
