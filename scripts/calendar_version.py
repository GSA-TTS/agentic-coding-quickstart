"""Print the next calendar version, YYYY.M.PATCH (proposed in ADR-0083).

The month is the UTC month of the release. PATCH starts at 0 each month.
Nothing here tags or publishes, and no workflow calls it yet.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys

STABLE = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')
FIRST_YEAR = 2027


def parse(version: str) -> tuple[int, int, int]:
    """Split a stable X.Y.Z version, refusing previews and leading zeros."""
    match = STABLE.fullmatch(version)
    if not match:
        raise ValueError(f'expected a stable X.Y.Z version, got {version!r}')
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def is_calendar(version: str) -> bool:
    """True for YYYY.M.PATCH with a real month; False for 4.x and 5.x."""
    year, month, _ = parse(version)
    return FIRST_YEAR <= year <= 9999 and 1 <= month <= 12


def next_version(current: str, today: dt.date) -> str:
    """Return the version after CURRENT for a release made on TODAY."""
    year, month, patch = parse(current)
    now = (today.year, today.month)
    if (year, month) == now:
        return f'{year}.{month}.{patch + 1}'
    if (year, month) > now:
        raise ValueError(f'{current} is later than {today.isoformat()}; check the date')
    return f'{today.year}.{today.month}.0'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('current', help='latest stable version, for example 2027.1.0')
    parser.add_argument('--date', type=dt.date.fromisoformat,
                        help='release date as YYYY-MM-DD (default: today in UTC)')
    args = parser.parse_args(argv)
    try:
        today = args.date or dt.datetime.now(dt.timezone.utc).date()  # noqa: UP017 - runs on older Pythons
        print(next_version(args.current, today))
    except ValueError as error:
        print(f'calendar_version: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
