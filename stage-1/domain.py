"""Exposure domain logic (stage 1). OWNER: Specialist. Pure functions, stdlib only, no I/O.

Interface contract fixed by the Coordinator in S1-C0. app.py (Builder) imports these;
do not change a signature without agreeing it with the Builder in the room.

Versions are passed around as their canonical strings ("1.2.0"); ranges are
{"introduced": str|None, "fixed": str|None}.
"""
from __future__ import annotations


def parse_version(s) -> tuple[int, int, int] | None:
    """Return (major, minor, patch) for a valid §3 version string, else None.
    Non-str input -> None. Max 9 digits per component, no leading zero (except "0")."""
    raise NotImplementedError


def in_ranges(version: str, ranges: list[dict]) -> bool:
    """True when `version` is inside at least one range (§3 Ranges)."""
    raise NotImplementedError


def valid_range(rng: dict) -> bool:
    """True when both bounds (if non-null) are valid versions and, when both are set,
    introduced < fixed. (Shape/unknown-key checks are the Builder's job.)"""
    raise NotImplementedError


def fix_by(opened_day: int, severity: int) -> int:
    """§9: +7 for severity>=90, +30 for 70..89, +90 for 40..69, +180 below 40."""
    raise NotImplementedError


def weight(criticality: int, severity: int, exploited_day: int | None,
           fix_by_day: int, d: int) -> int:
    """§11 weight of one open exposure on day d."""
    raise NotImplementedError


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
