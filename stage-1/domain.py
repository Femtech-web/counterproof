"""Exposure domain logic (stage 1). OWNER: Specialist. Pure functions, stdlib only, no I/O.

Interface contract fixed by the Coordinator in S1-C0. app.py (Builder) imports these;
do not change a signature without agreeing it with the Builder in the room.

Versions are passed around as their canonical strings ("1.2.0"); ranges are
{"introduced": str|None, "fixed": str|None}.
"""
from __future__ import annotations

import re
from functools import lru_cache


_COMPONENT = r"(?:0|[1-9][0-9]{0,8})"
_VERSION = re.compile(rf"{_COMPONENT}\.{_COMPONENT}\.{_COMPONENT}")


@lru_cache(maxsize=32768)
def _numbers(text: str) -> tuple[int, int, int] | None:
    if not _VERSION.fullmatch(text):
        return None
    major, minor, patch = text.split(".")
    return int(major), int(minor), int(patch)


def parse_version(s) -> tuple[int, int, int] | None:
    """Return (major, minor, patch) for a valid §3 version string, else None.
    Non-str input -> None. Max 9 digits per component, no leading zero (except "0")."""
    # Reject non-strings and oversized inputs before they reach the cache.
    return _numbers(s) if isinstance(s, str) and len(s) <= 29 else None


def in_ranges(version: str, ranges: list[dict]) -> bool:
    """True when `version` is inside at least one range (§3 Ranges)."""
    at = parse_version(version)
    if at is None:
        return False
    for interval in ranges:
        lo, hi = interval["introduced"], interval["fixed"]
        if (lo is None or parse_version(lo) <= at) and (hi is None or at < parse_version(hi)):
            return True
    return False


def valid_range(rng: dict) -> bool:
    """True when both bounds (if non-null) are valid versions and, when both are set,
    introduced < fixed. (Shape/unknown-key checks are the Builder's job.)"""
    if not isinstance(rng, dict) or rng.keys() != {"introduced", "fixed"}:
        return False
    lo, hi = rng["introduced"], rng["fixed"]
    start, stop = parse_version(lo), parse_version(hi)
    if (lo is not None and start is None) or (hi is not None and stop is None):
        return False
    return start is None or stop is None or start < stop


def fix_by(opened_day: int, severity: int) -> int:
    """§9: +7 for severity>=90, +30 for 70..89, +90 for 40..69, +180 below 40."""
    if severity >= 90:
        return opened_day + 7
    if severity >= 70:
        return opened_day + 30
    return opened_day + (90 if severity >= 40 else 180)


def weight(criticality: int, severity: int, exploited_day: int | None,
           fix_by_day: int, d: int) -> int:
    """§11 weight of one open exposure on day d."""
    factor = 10 if exploited_day is not None and exploited_day <= d else 1
    return criticality * severity * factor * (5 if d > fix_by_day else 1)


def make_plan(day: int, slots: int, deployments: dict, releases: dict,
              advisories: dict, exposures: list[dict]) -> list[dict]:
    """Return the plan's upgrades: [{"deployment_id", "package", "version"}, ...].

    Inputs (read-only snapshots built by app.py as of `day`):
      deployments: {deployment_id: {"criticality": int, "windows": [int],
                                    "packages": {package: version}}}
      releases:    {package: [version, ...]}            (every released version)
      advisories:  {advisory_id: {"package": str, "ranges": [range], "severity": int,
                                  "likelihood": int, "exploited_day": int|None,
                                  "published_day": int}}
      exposures:   currently open exposures:
                   [{"deployment_id", "advisory_id", "package", "version",
                     "opened_day", "fix_by"}]
    Must satisfy §1 rules 3 and 4. Upgrade order in the list: as the planner chooses
    (app.py returns it unchanged).
    """
    raise NotImplementedError
