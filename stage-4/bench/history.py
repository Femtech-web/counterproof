"""Differential replay over local HTTP. Run with python -B bench/history.py [seed ...].

The fixture uses plain versions 1.0.0 to 4.0.0, with p1 requiring p0 on
odd majors. Every read rebuilds all pairs from the accepted request prefix.
"""
from collections import Counter
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from random import Random
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from urllib.parse import urlencode
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Server


class Client:
    def __init__(self, address, deployments, teams):
        self.conn = HTTPConnection(*address, timeout=15)
        self.auth = {role: token_hex() for role in ("feed", "scanner", "ops")}
        self.log = []
        self.ids = [f"d{i:03}" for i in range(deployments)]
        initial = {role + "_token": value for role, value in self.auth.items()}
        initial["teams"] = [dict(team_id=f"t{i}", token=token_hex()) for i in range(teams)]
        initial["deployments"] = [dict(deployment_id=did, team_id=f"t{i % teams}",
                                       windows=[0], criticality=3) for i, did in enumerate(self.ids)]
        self.conn.request("POST", "/_test/reset", json.dumps(initial))
        response = self.conn.getresponse()
        assert response.status == 204, response.read()
        response.read()

    def request(self, path, body=None, role="ops"):
        headers = {"Authorization": "Bearer " + self.auth[role]}
        if body is not None:
            headers["Idempotency-Key"] = str(len(self.log))
        start = perf_counter()
        self.conn.request("POST" if body else "GET", path, json.dumps(body) if body else None, headers)
        response = self.conn.getresponse()
        raw = response.read()
        self.ms = (perf_counter() - start) * 1000
        assert response.status in (200, 201), (path, body, response.status, raw[:300])
        if body:
            self.log.append((path, body))
        return json.loads(raw)


@contextmanager
def service(deployments=3, teams=1):
    with TemporaryDirectory() as folder, Server(("127.0.0.1", 0), str(Path(folder)/"db")) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        worker.start()
        try:
            client = Client(server.server_address, deployments, teams)
            yield client
            client.conn.close()
        finally:
            server.shutdown()
            worker.join()


def replay(client, day, known):
    # The first higher day terminates knowledge, even if subsequent scans
    # have effective dates earlier than the cutoff.
    events, flags = [], {}
    for path, body in client.log:
        if body["day"] > known:
            break
        action = path.split("/")[-1]
        if action == "exploited":
            flags[path.split("/")[2]] = body.get("since", body["day"])
        elif body["day"] <= day and action != "releases":
            events.append((path, body))
    installed = {did: {} for did in client.ids}
    criticality = dict.fromkeys(client.ids, 3)
    active, opened, until = {}, {}, {}
    for path, body in sorted(events, key=lambda e: e[1]["day"]):
        *_, target, action = path.split("/")
        if action == "advisories":
            active[body["advisory_id"]] = body.copy()
        elif action == "withdrawal":
            del active[target]
        elif action == "amendments":
            active[target].update(body)
        elif action == "changes":
            criticality[target] = body["criticality"]
        elif action == "scans":
            installed[target] = {p["package"]: p["version"] for p in body["packages"]}
        elif action == "acceptances":
            pair = body["deployment_id"], body["advisory_id"]
            if body["until"] >= day:
                until[pair] = max(until.get(pair, 0), body["until"])
        else:
            raise ValueError(action)
        now = {}
        for did, packages in installed.items():
            for aid, adv in active.items():
                v = packages.get(adv["package"])
                if v and any((not r["introduced"] or r["introduced"] <= v) and
                             (not r["fixed"] or v < r["fixed"]) for r in adv["ranges"]):
                    now[did, aid] = opened.get((did, aid), body["day"])
        opened = now
    rows, risk = [], 0
    for (did, aid), start in sorted(opened.items()):
        adv = active[aid]
        name, sev = adv["package"], adv["severity"]
        packages = installed[did]
        via = ["p1"] if name == "p0" and packages.get("p1") in ("1.0.0", "3.0.0") else [name]
        due = start + (7 if sev >= 90 else 30 if sev >= 70 else 90 if sev >= 40 else 180)
        accepted = until.get((did, aid))
        exploited = aid in flags and flags[aid] <= day
        overdue = accepted is None and due < day
        if accepted is None:
            risk += criticality[did] * sev * (10 if exploited else 1) * (5 if overdue else 1)
        rows.append(dict(deployment_id=did, advisory_id=aid, ecosystem="plain", package=name,
                         via=via, version=packages[name], opened_day=start, fix_by=due,
                         accepted_until=accepted, overdue=overdue, exploited=exploited))
    return rows, dict(day=day, risk=risk, open_exposures=len(rows),
                      overdue=sum(r["overdue"] for r in rows),
                      exploited_open=sum(r["exploited"] for r in rows))


def check(client, today, as_of=None, known=None):
    params = {k: v for k, v in [("as_of", as_of), ("known", known)] if v is not None}
    rows, summary = replay(client, today if as_of is None else as_of,
                          today if known is None else known)
    for endpoint, expected in [("exposures", dict(exposures=rows, has_more=False)), ("summary", summary)]:
        path = "/" + endpoint + "?" + urlencode(params)
        actual = client.request(path)
        assert expected == actual, (len(client.log), path, expected, actual)


def experiment(client, seed, days=36):
    rng = Random(seed)
    names = ["p0", "p1", "p2"]
    versions = [f"{n}.0.0" for n in range(1, 5)]
    severities = [0, 39, 40, 69, 70, 89, 90, 100]
    for name in names:
        for v in versions:
            edges = []
            if name == "p1" and v in versions[::2]:
                edges.append(dict(package="p0", range=dict(introduced=None, fixed=None)))
            client.request("/releases", dict(package=name, version=v, day=0, requires=edges), "feed")
    live, flagged = {}, set()
    reads = 0
    for day in range(days):
        did = rng.choice(client.ids)
        client.request(f"/deployments/{did}/changes", dict(day=day, criticality=rng.randint(1, 5)))
        if day < 6 or day % 5 == 0:
            aid = f"a{day}"
            live[aid] = day
            client.request("/advisories", dict(day=day, advisory_id=aid, package=rng.choice(names),
                           severity=rng.choice(severities), likelihood=100,
                           ranges=[dict(introduced=None, fixed="4.0.0")]), "feed")
        for i in range(3):
            did = rng.choice(client.ids)
            packages = [dict(package=p, version=rng.choice(versions)) for p in names if rng.random() < .8]
            lag = rng.randint(0, min(day, 14)) if i else 0
            client.request(f"/deployments/{did}/scans", dict(day=day-lag, packages=packages), "scanner")
            if i == 1:
                aid = rng.choice(list(live))
                low, high = sorted(rng.sample(versions, 2))
                client.request(f"/advisories/{aid}/amendments",
                               dict(day=day, severity=rng.choice(severities),
                                    ranges=[dict(introduced=low, fixed=high)]), "feed")
        if day % 4 == 3:
            candidates = sorted(live.keys() - flagged)
            if candidates:
                aid = rng.choice(candidates)
                client.request(f"/advisories/{aid}/exploited",
                               dict(day=day, since=rng.randint(live[aid], day)), "feed")
                flagged.add(aid)
        if day % 7 == 6:
            aid = rng.choice(list(live))
            client.request(f"/advisories/{aid}/withdrawal", dict(day=day), "feed")
            del live[aid]
        rows, _ = replay(client, day, day)
        if rows:
            row = rng.choice(rows)
            for duration in (rng.randint(0, 12), 0):
                client.request("/acceptances", dict(day=day, deployment_id=row["deployment_id"],
                               advisory_id=row["advisory_id"], until=day+duration))
        check(client, day)
        reads += 2
    for day in range(days):
        check(client, days-1, day)
        reads += 2
        for known in range(day, days):
            check(client, days-1, day, known)
            reads += 2
    print(f"seed={seed} reads={reads} passed", dict(Counter(p.split("/")[-1] for p, _ in client.log)),
          flush=True)


if __name__ == "__main__":
    for value in list(map(int, sys.argv[1:])) or [17, 29]:
        with service() as local:
            experiment(local, value)
