"""The current fleet, rebuilt from the journal after a restart."""
from bisect import bisect_left, bisect_right, insort_right
from collections import defaultdict
from operator import itemgetter
import re

import domain
from validation import ECOSYSTEMS, Error, ID, package_id, require


def conflict(code):
    raise Error(409, code)


DAY = itemgetter(0)
MOMENT = itemgetter(0, 1)


class Openings(dict):
    """Opening days with a cumulative advisory bitset for each distinct day."""

    def __init__(self, entries, bits, *, previous=None, added=None):
        super().__init__(entries)
        if previous is not None:
            # A single publication adds at the end of the effective timeline.
            # Earlier cumulative masks can be shared with the previous snapshot.
            day = entries[added]
            self.days = previous.days.copy()
            self.masks = previous.masks.copy()
            if not self.days or self.days[-1] != day:
                self.days.append(day)
                self.masks.append(self.masks[-1])
            self.masks[-1] |= bits[added]
            return
        days = defaultdict(int)
        for aid, day in entries.items():
            days[day] |= bits[aid]
        self.days = sorted(days)
        self.masks = [0]
        for day in self.days:
            self.masks.append(self.masks[-1] | days[day])

    def before(self, day):
        return self.masks[bisect_left(self.days, day)]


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
        self.bits = {}
        self.open = {did: Openings({}, self.bits) for did in self.deployments}
        self.sequence = 0
        self.revisions = defaultdict(list)
        self.advisory_events = []
        self.local_events = defaultdict(list)
        self.prior_views = defaultdict(list)
        self.reported = {}
        self.acceptances = defaultdict(lambda: defaultdict(list))
        self.history_floor = 0
        self.import_floor = 0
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
        # Package, window and opening maps are replaced, never edited in place.
        timeline = self.history[did]
        if timeline and timeline[-1][0] == day:
            timeline.pop()
        timeline.append((day, self.deployments[did].copy(), self.scans.get(did), self.open[did]))

    def at(self, did, day, known=None):
        timeline = self.history[did]
        if known is not None:
            views = self.prior_views.get(did, ())
            index = bisect_right(views, known, key=DAY)
            if index < len(views):
                timeline = views[index][1]
        return timeline[bisect_right(timeline, day, key=DAY) - 1][1:]

    def parse_day(self, value, minimum):
        require(re.fullmatch("[0-9]+", value))
        digits = value.lstrip("0") or "0"
        require(len(digits) <= len(str(self.day)))
        day = int(digits)
        require(minimum <= day <= self.day)
        return day

    def read_day(self, query):
        return self.parse_day(query["as_of"], self.history_floor) if "as_of" in query else self.day

    def read_view(self, query):
        day = self.read_day(query)
        if "known" not in query:
            return day, self.day
        require("as_of" in query)
        return day, self.parse_day(query["known"], max(day, self.import_floor))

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

    def revision(self, aid, moment):
        versions = self.revisions[aid]
        index = bisect_right(versions, moment, key=MOMENT)
        return versions[index - 1][2] if index else None

    @staticmethod
    def reconcile(opened, aid, adv, version, day):
        if (version is not None and adv and adv["withdrawn_day"] is None
                and domain.in_ranges(adv["ecosystem"], version, adv["ranges"])):
            opened.setdefault(aid, day)
        else:
            opened.pop(aid, None)

    def apply_event(self, did, event):
        """Apply one scan, deployment change or advisory revision in effective order."""
        day, seq, kind, data = event
        dep = self.deployments[did]
        packages = dep["packages"]
        if kind == "advisory":
            aid, adv = data
            pkg = package_id(adv)
            if pkg not in packages:
                return
            opened = self.open[did].copy()
            self.reconcile(opened, aid, adv, packages[pkg], day)
            if opened == self.open[did]:
                return
            if aid in opened:
                self.open[did] = Openings(opened, self.bits, previous=self.open[did], added=aid)
            else:
                self.open[did] = Openings(opened, self.bits)
        elif kind == "scan":
            opened = self.open[did].copy()
            for pkg in packages.keys() | data.keys():
                if packages.get(pkg) != data.get(pkg):
                    for aid in self.by_package.get(pkg, ()):
                        adv = self.revision(aid, (day, seq))
                        self.reconcile(opened, aid, adv, data.get(pkg), day)
            if opened != self.open[did]:
                self.open[did] = Openings(opened, self.bits)
            dep["packages"] = data
            self.scans[did] = day
        else:
            dep.update(data)
        self.snapshot(did, day)

    def local_event(self, did, day, kind, data):
        event = (day, self.sequence, kind, data)
        events = self.local_events[did]
        insort_right(events, event, key=MOMENT)
        if day >= self.day:
            self.apply_event(did, event)
            return

        # A late scan follows every previously accepted event of its day.
        # Preserve the pre-correction timeline for earlier knowledge cutoffs.
        views = self.prior_views[did]
        timeline = self.history[did]
        if not views or views[-1][0] != self.day:
            views.append((self.day, timeline.copy()))
        del timeline[bisect_right(timeline, day, key=DAY):]
        _, dep, scanned, self.open[did] = timeline[-1]
        self.deployments[did] = dep.copy()
        self.scans[did] = scanned
        self.apply_event(did, event)
        later = events[bisect_right(events, day, key=DAY):]
        later += self.advisory_events[bisect_right(self.advisory_events, day, key=DAY):]
        for change in sorted(later, key=MOMENT):
            self.apply_event(did, change)

    def accepted_until(self, did, aid, day):
        periods = self.acceptances.get(did, {}).get(aid, ())
        return max((end for start, end in periods if start <= day <= end), default=None)

    def exposure_terms(self, did, aid, opened, day, known):
        severity = self.revision(aid, (day, self.sequence))["severity"]
        due = domain.fix_by(opened, severity)
        flagged = self.advisories[aid]["exploited_day"] if self.reported.get(aid, known + 1) <= known else None
        return severity, due, flagged, self.accepted_until(did, aid, day)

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
        day, known = self.read_view(query)
        results = []
        for did in ([target] if target is not None else sorted(self.open)):
            if did < start[0] or (caller.startswith("team:") and caller != "team:" + self.teams[did]):
                continue
            dep, _, opened = self.at(did, day, known)
            via = None
            for aid in sorted(opened):
                if (did, aid) <= start:
                    continue
                adv = self.advisories[aid]
                pkg = package_id(adv)
                if eco is not None and pkg[0] != eco:
                    continue
                if len(results) == limit:
                    return {"exposures": results, "has_more": True}
                if via is None:
                    via = self.roots(dep["packages"])
                _, due, flagged, until = self.exposure_terms(did, aid, opened[aid], day, known)
                results.append({"deployment_id": did, "advisory_id": aid,
                                "ecosystem": pkg[0], "package": pkg[1],
                                "version": dep["packages"][pkg], "via": via[pkg],
                                "opened_day": opened[aid], "fix_by": due, "overdue": until is None and day > due,
                                "accepted_until": until,
                                "exploited": flagged is not None and flagged <= day})
        return {"exposures": results, "has_more": False}

    def summary(self, query=None):
        day, known = self.read_view(query or {})
        if self.cached_summary and self.cached_summary[0] == (day, known):
            return self.cached_summary[1]
        # One bit per advisory. Group by fix interval and by each binary
        # digit of severity so sums need only a handful of population counts
        # per deployment, even when every advisory is open everywhere.
        deadlines = defaultdict(int)
        severity_bits = [0] * 7
        flagged = 0
        for aid, bit in self.bits.items():
            adv = self.revision(aid, (day, self.sequence))
            if not adv or adv["withdrawn_day"] is not None:
                continue
            severity = adv["severity"]
            deadlines[domain.fix_by(0, severity)] |= bit
            for i in range(severity.bit_length()):
                if severity & (1 << i):
                    severity_bits[i] |= bit
            if aid in self.reported and self.reported[aid] <= known and self.advisories[aid]["exploited_day"] <= day:
                flagged |= bit

        def severity_sum(mask):
            return sum((mask & group).bit_count() << i for i, group in enumerate(severity_bits))

        count = overdue = exploited = risk = 0
        for did in self.deployments:
            dep, _, opened = self.at(did, day, known)
            count += len(opened)
            active = opened.masks[-1]
            exploited += (active & flagged).bit_count()
            for aid in self.acceptances.get(did, ()):
                if self.accepted_until(did, aid, day) is not None:
                    active &= ~self.bits[aid]
            late = 0
            for delay, group in deadlines.items():
                late |= opened.before(day - delay) & group
            late &= active
            overdue += late.bit_count()
            # §11: exploited multiplies by ten and overdue by five.
            base = severity_sum(active) + 9 * severity_sum(active & flagged)
            penalty = severity_sum(late) + 9 * severity_sum(late & flagged)
            risk += dep["criticality"] * (base + 4 * penalty)
        result = {"day": day, "open_exposures": count, "overdue": overdue,
                  "exploited_open": exploited, "risk": risk}
        self.cached_summary = (day, known), result
        return result

    def apply(self, action, target, body, *, strict_time=False):
        day = body["day"]
        minimum = self.day
        if action == "scans" and not strict_time:
            minimum = max(self.import_floor, self.day - 14)
        if day < minimum:
            conflict("stale_time")
        self.sequence += 1
        status, result = getattr(self, "post_" + action)(target, body)
        self.day = max(self.day, day)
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
        self.bits[aid] = 1 << len(self.bits)
        self.by_package[pkg].append(aid)
        self.publish_revision(aid, day, {
            "ecosystem": pkg[0], "package": pkg[1], "ranges": body["ranges"], "severity": body["severity"],
            "likelihood": body["likelihood"], "published_day": day, "exploited_day": None,
            "amended_day": None, "withdrawn_day": None
        })
        return 201, self.advisory(aid)

    def publish_revision(self, aid, day, adv):
        self.advisories[aid] = adv
        self.revisions[aid].append((day, self.sequence, adv))
        event = (day, self.sequence, "advisory", (aid, adv))
        self.advisory_events.append(event)
        for did in self.deployments:
            self.apply_event(did, event)

    def active_advisory(self, aid):
        adv = self.advisories[aid]
        if adv["withdrawn_day"] is not None:
            conflict("withdrawn")
        return adv

    def post_amendments(self, aid, body):
        adv = self.active_advisory(aid)
        changes = {k: v for k, v in body.items() if k != "day"}
        self.publish_revision(aid, body["day"], {**adv, **changes, "amended_day": body["day"]})
        return 200, self.advisory(aid)

    def post_withdrawal(self, aid, body):
        adv = self.active_advisory(aid)
        self.publish_revision(aid, body["day"], {**adv, "withdrawn_day": body["day"]})
        return 200, self.advisory(aid)

    def post_exploited(self, aid, body):
        adv = self.active_advisory(aid)
        if adv["exploited_day"] is not None:
            conflict("already_exploited")
        since = body.get("since", body["day"])
        if since < adv["published_day"]:
            conflict("before_publication")
        self.reported[aid] = body["day"]
        self.advisories[aid] = {**adv, "exploited_day": since}
        return 200, self.advisory(aid)

    def post_acceptances(self, caller, body):
        did, aid = body["deployment_id"], body["advisory_id"]
        self.check_deployment(did, caller)
        if aid not in self.open[did]:
            conflict("not_exposed")
        self.acceptances[did][aid].append((body["day"], body["until"]))
        return 201, {"acceptance": {"deployment_id": did, "advisory_id": aid,
                                    "from": body["day"], "until": body["until"]}}

    def post_scans(self, did, body):
        packages = {package_id(p): p["version"] for p in body["packages"]}
        if any(domain.version_key(p[0], v) not in self.releases.get(p, {}) for p, v in packages.items()):
            conflict("unknown_release")
        self.local_event(did, body["day"], "scan", packages)
        return 200, self.deployment(did)

    def post_changes(self, did, body):
        self.local_event(did, body["day"], "settings", {k: v for k, v in body.items() if k != "day"})
        return 200, self.deployment(did)

    def plan_inputs(self, day):
        deployments = {did: {**dep, "frozen": self.frozen(did, day)}
                       for did, dep in self.deployments.items()}
        releases = {p: [text for key, text in versions.items() if (p, key) not in self.yanked]
                    for p, versions in self.releases.items()}
        exposures = []
        for did, opened in self.open.items():
            for aid, start in opened.items():
                adv = self.advisories[aid]
                pkg = package_id(adv)
                exposures.append({
                    "deployment_id": did, "advisory_id": aid, "ecosystem": pkg[0], "package": pkg[1],
                    "version": deployments[did]["packages"][pkg], "opened_day": start,
                    "fix_by": domain.fix_by(start, adv["severity"]),
                    "accepted_until": self.accepted_until(did, aid, day)
                })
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
