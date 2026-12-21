"""The current fleet, rebuilt from the journal after a restart."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
import re

import domain
from validation import ECOSYSTEMS, Error, ID, package_id, require


def conflict(code):
    raise Error(409, code)


@dataclass
class SummaryDelta:
    count: int = 0
    overdue: int = 0
    exploited: int = 0
    risk: int = 0


class Fleet:
    def __init__(self, initial=None):
        self.day = 0
        self.tokens = {}
        self.teams = {}
        self.deployments = {}
        if initial is not None:
            self.tokens = {role: initial[role + "_token"] for role in ("feed", "scanner", "ops")}
            for team in initial["teams"]:
                self.tokens["team:" + team["team_id"]] = team["token"]
            for dep in initial["deployments"]:
                did = dep["deployment_id"]
                self.teams[did] = dep["team_id"]
                self.deployments[did] = {
                    "criticality": dep["criticality"], "windows": dep["windows"], "packages": {}
                }
        self.callers = {token: caller for caller, token in self.tokens.items()}
        self.used_tokens = set(self.callers)
        self.scans = {}
        self.releases = defaultdict(dict)
        self.requires = defaultdict(dict)
        self.yanked = set()
        self.freezes = defaultdict(list)
        self.advisories = {}
        self.by_package = defaultdict(list)
        self.open = {did: {} for did in self.deployments}
        self.summary_changes = defaultdict(SummaryDelta)
        self.history_floor = 0
        self.opened_by_ecosystem = {}
        self.history = {did: [] for did in self.deployments}
        for did in self.deployments:
            self.snapshot(did, 0)
        self.planned = set()
        self.cached_summary = None

    def check_deployment(self, did, caller):
        if did not in self.teams or (caller.startswith("team:") and caller != "team:" + self.teams[did]):
            raise Error(404, "not_found")

    def check_advisory(self, aid):
        if aid not in self.advisories:
            raise Error(404, "not_found")

    def snapshot(self, did, day):
        # Scans replace package maps and changes replace windows. Share both
        # across snapshots and keep only opening days from mutable exposures.
        timeline = self.history[did]
        if timeline and timeline[-1][0] == day:
            timeline.pop()
        # Changing a scanned version alone changes neither the opening
        # dates nor the ecosystem index. Reuse it until membership changes.
        opened = self.opened_by_ecosystem.get(did)
        if opened is None:
            opened = {}
            for aid, entry in self.open[did].items():
                opened.setdefault(entry["ecosystem"], {})[aid] = entry["opened_day"]
            self.opened_by_ecosystem[did] = opened
        timeline.append((day, self.deployments[did].copy(), self.scans.get(did), opened))

    def at(self, did, day):
        timeline = self.history[did]
        index = bisect_right(timeline, day, key=lambda row: row[0]) - 1
        return timeline[index][1:]

    def read_day(self, query):
        if "as_of" not in query:
            return self.day
        value = query["as_of"]
        require(re.fullmatch("[0-9]+", value))
        digits = value.lstrip("0") or "0"
        require(len(digits) <= len(str(self.day)))
        day = int(digits)
        require(self.history_floor <= day <= self.day)
        return day

    def deployment(self, did, query=None):
        if query is None:
            dep, scanned = self.deployments[did], self.scans.get(did)
        else:
            dep, scanned, _ = self.at(did, self.read_day(query))
        packages = [{"ecosystem": eco, "package": p, "version": v}
                    for (eco, p), v in sorted(dep["packages"].items())]
        return {"deployment": {**dep, "deployment_id": did, "team_id": self.teams[did],
                               "last_scan_day": scanned, "packages": packages}}

    def roots(self, packages):
        """Reachability follows declared edges even when a range is broken."""
        edges = {}
        top = set(packages)
        for pkg, version in packages.items():
            requirements = self.requires[pkg][domain.version_key(pkg[0], version)]
            edges[pkg] = {(pkg[0], r["package"]) for r in requirements} & packages.keys()
            top.difference_update(edges[pkg])
        via = {pkg: [] for pkg in packages}
        for root in sorted(top):
            visited = set()
            stack = [root]
            while stack:
                pkg = stack.pop()
                if pkg not in visited:
                    visited.add(pkg)
                    via[pkg].append(root[1])
                    stack.extend(edges[pkg])
        return via

    def advisory(self, aid):
        return {"advisory": {"advisory_id": aid, **self.advisories[aid]}}

    def reconcile(self, did, aid, version, day):
        """Update membership without resetting a continuous exposure on a version change."""
        adv = self.advisories[aid]
        current = self.open[did]
        if version is None or not domain.in_ranges(adv["ecosystem"], version, adv["ranges"]):
            if aid in current:
                self.account(current.pop(aid), day, -1)
                self.opened_by_ecosystem.pop(did, None)
        elif aid in current:
            current[aid]["version"] = version
        else:
            current[aid] = {
                "deployment_id": did, "advisory_id": aid,
                "ecosystem": adv["ecosystem"], "package": adv["package"],
                "version": version, "opened_day": day, "fix_by": domain.fix_by(day, adv["severity"])
            }
            self.account(current[aid], day, 1)
            self.opened_by_ecosystem.pop(did, None)

    def exposures(self, caller, query):
        target = query.get("deployment_id")
        if target is not None:
            self.check_deployment(target, caller)
        eco = query.get("ecosystem")
        require(eco is None or eco in ECOSYSTEMS)
        size = query.get("limit", "100")
        require(re.fullmatch("[0-9]+", size))
        size = size.lstrip("0")
        require(1 <= len(size) <= 3 and int(size) <= 500)
        limit = int(size)
        start = ("", "")
        if "after" in query:
            start = tuple(query["after"].split("/"))
            require(len(start) == 2 and all(ID.fullmatch(part) for part in start))
        day = self.read_day(query)
        results = []
        for did in ([target] if target is not None else sorted(self.open)):
            if did < start[0] or (caller.startswith("team:") and caller != "team:" + self.teams[did]):
                continue
            dep, _, groups = self.at(did, day)
            if eco is not None:
                opened = groups.get(eco, {})
            else:
                opened = {aid: since for group in groups.values() for aid, since in group.items()}
            via = None
            for aid in sorted(opened):
                if (did, aid) <= start:
                    continue
                adv = self.advisories[aid]
                pkg = package_id(adv)
                if len(results) == limit:
                    return {"exposures": results, "has_more": True}
                if via is None:
                    via = self.roots(dep["packages"])
                due = domain.fix_by(opened[aid], adv["severity"])
                flagged = adv["exploited_day"]
                results.append({"deployment_id": did, "advisory_id": aid,
                                "ecosystem": pkg[0], "package": pkg[1],
                                "version": dep["packages"][pkg], "via": via[pkg],
                                "opened_day": opened[aid], "fix_by": due, "overdue": day > due,
                                "exploited": flagged is not None and flagged <= day})
        return {"exposures": results, "has_more": False}

    def account(self, entry, day, sign):
        """Add or remove an exposure's contribution from this day onward.

        Before a weight change, remove the old contribution, including its
        future overdue step. Then schedule the replacement with the new weight.
        """
        adv = self.advisories[entry["advisory_id"]]
        criticality = self.deployments[entry["deployment_id"]]["criticality"]
        due = entry["fix_by"]
        flagged = adv["exploited_day"]
        amount = sign * domain.weight(criticality, adv["severity"], flagged, due, day)
        delta = self.summary_changes[day]
        delta.count += sign
        delta.exploited += sign * (flagged is not None and flagged <= day)
        delta.risk += amount
        if day > due:
            delta.overdue += sign
        else:
            later = self.summary_changes[due + 1]
            later.overdue += sign
            later.risk += 4 * amount

    def summary(self, query=None):
        day = self.read_day(query or {})
        if self.cached_summary is None or self.cached_summary["day"] != day:
            count = overdue = exploited = risk = 0
            for when, delta in self.summary_changes.items():
                if when <= day:
                    count += delta.count
                    overdue += delta.overdue
                    exploited += delta.exploited
                    risk += delta.risk
            self.cached_summary = {"day": day, "open_exposures": count, "overdue": overdue,
                                   "exploited_open": exploited, "risk": risk}
        return self.cached_summary

    def apply(self, action, target, body):
        day = body["day"]
        if day < self.day:
            conflict("stale_time")
        status, result = getattr(self, "post_" + action)(target, body)
        self.day = day
        self.cached_summary = None
        return status, result

    def post_tokens(self, _, body):
        caller = body["role"] if "role" in body else "team:" + body["team_id"]
        if caller not in self.tokens:
            raise Error(404, "not_found")
        new = body["token"]
        if new in self.used_tokens:
            conflict("token_taken")
        del self.callers[self.tokens[caller]]
        self.tokens[caller] = new
        self.callers[new] = caller
        self.used_tokens.add(new)
        return 200, {"token": {k: v for k, v in body.items() if k != "token"}}

    def post_releases(self, _, body):
        pkg = package_id(body)
        versions = self.releases[pkg]
        key = domain.version_key(pkg[0], body["version"])
        if key in versions:
            conflict("already_released")
        versions[key] = body["version"]
        self.requires[pkg][key] = body.get("requires", [])
        return 201, {"release": {"ecosystem": pkg[0], "requires": [], **body}}

    def post_yanks(self, _, body):
        pkg = package_id(body)
        key = domain.version_key(pkg[0], body["version"])
        spelling = self.releases.get(pkg, {}).get(key)
        if spelling is None:
            conflict("unknown_release")
        if (pkg, key) in self.yanked:
            conflict("already_yanked")
        self.yanked.add((pkg, key))
        return 200, {"yank": {**body, "ecosystem": pkg[0], "version": spelling}}

    def post_freezes(self, caller, body):
        did = body["deployment_id"]
        self.check_deployment(did, caller)
        self.freezes[did].append((body["from"], body["until"]))
        return 201, {"freeze": body}

    def frozen(self, did, day):
        return any(start <= day <= end for start, end in self.freezes.get(did, ()))

    def post_advisories(self, _, body):
        aid, pkg, day = body["advisory_id"], package_id(body), body["day"]
        if aid in self.advisories:
            conflict("already_exists")
        self.advisories[aid] = {
            "ecosystem": pkg[0], "package": pkg[1], "ranges": body["ranges"], "severity": body["severity"],
            "likelihood": body["likelihood"], "published_day": day, "exploited_day": None
        }
        self.by_package[pkg].append(aid)
        for did, dep in self.deployments.items():
            if pkg in dep["packages"]:
                self.reconcile(did, aid, dep["packages"][pkg], day)
                if aid in self.open[did]:
                    self.snapshot(did, day)
        return 201, self.advisory(aid)

    def post_exploited(self, aid, body):
        adv = self.advisories[aid]
        if adv["exploited_day"] is not None:
            conflict("already_exploited")
        affected = [entries[aid] for entries in self.open.values() if aid in entries]
        for entry in affected:
            self.account(entry, body["day"], -1)
        adv["exploited_day"] = body["day"]
        for entry in affected:
            self.account(entry, body["day"], 1)
        return 200, self.advisory(aid)

    def post_scans(self, did, body):
        packages = {package_id(p): p["version"] for p in body["packages"]}
        if any(domain.version_key(p[0], v) not in self.releases.get(p, {}) for p, v in packages.items()):
            conflict("unknown_release")
        previous = self.deployments[did]["packages"]
        for pkg in previous.keys() | packages.keys():
            if previous.get(pkg) != packages.get(pkg):
                for aid in self.by_package.get(pkg, ()):
                    self.reconcile(did, aid, packages.get(pkg), body["day"])
        self.deployments[did]["packages"] = packages
        self.scans[did] = body["day"]
        self.snapshot(did, body["day"])
        return 200, self.deployment(did)

    def post_changes(self, did, body):
        if "criticality" in body:
            for entry in self.open[did].values():
                self.account(entry, body["day"], -1)
            self.deployments[did]["criticality"] = body["criticality"]
            for entry in self.open[did].values():
                self.account(entry, body["day"], 1)
        if "windows" in body:
            self.deployments[did]["windows"] = body["windows"]
        self.snapshot(did, body["day"])
        return 200, self.deployment(did)

    def plan_inputs(self, day):
        deployments = {did: {**dep, "frozen": self.frozen(did, day)}
                       for did, dep in self.deployments.items()}
        releases = {p: [text for key, text in versions.items() if (p, key) not in self.yanked]
                    for p, versions in self.releases.items()}
        exposures = [entry for group in self.open.values() for entry in group.values()]
        return deployments, releases, self.advisories, exposures

    def post_plans(self, _, body):
        day, slots = body["day"], body["slots"]
        if day in self.planned:
            conflict("already_planned")
        upgrades = []
        if slots:
            upgrades = domain.make_plan(day, slots, *self.plan_inputs(day), requires=self.requires)
        self.planned.add(day)
        return 201, {"plan": {**body, "upgrades": upgrades}}
