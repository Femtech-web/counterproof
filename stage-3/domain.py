"""Exposure domain logic. Keep original version text for responses and compare by key."""
from __future__ import annotations

import re
from bisect import bisect_left
from collections import defaultdict
from functools import lru_cache
from itertools import accumulate
from operator import xor


_COMPONENT = r"(?:0|[1-9][0-9]{0,8})"
_VERSION = re.compile(rf"{_COMPONENT}\.{_COMPONENT}\.{_COMPONENT}")
ECOSYSTEMS = ("plain", "wren", "heron", "crane")
_IDS = r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
_WREN = re.compile(rf"({_VERSION.pattern})(?:-({_IDS}))?(?:\+{_IDS})?")
_HERON = re.compile(rf"(?:({_COMPONENT})!)?({_COMPONENT}(?:\.{_COMPONENT}){{0,4}})"
                    rf"(?:(a|b|rc|\.post|\.dev)({_COMPONENT}))?")
_SUFFIX = (".dev", "a", "b", "rc", None, ".post")
_CRANE = re.compile(rf"(?:({_COMPONENT}):)?([0-9][A-Za-z0-9.+~]*)(?:-([A-Za-z0-9.+~]+))?")
_RANK = {"~": -1, ".": 123, "+": 124}


def _crane_key(part):
    # A zero terminator places a run's end between ~ and letters, including
    # when the other part has already ended. Missing numeric runs count as 0.
    result = []
    for chars, digits in re.findall(r"([^0-9]*)([0-9]*)", part):
        order = tuple(_RANK.get(c, ord(c)) for c in chars) + (0,)
        result.append((order, int(digits or "0")))
    return tuple(result)


@lru_cache(maxsize=32768)
def _numbers(text, ecosystem):
    if ecosystem == "plain":
        return tuple(map(int, text.split("."))) if _VERSION.fullmatch(text) else None
    if ecosystem == "wren":
        match = _WREN.fullmatch(text)
        if not match:
            return None
        release, pre = match.groups()
        identifiers = []
        if pre is not None:
            for token in pre.split("."):
                if token.isdigit():
                    if not re.fullmatch(_COMPONENT, token):
                        return None
                    identifiers.append((1, int(token)))
                else:
                    identifiers.append((0, token))
        return tuple(map(int, release.split("."))), pre is None, tuple(identifiers)
    if ecosystem == "heron":
        match = _HERON.fullmatch(text)
        if not match:
            return None
        epoch, release, suffix, n = match.groups()
        parts = tuple(map(int, release.split(".")))
        return int(epoch or 0), parts + (0,) * (5 - len(parts)), _SUFFIX.index(suffix), int(n or 0)
    match = _CRANE.fullmatch(text)
    if not match or re.search(r"[0-9]{10}", text):
        return None
    epoch, upstream, revision = match.groups()
    return int(epoch or 0), _crane_key(upstream), _crane_key(revision or "0")


def parse_version(s, ecosystem="plain") -> tuple | None:
    """A hashable comparison key within this ecosystem, or None for invalid input."""
    if not isinstance(s, str) or len(s) > 64 or ecosystem not in ECOSYSTEMS:
        return None
    return _numbers(s, ecosystem)


def version_key(ecosystem, text):
    return parse_version(text, ecosystem)


def in_ranges(ecosystem, version: str, ranges: list[dict]) -> bool:
    """True when `version` is inside at least one range (§3 Ranges)."""
    at = parse_version(version, ecosystem)
    if at is None:
        return False
    for interval in ranges:
        lo, hi = interval["introduced"], interval["fixed"]
        if ((lo is None or parse_version(lo, ecosystem) <= at)
                and (hi is None or at < parse_version(hi, ecosystem))):
            return True
    return False


def valid_range(ecosystem, rng: dict) -> bool:
    """True when both bounds (if non-null) are valid versions and, when both are set,
    introduced < fixed. (Shape/unknown-key checks are the Builder's job.)"""
    if not isinstance(rng, dict) or rng.keys() != {"introduced", "fixed"}:
        return False
    lo, hi = rng["introduced"], rng["fixed"]
    start, stop = parse_version(lo, ecosystem), parse_version(hi, ecosystem)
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


def _spans(numbers, ranges, ecosystem):
    """Disjoint half-open slices of the sorted release list for one advisory."""
    pieces = []
    for interval in ranges:
        lo, hi = interval["introduced"], interval["fixed"]
        start = 0 if lo is None else bisect_left(numbers, parse_version(lo, ecosystem))
        stop = len(numbers) if hi is None else bisect_left(numbers, parse_version(hi, ecosystem))
        if start < stop:
            pieces.append((start, stop))
    merged = []
    for start, stop in sorted(pieces):
        if merged and start <= merged[-1][1]:
            start = merged[-1][0]
            stop = max(stop, merged.pop()[1])
        merged.append((start, stop))
    return merged


class _Targets:
    """Index a package once per plan, sharing the work across deployments."""

    def __init__(self, day, versions, advisories, ecosystem, scans):
        # Scans may have an alternative spelling or refer to a yanked release.
        # Index both sets but take every upgrade's text from a live release.
        live = {parse_version(v, ecosystem): v for v in versions}
        numbers = sorted(live.keys() | scans)
        self.versions = [live.get(key) for key in numbers]
        self.choices = {}
        self.position = {v: i for i, v in enumerate(numbers)}
        self.latest = self.position[max(live)]
        self.spans = {}
        self.cost = {}
        # Each advisory has one bit. Flipping it at both ends of every merged
        # slice preserves membership even for zero severity and disjoint ranges.
        flips = [0] * (len(numbers) + 1)
        delta = [0] * len(flips)
        for bit, (aid, a) in enumerate(advisories):
            spans = self.spans[aid] = _spans(numbers, a["ranges"], ecosystem)
            severity = a["severity"]
            if a["exploited_day"] is not None and a["exploited_day"] <= day:
                cost = 10_000 * severity
            else:
                # A modest premium for possible exploitation before the next
                # window. Keep all ranking arithmetic in integers.
                cost = (1000 + a["likelihood"]) * severity
            self.cost[aid] = cost
            for start, stop in spans:
                flips[start] ^= 1 << bit
                flips[stop] ^= 1 << bit
                delta[start] += cost
                delta[stop] -= cost
        self.affected = list(accumulate(flips[:-1], xor))
        self.base = list(accumulate(delta[:-1]))
        self.last_clear = max((i for i, mask in enumerate(self.affected)
                               if not mask and self.versions[i] is not None),
                              default=-1)

    def best(self, current, due, day, horizon):
        """Estimate net risk saved over the scheduling horizon by the best target."""
        # Within this plan, deployments sharing a release, horizon and due
        # dates have identical choices. Criticality scales the result later.
        key = current, horizon, tuple(due)
        if key not in self.choices:
            self.choices[key] = self._score(current, due, day, horizon)
        return self.choices[key]

    def _score(self, current, due, day, horizon):
        mask = self.affected[current]
        before = self.base[current] * horizon
        extra = None
        for aid, deadline in due:
            late = min(horizon, day + horizon - 1 - deadline)
            if late <= 0:
                continue
            premium = 4 * late * self.cost[aid]
            before += premium
            # An exposure still open after an upgrade retains its original
            # deadline. New ones cannot go overdue within a seven-day gap.
            if self.last_clear <= current:
                if extra is None:
                    extra = [0] * (len(self.versions) + 1)
                for start, stop in self.spans[aid]:
                    extra[start] += premium
                    extra[stop] -= premium
        if self.last_clear > current:
            return before, self.versions[self.last_clear]

        best, penalty = None, 0
        for i, affected in enumerate(self.affected):
            if extra is not None:
                penalty += extra[i]
            if i <= current or self.versions[i] is None or not (mask & ~affected):
                continue
            saved = before - self.base[i] * horizon - penalty
            if best is None or saved >= best[0]:
                best = saved, self.versions[i]
        return best


def make_plan(day: int, slots: int, deployments: dict, releases: dict,
              advisories: dict, exposures: list[dict]) -> list[dict]:
    """Choose one target per deployment/package, then rank groups by benefit.

    Deployment packages and available releases use (ecosystem, name) keys.
    The caller removes yanked targets and flags frozen deployments.
    """
    if not slots:
        return []
    by_package = defaultdict(list)
    for aid, advisory in advisories.items():
        key = advisory["ecosystem"], advisory["package"]
        by_package[key].append((aid, advisory))
    due = defaultdict(list)
    for e in exposures:
        key = e["ecosystem"], e["package"]
        due[e["deployment_id"], key].append((e["advisory_id"], e["fix_by"]))

    weekday = day % 7
    installed = defaultdict(list)
    for did, deployment in deployments.items():
        windows = deployment["windows"]
        if deployment.get("frozen") or weekday not in windows:
            continue
        gap = min((w - weekday) % 7 or 7 for w in windows)
        # Other deployments may take the next window's slots.
        horizon = min(7, gap + 3)
        for key, running in deployment["packages"].items():
            installed[key].append((did, parse_version(running, key[0]), horizon))

    groups = defaultdict(list)
    benefit = defaultdict(int)
    preventive = defaultdict(int)
    for key, scans in installed.items():
        versions = releases.get(key)
        if not versions:
            continue
        ecosystem, package = key
        targets = _Targets(day, versions, by_package[key], ecosystem,
                           {running for _, running, _ in scans})
        for did, running, horizon in scans:
            current = targets.position[running]
            behind = targets.latest - current
            if behind <= 0:
                continue
            criticality = deployments[did]["criticality"]
            if targets.affected[current]:
                best = targets.best(current, due.get((did, key), ()), day, horizon)
                if best is None:
                    continue
                saved, version = best
                priority = criticality * saved
                scores = benefit
            elif not targets.affected[targets.latest]:
                # A safe preventive update can ride in a shared slot for free.
                version = targets.versions[targets.latest]
                priority = criticality * horizon * behind * (1 + len(by_package[key]))
                scores = preventive
            else:
                continue
            # The release index picks one canonical spelling per version.
            slot = (ecosystem, package, version, did if ecosystem == "plain" else "")
            groups[slot].append(did)
            scores[slot] += priority

    # Retain zero-weight and net-negative fixes as required by the fill rule.
    ranked = sorted(benefit, key=lambda slot: (-benefit[slot], slot))[:slots]
    if len(ranked) < slots:
        spare = sorted(preventive.keys() - benefit.keys(), key=lambda s: (-preventive[s], s))
        ranked.extend(spare[:slots - len(ranked)])
    return [{"deployment_id": did, "ecosystem": slot[0], "package": slot[1], "version": slot[2]}
            for slot in ranked for did in sorted(groups[slot])]
