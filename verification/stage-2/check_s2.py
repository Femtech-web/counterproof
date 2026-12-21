"""Verifier-authored independent checks for Exposure stage 2 (ecosystems, slots, yanks, freezes,
stage-1 import, dashboard). Runs from outside against a base URL:

    python check_s2.py --base http://127.0.0.1:PORT [--s1-base http://127.0.0.1:PORT1] [--only a,b]

`--s1-base` is a running stage-1 service (for the stage-1 export -> stage-2 import check).
Reuses the HTTP helpers of ../stage-1/check_s1.py.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stage-1"))
import check_s1 as c1  # noqa: E402
from check_s1 import FEED, SCAN, OPS, Fail, check, soft, err, call, fleet, R  # noqa: E402

S1_BASE = None
CONTAINER = None
CHECKS = []


def chk(fn):
    CHECKS.append(fn)
    return fn


def reset(body=None):
    c1.reset(body or fleet(windows=[list(range(7))]))


def rel(eco, pkg, ver, day=0, key="auto"):
    body = {"package": pkg, "version": ver, "day": day}
    if eco is not None:
        body["ecosystem"] = eco
    return call("POST", "/releases", FEED, body, key)


def adv(aid, eco, pkg, ranges, sev=50, day=0, key="auto"):
    body = {"advisory_id": aid, "package": pkg, "ranges": ranges, "severity": sev,
            "likelihood": 10, "day": day}
    if eco is not None:
        body["ecosystem"] = eco
    return call("POST", "/advisories", FEED, body, key)


def scan(dep, day, entries, key="auto"):
    pk = []
    for e in entries:
        eco, p, v = e
        d = {"package": p, "version": v}
        if eco is not None:
            d["ecosystem"] = eco
        pk.append(d)
    return call("POST", f"/deployments/{dep}/scans", SCAN, {"day": day, "packages": pk}, key)


def plan(day, slots):
    return err(call("POST", "/plans", OPS, {"day": day, "slots": slots}), 201)["plan"]


def exposures(**p):
    return c1.exposures(OPS, **p)


@chk
def eco_basic():
    reset()
    s_, _ = call("POST", "/releases", FEED, {"ecosystem": None, "package": "libz",
                                             "version": "1.0.0", "day": 0})
    soft(s_ == 422, f"ecosystem null -> {s_}")
    for e in ("npm", 5, "", "Plain", ["wren"]):
        err(call("POST", "/releases", FEED, {"ecosystem": e, "package": "libz", "version": "1.0.0",
                                              "day": 0}), 422, "validation_failed")
    err(rel("wren", "libz", "1.0.0"), 201)
    err(rel("crane", "libz", "1.0"), 201)
    err(rel(None, "libz", "1.0.0"), 201)
    err(rel("plain", "libz", "1.0.0"), 409, "already_released")  # J1 explicit plain == absent
    err(rel("wren", "libz", "1.0.0"), 409, "already_released")
    err(adv("A1", "wren", "libz", [R(None, "2.0.0")]), 201)
    err(scan("d1", 0, [("crane", "libz", "1.0")]), 200)
    check(exposures() == [], "crane libz exposed to wren advisory")
    err(scan("d1", 0, [("crane", "libz", "1.0"), ("wren", "libz", "1.0.0")]), 200)
    ex = exposures()
    check(len(ex) == 1 and ex[0]["ecosystem"] == "wren" and ex[0]["package"] == "libz", f"{ex}")
    err(scan("d2", 0, [("crane", "libz", "1.0.0")]), 409, "unknown_release")  # 1.0.0 vs 1.0 crane?
    err(call("POST", "/deployments/d2/scans", SCAN, {"day": 0, "packages": [
        {"ecosystem": "bogus", "package": "libz", "version": "1.0"}]}), 422)
    err(adv("A2", "bogus", "libz", [R(None, None)]), 422)
    # same name, same ecosystem, listed twice -> 422; different ecosystems ok
    err(scan("d2", 0, [("wren", "libz", "1.0.0"), ("wren", "libz", "1.0.0")]), 422)
    err(scan("d2", 0, [(None, "libz", "1.0.0"), ("plain", "libz", "1.0.0")]), 422)


@chk
def eco_records():
    reset()
    d = err(rel(None, "zeta", "1.0.0"), 201)
    check(d == {"release": {"ecosystem": "plain", "package": "zeta", "version": "1.0.0", "day": 0}},
          f"plain release record {d}")
    d = err(rel("heron", "beta", "2.0"), 201)
    check(d["release"] == {"ecosystem": "heron", "package": "beta", "version": "2.0", "day": 0},
          f"{d}")
    for e, p, v in (("crane", "alpha", "1.0"), ("crane", "beta", "1.0"), ("heron", "alpha", "1.0"),
                    ("wren", "alpha", "1.0.0")):
        err(rel(e, p, v), 201)
    a = err(adv("A1", "heron", "beta", [R(None, "3.0")]), 201)["advisory"]
    check(a["ecosystem"] == "heron" and a["package"] == "beta", f"advisory {a}")
    dep = err(scan("d1", 0, [(None, "zeta", "1.0.0"), ("heron", "beta", "2.0"),
                             ("crane", "beta", "1.0"), ("wren", "alpha", "1.0.0"),
                             ("crane", "alpha", "1.0"), ("heron", "alpha", "1.0")]),
              200)["deployment"]
    order = [(p["ecosystem"], p["package"]) for p in dep["packages"]]
    check(order == [("crane", "alpha"), ("crane", "beta"), ("heron", "alpha"), ("heron", "beta"),
                    ("plain", "zeta"), ("wren", "alpha")], f"package order {order}")
    e = exposures()[0]
    check(e["ecosystem"] == "heron" and e["version"] == "2.0", f"exposure {e}")
    err(rel("heron", "beta", "3.0"), 201)
    p = plan(0, 5)
    check(p["upgrades"] == [{"deployment_id": "d1", "ecosystem": "heron", "package": "beta",
                             "version": "3.0"}], f"plan {p}")


@chk
def eco_filter():
    reset()
    for e in ("wren", "heron", "crane", None):
        err(rel(e, "libz", "1.0.0" if e in ("wren", None) else "1.0"), 201)
        err(adv(f"A-{e or 'plain'}", e, "libz", [R(None, None)]), 201)
    err(scan("d1", 0, [("wren", "libz", "1.0.0"), ("heron", "libz", "1.0"),
                       ("crane", "libz", "1.0"), (None, "libz", "1.0.0")]), 200)
    check(len(exposures()) == 4, "4 exposures")
    for e in ("wren", "heron", "crane", "plain"):
        got = exposures(ecosystem=e)
        check([x["ecosystem"] for x in got] == [e], f"filter {e}: {got}")
    err(call("GET", "/exposures", OPS, params={"ecosystem": "npm"}), 422, "validation_failed")
    err(call("GET", "/exposures", OPS, params={"ecosystem": ""}), 422)
    got = exposures(ecosystem="heron", deployment_id="d1")
    check(len(got) == 1, f"filter combo {got}")


GRAMMAR = {
    "wren": (["1.4.0", "1.4.0-rc.2", "1.4.0+exp.7", "1.4.0-rc.2+exp.7", "1.0.0-0", "1.0.0-x-y",
              "1.0.0--x", "1.0.0+001", "1.0.0-a.0.b"],
             ["1.0", "01.0.0", "1.0.0-", "1.0.0-01", "1.0.0-a..b", "1.0.0+", "1.0.0-a_b",
              "1.0.0+a+b", "v1.0.0", "1.0.0-rc.2+", "1.0.0 "]),
    "heron": (["2.0", "1.4.2", "1!0.3", "2.0rc1", "2.0.post3", "3.1.dev0", "1", "1.2.3.4.5",
               "1.0a0", "1.0b12"],
              ["1.2.3.4.5.6", "1!", "a1.0", "1.0rc", "1.0.post", "1.0rc1.post1", "1.0-1", "01.0",
               "1.0.dev01", "v1.0", "1.0c1", "1.0post1", "!1.0", "1.0.", ".1"]),
    "crane": (["1.2", "1.2-3", "2:0.9~rc1-1", "1.10+dfsg.1", "007", "1.0~", "1a", "1:1.0"],
              ["a1.0", "1.0-", "1:", ":1.0", "1.0_1", "1.0 1", "1234567890", "01:1.0", "1.0-a_b",
               "~1.0", ""]),
    "plain": (["1.0.0"], ["1.0", "1.0.0-rc1", "1!1.0.0"]),
}


@chk
def grammar():
    reset()
    for eco, (good, bad) in GRAMMAR.items():
        for i, v in enumerate(good):
            s, d = rel(eco, f"g{i}", v)
            check(s == 201, f"{eco} {v!r} valid but got {s} {d}")
        for v in bad:
            s, d = rel(eco, "gbad", v)
            check(s == 422, f"{eco} {v!r} invalid but got {s} {d}")
    s, _ = rel("crane", "z", "1.0-1-2")
    soft(s == 422, f"crane '1.0-1-2' (hyphen not in allowed chars) -> {s}")
    long64 = "1." + "a" * 62
    long65 = "1." + "a" * 63
    err(rel("crane", "long", long64), 201)
    err(rel("crane", "long", long65), 422, "validation_failed")
    # range bounds in the advisory's ecosystem
    err(adv("G1", "heron", "x", [R("1.0rc1", "2!1.0")]), 201)
    err(adv("G2", "heron", "x", [R("1.0.0-rc1", None)]), 422)
    err(adv("G3", "crane", "x", [R("1.0~rc1", "1.0")]), 201)
    err(adv("G4", "wren", "x", [R("1.0", None)]), 422)
    # introduced must be older than fixed in the ecosystem's order
    err(adv("G5", "heron", "x", [R("2.0", "2.0.0")]), 422)   # same version
    err(adv("G6", "heron", "x", [R("1.10", "1.9")]), 422)
    err(adv("G7", "crane", "x", [R("1.0", "1.0~")]), 422)


ORDER = {  # each list strictly increasing
    "wren": [["1.0.0-alpha", "1.0.0-alpha.beta", "1.0.0-alpha.1", "1.0.0-alpha.2",
              "1.0.0-alpha.10", "1.0.0-beta", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.9.0", "1.10.0"],
             ["1.0.0-B", "1.0.0-a", "1.0.0-1"], ["1.0.0-rc", "1.0.0-rc.0"]],
    "heron": [["1.0.dev0", "1.0.dev5", "1.0a1", "1.0a2", "1.0a10", "1.0b1", "1.0rc1", "1.0",
               "1.0.post1", "1.0.1", "1.9", "1.10", "1!0.1"]],
    "crane": [["1.0~~", "1.0~", "1.0", "1.0-1", "1.0-2", "1.0a", "1.0.1", "1.0+1", "1.2", "1.10",
               "1:0.1"], ["1.0~rc1", "1.0", "1.0a~", "1.0a"]],
}
SAME = {"wren": [("1.0.0+a", "1.0.0+b")], "heron": [("2.0", "2.0.0"), ("1.0", "0!1.0.0.0")],
        "crane": [("1.2", "1.2-0"), ("007", "7"), ("1.0", "0:1.0")]}


def exposed(eco, pkg, scanned, fixed, n):
    aid = f"O{n}"
    err(adv(aid, eco, pkg, [R(None, fixed)]), 201)
    err(scan("d1", 0, [(eco, pkg, scanned)]), 200)
    return any(e["advisory_id"] == aid for e in exposures(deployment_id="d1"))


@chk
def order():
    reset()
    n = 0
    for eco, chains in ORDER.items():
        for ci, chain in enumerate(chains):
            pkg = f"o{eco[0]}{ci}"
            for v in chain:
                err(rel(eco, pkg, v), 201)
            for i in range(len(chain) - 1):
                a, b = chain[i], chain[i + 1]
                n += 1
                check(exposed(eco, pkg, a, b, n), f"{eco}: {a} should be older than {b}")
                # b is not older than a: range fixed=a does not contain b
                n += 1
                aid = f"O{n}"
                err(adv(aid, eco, pkg, [R(None, a)]), 201)
                err(scan("d1", 0, [(eco, pkg, b)]), 200)
                check(not any(e["advisory_id"] == aid for e in exposures(deployment_id="d1")),
                      f"{eco}: {b} inside fixed={a}")


@chk
def same_version():
    reset()
    for eco, pairs in SAME.items():
        for i, (a, b) in enumerate(pairs):
            pkg = f"s{eco[0]}{i}"
            d = err(rel(eco, pkg, a), 201)
            check(d["release"]["version"] == a, f"release text {d}")
            err(rel(eco, pkg, b), 409, "already_released")
            # scan with other spelling is a known release, record keeps the scan's text
            dep = err(scan("d2", 0, [(eco, pkg, b)]), 200)["deployment"]
            check(dep["packages"][0]["version"] == b, f"scan text kept {dep}")
            # advisory fixed at other spelling: same version is not inside
            err(adv(f"S{eco}{i}", eco, pkg, [R(None, b)]), 201)
            check(not any(e["advisory_id"] == f"S{eco}{i}"
                          for e in exposures(deployment_id="d2")), f"{a}=={b} treated as older")
    # a plan names the release as released
    err(rel("heron", "pl", "1.0"), 201)
    err(rel("heron", "pl", "2.0"), 201)
    err(adv("P1", "heron", "pl", [R(None, "2.0.0")]), 201)
    err(scan("d3", 0, [("heron", "pl", "1.0.0")]), 200)
    e = [x for x in exposures(deployment_id="d3") if x["advisory_id"] == "P1"]
    check(len(e) == 1 and e[0]["version"] == "1.0.0", f"exposure text {e}")
    ups = plan(0, 1)["upgrades"]
    check([(u["deployment_id"], u["version"]) for u in ups] == [("d3", "2.0")], f"plan {ups}")


@chk
def slots():
    reset(fleet(n=5, windows=[list(range(7))]))
    err(rel("crane", "libq", "1.0-1"), 201)
    err(rel("crane", "libq", "1.0-2"), 201)
    err(adv("A1", "crane", "libq", [R(None, "1.0-2")]), 201)
    for d in ("d1", "d2", "d3"):
        err(scan(d, 0, [("crane", "libq", "1.0-1")]), 200)
    ups = plan(0, 1)["upgrades"]
    check(sorted(u["deployment_id"] for u in ups) in (["d1", "d2", "d3"], ["d1"], ["d2"], ["d3"],
                                                       ["d1", "d2"], ["d1", "d3"], ["d2", "d3"])
          and len({u["version"] for u in ups}) == 1, f"one slot {ups}")
    soft(len(ups) == 3, f"slot-sharing: only {len(ups)} of 3 free riders taken with slots=1")
    # rule 4 in slots: slots=2 with free riders available must take all three (otherwise a
    # further upgrade allowed by rule 3 would close an exposure while using < 2 slots)
    ups = plan(1, 2)["upgrades"]
    check(len(ups) == 3, f"rule 4 in slots: {ups}")
    # plain: each upgrade its own slot
    err(rel(None, "pz", "1.0.0", day=1), 201)
    err(rel(None, "pz", "2.0.0", day=1), 201)
    err(adv("B1", None, "pz", [R(None, "2.0.0")], day=1), 201)
    for d in ("d1", "d2", "d3", "d4", "d5"):
        err(scan(d, 1, [(None, "pz", "1.0.0")] + ([("crane", "libq", "1.0-1")]
                                                    if d in ("d1", "d2", "d3") else [])), 200)
    ups = plan(2, 3)["upgrades"]
    plain_n = sum(u["ecosystem"] == "plain" for u in ups)
    crane_v = {u["version"] for u in ups if u["ecosystem"] == "crane"}
    cost = plain_n + len(crane_v)
    check(cost == 3, f"rule 4 slots used {cost} of 3: {ups}")
    check(len({(u['deployment_id'], u['ecosystem'], u['package']) for u in ups}) == len(ups),
          "dup dep/pkg")
    # two versions of one package take two slots
    reset(fleet(n=4, windows=[list(range(7))]))
    for v in ("1.0", "2.0", "2.1"):
        err(rel("heron", "libz", v), 201)
    err(adv("H1", "heron", "libz", [R(None, "2.0")]), 201)
    err(adv("H2", "heron", "libz", [R("2.0", "2.1")]), 201)
    err(scan("d1", 0, [("heron", "libz", "1.0")]), 200)
    err(scan("d4", 0, [("heron", "libz", "2.0")]), 200)
    ups = plan(0, 1)["upgrades"]
    check(len({u["version"] for u in ups}) == 1, f"two versions in one slot {ups}")


@chk
def yanks():
    reset()
    for v in ("1.0", "2.0", "3.0"):
        err(rel("heron", "libz", v), 201)
    err(adv("A1", "heron", "libz", [R(None, "2.0")]), 201)
    err(scan("d3", 0, [("heron", "libz", "1.0")]), 200)
    body = {"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 1}
    err(call("POST", "/yanks", SCAN, body), 403, "forbidden")
    err(call("POST", "/yanks", OPS, body), 403)
    err(call("POST", "/yanks", None, body), 401)
    err(call("POST", "/yanks", FEED, body, key=None), 422, "validation_failed")
    err(call("POST", "/yanks", FEED, {**body, "x": 1}), 422)
    err(call("POST", "/yanks", FEED, {**body, "version": "2.0-rc"}), 422)
    err(call("POST", "/yanks", FEED, {**body, "ecosystem": "npm"}), 422)
    first = call("POST", "/yanks", FEED, body, key="Y1")
    d = err(first, 200)
    check(d == {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 1}},
          f"yank answer {d}")
    check(call("POST", "/yanks", FEED, body, key="Y1") == first, "yank replay")
    err(call("POST", "/yanks", FEED, {**body, "version": "2.0"}), 409, "already_yanked")
    err(call("POST", "/yanks", FEED, {**body, "version": "9.0"}), 409, "unknown_release")
    err(call("POST", "/yanks", FEED, {**body, "ecosystem": "crane"}), 409, "unknown_release")
    err(call("POST", "/yanks", FEED, {**body, "day": 0}), 409, "stale_time")
    ups = plan(1, 2)["upgrades"]
    check([(u["deployment_id"], u["version"]) for u in ups] == [("d3", "3.0")], f"yanked {ups}")
    err(call("POST", "/yanks", FEED, {**body, "version": "3.0"}), 200)
    ups = plan(2, 2)["upgrades"]
    check(ups == [], f"all closers yanked {ups}")
    # scan may still report a yanked release
    err(scan("d2", 2, [("heron", "libz", "2.0")]), 200)
    # plain yank without ecosystem
    err(rel(None, "pp", "1.0.0", day=2), 201)
    d = err(call("POST", "/yanks", FEED, {"package": "pp", "version": "1.0.0", "day": 2}), 200)
    check(d["yank"].get("ecosystem") == "plain", f"plain yank {d}")


@chk
def freezes():
    reset(fleet(n=3, windows=[list(range(7))]))
    b = {"deployment_id": "d1", "from": 12, "until": 15, "day": 10}
    err(call("POST", "/freezes", FEED, b), 403, "forbidden")
    err(call("POST", "/freezes", SCAN, b), 403)
    err(call("POST", "/freezes", None, b), 401)
    err(call("POST", "/freezes", OPS, b, key=None), 422)
    for bad in ({**b, "from": 9}, {**b, "until": 11}, {**b, "x": 1}, {**b, "from": -1, "day": 0},
                {"deployment_id": "d1", "from": 12, "day": 10}, {**b, "from": 12.5},
                {**b, "until": True}, {**b, "deployment_id": 5}):
        err(call("POST", "/freezes", OPS, bad), 422, "validation_failed")
    err(call("POST", "/freezes", OPS, {**b, "deployment_id": "dX"}), 404, "not_found")
    err(call("POST", "/freezes", "tok-t1", {**b, "deployment_id": "d2"}), 404, "not_found")
    first = call("POST", "/freezes", "tok-t1", b, key="F1")
    d = err(first, 201)
    check(d == {"freeze": b}, f"freeze echo {d}")
    check(call("POST", "/freezes", "tok-t1", b, key="F1") == first, "freeze replay")
    err(call("POST", "/freezes", OPS, {**b, "from": 10, "until": 10}), 201)  # from == day ok
    err(call("POST", "/freezes", OPS, {**b, "day": 9}), 409, "stale_time")
    for v in ("1.0", "2.0"):
        err(rel("heron", "libz", v, day=10), 201)
    err(adv("A1", "heron", "libz", [R(None, "2.0")], day=10), 201)
    for dep in ("d1", "d2"):
        err(scan(dep, 10, [("heron", "libz", "1.0")]), 200)
    for day, frozen in ((10, True), (11, False), (12, True), (15, True), (16, False)):
        ups = plan(day, 5)["upgrades"]
        deps = sorted(u["deployment_id"] for u in ups)
        want = ["d2"] if frozen else ["d1", "d2"]
        check(deps == want, f"day {day}: planned {deps}, want {want}")


@chk
def upgrade_import():
    if not S1_BASE:
        print("    upgrade_import: SKIPPED (no --s1-base)")
        return
    s2 = c1.BASE
    c1.BASE, c1._local = S1_BASE, None
    try:
        c1.reset(fleet())
        err(c1.rel("libz", "1.0.0"), 201)
        err(c1.rel("libz", "1.2.0"), 201)
        err(c1.adv("A1", "libz", [R(None, "1.2.0")], sev=95), 201)
        err(c1.scan("d1", 2, libz="1.0.0"), 200)
        first = call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 3},
                     key="IMP1")
        refused = call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0",
                                                    "day": 3}, key="IMP2")
        err(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "t1-x", "day": 3}), 200)
        p1 = call("POST", "/plans", OPS, {"day": 3, "slots": 1}, key="IMP3")
        s1sum = c1.summary()
        s, doc = call("GET", "/_test/export")
        check(s == 200, f"s1 export {s}")
    finally:
        c1.BASE, c1._local = s2, None
    c1.reset(fleet())
    s, d = call("POST", "/_test/import", body=doc, key=None)
    check(s == 204, f"stage-2 import of stage-1 export -> {s} {str(d)[:200]}")
    check(call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 3},
               key="IMP1") == first, "stage-1 response not repeated exactly")
    check(call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 3},
               key="IMP2") == refused, "stage-1 refusal not repeated exactly")
    check(call("POST", "/plans", OPS, {"day": 3, "slots": 1}, key="IMP3") == p1, "plan replay")
    check(c1.summary() == s1sum, f"summary differs {c1.summary()} vs {s1sum}")
    ex = exposures()
    check(len(ex) == 1 and ex[0]["ecosystem"] == "plain" and ex[0]["opened_day"] == 2
          and ex[0]["fix_by"] == 9, f"imported exposure {ex}")
    err(call("GET", "/deployments/d1", "t1-x"), 200)
    err(call("GET", "/deployments/d1", "tok-t1"), 401)
    err(rel(None, "libz", "1.1.0", day=2), 409, "stale_time")
    err(rel("plain", "libz", "1.2.0", day=3), 409, "already_released")
    err(rel("heron", "libz", "1.2", day=4), 201)
    err(scan("d1", 4, [(None, "libz", "1.2.0")]), 200)
    check(exposures() == [], "continue after import")


@chk
def dashboard_static():
    r = c1.client().get("/dashboard")
    check(r.status_code == 200, f"/dashboard {r.status_code}")
    html = r.text
    check("text/html" in r.headers.get("content-type", ""), f"ctype {r.headers.get('content-type')}")
    for tid in ("dashboard-token", "dashboard-open", "dashboard-refresh", "dashboard-error",
                "summary-day", "summary-open-exposures", "summary-overdue",
                "summary-exploited-open", "summary-risk", "exposures-ecosystem", "exposures"):
        check(tid in html, f"testid {tid} missing from served page")
    ext = re.findall(r'(?:src|href)\s*=\s*["\']((?:https?:)?//[^"\']+)', html)
    check(not ext, f"external resources {ext}")
    check(not re.search(r"@import\s+url\(\s*['\"]?(https?:)?//", html), "css import external")


@chk
def dashboard_browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("    dashboard_browser: SKIPPED (no playwright)")
        return
    reset(fleet(n=3))
    for e, v in (("wren", "1.0.0"), ("heron", "1.0"), (None, "1.0.0")):
        err(rel(e, "libz", v), 201)
    err(adv("A1", "wren", "libz", [R(None, None)], sev=75), 201)
    err(adv("A2", "heron", "libz", [R(None, None)], sev=95), 201)
    err(adv("A3", None, "libz", [R(None, None)], sev=10), 201)
    err(scan("d1", 0, [("wren", "libz", "1.0.0"), ("heron", "libz", "1.0"), (None, "libz", "1.0.0")]),
        200)
    err(scan("d2", 0, [("heron", "libz", "1.0")]), 200)
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 9}), 200)  # day 9 -> A2 overdue
    T = lambda t: f'[data-testid="{t}"]'  # noqa: E731
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page()
        external = []
        pg.on("request", lambda rq: external.append(rq.url)
              if not rq.url.startswith(c1.BASE) and not rq.url.startswith("data:") else None)
        pg.goto(c1.BASE + "/dashboard")
        for t in ("summary-day", "summary-risk", "exposure-d1/A1"):
            loc = pg.locator(T(t))
            check(loc.count() == 0 or not loc.first.is_visible(), f"{t} visible before open")
        pg.fill(T("dashboard-token"), "tok-t1")
        pg.click(T("dashboard-open"))
        pg.locator(T("dashboard-error")).wait_for(state="visible", timeout=5000)
        check(pg.locator(T("dashboard-error")).inner_text().strip() != "", "empty error")
        for t in ("summary-day", "summary-risk", "exposure-d1/A1"):
            loc = pg.locator(T(t))
            check(loc.count() == 0 or not loc.first.is_visible(), f"{t} shown with wrong token")
        pg.fill(T("dashboard-token"), OPS)
        pg.click(T("dashboard-open"))
        pg.locator(T("summary-day")).wait_for(state="visible", timeout=5000)
        err_loc = pg.locator(T("dashboard-error"))
        check(err_loc.count() == 0 or not err_loc.first.is_visible(), "error still visible")
        sm = c1.summary()
        for k in ("day", "open_exposures", "overdue", "exploited_open", "risk"):
            got = pg.locator(T("summary-" + k.replace("_", "-"))).inner_text().strip()
            check(got == str(sm[k]), f"summary {k}: page {got!r} api {sm[k]}")

        def rows():
            kids = pg.locator(T("exposures") + " > *")
            return [kids.nth(i).get_attribute("data-testid") for i in range(kids.count())]

        api = exposures()
        check(rows() == [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in api][:50],
              f"rows {rows()} vs api")
        for e in api:
            r = f"exposure-{e['deployment_id']}/{e['advisory_id']}"
            check(pg.locator(T(r + "-package")).inner_text().strip()
                  == f"{e['ecosystem']} {e['package']}", f"{r} package")
            check(pg.locator(T(r + "-version")).inner_text().strip() == e["version"], f"{r} ver")
            check(pg.locator(T(r + "-due")).inner_text().strip() == str(e["fix_by"]), f"{r} due")
            st = "exploited" if e["exploited"] else "overdue" if e["overdue"] else "open"
            check(pg.locator(T(r + "-state")).inner_text().strip() == st, f"{r} state")
        opts = pg.locator(T("exposures-ecosystem") + " option")
        vals = sorted(opts.nth(i).get_attribute("value") or "" for i in range(opts.count()))
        check(vals == ["", "crane", "heron", "plain", "wren"], f"select options {vals}")
        pg.select_option(T("exposures-ecosystem"), "heron")
        pg.wait_for_timeout(700)
        want = [f"exposure-{e['deployment_id']}/{e['advisory_id']}"
                for e in exposures(ecosystem="heron")]
        check(rows() == want, f"heron filter rows {rows()} want {want}")
        # refresh keeps filter and token, shows new data
        err(scan("d3", 9, [("heron", "libz", "1.0")]), 200)
        pg.click(T("dashboard-refresh"))
        pg.wait_for_timeout(700)
        want = [f"exposure-{e['deployment_id']}/{e['advisory_id']}"
                for e in exposures(ecosystem="heron")]
        check(rows() == want, f"after refresh rows {rows()} want {want}")
        check(pg.locator(T("summary-open-exposures")).inner_text().strip()
              == str(c1.summary()["open_exposures"]), "refresh summary")
        br.close()
    check(not external, f"page loaded other hosts: {external[:3]}")
    # more than 50 rows: first 50 only
    reset(fleet(n=60, teams=2))
    err(rel(None, "libz", "1.0.0"), 201)
    err(adv("A1", None, "libz", [R(None, None)]), 201)
    for i in range(60):
        err(scan(f"d{i + 1}", 0, [(None, "libz", "1.0.0")]), 200)
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page()
        pg.goto(c1.BASE + "/dashboard")
        pg.fill(T("dashboard-token"), OPS)
        pg.click(T("dashboard-open"))
        pg.locator(T("summary-day")).wait_for(state="visible", timeout=5000)
        pg.wait_for_timeout(500)
        kids = pg.locator(T("exposures") + " > *")
        got = [kids.nth(i).get_attribute("data-testid") for i in range(kids.count())]
        want = [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in exposures()][:50]
        check(got == want, f"first 50: got {len(got)} rows, first mismatch "
                           f"{next((a, b) for a, b in zip(got + [None] * 60, want) if a != b) if got != want else None}")
        br.close()


@chk
def restart_s2():
    """Kill -9 + start: ecosystems, yanks, freezes and their replays survive (§9/§12 + stage 2)."""
    if not CONTAINER:
        print("    restart_s2: SKIPPED (no --container)")
        return
    import subprocess
    import time
    import httpx
    reset(fleet(n=3, windows=[list(range(7))]))
    for v in ("1.0", "2.0", "3.0"):
        err(rel("heron", "libz", v), 201)
    err(rel("crane", "libz", "1.0-1"), 201)
    err(rel("crane", "libz", "1.0-2"), 201)
    err(adv("A1", "heron", "libz", [R(None, "3.0")]), 201)
    err(adv("A2", "crane", "libz", [R(None, "1.0-2")]), 201)
    for d in ("d1", "d2", "d3"):
        err(scan(d, 0, [("heron", "libz", "1.0"), ("crane", "libz", "1.0-1")]), 200)
    yb = {"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 1}
    y = call("POST", "/yanks", FEED, yb, key="RY")
    err(y, 200)
    fb = {"deployment_id": "d1", "from": 1, "until": 3, "day": 1}
    f = call("POST", "/freezes", OPS, fb, key="RF")
    err(f, 201)
    p = call("POST", "/plans", OPS, {"day": 1, "slots": 5}, key="RP")
    snap = (exposures(), c1.summary(), call("GET", "/deployments/d2", OPS))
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
    check((exposures(), c1.summary(), call("GET", "/deployments/d2", OPS)) == snap,
          "state lost on kill")
    check(call("POST", "/yanks", FEED, yb, key="RY") == y, "yank replay lost")
    check(call("POST", "/freezes", OPS, fb, key="RF") == f, "freeze replay lost")
    check(call("POST", "/plans", OPS, {"day": 1, "slots": 5}, key="RP") == p, "plan replay lost")
    err(call("POST", "/yanks", FEED, {**yb, "version": "2.0"}), 409, "already_yanked")
    ups = plan(2, 5)["upgrades"]
    check(all(u["deployment_id"] != "d1" for u in ups), f"freeze lost on restart {ups}")
    check(all(not (u["ecosystem"] == "heron" and u["version"] == "2.0") for u in ups),
          f"yank lost on restart {ups}")


@chk
def policy_pass_over():
    """Starting policy/rule 3: an exposure whose only closing release is yanked is passed over
    and the walk continues; the upgrade names the release as released."""
    reset(fleet(n=2, windows=[list(range(7))]))
    err(rel("wren", "a", "1.0.0"), 201)
    err(rel("wren", "a", "2.0.0+build.1"), 201)
    err(rel("wren", "b", "1.0.0"), 201)
    err(rel("wren", "b", "1.1.0"), 201)
    err(adv("X1", "wren", "a", [R(None, "2.0.0")], sev=99), 201)
    err(adv("X2", "wren", "b", [R(None, "1.1.0")], sev=10), 201)
    err(scan("d1", 0, [("wren", "a", "1.0.0"), ("wren", "b", "1.0.0")]), 200)
    d = err(call("POST", "/yanks", FEED, {"ecosystem": "wren", "package": "a",
                                          "version": "2.0.0", "day": 0}), 200)
    check(d["yank"]["version"] == "2.0.0+build.1", f"yank names release as released {d}")
    ups = plan(0, 1)["upgrades"]
    check([(u["package"], u["version"]) for u in ups] == [("b", "1.1.0")], f"pass over {ups}")
    # build metadata ignored: 2.0.0+x is the same version, already released
    err(rel("wren", "a", "2.0.0+other"), 409, "already_released")


@chk
def retry_rules_s2():
    """§12 for yanks and freezes: same key+body replays (incl. refusals), different body or path
    -> 409 idempotency_key_reuse, replay before stale_time, key length bounds."""
    reset(fleet(n=2, windows=[list(range(7))]))
    for v in ("1.0", "2.0"):
        err(rel("heron", "k", v, day=3), 201)
    yb = {"ecosystem": "heron", "package": "k", "version": "2.0", "day": 3}
    y = call("POST", "/yanks", FEED, yb, key="K1")
    err(y, 200)
    err(call("POST", "/yanks", FEED, {**yb, "version": "1.0"}, key="K1"), 409,
        "idempotency_key_reuse")
    fb = {"deployment_id": "d1", "from": 3, "until": 4, "day": 3}
    err(call("POST", "/freezes", OPS, fb, key="K1"), 201)  # keys scoped per caller
    err(call("POST", "/releases", FEED, {"ecosystem": "heron", "package": "k", "version": "3.0",
                                         "day": 3}, key="K1"), 409, "idempotency_key_reuse")
    err(call("POST", "/freezes", OPS, {**fb, "until": 5}, key="K1"), 409, "idempotency_key_reuse")
    # a refusal is replayed too
    r1 = call("POST", "/yanks", FEED, {**yb, "version": "9.0"}, key="K2")
    err(r1, 409, "unknown_release")
    err(rel("heron", "k", "9.0", day=4), 201)
    check(call("POST", "/yanks", FEED, {**yb, "version": "9.0"}, key="K2") == r1,
          "refused yank not replayed")
    fx = {"deployment_id": "dX", "from": 4, "until": 4, "day": 4}
    f404 = call("POST", "/freezes", OPS, fx, key="K3")
    err(f404, 404, "not_found")
    check(call("POST", "/freezes", OPS, fx, key="K3") == f404,
          "refused freeze not replayed")
    # replay recognised before stale_time (day 3 < current 4)
    check(call("POST", "/yanks", FEED, yb, key="K1") == y, "yank replay after time moved")
    err(call("POST", "/yanks", FEED, {**yb, "version": "1.0"}, key="x" * 201), 422,
        "validation_failed")
    err(call("POST", "/yanks", FEED, {**yb, "version": "1.0", "day": 4}, key="x" * 200), 200)
    err(call("POST", "/freezes", OPS, {**fb, "day": 4, "from": 4}, key=""), 422,
        "validation_failed")


@chk
def crane_bounds_and_oldest():
    """Range bounds invalid in their advisory's ecosystem -> 422; a plan upgrade closes the
    exposure (oldest-closing is §14's baseline, not a rule; the world simulator checks the
    stage-2 baseline loss); a numeric wren pre-release identifier is newer than alphanumeric."""
    reset(fleet(n=2, windows=[list(range(7))]))
    for bad in ("a1.0", "1.0-", "1.0_1", "1:", ":1.0", "1.0-1:2", "1234567890.0", "1.0 ", "-1"):
        err(adv("CB", "crane", "c", [R(None, bad)]), 422, "validation_failed")
        err(adv("CB", "crane", "c", [R(bad, None)]), 422, "validation_failed")
    err(adv("CB", "crane", "c", [R("01.0", "1:0.1-001")]), 201)  # leading zeros allowed
    err(adv("CW", "wren", "c", [R(None, "1.0.0-01")]), 422, "validation_failed")
    err(adv("CW2", "wren", "c", [R(None, "1.0.0-rc..1")]), 422, "validation_failed")
    err(adv("CH", "heron", "c", [R(None, "1.2.3.4.5.6")]), 422, "validation_failed")
    err(adv("CH2", "heron", "c", [R(None, "1.0rc1.post1")]), 422, "validation_failed")
    # oldest closing version (crane): 1.0-1 exposed below 1.0-3; releases 1.0-2 (not closing),
    # 1.0-3, 1.0-4, 1.1 -> upgrade to 1.0-3
    for v in ("1.0-1", "1.0-2", "1.1", "1.0-4", "1.0-3"):
        err(rel("crane", "q", v), 201)
    err(adv("Q1", "crane", "q", [R(None, "1.0-3")], sev=90), 201)
    err(scan("d1", 0, [("crane", "q", "1.0-1")]), 200)
    ups = plan(0, 1)["upgrades"]
    # §14 is not a requirement: any closing released version is allowed (rules 2-3), but never
    # 1.0-2, which stays inside the range
    check(len(ups) == 1 and (ups[0]["package"], ups[0]["version"]) in
          {("q", "1.0-3"), ("q", "1.0-4"), ("q", "1.1")}, f"closing crane version: {ups}")
    # wren: numeric pre-release identifier is newer than alphanumeric: 1.0.0-rc.x < 1.0.0-rc.1
    for v in ("1.0.0-rc.x", "1.0.0-rc.1", "1.0.0"):
        err(rel("wren", "w", v), 201)
    err(adv("W1", "wren", "w", [R(None, "1.0.0-rc.1")], sev=90), 201)
    err(scan("d2", 0, [("wren", "w", "1.0.0-rc.x")]), 200)
    check(any(e["advisory_id"] == "W1" for e in exposures(deployment_id="d2")),
          "rc.x should be older than rc.1")
    ups = plan(1, 2)["upgrades"]
    wv = [u["version"] for u in ups if u["deployment_id"] == "d2"]
    check(wv in (["1.0.0-rc.1"], ["1.0.0"]), f"closing wren version: {ups}")


def main():
    global S1_BASE, CONTAINER
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--s1-base")
    ap.add_argument("--only")
    ap.add_argument("--container")
    a = ap.parse_args()
    CONTAINER = a.container
    c1.BASE = a.base.rstrip("/")
    S1_BASE = a.s1_base.rstrip("/") if a.s1_base else None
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
