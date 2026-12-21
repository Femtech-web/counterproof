"""The current fleet, rebuilt from the journal after a restart."""
from collections import defaultdict
import re

import domain
from validation import Error, ID, require


def conflict(code):
    raise Error(409, code)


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
        self.advisories = {}
        self.by_package = defaultdict(list)
        self.open = {did: {} for did in self.deployments}
        self.planned = set()
        self.cached_summary = None

    def check_deployment(self, did, caller):
        if did not in self.teams or (caller.startswith("team:") and caller != "team:" + self.teams[did]):
            raise Error(404, "not_found")

    def check_advisory(self, aid):
        if aid not in self.advisories:
            raise Error(404, "not_found")

    def deployment(self, did):
        dep = self.deployments[did]
        packages = [{"package": p, "version": v} for p, v in sorted(dep["packages"].items())]
        return {"deployment": {**dep, "deployment_id": did, "team_id": self.teams[did],
                               "last_scan_day": self.scans.get(did), "packages": packages}}

    def advisory(self, aid):
        return {"advisory": {"advisory_id": aid, **self.advisories[aid]}}

    def reconcile(self, did, aid, version, day):
        """Update membership without resetting a continuous exposure on a version change."""
        adv = self.advisories[aid]
        current = self.open[did]
        if version is None or not domain.in_ranges(version, adv["ranges"]):
            current.pop(aid, None)
        elif aid in current:
            current[aid]["version"] = version
        else:
            current[aid] = {
                "deployment_id": did, "advisory_id": aid, "package": adv["package"],
                "version": version, "opened_day": day, "fix_by": domain.fix_by(day, adv["severity"])
            }

    def exposures(self, caller, query):
        target = query.get("deployment_id")
        if target is not None:
            self.check_deployment(target, caller)
        size = query.get("limit", "100")
        require(re.fullmatch("[0-9]+", size))
        size = size.lstrip("0")
        require(1 <= len(size) <= 3 and int(size) <= 500)
        limit = int(size)
        start = ("", "")
        if "after" in query:
            start = tuple(query["after"].split("/"))
            require(len(start) == 2 and all(ID.fullmatch(part) for part in start))
        results = []
        for did in ([target] if target is not None else sorted(self.open)):
            if did < start[0] or (caller.startswith("team:") and caller != "team:" + self.teams[did]):
                continue
            for aid in sorted(self.open[did]):
                if (did, aid) <= start:
                    continue
                if len(results) == limit:
                    return {"exposures": results, "has_more": True}
                entry = self.open[did][aid]
                results.append({**entry, "overdue": self.day > entry["fix_by"],
                                "exploited": self.advisories[aid]["exploited_day"] is not None})
        return {"exposures": results, "has_more": False}

    def summary(self):
        if self.cached_summary is None:
            count = overdue = exploited = risk = 0
            for did, entries in self.open.items():
                criticality = self.deployments[did]["criticality"]
                count += len(entries)
                for aid, entry in entries.items():
                    adv = self.advisories[aid]
                    overdue += self.day > entry["fix_by"]
                    exploited += adv["exploited_day"] is not None
                    risk += domain.weight(criticality, adv["severity"], adv["exploited_day"],
                                          entry["fix_by"], self.day)
            self.cached_summary = {"day": self.day, "open_exposures": count, "overdue": overdue,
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
        versions = self.releases[body["package"]]
        if body["version"] in versions:
            conflict("already_released")
        versions[body["version"]] = body["day"]
        return 201, {"release": body}

    def post_advisories(self, _, body):
        aid, pkg, day = body["advisory_id"], body["package"], body["day"]
        if aid in self.advisories:
            conflict("already_exists")
        self.advisories[aid] = {
            "package": pkg, "ranges": body["ranges"], "severity": body["severity"],
            "likelihood": body["likelihood"], "published_day": day, "exploited_day": None
        }
        self.by_package[pkg].append(aid)
        for did, dep in self.deployments.items():
            if pkg in dep["packages"]:
                self.reconcile(did, aid, dep["packages"][pkg], day)
        return 201, self.advisory(aid)

    def post_exploited(self, aid, body):
        adv = self.advisories[aid]
        if adv["exploited_day"] is not None:
            conflict("already_exploited")
        adv["exploited_day"] = body["day"]
        return 200, self.advisory(aid)

    def post_scans(self, did, body):
        packages = {p["package"]: p["version"] for p in body["packages"]}
        if any(v not in self.releases.get(p, {}) for p, v in packages.items()):
            conflict("unknown_release")
        previous = self.deployments[did]["packages"]
        for pkg in previous.keys() | packages.keys():
            if previous.get(pkg) != packages.get(pkg):
                for aid in self.by_package.get(pkg, ()):
                    self.reconcile(did, aid, packages.get(pkg), body["day"])
        self.deployments[did]["packages"] = packages
        self.scans[did] = body["day"]
        return 200, self.deployment(did)

    def post_changes(self, did, body):
        for field in ("criticality", "windows"):
            if field in body:
                self.deployments[did][field] = body[field]
        return 200, self.deployment(did)

    def post_plans(self, _, body):
        day, slots = body["day"], body["slots"]
        if day in self.planned:
            conflict("already_planned")
        upgrades = []
        if slots:
            releases = {p: list(versions) for p, versions in self.releases.items()}
            exposures = [entry for group in self.open.values() for entry in group.values()]
            upgrades = domain.make_plan(day, slots, self.deployments, releases, self.advisories, exposures)
        self.planned.add(day)
        return 201, {"plan": {**body, "upgrades": upgrades}}
