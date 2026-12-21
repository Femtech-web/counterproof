"""Verifier-authored independent checks for Exposure stage 4 (amendments, withdrawals, late
exploit flags, late scans, `known`, acceptances, failed upgrades, stage-3 import). Runs from
outside against a base URL:

    python check_s4.py --base http://127.0.0.1:PORT [--s3-base http://127.0.0.1:PORT3]
                       [--container NAME] [--only a,b]

`--s3-base` is a running stage-3 service (stage-3 export -> stage-4 import check).
`--container` enables the kill -9 restart check. Reuses ../stage-1/check_s1.py helpers.
Interpretations K1..K12 are in LEDGER.md.
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stage-1"))
import check_s1 as c1  # noqa: E402
from check_s1 import FEED, SCAN, OPS, Fail, check, soft, err, call, fleet, R  # noqa: E402

S3_BASE = None
CONTAINER = None
CHECKS = []
ALL = [list(range(7))]
BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def chk(fn):
    CHECKS.append(fn)
    return fn


def band(sev):
    return next(d for lo, d in BANDS if sev >= lo)


def reset(n=3, teams=2, crit=None):
    c1.reset(fleet(n=n, teams=teams, windows=ALL, crit=crit))


def rel(pkg, ver, day=0, key="auto", eco=None):
    body = {"package": pkg, "version": ver, "day": day}
    if eco:
        body["ecosystem"] = eco
    return call("POST", "/releases", FEED, body, key)


def adv(aid, pkg, ranges, sev=50, day=0, key="auto", eco=None):
    body = {"advisory_id": aid, "package": pkg, "ranges": ranges, "severity": sev,
            "likelihood": 10, "day": day}
    if eco:
        body["ecosystem"] = eco
    return call("POST", "/advisories", FEED, body, key)


def scan(dep, day, key="auto", **pk):
    return call("POST", f"/deployments/{dep}/scans", SCAN,
                {"day": day, "packages": [{"package": p, "version": v}
                                          for p, v in sorted(pk.items())]}, key)


def amend(aid, body, key="auto", token=FEED):
    return call("POST", f"/advisories/{aid}/amendments", token, body, key)


def withdraw(aid, day, key="auto", token=FEED, body=None):
    return call("POST", f"/advisories/{aid}/withdrawal", token,
                body if body is not None else {"day": day}, key)


def flag(aid, day, since="omit", key="auto"):
    body = {"day": day}
    if since != "omit":
        body["since"] = since
    return call("POST", f"/advisories/{aid}/exploited", FEED, body, key)


def accept(dep, aid, until, day, token=OPS, key="auto", body=None):
    return call("POST", "/acceptances", token,
                body if body is not None else
                {"deployment_id": dep, "advisory_id": aid, "until": until, "day": day}, key)


def exposures(token=OPS, **p):
    return c1.exposures(token, **{k: v for k, v in p.items() if v is not None})


def summary(**p):
    return err(call("GET", "/summary", OPS, params=p or None), 200)


def dep(d, token=OPS, **p):
    return err(call("GET", f"/deployments/{d}", token, params=p or None), 200)["deployment"]


def advisory(aid):
    return err(call("GET", f"/advisories/{aid}", OPS), 200)["advisory"]


def tick(day):
    """Raise the highest accepted day with a harmless release."""
    err(rel(f"tick-{day}", "1.0.0", day=day), 201)


def rows(**p):
    return {(e["deployment_id"], e["advisory_id"]): e for e in exposures(**p)}


def pick(e, *keys):
    return {k: e.get(k) for k in keys}


def libz(sev=50, fixed="1.1.0", extra=()):
    for v in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", *extra):
        err(rel("libz", v), 201)
    err(adv("A1", "libz", [R(None, fixed)], sev=sev), 201)


# --------------------------------------------------------------------------------------

@chk
def amend_record():
    reset()
    libz()
    a = err(call("GET", "/advisories/A1", OPS), 200)["advisory"]
    check("amended_day" in a and a["amended_day"] is None and "withdrawn_day" in a
          and a["withdrawn_day"] is None, f"fresh advisory record {a}")
    s_, pub = c1.call("POST", "/advisories", FEED, {"advisory_id": "A0", "package": "libq",
                                                   "ranges": [R(None, None)], "severity": 1,
                                                   "likelihood": 1, "day": 0})
    check(s_ == 201 and pub["advisory"].get("amended_day", "x") is None
          and pub["advisory"].get("withdrawn_day", "x") is None, f"publish response {pub}")
    err(scan("d3", 0, libz="1.0.0"), 200)
    err(scan("d1", 2, libz="1.1.0"), 200)
    got = err(amend("A1", {"day": 3, "ranges": [R(None, "1.2.0")]}), 200)["advisory"]
    check(got["ranges"] == [R(None, "1.2.0")] and got["severity"] == 50
          and got["amended_day"] == 3 and got["withdrawn_day"] is None
          and got["published_day"] == 0 and got["advisory_id"] == "A1"
          and got["package"] == "libz" and got["likelihood"] == 10
          and got["exploited_day"] is None, f"amended record {got}")
    check(advisory("A1") == got, f"GET after amend {advisory('A1')} vs {got}")
    r = rows()
    check(sorted((k[0], e["opened_day"]) for k, e in r.items() if k[1] == "A1")
          == [("d1", 3), ("d3", 0)], f"after range amendment {r}")
    check(sorted(k[0] for k in rows(as_of=2) if k[1] == "A1") == ["d3"], "as_of 2 before amendment")
    got = err(amend("A1", {"day": 5, "severity": 85}), 200)["advisory"]
    check(got["ranges"] == [R(None, "1.2.0")] and got["severity"] == 85
          and got["amended_day"] == 5, f"severity amendment keeps ranges {got}")
    f = err(flag("A1", 6), 200)["advisory"]
    check(f["exploited_day"] == 6 and f["amended_day"] == 5 and f["withdrawn_day"] is None
          and f["severity"] == 85, f"flag response {f}")
    d3 = rows()[("d3", "A1")]
    check(d3["fix_by"] == 0 + 30, f"fix_by by current severity 85: {d3}")
    check(rows(as_of=4)[("d3", "A1")]["fix_by"] == 90, "as_of 4 fix_by by severity 50")


@chk
def amend_validation():
    reset()
    for v in ("1.0.0", "1.1.0"):
        err(rel("libz", v), 201)
    err(adv("A1", "libz", [R(None, "1.1.0")], day=2), 201)
    err(rel("libz", "1.0", eco="heron", day=2), 201)
    err(adv("H1", "libz", [R(None, "2.0")], eco="heron", day=2), 201)
    bad = [
        {}, {"day": 3}, {"severity": 50}, {"ranges": [R(None, "1.2.0")]},
        {"day": 3, "ranges": []}, {"day": 3, "ranges": [R(None, None)] * 11},
        {"day": 3, "ranges": [R("1.2.0", "1.0.0")]}, {"day": 3, "ranges": [R("1.0.0", "1.0.0")]},
        {"day": 3, "ranges": [R("1.0", None)]}, {"day": 3, "ranges": [R(None, "v1")]},
        {"day": 3, "ranges": [{"introduced": None}]},
        {"day": 3, "ranges": [{"introduced": None, "fixed": None, "x": 1}]},
        {"day": 3, "ranges": R(None, None)}, {"day": 3, "ranges": "x"},
        {"day": 3, "severity": -1}, {"day": 3, "severity": 101}, {"day": 3, "severity": 1.5},
        {"day": 3, "severity": "5"}, {"day": 3, "severity": 50, "x": 1},
        {"day": -1, "severity": 5}, {"day": "3", "severity": 5}, {"day": 1.5, "severity": 5},
        {"day": 3, "severity": 50, "likelihood": 5},
    ]
    for b in bad:
        err(amend("A1", b), 422, "validation_failed")
    s_, _ = amend("A1", {"day": 3, "severity": True})
    soft(s_ == 422, f"severity true -> {s_}")
    s_, _ = amend("A1", {"day": 3, "severity": None})
    soft(s_ == 422, f"severity null -> {s_}")
    check(advisory("A1")["amended_day"] is None, "a refused amendment changed the advisory")
    err(amend("H1", {"day": 3, "ranges": [R("1.0~rc1", None)]}), 422, "validation_failed")
    err(amend("H1", {"day": 3, "ranges": [R(None, "2.0rc1")]}), 200)
    err(amend("A1", {"day": 3, "severity": 5}, token=None), 401, "unauthenticated")
    err(amend("A1", {"day": 3, "severity": 5}, token="nope"), 401, "unauthenticated")
    for tok in (OPS, SCAN, "tok-t1"):
        err(amend("A1", {"day": 3, "severity": 5}, token=tok), 403, "forbidden")
        err(withdraw("A1", 3, token=tok), 403, "forbidden")
    err(amend("AX", {"day": 3, "severity": 5}), 404, "not_found")
    err(amend("AX", {}), 404, "not_found")                       # path id before body
    err(withdraw("AX", 3), 404, "not_found")
    err(amend("A1", {"day": 3, "severity": 5}, key=None), 422, "validation_failed")
    err(withdraw("A1", 3, key=None), 422, "validation_failed")
    err(amend("A1", {"day": 3, "severity": 5}, key="k" * 201), 422, "validation_failed")
    for b in ({}, {"day": 3, "x": 1}, {"day": -1}, {"day": "3"}, {"day": 3, "severity": 5}):
        err(withdraw("A1", 0, body=b), 422, "validation_failed")
    tick(10)
    err(amend("A1", {"day": 9, "severity": 5}), 409, "stale_time")
    err(amend("A1", {"day": 9, "severity": 500}), 422, "validation_failed")   # body before stale
    err(withdraw("A1", 9), 409, "stale_time")
    check(advisory("A1")["withdrawn_day"] is None and advisory("A1")["severity"] == 50,
          "stale request changed the advisory")
    check(summary()["day"] == 10, "highest day")


@chk
def amend_idem():
    reset()
    libz()
    k1 = amend("A1", {"day": 2, "severity": 85}, key="AM1")
    err(k1, 200)
    check(amend("A1", {"day": 2, "severity": 85}, key="AM1") == k1, "replay not identical")
    check(advisory("A1")["amended_day"] == 2, "replay")
    err(amend("A1", {"day": 3, "severity": 95}, key="AM2"), 200)
    check(amend("A1", {"day": 2, "severity": 85}, key="AM1") == k1, "replay after later amend")
    a = advisory("A1")
    check(a["severity"] == 95 and a["amended_day"] == 3, f"replay changed advisory {a}")
    err(amend("A1", {"day": 3, "severity": 80}, key="AM1"), 409, "idempotency_key_reuse")
    err(withdraw("A1", 3, key="AM1"), 409, "idempotency_key_reuse")
    w = withdraw("A1", 4, key="WD1")
    err(w, 200)
    check(withdraw("A1", 4, key="WD1") == w, "withdrawal replay not identical")
    check(amend("A1", {"day": 2, "severity": 85}, key="AM1") == k1,
          "replay after withdrawal must return the first response (key before state)")
    tick(9)
    check(withdraw("A1", 4, key="WD1") == w, "withdrawal replay after day moved on")


@chk
def withdraw_():
    reset()
    libz()
    err(adv("A2", "libz", [R(None, "1.1.0")], sev=40), 201)
    err(scan("d3", 0, libz="1.0.0"), 200)
    err(scan("d1", 1, libz="1.0.0"), 200)
    err(flag("A2", 2), 200)
    w = err(withdraw("A1", 4), 200)["advisory"]
    check(w["withdrawn_day"] == 4 and w["ranges"] == [R(None, "1.1.0")] and w["severity"] == 50
          and w["amended_day"] is None and w["exploited_day"] is None, f"withdrawn record {w}")
    check(advisory("A1") == w, "GET after withdrawal")
    check([k for k in rows() if k[1] == "A1"] == [], "withdrawn advisory still exposes")
    check(sorted(k for k in rows(as_of=3) if k[1] == "A1") == [("d1", "A1"), ("d3", "A1")],
          "as_of 3 before withdrawal")
    check([k for k in rows(as_of=4) if k[1] == "A1"] == [], "as_of 4 = withdrawal day")
    err(amend("A1", {"day": 5, "severity": 90}), 409, "withdrawn")
    err(withdraw("A1", 5), 409, "withdrawn")
    err(flag("A1", 5), 409, "withdrawn")
    err(flag("A1", 5, since=1), 409, "withdrawn")
    check(advisory("A1") == w, "refused requests changed the withdrawn advisory")
    check(summary()["day"] == 4, "refusals raised the day")
    err(accept("d1", "A1", 9, 5), 409, "not_exposed")
    err(scan("d2", 5, libz="1.0.0"), 200)
    check(("d2", "A1") not in rows(), "a scan after withdrawal opened an exposure")
    err(scan("d2", 2, libz="1.0.0"), 200)                         # late, before withdrawal
    check(("d2", "A1") in rows(as_of=2) and ("d2", "A1") in rows(as_of=3)
          and ("d2", "A1") not in rows(as_of=4), "late scan before withdrawal")
    err(withdraw("A2", 5), 200)
    s_, d = flag("A2", 5)
    soft(s_ == 409 and d["error"]["code"] == "withdrawn",
         f"flag of a flagged+withdrawn advisory -> {s_} {d}")
    check(s_ == 409, f"flag of flagged+withdrawn advisory must be 409, got {s_}")


@chk
def amend_continuity():
    reset()
    libz()
    err(scan("d3", 0, libz="1.0.0"), 200)
    err(amend("A1", {"day": 2, "ranges": [R(None, "1.2.0")]}), 200)
    check(rows()[("d3", "A1")]["opened_day"] == 0, "amendment keeping cover reopened")
    err(amend("A1", {"day": 4, "ranges": [R("1.1.0", "1.2.0")]}), 200)
    check(("d3", "A1") not in rows(), "uncovering amendment did not close")
    check(rows(as_of=3)[("d3", "A1")]["opened_day"] == 0, "as_of 3")
    check(("d3", "A1") not in rows(as_of=4), "as_of 4")
    err(amend("A1", {"day": 6, "ranges": [R(None, "1.2.0")]}), 200)
    e = rows()[("d3", "A1")]
    check(e["opened_day"] == 6 and e["fix_by"] == 96, f"re-cover is a new exposure {e}")
    check(rows(as_of=3)[("d3", "A1")]["opened_day"] == 0, "past exposure kept")
    err(amend("A1", {"day": 7, "ranges": [R("1.1.0", "1.2.0")]}), 200)
    err(amend("A1", {"day": 7, "ranges": [R(None, "1.2.0")]}), 200)
    check(rows()[("d3", "A1")]["opened_day"] == 7, "close+reopen within day 7 -> opened 7")
    check(rows(as_of=6)[("d3", "A1")]["opened_day"] == 6, "as_of 6")


@chk
def late_before_publication():
    reset()
    libz()
    tick(10)
    err(adv("A9", "libz", [R(None, "1.1.0")], sev=50, day=10), 201)
    err(scan("d1", 3, libz="1.0.0"), 200)
    e = rows()[("d1", "A9")]
    check(e["opened_day"] == 10 and e["fix_by"] == 100, f"exposure before publication {e}")
    check(rows(as_of=3)[("d1", "A1")]["opened_day"] == 3, "A1 (published 0) opens on day 3")
    check(("d1", "A9") not in rows(as_of=9), "as_of before publication")
    d = dep("d1", as_of=3)
    check(d["packages"][0]["version"] == "1.0.0" and d["last_scan_day"] == 3, f"{d}")
    d = dep("d1", as_of=2)
    check(d["packages"] == [] and d["last_scan_day"] is None, f"{d}")
    err(flag("A9", 10, since=9), 409, "before_publication")
    check(err(flag("A9", 10, since=10), 200)["advisory"]["exploited_day"] == 10, "since=pub")


@chk
def since():
    reset()
    libz()
    err(adv("A2", "libz", [R(None, "1.1.0")], sev=50, day=2), 201)
    err(scan("d3", 2, libz="1.0.0"), 200)
    tick(6)
    for s in (-1, 7, 1.5, True, "3", [3]):
        err(flag("A2", 6, since=s), 422, "validation_failed")
    s_, _ = flag("A2", 6, since=None)
    soft(s_ == 422, f"since null -> {s_}")
    err(flag("A2", 6, since=1), 409, "before_publication")
    err(flag("A2", 5, since=7), 422, "validation_failed")           # body before stale
    err(flag("A2", 5, since=1), 409, "stale_time")                  # stale before state
    err(call("POST", "/advisories/A2/exploited", FEED, {"day": 6, "since": 4, "x": 1}), 422)
    check(advisory("A2")["exploited_day"] is None, "refusals flagged")
    got = err(flag("A2", 6, since=4), 200)["advisory"]
    check(got["exploited_day"] == 4, f"exploited_day = since {got}")
    err(flag("A2", 6, since=4), 409, "already_exploited")
    s3, s4, s5 = summary(as_of=3), summary(as_of=4), summary(as_of=5)
    # d3 crit 1, A1 (sev 50, pub 0) not exploited; A2 sev 50
    check(s3["risk"] == 50 + 50 and s3["exploited_open"] == 0, f"as_of 3 {s3}")
    check(s4["risk"] == 50 + 500 and s4["exploited_open"] == 1, f"as_of 4 {s4}")
    check(s5["risk"] == 550, f"as_of 5 {s5}")
    check(rows(as_of=4)[("d3", "A2")]["exploited"] is True
          and rows(as_of=3)[("d3", "A2")]["exploited"] is False, "exploited by as_of")
    check(err(flag("A1", 6, since=0), 200)["advisory"]["exploited_day"] == 0, "since 0")
    err(adv("A3", "libz", [R(None, "1.1.0")], day=6), 201)
    check(err(flag("A3", 6), 200)["advisory"]["exploited_day"] == 6, "no since -> day")


@chk
def late_window():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.1.0"), 201)
    first = scan("d3", 3, key="LW1", libz="1.0.0")
    err(first, 200)
    tick(20)
    err(adv("A1", "libz", [R(None, "1.1.0")], day=20), 201)
    err(scan("d1", 6, libz="1.0.0"), 200)
    err(scan("d1", 5, libz="1.0.0"), 409, "stale_time")
    err(scan("d2", 5, libz="1.0.0"), 409, "stale_time")
    err(scan("d2", 0), 409, "stale_time")
    check(scan("d3", 3, key="LW1", libz="1.0.0") == first, "old scan replay")
    err(scan("d2", 7, libz="9.9.9"), 409, "unknown_release")
    err(scan("d2", 7, libz="bad"), 422, "validation_failed")
    err(call("POST", "/deployments/dX/scans", SCAN, {"day": 0, "packages": []}), 404)
    check(summary()["day"] == 20, "late scan raised/lowered the day")
    check(dep("d1")["last_scan_day"] == 6 and dep("d2")["last_scan_day"] is None, "late scan")
    for path, tok, body in (
            ("/releases", FEED, {"package": "libz", "version": "1.2.0", "day": 19}),
            ("/advisories", FEED, {"advisory_id": "A2", "package": "libz",
                                   "ranges": [R(None, None)], "severity": 1,
                                   "likelihood": 1, "day": 19}),
            ("/advisories/A1/exploited", FEED, {"day": 19}),
            ("/advisories/A1/amendments", FEED, {"day": 19, "severity": 1}),
            ("/advisories/A1/withdrawal", FEED, {"day": 19}),
            ("/deployments/d1/changes", OPS, {"day": 19, "criticality": 2}),
            ("/plans", OPS, {"day": 19, "slots": 1}),
            ("/tokens", OPS, {"team_id": "t1", "token": "new", "day": 19}),
            ("/yanks", FEED, {"package": "libz", "version": "1.1.0", "day": 19}),
            ("/freezes", OPS, {"deployment_id": "d1", "from": 19, "until": 19, "day": 19}),
            ("/acceptances", OPS, {"deployment_id": "d1", "advisory_id": "A1", "until": 30,
                                   "day": 19})):
        err(call("POST", path, tok, body), 409, "stale_time")
    a = advisory("A1")
    check(a["exploited_day"] is None and a["amended_day"] is None and a["withdrawn_day"] is None
          and a["severity"] == 50, f"stale requests changed A1 {a}")
    check(rows()[("d1", "A1")]["accepted_until"] is None, "stale acceptance applied")
    err(call("GET", "/advisories/A2", OPS), 404)
    check(dep("d1")["criticality"] == 3, "stale change applied")


@chk
def late_between():
    reset()
    libz(extra=("2.0.0",))
    tick(2)
    r10 = err(scan("d1", 10, libz="1.1.0"), 200)
    late = err(scan("d1", 4, libz="1.0.0"), 200)
    soft(late["deployment"] == dep("d1"), f"late scan response {late} vs current {dep('d1')}")
    d = dep("d1")
    check(d["packages"] == r10["deployment"]["packages"] and d["last_scan_day"] == 10,
          f"current deployment after late scan {d}")
    check(("d1", "A1") not in rows(), "late scan overrode the later scan")
    for day in range(4, 10):
        e = rows(as_of=day).get(("d1", "A1"))
        check(e is not None and e["opened_day"] == 4 and e["version"] == "1.0.0",
              f"as_of {day}: {e}")
    check(("d1", "A1") not in rows(as_of=10) and ("d1", "A1") not in rows(as_of=3), "edges")
    d6 = dep("d1", as_of=6)
    check(d6["packages"][0]["version"] == "1.0.0" and d6["last_scan_day"] == 4, f"{d6}")
    check(dep("d1", as_of=3)["last_scan_day"] is None, "as_of 3")
    check(dep("d1", as_of=10)["last_scan_day"] == 10, "as_of 10")
    s5 = summary(as_of=5)
    check(s5["open_exposures"] == 1 and s5["risk"] == 3 * 50 and s5["day"] == 5, f"{s5}")
    err(scan("d1", 7, libz="2.0.0"), 200)
    check(all(rows(as_of=d).get(("d1", "A1")) for d in (4, 5, 6))
          and not any(rows(as_of=d).get(("d1", "A1")) for d in (7, 8, 9)), "second late scan")
    check(dep("d1")["last_scan_day"] == 10 and dep("d1", as_of=8)["last_scan_day"] == 7, "lsd")


@chk
def late_extends():
    reset()
    libz(sev=95)
    tick(20)
    err(scan("d1", 20, libz="1.0.0"), 200)
    e = rows()[("d1", "A1")]
    check(e["opened_day"] == 20 and e["fix_by"] == 27 and not e["overdue"], f"{e}")
    err(scan("d1", 8, libz="1.0.0"), 200)
    e = rows()[("d1", "A1")]
    check(e["opened_day"] == 8 and e["fix_by"] == 15 and e["overdue"] is True,
          f"late scan extends exposure back {e}")
    s = summary()
    check(s["overdue"] == 1 and s["risk"] == 3 * 95 * 5, f"summary {s}")
    check(rows(as_of=15)[("d1", "A1")]["overdue"] is False
          and rows(as_of=16)[("d1", "A1")]["overdue"] is True, "overdue boundary as_of")
    check(("d1", "A1") not in rows(as_of=7), "as_of 7")


@chk
def late_split():
    reset()
    libz()
    err(scan("d1", 2, libz="1.0.0"), 200)
    err(scan("d1", 12, libz="1.0.0"), 200)
    tick(14)
    check(rows()[("d1", "A1")]["opened_day"] == 2, "before split")
    err(scan("d1", 8, libz="1.1.0"), 200)
    e = rows()[("d1", "A1")]
    check(e["opened_day"] == 12 and e["fix_by"] == 102, f"split exposure {e}")
    check(rows(as_of=7)[("d1", "A1")]["opened_day"] == 2, "as_of 7")
    check(("d1", "A1") not in rows(as_of=8) and ("d1", "A1") not in rows(as_of=11), "gap")


@chk
def late_same_day():
    reset()
    libz()
    tick(10)
    err(scan("d1", 5, libz="1.0.0"), 200)
    err(scan("d1", 5, libz="1.1.0"), 200)
    check(("d1", "A1") not in rows(as_of=5) and ("d1", "A1") not in rows(), "same-day order")
    check(dep("d1", as_of=5)["packages"][0]["version"] == "1.1.0", "as_of 5 later accepted")
    check(dep("d1")["packages"][0]["version"] == "1.1.0" and dep("d1")["last_scan_day"] == 5,
          "current")
    err(scan("d2", 10, libz="1.0.0"), 200)
    err(amend("A1", {"day": 10, "ranges": [R(None, "1.0.0")]}), 200)
    err(scan("d3", 10, libz="1.0.0"), 200)
    check(not [k for k in rows() if k[1] == "A1"], f"narrowed same day {rows()}")
    err(amend("A1", {"day": 10, "ranges": [R(None, "1.1.0")]}), 200)
    r = rows()
    check(r[("d2", "A1")]["opened_day"] == 10 and r[("d3", "A1")]["opened_day"] == 10, f"{r}")
    check(("d1", "A1") not in r, "d1 runs 1.1.0")


@chk
def known_validation():
    reset()
    tick(5)
    for route in ("/exposures", "/summary"):
        for p in ({"known": 3}, {"as_of": 3, "known": 2}, {"as_of": 3, "known": 6},
                  {"as_of": 3, "known": "x"}, {"as_of": 3, "known": -1},
                  {"as_of": 3, "known": "3.0"}, {"as_of": 3, "known": ""},
                  {"as_of": 6, "known": 6}, {"as_of": "x", "known": 4}):
            err(call("GET", route, OPS, params=p), 422, "validation_failed")
        for p in ({"as_of": 3, "known": 3}, {"as_of": 3, "known": 5}, {"as_of": 0, "known": 0},
                  {"as_of": 5, "known": 5}):
            err(call("GET", route, OPS, params=p), 200)
    err(call("GET", "/exposures", OPS, params={"limit": 0, "as_of": 3, "known": 4}), 422)
    err(call("GET", "/exposures", "tok-t1", params={"as_of": 3, "known": 4}), 200)


def known_world():
    """A fleet where much is learnt after day 5 about day 4. Returns the day-5 view."""
    reset()
    libz()
    err(scan("d3", 0, libz="1.0.0"), 200)            # d3 crit 1
    tick(5)
    err(scan("d2", 3, libz="1.0.0"), 200)            # late, but known by end of day 5
    view5 = (exposures(as_of=4), summary(as_of=4), exposures(as_of=5), summary(as_of=5))
    tick(6)
    err(scan("d1", 4, libz="1.0.0"), 200)            # late, learnt on day 6
    err(accept("d3", "A1", 20, 6), 201)
    err(flag("A1", 6, since=3), 200)
    err(amend("A1", {"day": 6, "severity": 95}), 200)
    err(rel("libz", "1.0.0", day=7), 409, "already_released")   # refusal: does not count
    err(scan("d2", 5, libz="9.9.9"), 409, "unknown_release")
    return view5


@chk
def known_view():
    view5 = known_world()
    check(exposures(as_of=4, known=5) == view5[0], f"known 5 as_of 4 {exposures(as_of=4, known=5)}"
          f" vs {view5[0]}")
    check(summary(as_of=4, known=5) == view5[1], f"{summary(as_of=4, known=5)} vs {view5[1]}")
    check(exposures(as_of=5, known=5) == view5[2] and summary(as_of=5, known=5) == view5[3],
          "known 5 as_of 5")
    check(sorted(e["deployment_id"] for e in view5[0]) == ["d2", "d3"], f"day-5 view {view5[0]}")
    check(all(not e["exploited"] and e["accepted_until"] is None and e["fix_by"] == e["opened_day"] + 90
              for e in view5[0]), f"day-5 view flags {view5[0]}")
    check(view5[1]["risk"] == 50 + 5 * 50, f"day-5 risk {view5[1]}")
    now4 = rows(as_of=4)
    check(sorted(k[0] for k in now4) == ["d1", "d2", "d3"], f"as known now {now4}")
    check(all(e["exploited"] and e["fix_by"] == e["opened_day"] + 90 and e["accepted_until"] is None
              for e in now4.values()), f"as_of 4 now: since 3, severity 50 on day 4 {now4}")
    check(summary(as_of=4)["risk"] == (3 + 5 + 1) * 50 * 10, f"{summary(as_of=4)}")
    check(exposures(as_of=4, known=6) == exposures(as_of=4), "known = highest equals now")
    n6 = rows(as_of=6, known=6)
    check(n6[("d3", "A1")]["accepted_until"] == 20 and n6[("d3", "A1")]["fix_by"] == 7
          and n6[("d1", "A1")]["fix_by"] == 11, f"as_of 6 {n6}")
    s6 = summary(as_of=6, known=6)
    check(s6["risk"] == (3 + 5) * 95 * 10 and s6["open_exposures"] == 3
          and s6["exploited_open"] == 3 and s6["overdue"] == 0, f"{s6}")
    tick(11)
    check(rows()[("d3", "A1")]["overdue"] is False, "accepted not overdue")
    check(rows()[("d1", "A1")]["overdue"] is False and rows()[("d2", "A1")]["overdue"] is True,
          f"d1 fix_by 11, d2 fix_by 10 at day 11: {rows()}")
    check(exposures(as_of=6, known=6) == exposures(as_of=6, known=8), "no request in 7..8")
    check(exposures(as_of=4, known=5) == view5[0], "known view stable after more requests")
    check(exposures("tok-t1", as_of=4, known=5) == [e for e in view5[0]
                                                    if e["deployment_id"] in ("d1", "d3")],
          "team scope with known")
    check(exposures(as_of=4, known=5, deployment_id="d2", limit=1) == [view5[0][0]], "params")


@chk
def accept_api():
    reset()
    libz()
    err(rel("libq", "1.0.0"), 201)
    err(adv("A2", "libq", [R(None, None)]), 201)
    err(scan("d1", 0, libz="1.0.0"), 200)
    err(scan("d2", 0, libz="1.0.0"), 200)
    a = err(accept("d1", "A1", 10, 1, token="tok-t1"), 201)
    check(a.get("acceptance", {}) and pick(a["acceptance"], "deployment_id", "advisory_id",
                                           "from", "until")
          == {"deployment_id": "d1", "advisory_id": "A1", "from": 1, "until": 10}, f"{a}")
    soft(set(a["acceptance"]) == {"deployment_id", "advisory_id", "from", "until"}, f"{a}")
    err(accept("d2", "A1", 5, 1), 201)
    err(accept("d2", "A1", 5, 1, token="tok-t1"), 404, "not_found")
    err(accept("d1", "A1", 5, 1, token="tok-t2"), 404, "not_found")
    err(accept("dX", "A1", 5, 1), 404, "not_found")
    err(accept("dX", "A1", 5, 1, token="tok-t1"), 404, "not_found")
    err(accept("d1", "A1", 5, 1, token=FEED), 403, "forbidden")
    err(accept("d1", "A1", 5, 1, token=SCAN), 403, "forbidden")
    err(accept("d1", "A1", 5, 1, token=None), 401, "unauthenticated")
    for b in ({"deployment_id": "d1", "advisory_id": "A1", "until": 0, "day": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "day": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "until": 5},
              {"advisory_id": "A1", "until": 5, "day": 1},
              {"deployment_id": "d1", "until": 5, "day": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": 1, "from": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "until": "5", "day": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "until": 5.5, "day": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "until": -1, "day": 1},
              {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": -1},
              {"deployment_id": "d 1", "advisory_id": "A1", "until": 5, "day": 1},
              {"deployment_id": "d1", "advisory_id": "A/1", "until": 5, "day": 1},
              {"deployment_id": 1, "advisory_id": "A1", "until": 5, "day": 1}, [], "x"):
        err(accept("d1", "A1", 0, 0, body=b), 422, "validation_failed")
    err(accept("d1", "A1", 2, 2, token="tok-t1"), 201)                # until == day
    err(accept("d1", "AX", 9, 2), 409, "not_exposed")
    err(accept("d1", "A2", 9, 2), 409, "not_exposed")
    err(scan("d2", 3, libz="1.1.0"), 200)
    err(accept("d2", "A1", 9, 3), 409, "not_exposed")
    err(accept("d1", "A1", 9, 3, key=None), 422, "validation_failed")
    k = accept("d1", "A1", 9, 3, key="AK1", token="tok-t1")
    err(k, 201)
    check(accept("d1", "A1", 9, 3, key="AK1", token="tok-t1") == k, "replay")
    err(accept("d1", "A1", 8, 3, key="AK1", token="tok-t1"), 409, "idempotency_key_reuse")
    tick(9)
    check(accept("d1", "A1", 9, 3, key="AK1", token="tok-t1") == k, "replay after stale")
    err(accept("d1", "A1", 12, 8), 409, "stale_time")
    nx = accept("d2", "A1", 12, 9, key="AK2")
    err(nx, 409, "not_exposed")
    err(scan("d2", 9, libz="1.0.0"), 200)
    check(accept("d2", "A1", 12, 9, key="AK2") == nx, "refusal replay")


@chk
def accept_effect():
    reset()
    libz(sev=95)
    err(scan("d1", 0, libz="1.0.0"), 200)            # crit 3, fix_by 7
    tick(9)
    check(rows()[("d1", "A1")]["overdue"] is True and summary()["risk"] == 3 * 95 * 5, "pre")
    err(accept("d1", "A1", 12, 9, token="tok-t1"), 201)
    e = rows()[("d1", "A1")]
    check(e["accepted_until"] == 12 and e["overdue"] is False and e["fix_by"] == 7, f"{e}")
    s = summary()
    check(s["risk"] == 0 and s["overdue"] == 0 and s["open_exposures"] == 1, f"{s}")
    e8 = rows(as_of=8)[("d1", "A1")]
    check(e8["accepted_until"] is None and e8["overdue"] is True, f"as_of 8 {e8}")
    check(summary(as_of=8)["risk"] == 3 * 95 * 5, "as_of 8 risk")
    check(exposures("tok-t1")[0]["accepted_until"] == 12, "team record")
    tick(10)
    err(accept("d1", "A1", 15, 10), 201)
    check(rows()[("d1", "A1")]["accepted_until"] == 15, "max until")
    err(accept("d1", "A1", 11, 10), 201)
    check(rows()[("d1", "A1")]["accepted_until"] == 15, "max until with lower")
    check(rows(as_of=9)[("d1", "A1")]["accepted_until"] == 12, "as_of 9")
    tick(13)
    check(rows()[("d1", "A1")]["accepted_until"] == 15, "day 13")
    tick(15)
    check(rows()[("d1", "A1")]["accepted_until"] == 15 and summary()["risk"] == 0, "until day")
    tick(16)
    e = rows()[("d1", "A1")]
    check(e["accepted_until"] is None and e["overdue"] is True
          and summary()["risk"] == 3 * 95 * 5, f"after until {e}")
    err(accept("d1", "A1", 30, 16), 201)
    err(scan("d1", 17, libz="1.1.0"), 200)
    err(scan("d1", 18, libz="1.0.0"), 200)
    err(flag("A1", 18), 200)
    e = rows()[("d1", "A1")]
    check(e["opened_day"] == 18 and e["accepted_until"] == 30 and e["exploited"], f"K9 {e}")
    s = summary()
    check(s["risk"] == 0 and s["exploited_open"] == 1 and s["overdue"] == 0, f"{s}")
    err(accept("d1", "A1", 40, 18), 201)
    check(rows()[("d1", "A1")]["accepted_until"] == 40, "new acceptance on reopened")
    check(rows(as_of=17) == {}, "as_of 17 closed")


@chk
def accept_plan():
    reset()
    libz()
    err(rel("libq", "1.0.0"), 201)
    err(rel("libq", "1.1.0"), 201)
    err(adv("A2", "libq", [R(None, "1.1.0")]), 201)
    err(scan("d1", 0, libq="1.0.0", libz="1.0.0"), 200)
    err(accept("d1", "A1", 10, 1), 201)
    p = err(call("POST", "/plans", OPS, {"day": 1, "slots": 5}), 201)["plan"]
    ups = {(u["deployment_id"], u["package"]) for u in p["upgrades"]}
    check(("d1", "libq") in ups, f"unaccepted exposure must be closed {p}")
    soft(("d1", "libz") not in ups, f"accepted exposure upgraded anyway (allowed): {p}")
    err(scan("d1", 2, libq="1.1.0", libz="1.0.0"), 200)
    p = err(call("POST", "/plans", OPS, {"day": 3, "slots": 5}), 201)["plan"]
    soft(p["upgrades"] == [], f"only accepted exposure open; plan {p}")
    p = err(call("POST", "/plans", OPS, {"day": 11, "slots": 5}), 201)["plan"]
    check(("d1", "libz") in {(u["deployment_id"], u["package"]) for u in p["upgrades"]},
          f"acceptance over: rule 4 requires libz {p}")


@chk
def failed_upgrade():
    reset()
    libz()
    err(scan("d1", 0, libz="1.0.0"), 200)
    p = err(call("POST", "/plans", OPS, {"day": 1, "slots": 1}), 201)["plan"]
    check([(u["deployment_id"], u["package"]) for u in p["upgrades"]] == [("d1", "libz")], f"{p}")
    tick(2)
    e = rows()[("d1", "A1")]
    check(e["version"] == "1.0.0" and e["opened_day"] == 0, f"failed upgrade: still open {e}")
    check(dep("d1")["packages"][0]["version"] == "1.0.0", "plan changed what runs")
    p = err(call("POST", "/plans", OPS, {"day": 2, "slots": 1}), 201)["plan"]
    check([(u["deployment_id"], u["package"]) for u in p["upgrades"]] == [("d1", "libz")],
          f"re-plan after failed upgrade {p}")


# ---- history, transfer, restart, stage-3 import ------------------------------------------

H4 = 12


def build_history4():
    reset()
    libz(sev=60)
    keys = {}
    err(scan("d3", 0, libz="1.0.0"), 200)
    keys["K1"] = scan("d1", 1, key="K1", libz="1.0.0")
    tick(3)
    keys["K2"] = amend("A1", {"day": 3, "ranges": [R(None, "1.2.0")]}, key="K2")
    err(scan("d2", 2, libz="1.1.0"), 200)                       # late
    keys["K3"] = accept("d3", "A1", 9, 4, key="K3", token="tok-t1")
    err(adv("A2", "libz", [R("1.1.0", "1.3.0")], sev=92, day=4), 201)
    err(scan("d1", 5, libz="1.1.0"), 200)
    keys["K4"] = call("POST", "/plans", OPS, {"day": 6, "slots": 2}, key="K4")
    err(amend("A1", {"day": 7, "severity": 20}), 200)
    keys["K5"] = flag("A2", 8, since=5, key="K5")
    err(scan("d3", 3, libz="1.2.0"), 200)                       # late, splits d3 history
    keys["K6"] = withdraw("A2", 9, key="K6")
    err(call("POST", "/deployments/d2/changes", OPS, {"day": 10, "criticality": 2}), 200)
    keys["K7"] = accept("d1", "A2", 11, 10, key="K7")            # refused: withdrawn
    tick(11)
    err(scan("d2", 9, libz="1.0.0"), 200)                       # late
    tick(H4)
    for k, v in keys.items():
        check(v[0] in (200, 201, 409), f"history {k} {v}")
    return keys


def history4():
    out = {}
    for as_of in range(H4 + 1):
        for known in range(as_of, H4 + 1):
            out[(as_of, known)] = (exposures(as_of=as_of, known=known),
                                   summary(as_of=as_of, known=known))
        out[as_of] = [dep(d, as_of=as_of) for d in ("d1", "d2", "d3")]
    out["adv"] = [advisory(a) for a in ("A1", "A2")]
    out["now"] = (exposures(), summary(), [dep(d) for d in ("d1", "d2", "d3")])
    return out


def replays4(keys):
    bodies = {
        "K1": lambda: scan("d1", 1, key="K1", libz="1.0.0"),
        "K2": lambda: amend("A1", {"day": 3, "ranges": [R(None, "1.2.0")]}, key="K2"),
        "K3": lambda: accept("d3", "A1", 9, 4, key="K3", token="tok-t1"),
        "K4": lambda: call("POST", "/plans", OPS, {"day": 6, "slots": 2}, key="K4"),
        "K5": lambda: flag("A2", 8, since=5, key="K5"),
        "K6": lambda: withdraw("A2", 9, key="K6"),
        "K7": lambda: accept("d1", "A2", 11, 10, key="K7"),
    }
    for k, f in bodies.items():
        check(f() == keys[k], f"replay {k} differs")


@chk
def history_sanity():
    keys = build_history4()
    check(keys["K7"][0] == 409, f"K7 {keys['K7']}")
    r = rows()
    check(("d2", "A1") in r and r[("d2", "A1")]["opened_day"] == 3
          and r[("d2", "A1")]["version"] == "1.0.0", f"d2 continuous from amendment day 3 {r}")
    check(sorted(k for k in rows(as_of=2, known=2)) == [("d1", "A1"), ("d3", "A1")], "known 2")
    # d3: 1.0.0 day0..2 covered by A1; late scan day 3 -> 1.2.0 not covered by A1 [None,1.2.0)
    check(("d3", "A1") not in r and rows(as_of=2)[("d3", "A1")]["accepted_until"] is None, f"{r}")
    check(rows(as_of=3, known=7).get(("d3", "A1")) is not None, "d3 known 7 before late scan")
    check(rows(as_of=4, known=7)[("d3", "A1")]["accepted_until"] == 9, "acceptance in known 7")
    a2 = rows(as_of=6)
    check(a2[("d1", "A2")]["exploited"] and a2[("d1", "A2")]["fix_by"] == 5 + 7, f"{a2}")
    check(not rows(as_of=6, known=7)[("d1", "A2")]["exploited"], "flag learnt on day 8")


@chk
def transfer_s4():
    keys = build_history4()
    snap = history4()
    s_, doc = call("GET", "/_test/export")
    check(s_ == 200, f"export {s_}")
    reset()
    s_, d = call("POST", "/_test/import", body=doc, key=None)
    check(s_ == 204, f"import {s_} {str(d)[:200]}")
    after = history4()
    bad = [k for k in snap if snap[k] != after[k]]
    check(not bad, f"history differs after export/import at {bad[:5]}")
    replays4(keys)
    tick(26)
    err(scan("d1", 11, libz="1.0.0"), 409, "stale_time")
    err(scan("d1", 12, libz="1.2.0"), 200)                       # late window survives


@chk
def restart_s4():
    if not CONTAINER:
        print("    restart_s4: SKIPPED (no --container)")
        return
    import subprocess
    import time
    import httpx
    keys = build_history4()
    snap = history4()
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
    after = history4()
    bad = [k for k in snap if snap[k] != after[k]]
    check(not bad, f"history lost on kill -9 at {bad[:5]}")
    replays4(keys)


@chk
def upgrade_import_s3():
    if not S3_BASE:
        print("    upgrade_import_s3: SKIPPED (no --s3-base)")
        return
    s4 = c1.BASE
    c1.BASE, c1._local = S3_BASE, None
    keys = {}
    try:
        reset()
        for v in ("1.0.0", "1.1.0", "1.2.0"):
            err(rel("libz", v), 201)
        keys["P1"] = call("POST", "/advisories", FEED, {
            "advisory_id": "A1", "package": "libz", "ranges": [R(None, "1.1.0")],
            "severity": 75, "likelihood": 10, "day": 0}, key="P1")
        err(scan("d1", 0, libz="1.0.0"), 200)
        err(scan("d3", 1, libz="1.0.0"), 200)
        keys["P2"] = call("POST", "/advisories/A1/exploited", FEED, {"day": 2}, key="P2")
        keys["P3"] = call("POST", "/plans", OPS, {"day": 3, "slots": 1}, key="P3")
        err(scan("d1", 4, libz="1.1.0"), 200)
        keys["P4"] = call("POST", "/advisories/A1/exploited", FEED, {"day": 4}, key="P4")
        s3_hist = {d: (exposures(as_of=d), summary(as_of=d),
                       [dep(x, as_of=d) for x in ("d1", "d2", "d3")]) for d in range(5)}
        s_, doc = call("GET", "/_test/export")
        check(s_ == 200, f"s3 export {s_}")
    finally:
        c1.BASE, c1._local = s4, None
    check(keys["P4"][0] == 409, f"P4 {keys['P4']}")
    reset()
    s_, d = call("POST", "/_test/import", body=doc, key=None)
    check(s_ == 204, f"stage-4 import of stage-3 export -> {s_} {str(d)[:200]}")
    check(call("POST", "/advisories", FEED, {
        "advisory_id": "A1", "package": "libz", "ranges": [R(None, "1.1.0")],
        "severity": 75, "likelihood": 10, "day": 0}, key="P1") == keys["P1"],
        "stage-3 advisory response not repeated exactly")
    check(call("POST", "/advisories/A1/exploited", FEED, {"day": 2}, key="P2") == keys["P2"],
          "flag replay")
    check(call("POST", "/plans", OPS, {"day": 3, "slots": 1}, key="P3") == keys["P3"], "plan")
    check(call("POST", "/advisories/A1/exploited", FEED, {"day": 4}, key="P4") == keys["P4"],
          "refusal replay")
    a = advisory("A1")
    check(a.get("amended_day", "x") is None and a.get("withdrawn_day", "x") is None
          and a["exploited_day"] == 2, f"imported advisory {a}")

    def strip(ex):
        check(all(e.get("accepted_until", "x") is None for e in ex), f"accepted_until {ex}")
        return [{k: v for k, v in e.items() if k != "accepted_until"} for e in ex]
    for day, (ex, su, deps) in s3_hist.items():
        check(strip(exposures(as_of=day)) == ex, f"as_of {day} exposures differ after import")
        check(summary(as_of=day) == su, f"as_of {day} summary {summary(as_of=day)} vs {su}")
        check([dep(x, as_of=day) for x in ("d1", "d2", "d3")] == deps, f"as_of {day} deps")
    err(scan("d2", 3, libz="1.0.0"), 409, "stale_time")
    err(scan("d2", 0), 409, "stale_time")
    for p in ({"as_of": 1, "known": 3}, {"as_of": 0, "known": 0}, {"as_of": 3, "known": 3}):
        err(call("GET", "/exposures", OPS, params=p), 422, "validation_failed")
        err(call("GET", "/summary", OPS, params=p), 422, "validation_failed")
    check(strip(exposures(as_of=1, known=4)) == s3_hist[1][0], "known = H after import")
    err(scan("d2", 4, libz="1.0.0"), 200)
    err(amend("A1", {"day": 5, "severity": 95}), 200)
    err(accept("d3", "A1", 9, 5, token="tok-t1"), 201)
    r = rows()
    check(r[("d2", "A1")]["fix_by"] == 4 + 7 and r[("d3", "A1")]["accepted_until"] == 9, f"{r}")
    err(scan("d2", 4, libz="1.1.0"), 200)                        # late window from day 4 ok
    check(("d2", "A1") not in rows(), "late scan after import within window")
    err(scan("d2", 3, libz="1.1.0"), 409, "stale_time")


def main():
    global S3_BASE, CONTAINER
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--s3-base")
    ap.add_argument("--only")
    ap.add_argument("--container")
    a = ap.parse_args()
    CONTAINER = a.container
    c1.BASE = a.base.rstrip("/")
    S3_BASE = a.s3_base.rstrip("/") if a.s3_base else None
    only = set(a.only.split(",")) if a.only else None
    passed = failed = 0
    for fn in CHECKS:
        if only and fn.__name__ not in only:
            continue
        try:
            fn()
            passed += 1
            print(f"PASS {fn.__name__}", flush=True)
        except Fail as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}", flush=True)
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}", flush=True)
            traceback.print_exc(limit=3)
    print(f"RESULT passed={passed} failed={failed} soft={len(c1.SOFT)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
