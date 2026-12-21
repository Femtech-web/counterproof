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
        self.bits = {}
        # Each advisory has one bit. Flipping it at both ends of every merged
        # slice preserves membership even for zero severity and disjoint ranges.
        flips = [0] * (len(numbers) + 1)
        delta = [0] * len(flips)
        for bit, (aid, a) in enumerate(advisories):
            self.bits[aid] = 1 << bit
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
        # Only unaccepted exposures may justify a fix. Discount accepted
        # advisories on both sides when comparing possible versions.
        mask = 0
        before = 0
        accepted = []
        for aid, deadline in due:
            if deadline is None:
                accepted.append(aid)
            else:
                mask |= self.bits[aid]
                before += self.cost[aid] * horizon
        if not mask:
            return None
        extra = None
        for aid, deadline in due:
            if deadline is None:
                continue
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

        for aid in accepted:
            if extra is None:
                extra = [0] * (len(self.versions) + 1)
            for start, stop in self.spans[aid]:
                extra[start] -= self.cost[aid] * horizon
                extra[stop] += self.cost[aid] * horizon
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


def _ranked_groups(day: int, deployments: dict, releases: dict,
                   advisories: dict, exposures: list[dict]):
    """Choose one target per deployment/package, then rank groups by benefit.

    Deployment packages and available releases use (ecosystem, name) keys.
    The caller removes yanked targets and flags frozen deployments.
    """
    by_package = defaultdict(list)
    for aid, advisory in advisories.items():
        if advisory.get("withdrawn_day") is not None:
            continue
        key = advisory["ecosystem"], advisory["package"]
        by_package[key].append((aid, advisory))
    due = defaultdict(list)
    for e in exposures:
        key = e["ecosystem"], e["package"]
        deadline = e["fix_by"] if e.get("accepted_until") is None else None
        due[e["deployment_id"], key].append((e["advisory_id"], deadline))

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
    ranked = sorted(benefit, key=lambda slot: (-benefit[slot], slot))
    spare = sorted(preventive.keys() - benefit.keys(), key=lambda s: (-preventive[s], s))
    for slot in ranked + spare:
        yield slot, sorted(groups[slot])


def _interval(numbers, ecosystem, bounds):
    """Bitset of installed and live releases inside a half-open range."""
    lo, hi = bounds["introduced"], bounds["fixed"]
    a = bisect_left(numbers, version_key(ecosystem, lo)) if lo is not None else 0
    b = bisect_left(numbers, version_key(ecosystem, hi)) if hi is not None else len(numbers)
    return (1 << b) - (1 << a)


class _Graph:
    """Compile release constraints once, in both directions.

    Bit i names the i-th version in package order. Current versions can be
    yanked, so they participate in constraints but never in the live mask.
    """

    def __init__(self, deployments, releases, requires):
        known = defaultdict(set)
        for dep in deployments.values():
            for p, text in dep["packages"].items():
                known[p].add(version_key(p[0], text))
        self.numbers, self.index, self.names, self.live = {}, {}, {}, {}
        self.edges = defaultdict(list)
        self.missing = set()
        for p, scans in known.items():
            live = {version_key(p[0], text): text for text in releases.get(p, ())}
            numbers = self.numbers[p] = sorted(scans | live.keys())
            self.names[p] = [live.get(v) for v in numbers]
            self.index[p] = {v: i for i, v in enumerate(numbers)}
            self.live[p] = sum(1 << self.index[p][v] for v in live)

        # For reverse edges, sweep the required versions. Each interval
        # toggles a client bit at most twice, avoiding a Cartesian product.
        reverse = defaultdict(lambda: defaultdict(int))
        for p, numbers in self.numbers.items():
            rows = requires.get(p, {})
            for i, v in enumerate(numbers):
                for req in rows.get(v, ()):
                    q = p[0], req["package"]
                    if q not in known:
                        self.missing.add((p, i))
                        continue
                    mask = _interval(self.numbers[q], p[0], req["range"])
                    self.edges[p, i].append((q, mask, True))
                    events = reverse[q, p]
                    events[0] ^= 1 << i
                    if mask:
                        events[(mask & -mask).bit_length() - 1] ^= 1 << i
                        events[mask.bit_length()] ^= 1 << i
        for (q, p), events in reverse.items():
            invalid = 0
            for j in range(len(self.numbers[q])):
                invalid ^= events.get(j, 0)
                if invalid:
                    self.edges[q, j].append((p, ~invalid, False))

    def position(self, p, text):
        return self.index[p].get(version_key(p[0], text))

    def closers(self, p, ranges):
        mask = self.live[p]
        for bounds in ranges:
            mask &= ~_interval(self.numbers[p], p[0], bounds)
        return mask


class _Selection:
    """A deployment's remaining choices after its committed upgrades."""

    def __init__(self, graph, packages):
        self.graph = graph
        self.current, self.domains = {}, {}
        for p, text in packages.items():
            bit = self.current[p] = 1 << graph.position(p, text)
            self.domains[p] = bit | (graph.live[p] & -(bit << 1))
        self.chosen = {}

    def pin(self, domains, p, i):
        # Previously pinned neighbours already restricted p in the other
        # direction. Constraints between two unchanged packages never apply.
        if (p, i) in self.graph.missing:
            return None
        remaining = domains.copy()
        del remaining[p]
        for q, compatible, required in self.graph.edges.get((p, i), ()):
            if q in remaining:
                remaining[q] &= compatible
                if not remaining[q]:
                    return None
            elif required and q not in self.current:
                return None
        return remaining

    def accept(self, moves):
        for p, i in moves.items():
            if not (self.domains.get(p, 0) & ~self.current.get(p, 0) & (1 << i)):
                return False
            self.domains = self.pin(self.domains, p, i)
            if self.domains is None:
                return False
            self.chosen[p] = i
        return all(mask & self.current[p] for p, mask in self.domains.items())

    def find(self, root, targets, free, budget, limit=30, preferred=None, oldest=False):
        """Exact extension search. Only branch on packages forced to move.

        A pinned release imposes unary restrictions on all remaining
        neighbours. If their current versions all survive, leaving them
        unchanged is a solution. Otherwise every completion must move each
        forced neighbour, so branch on the one with fewest options first.
        Within one deployment each new package costs one slot or rides free.
        """
        # Different paths can reach identical residual constraints. Within
        # one search, the number of remaining keys also determines the depth.
        # A failed state stays impossible with an equal or smaller budget.
        failed = {}

        def search(domains, p, mask, spare, left, first=None):
            if not left:
                return None
            paid = free.get(p, 0)
            if not spare:
                mask &= paid
            while mask:
                if first is not None and mask & (1 << first):
                    i = first
                    first = None
                else:
                    choices = mask & paid or mask
                    i = ((choices & -choices) if oldest else choices).bit_length() - 1
                bit = 1 << i
                mask ^= bit
                remaining = self.pin(domains, p, i)
                if remaining is None:
                    continue
                available = spare - int(not (paid & bit))
                forced = [q for q, options in remaining.items() if not options & self.current[q]]
                if not forced:
                    return {p: i}
                if len(forced) >= left or sum(not (remaining[q] & free.get(q, 0))
                                              for q in forced) > available:
                    continue
                signature = tuple(remaining.items())
                if failed.get(signature, -1) >= available:
                    continue
                q = min(forced, key=lambda key: remaining[key].bit_count())
                more = search(remaining, q, remaining[q], available, left - 1)
                if more is not None:
                    more[p] = i
                    return more
                if len(failed) < 8192:
                    failed[signature] = available
            return None

        mask = targets & self.domains.get(root, 0) & ~self.current[root]
        if not mask:
            return None
        answer = search(self.domains, root, mask, budget, limit, preferred)
        failed.clear()  # Release large state keys before cyclic GC runs.
        return answer


def _eligible(dep, day):
    return not dep.get("frozen") and day % 7 in dep["windows"]


def plan_valid(day, slots, deployments, releases, advisories, exposures, upgrades, requires=None):
    """Check a recorded decision independently of ranking and tie-breaking."""
    if not isinstance(upgrades, list):
        return False
    graph = _Graph(deployments, releases, requires or {})
    free, grouped, states = defaultdict(int), defaultdict(dict), {}
    used = 0
    for u in upgrades:
        if not isinstance(u, dict):
            return False
        did, v = u.get("deployment_id"), u.get("version")
        p = u.get("ecosystem", "plain"), u.get("package")
        if not all(isinstance(x, str) for x in (did, *p, v)):
            return False
        if did not in deployments or not _eligible(deployments[did], day):
            return False
        if p not in deployments[did]["packages"] or p in grouped[did]:
            return False
        i = graph.position(p, v)
        if i is None or graph.names[p][i] != v:
            return False
        grouped[did][p] = i
        used += int(not (free[p] & (1 << i)))
        if p[0] != "plain":
            free[p] |= 1 << i
    if used > slots:
        return False
    for did, moves in grouped.items():
        states[did] = _Selection(graph, deployments[did]["packages"])
        if not states[did].accept(moves):
            return False
    if used == slots:
        return True
    masks, checked = {}, set()
    for e in exposures:
        if e.get("accepted_until") is not None:
            continue
        did, aid = e["deployment_id"], e["advisory_id"]
        dep = deployments[did]
        if not _eligible(dep, day):
            continue
        p = e.get("ecosystem", "plain"), e["package"]
        if aid not in masks:
            masks[aid] = graph.closers(p, advisories[aid]["ranges"])
        if not masks[aid] or (did, p, masks[aid]) in checked:
            continue
        checked.add((did, p, masks[aid]))
        if did not in states:
            states[did] = _Selection(graph, dep["packages"])
        if states[did].find(p, masks[aid], free, slots - used):
            return False
    return True


def make_plan(day, slots, deployments, releases, advisories, exposures, requires=None):
    """Rank by risk, sharing a target's slot across eligible deployments.

    Every package with a possible fix appears in the ranked groups. On a
    failed preferred fix, search *all* versions closing any open advisory
    and allow simultaneous changes. A failed extension stays impossible:
    any later solution plus the intervening additions on this deployment
    would have fit the earlier budget, including any newly shared slots.
    """
    if not slots:
        return []
    groups = _ranked_groups(day, deployments, releases, advisories, exposures)
    if not requires or not any(any(rows.values()) for rows in requires.values()):
        return [{"deployment_id": did, "ecosystem": slot[0], "package": slot[1], "version": slot[2]}
                for _, (slot, ids) in zip(range(slots), groups) for did in ids]

    graph = _Graph(deployments, releases, requires)
    states, free, masks = {}, defaultdict(int), {}
    fixes = defaultdict(int)
    for e in exposures:
        if e.get("accepted_until") is not None:
            continue
        aid = e["advisory_id"]
        p = e["ecosystem"], e["package"]
        if aid not in masks:
            masks[aid] = graph.closers(p, advisories[aid]["ranges"])
        fixes[e["deployment_id"], p] |= masks[aid]

    result = []
    for (eco, name, text, _), ids in groups:
        p = eco, name
        preferred = graph.position(p, text)
        if not slots and not free[p]:
            continue
        for did in ids:
            if did not in states:
                states[did] = _Selection(graph, deployments[did]["packages"])
            state = states[did]
            if p in state.chosen:
                continue
            targets = fixes[did, p]
            if not targets:
                # Preventive moves must be safe without forcing other changes.
                targets = 1 << preferred
            moves = state.find(p, targets, free, slots, preferred=preferred,
                               limit=30 if fixes[did, p] else 1)
            if not moves:
                continue
            if not state.accept(moves):
                raise RuntimeError("inconsistent simultaneous upgrade")
            for q, i in moves.items():
                if not free[q] & (1 << i):
                    slots -= 1
                if q[0] != "plain":
                    free[q] |= 1 << i
                result.append(dict(deployment_id=did, ecosystem=q[0], package=q[1],
                                   version=graph.names[q][i]))
    return result
