"""Verifier-authored independent checks for Exposure stage 3 (requires, via, rule 3/4 with
requirements, reading the past, stage-2 import). Runs from outside against a base URL:

    python check_s3.py --base http://127.0.0.1:PORT [--s2-base http://127.0.0.1:PORT2]
                       [--container NAME] [--only a,b]

`--s2-base` is a running stage-2 service (stage-2 export -> stage-3 import check).
`--container` enables the kill -9 restart check. Reuses ../stage-1/check_s1.py helpers.
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stage-1"))
import check_s1 as c1  # noqa: E402
from check_s1 import FEED, SCAN, OPS, Fail, check, soft, err, call, fleet, R  # noqa: E402

S2_BASE = None
CONTAINER = None
CHECKS = []


def chk(fn):
    CHECKS.append(fn)
    return fn


ALL = [list(range(7))]


def reset(n=3, teams=2, windows=None, crit=None):
    c1.reset(fleet(n=n, teams=teams, windows=windows or ALL, crit=crit))


def req(p, i=None, f=None):
    return {"package": p, "range": {"introduced": i, "fixed": f}}


def rel(pkg, ver, *requires, eco="wren", day=0, key="auto", raw_requires="omit"):
    body = {"ecosystem": eco, "package": pkg, "version": ver, "day": day}
    if raw_requires != "omit":
        body["requires"] = raw_requires
    elif requires:
        body["requires"] = list(requires)
    return call("POST", "/releases", FEED, body, key)


def adv(aid, pkg, ranges, eco="wren", sev=50, day=0, key="auto"):
    return call("POST", "/advisories", FEED, {"advisory_id": aid, "ecosystem": eco, "package": pkg,
                                             "ranges": ranges, "severity": sev, "likelihood": 10,
                                             "day": day}, key)


def scan(dep, day, eco="wren", key="auto", **pk):
    return call("POST", f"/deployments/{dep}/scans", SCAN, {"day": day, "packages": [
        {"ecosystem": eco, "package": p, "version": v} for p, v in sorted(pk.items())]}, key)


def scanl(dep, day, triples, key="auto"):
    return call("POST", f"/deployments/{dep}/scans", SCAN, {"day": day, "packages": [
        {"ecosystem": e, "package": p, "version": v} for e, p, v in triples]}, key)


def plan(day, slots):
    return err(call("POST", "/plans", OPS, {"day": day, "slots": slots}), 201)["plan"]


def exposures(token=OPS, **p):
    return c1.exposures(token, **p)


def summary(**p):
    return err(call("GET", "/summary", OPS, params=p or None), 200)


def dep(d, token=OPS, **p):
    return err(call("GET", f"/deployments/{d}", token, params=p or None), 200)["deployment"]


def ups_of(p):
    return sorted((u["deployment_id"], u["package"], u["version"]) for u in p["upgrades"])


def via_map(**p):
    return {(e["deployment_id"], e["package"]): e["via"] for e in exposures(**p)}


def tick(day):
    """Raise the highest accepted day with a harmless release."""
    err(rel(f"tick-{day}", "1.0.0", day=day), 201)


# --------------------------------------------------------------------------------------

@chk
def requires_record():
    reset()
    r = err(rel("libz", "1.0.0"), 201)["release"]
    check(r.get("requires") == [], f"no requires -> {r}")
    check({k: r[k] for k in ("ecosystem", "package", "version", "day")} ==
          {"ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 0}, f"{r}")
    r = err(rel("api", "1.0.0", req("libz", "1.0.0", "2.0.0")), 201)["release"]
    check(r["requires"] == [req("libz", "1.0.0", "2.0.0")], f"{r}")
    r = err(rel("app", "1.0.0", req("zz", None, None), req("libz", None, "3.0.0")), 201)["release"]
    check(sorted(r["requires"], key=lambda x: x["package"]) ==
          [req("libz", None, "3.0.0"), req("zz")], f"{r}")
    r = err(rel("cli", "1.0.0", raw_requires=[]), 201)["release"]
    check(r["requires"] == [], f"{r}")
    r = err(rel("libz", "1.0-1", req("ssl", "1.0-1", "1.0-2"), eco="crane"), 201)["release"]
    check(r["requires"] == [req("ssl", "1.0-1", "1.0-2")] and r["ecosystem"] == "crane", f"{r}")
    r = err(rel("libz", "1.0", req("ssl", "1.0", "2.0"), eco="heron"), 201)["release"]
    check(r["requires"] == [req("ssl", "1.0", "2.0")], f"{r}")


@chk
def requires_validation():
    reset()
    ten = [req(f"p{i}") for i in range(10)]
    err(rel("big", "1.0.0", raw_requires=ten + [req("p10")]), 422, "validation_failed")
    err(rel("big", "1.0.0", raw_requires=ten), 201)
    bad = [
        [req("self")],                                   # own package
        [req("libz"), req("libz", "1.0.0")],             # twice
        [req("Libz")], [req("")], [req("-x")],           # bad names
        [req("libz", "1.0-1")],                          # crane text in wren
        [req("libz", "1.0.0", "1.0.0")],                 # introduced not older
        [req("libz", "2.0.0", "1.0.0")],
        [{"package": "libz", "range": R(None, None), "x": 1}],
        [{"package": "libz", "range": {"introduced": None, "fixed": None, "x": 1}}],
        [{"package": "libz"}], [{"range": R(None, None)}],
        [{"package": "libz", "range": None}], [{"package": "libz", "range": "1.0.0"}],
        [{"package": 5, "range": R(None, None)}],
        ["libz"], "libz", {"package": "libz"}, 5,
        [{"package": "libz", "range": {"introduced": 1, "fixed": None}}],
    ]
    for b in bad:
        err(rel("self", "1.0.0", raw_requires=b), 422, "validation_failed")
    s, _ = rel("self", "1.0.0", raw_requires=None)
    soft(s == 422, f"requires null -> {s}")
    s, _ = rel("self", "1.0.0", raw_requires=[{"package": "libz", "range": {"introduced": None}}])
    soft(s == 422, f"range missing fixed -> {s}")
    # heron: 1.0 and 1.0.0 are the same version -> not older
    err(rel("self", "1.0", eco="heron", raw_requires=[req("libz", "1.0", "1.0.0")]), 422)
    # a different ecosystem's same-named package is not the own package
    err(rel("self", "1.0", eco="heron", raw_requires=[req("libz", "1.0", "1.1")]), 201)
    # nothing created by the refusals; unreleased target fine
    err(rel("self", "1.0.0", req("nothing-yet", "1.0.0")), 201)
    err(rel("self", "1.0.0"), 409, "already_released")


@chk
def requires_retry():
    reset()
    body = {"ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 0,
            "requires": [req("libz", "1.0.0", "2.0.0")]}
    first = call("POST", "/releases", FEED, body, key="RQ1")
    err(first, 201)
    check(call("POST", "/releases", FEED, body, key="RQ1") == first, "replay differs")
    other = {**body, "requires": [req("libz", "1.0.0", "3.0.0")]}
    err(call("POST", "/releases", FEED, other, key="RQ1"), 409, "idempotency_key_reuse")
    err(call("POST", "/releases", FEED, other), 409, "already_released")
    err(call("POST", "/releases", FEED, {**other, "version": "1.0.0+b7"}), 409, "already_released")


@chk
def via_graph():
    reset()
    for p in ("leaf", "solo"):
        err(rel(p, "1.0.0"), 201)
    err(rel("mid", "1.0.0", req("leaf")), 201)
    err(rel("top", "1.0.0", req("mid", "1.0.0", "2.0.0")), 201)
    err(rel("top", "2.0.0"), 201)
    err(rel("side", "1.0.0", req("leaf", "5.0.0")), 201)  # never holds: still an edge
    err(rel("ghost-user", "1.0.0", req("ghost")), 201)
    err(rel("cyc-a", "1.0.0", req("cyc-b")), 201)
    err(rel("cyc-b", "1.0.0", req("cyc-a")), 201)
    err(rel("entry", "1.0.0", req("cyc-a")), 201)
    for i, p in enumerate(("leaf", "mid", "top", "side", "solo", "cyc-a", "cyc-b", "ghost-user",
                           "entry")):
        err(adv(f"A{i}-{p}", p, [R(None, None)]), 201)
    run = dict(leaf="1.0.0", mid="1.0.0", top="1.0.0", side="1.0.0", solo="1.0.0",
               **{"cyc-a": "1.0.0", "cyc-b": "1.0.0", "ghost-user": "1.0.0"})
    err(scan("d1", 0, **run), 200)
    err(scan("d2", 0, leaf="1.0.0", entry="1.0.0", **{"cyc-a": "1.0.0", "cyc-b": "1.0.0"}), 200)
    err(scan("d3", 0, leaf="1.0.0", mid="1.0.0", top="2.0.0"), 200)
    want = {
        ("d1", "leaf"): ["side", "top"], ("d1", "mid"): ["top"], ("d1", "top"): ["top"],
        ("d1", "side"): ["side"], ("d1", "solo"): ["solo"], ("d1", "cyc-a"): [],
        ("d1", "cyc-b"): [], ("d1", "ghost-user"): ["ghost-user"],
        ("d2", "leaf"): ["leaf"], ("d2", "entry"): ["entry"], ("d2", "cyc-a"): ["entry"],
        ("d2", "cyc-b"): ["entry"],
        ("d3", "leaf"): ["mid"], ("d3", "mid"): ["mid"], ("d3", "top"): ["top"],
    }
    got = via_map()
    check(got == want, f"via differs: {[(k, got.get(k), v) for k, v in want.items() if got.get(k) != v]}"
          f" extra {set(got) - set(want)}")
    err(scan("d1", 1, **{k: v for k, v in run.items() if k != "top"}), 200)
    got = via_map()
    check(got[("d1", "leaf")] == ["mid", "side"] and got[("d1", "mid")] == ["mid"],
          f"via after rescan {got}")
    # via is present on team reads too
    t = exposures("tok-t1", deployment_id="d1")
    check(all("via" in e for e in t) and t, f"team rows {t[:1]}")


@chk
def via_same_version():
    reset()
    err(rel("lib", "1.0", eco="heron"), 201)
    err(rel("app", "1.0", req("lib", "1.0", "2.0"), eco="heron"), 201)
    err(adv("H1", "lib", [R(None, "2.0")], eco="heron"), 201)
    err(scan("d1", 0, eco="heron", app="1.0.0", lib="1.0"), 200)
    check(via_map() == {("d1", "lib"): ["app"]}, f"{via_map()}")


@chk
def via_ecosystem():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.0", eco="heron"), 201)
    err(rel("app", "1.0.0", req("libz")), 201)
    err(adv("H1", "libz", [R(None, None)], eco="heron"), 201)
    err(adv("W1", "libz", [R(None, None)]), 201)
    err(scanl("d1", 0, [("heron", "libz", "1.0"), ("wren", "app", "1.0.0")]), 200)
    ex = exposures()
    check([(e["advisory_id"], e["via"]) for e in ex] == [("H1", ["libz"])], f"{ex}")
    err(scanl("d1", 0, [("heron", "libz", "1.0"), ("wren", "app", "1.0.0"),
                        ("wren", "libz", "1.0.0")]), 200)
    ex = exposures()
    check([(e["advisory_id"], e["via"]) for e in ex] == [("H1", ["libz"]), ("W1", ["app"])],
          f"{ex}")


@chk
def rule3_on():
    """The kit sample's case plus a set that needs both packages."""
    reset()
    for v in ("1.0.0", "1.1.0", "2.0.0"):
        err(rel("libz", v), 201)
    err(rel("api", "1.0.0", req("libz", "1.0.0", "2.0.0")), 201)
    err(adv("A1", "libz", [R(None, "1.1.0")]), 201)
    err(scan("d1", 0, api="1.0.0", libz="1.0.0"), 200)
    check(ups_of(plan(0, 1)) == [("d1", "libz", "1.1.0")], "libz must go to 1.1.0")
    # pinned: app 1.0.0 needs libz < 1.1.0, app 2.0.0 needs libz >= 1.1.0
    reset()
    for v in ("1.0.0", "1.1.0"):
        err(rel("libz", v), 201)
    err(rel("app", "1.0.0", req("libz", None, "1.1.0")), 201)
    err(rel("app", "2.0.0", req("libz", "1.1.0")), 201)
    err(adv("A1", "libz", [R(None, "1.1.0")]), 201)
    err(scan("d1", 0, app="1.0.0", libz="1.0.0"), 200)
    check(ups_of(plan(0, 1)) == [], "one slot: no valid upgrade exists")
    check(ups_of(plan(1, 2)) == [("d1", "app", "2.0.0"), ("d1", "libz", "1.1.0")],
          "two slots: the pair must be planned (rule 4)")


@chk
def rule3_of():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.5.0"), 201)
    err(rel("app", "1.0.0"), 201)
    err(rel("app", "1.1.0", req("libz", "1.5.0")), 201)
    err(adv("A1", "app", [R(None, "1.1.0")]), 201)
    err(scan("d1", 0, app="1.0.0", libz="1.0.0"), 200)
    p = ups_of(plan(0, 1))
    check(all(u[1] != "app" for u in p), f"app moved without libz {p}")
    check(ups_of(plan(1, 2)) == [("d1", "app", "1.1.0"), ("d1", "libz", "1.5.0")], "pair")
    # a requirement on a package the deployment does not run never holds
    reset()
    err(rel("app", "1.0.0"), 201)
    err(rel("app", "1.1.0", req("ghost")), 201)
    err(rel("app", "1.2.0"), 201)
    err(adv("A1", "app", [R(None, "1.1.0")]), 201)
    err(scan("d1", 0, app="1.0.0"), 200)
    check(ups_of(plan(0, 1)) == [("d1", "app", "1.2.0")], "must skip 1.1.0 (needs ghost)")
    # a requirement already broken between two non-upgraded packages does not block
    reset()
    err(rel("x", "1.0.0", req("y", "5.0.0")), 201)
    err(rel("y", "1.0.0"), 201)
    err(rel("z", "1.0.0"), 201)
    err(rel("z", "1.1.0"), 201)
    err(adv("A1", "z", [R(None, "1.1.0")]), 201)
    err(scan("d1", 0, x="1.0.0", y="1.0.0", z="1.0.0"), 200)
    check(ups_of(plan(0, 1)) == [("d1", "z", "1.1.0")], "unrelated broken requirement blocked")


@chk
def rule4_bundle():
    """The spec's example: api, worker, libz; and stage-2 slot sharing across deployments."""
    reset()
    for v in ("1.0.0", "1.1.0", "2.0.0"):
        err(rel("libz", v), 201)
    err(rel("api", "1.0.0", req("libz", None, "1.1.0")), 201)
    err(rel("worker", "1.0.0", req("libz", None, "1.1.0")), 201)
    err(rel("api", "2.0.0", req("libz", "1.1.0")), 201)
    err(rel("worker", "2.0.0", req("libz", "1.1.0", "2.0.0")), 201)
    err(adv("A1", "libz", [R(None, "1.1.0")], sev=90), 201)
    for d in ("d1", "d2"):
        err(scan(d, 0, api="1.0.0", worker="1.0.0", libz="1.0.0"), 200)
    check(ups_of(plan(0, 2)) == [], "two slots: no rule-3 set exists")
    want = sorted((d, p, v) for d in ("d1", "d2")
                  for p, v in (("api", "2.0.0"), ("worker", "2.0.0"), ("libz", "1.1.0")))
    got = ups_of(plan(1, 4))
    check(got == want, f"four slots: both sets, sharing 3 slots (rule 4): {got}")
    for d in ("d1", "d2"):
        err(scan(d, 1, api="2.0.0", worker="2.0.0", libz="1.1.0"), 200)
    check(exposures() == [], "closed after carrying out")


@chk
def as_of_validation():
    reset()
    err(rel("libz", "1.0.0"), 201)
    tick(5)
    err(rel("late", "1.0.0", day=9), 201)
    err(rel("late", "1.0.0", day=12), 409, "already_released")  # 409: highest day stays 9
    for path in ("/exposures", "/summary", "/deployments/d1"):
        for bad in ("-1", "10", "12", "x", "1.5", "", "1e0", "true", "null"):
            err(call("GET", path, OPS, params={"as_of": bad}), 422, "validation_failed")
        for good in ("0", "5", "9"):
            err(call("GET", path, OPS, params={"as_of": good}), 200)
    err(call("GET", "/exposures", OPS, params={"as_of": "3", "limit": "0"}), 422)
    err(call("GET", "/exposures", OPS, params={"as_of": "3", "after": "nope"}), 422)
    err(call("GET", "/deployments/zz", OPS, params={"as_of": "3"}), 404, "not_found")
    s, _ = call("GET", "/deployments/zz", OPS, params={"as_of": "x"})
    soft(s == 404, f"unknown deployment with bad as_of -> {s} (path id checked first)")
    err(call("GET", "/summary", "tok-t1", params={"as_of": "1"}), 403, "forbidden")
    err(call("GET", "/exposures", None, params={"as_of": "1"}), 401, "unauthenticated")
    check(summary(as_of=9)["day"] == 9 and summary(as_of=0)["day"] == 0, "summary day")
    s2 = summary(as_of=9)
    check({k: s2[k] for k in s2 if k != "day"} == {k: v for k, v in summary().items()
                                                    if k != "day"}, "as_of=highest != now")


@chk
def as_of_exposures():
    reset()
    for v in ("1.0.0", "1.1.0", "1.2.0", "2.0.0"):
        err(rel("libz", v), 201)
    err(rel("app", "1.0.0", req("libz")), 201)
    err(adv("A1", "libz", [R(None, "1.2.0")], sev=80), 201)
    err(scan("d1", 0, libz="1.0.0"), 200)
    err(scan("d1", 1, libz="1.1.0", app="1.0.0"), 200)
    err(scan("d1", 2, libz="1.2.0"), 200)
    err(scan("d1", 3, libz="1.0.0"), 200)
    err(adv("A2", "libz", [R(None, "2.0.0")], sev=40, day=4), 201)
    err(scan("d2", 4, libz="1.0.0"), 200)
    err(scan("d2", 4, libz="2.0.0"), 200)  # last scan of the day wins
    tick(6)

    def rows(day):
        return [(e["deployment_id"], e["advisory_id"], e["version"], e["opened_day"],
                 e["fix_by"], e["via"]) for e in exposures(as_of=day)]
    check(rows(0) == [("d1", "A1", "1.0.0", 0, 30, ["libz"])], f"0: {rows(0)}")
    check(rows(1) == [("d1", "A1", "1.1.0", 0, 30, ["app"])], f"1: {rows(1)}")
    check(rows(2) == [], f"2: {rows(2)}")
    check(rows(3) == [("d1", "A1", "1.0.0", 3, 33, ["libz"])], f"3: {rows(3)}")
    want4 = [("d1", "A1", "1.0.0", 3, 33, ["libz"]), ("d1", "A2", "1.0.0", 4, 94, ["libz"])]
    check(rows(4) == want4 and rows(6) == want4, f"4: {rows(4)} 6: {rows(6)}")
    now = exposures()
    check(exposures(as_of=6) == now, "as_of highest differs from now")
    full = exposures(as_of=1)[0]
    check(set(full) >= {"deployment_id", "advisory_id", "ecosystem", "package", "version",
                        "opened_day", "fix_by", "exploited", "overdue", "via"}, f"{full}")


@chk
def as_of_flags_summary():
    reset(n=1, crit=[3])
    err(rel("libz", "1.0.0"), 201)
    err(adv("B1", "libz", [R(None, None)], sev=95), 201)   # fix_by 0 + 7
    err(scan("d1", 0, libz="1.0.0"), 200)
    err(call("POST", "/advisories/B1/exploited", FEED, {"day": 3}), 200)
    err(call("POST", "/deployments/d1/changes", OPS, {"day": 5, "criticality": 5}), 200)
    tick(10)

    def flags(day):
        e = exposures(as_of=day)[0]
        return e["exploited"], e["overdue"]
    check(flags(2) == (False, False) and flags(3) == (True, False), "exploited by as_of")
    check(flags(7) == (True, False) and flags(8) == (True, True), "overdue by as_of")
    exp = {2: (3 * 95, 0, 0), 3: (3 * 95 * 10, 0, 1), 4: (3 * 95 * 10, 0, 1),
           5: (5 * 95 * 10, 0, 1), 7: (5 * 950, 0, 1), 8: (5 * 950 * 5, 1, 1),
           10: (5 * 950 * 5, 1, 1)}
    for day, (risk, overdue, exploited) in exp.items():
        s = summary(as_of=day)
        check(s == {"day": day, "open_exposures": 1, "overdue": overdue,
                    "exploited_open": exploited, "risk": risk}, f"as_of {day}: {s}")


@chk
def as_of_params():
    reset(n=4, teams=2)
    for v in ("1.0.0", "2.0.0"):
        err(rel("libz", v), 201)
        err(rel("libz", v.replace(".0.0", ".0"), eco="heron"), 201)
    for a in ("A1", "A2", "A3"):
        err(adv(a, "libz", [R(None, "2.0.0")]), 201)
    err(adv("H1", "libz", [R(None, "2.0")], eco="heron"), 201)
    for d in ("d1", "d2", "d3", "d4"):
        err(scanl(d, 0, [("heron", "libz", "1.0"), ("wren", "libz", "1.0.0")]), 200)
    for d in ("d1", "d2", "d3", "d4"):
        err(scanl(d, 1, []), 200)
    check(exposures() == [], "all closed now")
    past = exposures(as_of=0)
    check(len(past) == 16, f"{len(past)}")
    pages, after = [], None
    while True:
        p = {"as_of": 0, "limit": 3}
        if after:
            p["after"] = after
        d = err(call("GET", "/exposures", OPS, params=p), 200)
        pages += d["exposures"]
        if not d["has_more"]:
            break
        after = f"{d['exposures'][-1]['deployment_id']}/{d['exposures'][-1]['advisory_id']}"
    check(pages == past, "paging with as_of")
    check(exposures(as_of=0, deployment_id="d2") == [e for e in past if e["deployment_id"] == "d2"],
          "deployment_id filter")
    check(exposures(as_of=0, ecosystem="heron") == [e for e in past if e["ecosystem"] == "heron"],
          "ecosystem filter")
    t1 = exposures("tok-t1", as_of=0)
    check(t1 == [e for e in past if e["deployment_id"] in ("d1", "d3")], f"team scope {len(t1)}")
    err(call("GET", "/exposures", "tok-t1", params={"as_of": 0, "deployment_id": "d2"}), 404)
    err(call("GET", "/exposures", OPS, params={"as_of": 0, "deployment_id": "zz"}), 404)


@chk
def as_of_deployment():
    reset(windows=[[0]], crit=[3])
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.0", eco="heron"), 201)
    err(rel("ssl", "1.0.0"), 201)
    err(scan("d1", 1, libz="1.0.0"), 200)
    err(call("POST", "/deployments/d1/changes", OPS,
             {"day": 2, "criticality": 5, "windows": [1, 4]}), 200)
    err(scanl("d1", 3, [("wren", "ssl", "1.0.0"), ("heron", "libz", "1.0")]), 200)
    tick(4)
    now = dep("d1")
    d0 = dep("d1", as_of=0)
    check(d0["last_scan_day"] is None and d0["packages"] == [] and d0["criticality"] == 3
          and d0["windows"] == [0] and d0["team_id"] == "t1", f"as_of 0 {d0}")
    d1 = dep("d1", as_of=1)
    check(d1["last_scan_day"] == 1 and d1["criticality"] == 3 and d1["windows"] == [0]
          and [(p["package"], p["version"]) for p in d1["packages"]] == [("libz", "1.0.0")],
          f"as_of 1 {d1}")
    d2 = dep("d1", as_of=2)
    check(d2["criticality"] == 5 and d2["windows"] == [1, 4] and d2["last_scan_day"] == 1, f"{d2}")
    check(dep("d1", as_of=4) == now and dep("d1", as_of=3) == now, "as_of 3/4 == now")
    check(dep("d1", "tok-t1", as_of=1) == d1, "team own as_of")
    err(call("GET", "/deployments/d2", "tok-t1", params={"as_of": 1}), 404, "not_found")


def history_snapshot(last):
    out = {}
    for day in range(last + 1):
        out[day] = (exposures(as_of=day), summary(as_of=day),
                    [dep(d, as_of=day) for d in ("d1", "d2", "d3")])
    return out


def build_history():
    reset()
    for v in ("1.0.0", "1.1.0", "2.0.0"):
        err(rel("libz", v), 201)
    err(rel("api", "1.0.0", req("libz", None, "1.1.0")), 201)
    err(rel("api", "2.0.0", req("libz", "1.1.0")), 201)
    err(adv("A1", "libz", [R(None, "1.1.0")], sev=90), 201)
    err(scan("d1", 0, api="1.0.0", libz="1.0.0"), 200)
    err(scan("d2", 1, libz="1.0.0"), 200)
    first = call("POST", "/releases", FEED, {"ecosystem": "wren", "package": "cli",
                                             "version": "1.0.0", "day": 2,
                                             "requires": [req("libz")]}, key="HK1")
    err(first, 201)
    p = call("POST", "/plans", OPS, {"day": 3, "slots": 3}, key="HK2")
    err(p, 201)
    err(scan("d1", 3, api="2.0.0", libz="1.1.0"), 200)
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 4}), 200)
    err(call("POST", "/deployments/d2/changes", OPS, {"day": 4, "criticality": 4}), 200)
    err(scan("d3", 4, cli="1.0.0", libz="1.0.0"), 200)
    return {"HK1": first, "HK2": p}


def replays_hold(keys):
    check(call("POST", "/releases", FEED, {"ecosystem": "wren", "package": "cli",
                                           "version": "1.0.0", "day": 2,
                                           "requires": [req("libz")]}, key="HK1") == keys["HK1"],
          "release replay")
    check(call("POST", "/plans", OPS, {"day": 3, "slots": 3}, key="HK2") == keys["HK2"],
          "plan replay")


@chk
def transfer_s3():
    keys = build_history()
    snap = history_snapshot(4)
    s, doc = call("GET", "/_test/export")
    check(s == 200, f"export {s}")
    reset()
    s, d = call("POST", "/_test/import", body=doc, key=None)
    check(s == 204, f"import {s} {str(d)[:200]}")
    check(history_snapshot(4) == snap, "history differs after export/import")
    replays_hold(keys)
    err(call("GET", "/exposures", OPS, params={"as_of": 5}), 422)


@chk
def restart_s3():
    if not CONTAINER:
        print("    restart_s3: SKIPPED (no --container)")
        return
    import subprocess
    import time
    import httpx
    keys = build_history()
    snap = history_snapshot(4)
    subprocess.run(["docker", "kill", "-s", "KILL", CONTAINER], check=True, capture_output=True)
    subprocess.run(["docker", "start", CONTAINER], check=True, capture_output=True)
    c1._local = None
    deadline = time.monotonic() + 60
    while True:
        try:
            if httpx.get(f"{c1.BASE}/health", timeout=2).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        check(time.monotonic() < deadline, "no health 60s after restart")
        time.sleep(0.25)
    check(history_snapshot(4) == snap, "history lost on kill -9")
    replays_hold(keys)


@chk
def upgrade_import_s2():
    if not S2_BASE:
        print("    upgrade_import_s2: SKIPPED (no --s2-base)")
        return
    s3 = c1.BASE
    c1.BASE, c1._local = S2_BASE, None
    try:
        reset()
        err(call("POST", "/releases", FEED, {"ecosystem": "heron", "package": "libz",
                                             "version": "1.0", "day": 0}), 201)
        err(call("POST", "/releases", FEED, {"ecosystem": "heron", "package": "libz",
                                             "version": "1.2", "day": 0}), 201)
        first = call("POST", "/releases", FEED, {"ecosystem": "wren", "package": "app",
                                                 "version": "1.0.0", "day": 1}, key="IM1")
        err(first, 201)
        err(adv("A1", "libz", [R(None, "1.2")], eco="heron", sev=95, day=1), 201)
        err(scanl("d1", 2, [("heron", "libz", "1.0"), ("wren", "app", "1.0.0")]), 200)
        refused = call("POST", "/releases", FEED, {"ecosystem": "heron", "package": "libz",
                                                   "version": "1.0.0", "day": 3}, key="IM2")
        err(refused, 409, "already_released")
        p = call("POST", "/plans", OPS, {"day": 3, "slots": 1}, key="IM3")
        err(p, 201)
        sum2, ex2, dep2 = summary(), exposures(), dep("d1")
        s, doc = call("GET", "/_test/export")
        check(s == 200, f"s2 export {s}")
    finally:
        c1.BASE, c1._local = s3, None
    reset()
    s, d = call("POST", "/_test/import", body=doc, key=None)
    check(s == 204, f"stage-3 import of stage-2 export -> {s} {str(d)[:200]}")
    check(call("POST", "/releases", FEED, {"ecosystem": "wren", "package": "app",
                                           "version": "1.0.0", "day": 1}, key="IM1") == first,
          "stage-2 response not repeated exactly (must not gain requires)")
    check(call("POST", "/releases", FEED, {"ecosystem": "heron", "package": "libz",
                                           "version": "1.0.0", "day": 3}, key="IM2") == refused,
          "refusal replay")
    check(call("POST", "/plans", OPS, {"day": 3, "slots": 1}, key="IM3") == p, "plan replay")
    check(summary() == sum2, f"summary {summary()} vs {sum2}")
    ex = exposures()
    check([{k: v for k, v in e.items() if k != "via"} for e in ex] == ex2, f"exposures {ex} {ex2}")
    check([e.get("via") for e in ex] == [["libz"]], f"via after import {ex}")
    d3 = dep("d1")
    check(d3 == dep2, f"deployment {d3} vs {dep2}")
    for bad in (0, 1, 2):
        err(call("GET", "/exposures", OPS, params={"as_of": bad}), 422, "validation_failed")
        err(call("GET", "/summary", OPS, params={"as_of": bad}), 422, "validation_failed")
        err(call("GET", "/deployments/d1", OPS, params={"as_of": bad}), 422, "validation_failed")
    check(exposures(as_of=3) == ex, "as_of 3 after import")
    err(call("GET", "/exposures", OPS, params={"as_of": 4}), 422)
    err(rel("libz", "1.2", eco="heron", day=4), 409, "already_released")
    err(rel("app", "2.0.0", req("libz", "1.0.0"), day=4), 201)
    err(rel("libz", "1.0.0", day=4), 201)
    err(scanl("d1", 4, [("heron", "libz", "1.2"), ("wren", "app", "2.0.0"),
                        ("wren", "libz", "1.0.0")]), 200)
    check(exposures() == [] and exposures(as_of=3) == ex, "continue after import")
    check(exposures(as_of=4) == [], "as_of 4")


def main():
    global S2_BASE, CONTAINER
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--s2-base")
    ap.add_argument("--only")
    ap.add_argument("--container")
    a = ap.parse_args()
    CONTAINER = a.container
    c1.BASE = a.base.rstrip("/")
    S2_BASE = a.s2_base.rstrip("/") if a.s2_base else None
    only = set(a.only.split(",")) if a.only else None
    passed = failed = 0
    for fn in CHECKS:
        if only and fn.__name__ not in only:
            continue
        try:
            fn()
            passed += 1
            print(f"PASS {fn.__name__}")
        except Fail as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}")
            traceback.print_exc(limit=3)
    print(f"RESULT passed={passed} failed={failed} soft={len(c1.SOFT)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
