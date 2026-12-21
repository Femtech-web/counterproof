"""Verifier-authored independent checks for Exposure stage 1.

Runs from outside the service against a base URL:
    python check_s1.py --base http://127.0.0.1:PORT [--container NAME] [--only a,b]
`--container` enables the kill -9 restart check (docker kill / docker start).
Needs httpx (the kit venv has it). Prints one line per check and a PASS/FAIL count.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import itertools
import json
import random
import subprocess
import sys
import time
import traceback
import uuid

import httpx

FEED, SCAN, OPS = "feed-tok", "scan-tok", "ops-tok"
BASE = ""
CONTAINER = None
STRIP_PLAIN = False
_local = None


def _strip(x):
    """Stage-2 regression: drop `"ecosystem": "plain"` so stage-1 shapes compare equal."""
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if not (k == "ecosystem" and v == "plain")}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def client():
    global _local
    if _local is None:
        _local = httpx.Client(base_url=BASE, timeout=10)
    return _local


class Fail(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise Fail(msg)


SOFT = []


def soft(cond, msg):
    """An interpretation the spec does not settle beyond doubt: recorded, never a failure."""
    if not cond:
        SOFT.append(msg)
        print(f"    SOFT: {msg}")


def call(method, path, token=None, body=None, key="auto", raw=None, params=None, c=None,
         limit=1.0):
    headers = {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if method == "POST" and key is not None:
        headers["Idempotency-Key"] = uuid.uuid4().hex if key == "auto" else key
    kw = {}
    if raw is not None:
        kw["content"] = raw
        headers["Content-Type"] = "application/json"
    elif body is not None:
        kw["json"] = body
    t0 = time.monotonic()
    r = (c or client()).request(method, path, headers=headers, params=params, **kw)
    dt = time.monotonic() - t0
    if not path.startswith("/_test/"):
        check(dt < limit, f"{method} {path} took {dt:.3f}s (> {limit}s)")
    try:
        data = r.json() if r.content else None
    except ValueError:
        data = r.text
    if STRIP_PLAIN:
        data = _strip(data)
    return r.status_code, data


def err(resp, status, code=None):
    s, d = resp
    check(s == status, f"expected {status} {code or ''}, got {s} {str(d)[:300]}")
    if status >= 400:
        check(isinstance(d, dict) and isinstance(d.get("error"), dict)
              and isinstance(d["error"].get("code"), str)
              and isinstance(d["error"].get("message"), str),
              f"bad error envelope: {str(d)[:200]}")
        if code:
            check(d["error"]["code"] == code, f"expected code {code}, got {d['error']['code']}")
    return d


def fleet(n=3, teams=2, windows=None, crit=None):
    tids = [f"t{i + 1}" for i in range(teams)]
    wins = windows or [[0], [0, 3], [0, 1, 2, 3, 4, 5, 6]]
    crits = crit or [3, 5, 1]
    return {
        "teams": [{"team_id": t, "token": f"tok-{t}"} for t in tids],
        "deployments": [{"deployment_id": f"d{i + 1}", "team_id": tids[i % teams],
                         "criticality": crits[i % len(crits)],
                         "windows": list(wins[i % len(wins)])} for i in range(n)],
        "feed_token": FEED, "scanner_token": SCAN, "ops_token": OPS,
    }


def reset(body=None):
    s, d = call("POST", "/_test/reset", body=body or fleet(), key=None)
    check(s == 204, f"reset -> {s} {d}")


def rel(pkg, ver, day=0, key="auto"):
    return call("POST", "/releases", FEED, {"package": pkg, "version": ver, "day": day}, key)


def adv(aid, pkg, ranges, sev=75, lik=100, day=0, key="auto"):
    return call("POST", "/advisories", FEED, {"advisory_id": aid, "package": pkg,
                                             "ranges": ranges, "severity": sev,
                                             "likelihood": lik, "day": day}, key)


def scan(dep, day, key="auto", **pk):
    return call("POST", f"/deployments/{dep}/scans", SCAN,
                {"day": day, "packages": [{"package": p, "version": v}
                                          for p, v in pk.items()]}, key)


def scanl(dep, day, pairs, key="auto"):
    return call("POST", f"/deployments/{dep}/scans", SCAN,
                {"day": day, "packages": [{"package": p, "version": v} for p, v in pairs]},
                key)


def exposures(token=OPS, **params):
    out, after = [], None
    while True:
        p = dict(params)
        p.setdefault("limit", 500)
        if after:
            p["after"] = after
        d = err(call("GET", "/exposures", token, params=p), 200)
        out += d["exposures"]
        if not d["has_more"]:
            return out
        check(d["exposures"], "has_more true with empty page")
        last = d["exposures"][-1]
        after = f"{last['deployment_id']}/{last['advisory_id']}"


def summary():
    return err(call("GET", "/summary", OPS), 200)


R = lambda i, f: {"introduced": i, "fixed": f}  # noqa: E731

# --------------------------------------------------------------------------------------
CHECKS = []


def chk(fn):
    CHECKS.append(fn)
    return fn


@chk
def health():
    err(call("GET", "/health"), 200)


@chk
def authz():
    reset()
    err(rel("libz", "1.0.0"), 201)
    # missing / unknown token
    err(call("POST", "/releases", None, {"package": "a", "version": "1.0.0", "day": 0}), 401,
        "unauthenticated")
    err(call("POST", "/releases", "nope", {"package": "a", "version": "1.0.0", "day": 0}), 401,
        "unauthenticated")
    err(call("GET", "/summary", None), 401, "unauthenticated")
    err(call("GET", "/exposures", "nope"), 401, "unauthenticated")
    err(call("GET", "/deployments/d1", None), 401)
    # wrong caller -> 403
    for tok in (SCAN, OPS, "tok-t1"):
        err(call("POST", "/releases", tok, {"package": "a", "version": "1.0.0", "day": 0}),
            403, "forbidden")
        err(call("POST", "/advisories", tok, {"advisory_id": "X", "package": "a",
                                              "ranges": [R(None, None)], "severity": 1,
                                              "likelihood": 1, "day": 0}), 403, "forbidden")
    for tok in (FEED, OPS, "tok-t1"):
        err(call("POST", "/deployments/d1/scans", tok, {"day": 0, "packages": []}), 403,
            "forbidden")
    for tok in (FEED, SCAN, "tok-t1"):
        err(call("POST", "/plans", tok, {"day": 0, "slots": 1}), 403, "forbidden")
        err(call("POST", "/deployments/d1/changes", tok, {"day": 0, "criticality": 2}), 403)
        err(call("POST", "/tokens", tok, {"team_id": "t1", "token": "zz", "day": 0}), 403)
        err(call("GET", "/summary", tok), 403, "forbidden")
    for tok in (FEED, SCAN):
        err(call("GET", "/deployments/d1", tok), 403, "forbidden")
        err(call("GET", "/exposures", tok), 403, "forbidden")
    err(adv("A1", "libz", [R(None, None)]), 201)
    for tok in (FEED, SCAN, "tok-t1"):
        err(call("GET", "/advisories/A1", tok), 403, "forbidden")
    for tok in (SCAN, OPS, "tok-t1"):
        err(call("POST", "/advisories/A1/exploited", tok, {"day": 0}), 403, "forbidden")
    # 401 before 404 / 422; 403 before 404
    err(call("POST", "/deployments/dX/scans", None, {"bad": 1}), 401)
    err(call("POST", "/deployments/dX/scans", FEED, {"bad": 1}), 403)
    err(call("GET", "/advisories/AX", FEED), 403)


@chk
def team_scope():
    reset()
    err(call("GET", "/deployments/d1", "tok-t1"), 200)
    err(call("GET", "/deployments/d2", "tok-t1"), 404, "not_found")
    err(call("GET", "/deployments/d1", "tok-t2"), 404, "not_found")
    err(call("GET", "/deployments/dX", "tok-t1"), 404, "not_found")
    err(call("GET", "/deployments/dX", OPS), 404, "not_found")
    err(rel("libz", "1.0.0"), 201)
    err(adv("A1", "libz", [R(None, None)]), 201)
    for d in ("d1", "d2", "d3"):
        err(scan(d, 0, libz="1.0.0"), 200)
    t1 = exposures("tok-t1")
    check({e["deployment_id"] for e in t1} == {"d1", "d3"}, f"t1 sees {t1}")
    t2 = exposures("tok-t2")
    check({e["deployment_id"] for e in t2} == {"d2"}, f"t2 sees {t2}")
    err(call("GET", "/exposures", "tok-t2", params={"deployment_id": "d1"}), 404, "not_found")
    err(call("GET", "/exposures", "tok-t2", params={"deployment_id": "dX"}), 404)
    err(call("GET", "/exposures", OPS, params={"deployment_id": "dX"}), 404)
    e = exposures(OPS, deployment_id="d2")
    check([x["deployment_id"] for x in e] == ["d2"], f"filter {e}")
    check(len(exposures(OPS)) == 3, "ops sees all")


@chk
def versions():
    reset()
    bad = ["01.0.0", "1.0", "1.0.0.0", "1.0.0-rc1", " 1.0.0", "1.0.0 ", "1234567890.0.0",
           "+1.0.0", "1.0.0\n", "1..0", "a.b.c", "", "1.00.0", "1.0.-1", "v1.0.0",
           "1.0.0\u0000", "0x1.0.0"]
    s_, _ = rel("libz", "\u0661.0.0")
    soft(s_ == 422, f"arabic-indic digit version -> {s_}")
    for v in bad:
        err(rel("libz", v), 422, "validation_failed")
    for v in (100, 1.0, None, ["1.0.0"], {"v": 1}):
        err(rel("libz", v), 422, "validation_failed")
    for v in ("0.0.0", "999999999.999999999.999999999", "10.20.30"):
        err(rel("libz", v), 201)
    err(rel("libz", "0.0.0"), 409, "already_released")
    # bad versions inside ranges / scans
    err(adv("A1", "libz", [R("01.0.0", None)]), 422)
    err(adv("A1", "libz", [R(None, "1.0")]), 422)
    err(scan("d1", 0, libz="1.0"), 422)


@chk
def numeric_compare():
    reset()
    for v in ("1.9.0", "1.10.0", "1.2.0"):
        err(rel("libz", v), 201)
    err(adv("A1", "libz", [R("1.2.0", "1.10.0")], sev=95), 201)
    err(scan("d3", 0, libz="1.9.0"), 200)
    ex = exposures()
    check(len(ex) == 1 and ex[0]["version"] == "1.9.0", f"1.9.0 inside [1.2.0,1.10.0): {ex}")
    check(ex[0]["fix_by"] == 7, f"sev 95 fix_by {ex[0]}")
    p = err(call("POST", "/plans", OPS, {"day": 0, "slots": 5}), 201)["plan"]
    check(p["upgrades"] == [{"deployment_id": "d3", "package": "libz", "version": "1.10.0"}]
          or [{k: u[k] for k in ("deployment_id", "package", "version")} for u in p["upgrades"]]
          == [{"deployment_id": "d3", "package": "libz", "version": "1.10.0"}],
          f"plan {p}")


@chk
def ranges():
    reset()
    for v in ("1.0.0", "1.1.0", "1.2.0", "2.0.0"):
        err(rel("libz", v), 201)
    err(adv("B1", "libz", [R("1.0.0", "1.0.0")]), 422, "validation_failed")
    err(adv("B1", "libz", [R("1.2.0", "1.0.0")]), 422, "validation_failed")
    err(adv("B1", "libz", [{"introduced": "1.0.0"}]), 422)
    err(adv("B1", "libz", [{"introduced": "1.0.0", "fixed": None, "x": 1}]), 422)
    err(adv("B1", "libz", []), 422)
    err(adv("B1", "libz", [R(None, None)] * 11), 422)
    err(adv("B1", "libz", R(None, None)), 422)
    err(adv("B1", "libz", [R(None, None)] * 10, sev=0), 201)  # 10 ok, sev 0 ok
    # introduced inclusive, fixed exclusive
    err(adv("A1", "libz", [R("1.1.0", "2.0.0")], sev=50), 201)
    err(scan("d1", 0, libz="1.1.0"), 200)
    err(scan("d2", 0, libz="2.0.0"), 200)
    err(scan("d3", 0, libz="1.0.0"), 200)
    ex = {(e["deployment_id"], e["advisory_id"]) for e in exposures()}
    want = {("d1", "A1"), ("d1", "B1"), ("d2", "B1"), ("d3", "B1")}
    check(ex == want, f"got {sorted(ex)} want {sorted(want)}")
    # null introduced / null fixed
    err(adv("C1", "libz", [R(None, "1.1.0")]), 201)
    err(adv("C2", "libz", [R("2.0.0", None)]), 201)
    ex = {(e["deployment_id"], e["advisory_id"]) for e in exposures()}
    check(("d3", "C1") in ex and ("d1", "C1") not in ex, f"null introduced {sorted(ex)}")
    check(("d2", "C2") in ex and ("d1", "C2") not in ex, f"null fixed {sorted(ex)}")
    # multiple ranges
    err(adv("M1", "libz", [R("1.0.0", "1.1.0"), R("2.0.0", None)]), 201)
    ex = {(e["deployment_id"], e["advisory_id"]) for e in exposures()}
    check(("d3", "M1") in ex and ("d2", "M1") in ex and ("d1", "M1") not in ex, "multi range")


@chk
def names():
    reset()
    for p in ("Libz", "-libz", "", "a" * 65, "lib_z", "lib.z", "lib z", 5):
        err(rel(p, "1.0.0"), 422, "validation_failed")
    err(rel("a" * 64, "1.0.0"), 201)
    err(rel("0-x", "1.0.0"), 201)
    for a in ("A/1", "", "a" * 65, "A 1", "A#1", 7):
        err(adv(a, "libz", [R(None, None)]), 422, "validation_failed")
    err(adv("a" * 64, "libz", [R(None, None)]), 201)
    err(adv("A_.:-1", "libz", [R(None, None)]), 201)
    err(adv("X1", "Libz", [R(None, None)]), 422)


@chk
def day_validation():
    reset()
    s_, _ = call("POST", "/releases", FEED, {"package": "a", "version": "1.0.0", "day": 1.0})
    soft(s_ == 422, f"day 1.0 (float) -> {s_}, expected 422")
    for d in (-1, 1.5, True, "3", None):
        err(call("POST", "/releases", FEED, {"package": "a", "version": "1.0.0", "day": d}),
            422, "validation_failed")
    err(call("POST", "/releases", FEED, {"package": "a", "version": "1.0.0"}), 422)
    err(call("POST", "/plans", OPS, {"slots": 1}), 422)
    err(call("POST", "/deployments/d1/scans", SCAN, {"packages": []}), 422)
    err(call("POST", "/advisories/AX/exploited", FEED, {}), 404)  # path id first
    # large day ok
    err(call("POST", "/releases", FEED, {"package": "a", "version": "1.0.0", "day": 10**6}),
        201)


@chk
def stale():
    reset()
    err(rel("libz", "1.0.0", day=5), 201)
    err(rel("libz", "1.1.0", day=4), 409, "stale_time")
    err(rel("libz", "1.1.0", day=5), 201)  # proves 1.1.0 not created by stale
    for path, tok, body in (
            ("/advisories", FEED, {"advisory_id": "A1", "package": "libz",
                                   "ranges": [R(None, None)], "severity": 1,
                                   "likelihood": 1, "day": 3}),
            ("/deployments/d1/scans", SCAN, {"day": 3, "packages": []}),
            ("/deployments/d1/changes", OPS, {"day": 3, "criticality": 2}),
            ("/plans", OPS, {"day": 3, "slots": 1}),
            ("/tokens", OPS, {"team_id": "t1", "token": "new", "day": 3})):
        err(call("POST", path, tok, body), 409, "stale_time")
    err(call("GET", "/advisories/A1", OPS), 404)
    d = err(call("GET", "/deployments/d1", OPS), 200)["deployment"]
    check(d["criticality"] == 3 and d["last_scan_day"] is None, f"stale changed {d}")
    err(call("GET", "/deployments/d1", "tok-t1"), 200)  # token not rotated
    check(summary()["day"] == 5, "summary day 5")
    # stale beats state errors (409 already_released at stale day still stale_time)
    err(rel("libz", "1.0.0", day=4), 409, "stale_time")
    # 422 beats stale
    err(rel("libz", "bad", day=4), 422)
    # 404 beats stale
    err(call("POST", "/deployments/dX/scans", SCAN, {"day": 0, "packages": []}), 404)


@chk
def stale_refusal():
    reset()
    err(rel("libz", "1.0.0", day=2), 201)
    err(rel("libz", "1.0.0", day=9), 409, "already_released")
    check(summary()["day"] == 2, f"refusal raised day: {summary()}")
    err(scan("d1", 9, libz="9.9.9"), 409, "unknown_release")
    err(call("POST", "/plans", OPS, {"day": 9, "slots": 1001}), 422)
    check(summary()["day"] == 2, "422/409 raised day")
    err(rel("libz", "1.1.0", day=8), 201)
    check(summary()["day"] == 8, "day rose to 8")


@chk
def unknown_fields():
    reset()
    err(call("POST", "/releases", FEED, {"package": "a", "version": "1.0.0", "day": 0,
                                         "x": 1}), 422, "validation_failed")
    err(call("POST", "/releases", FEED, raw=b"{not json"), 422, "validation_failed")
    err(call("POST", "/releases", FEED, raw=b"[1,2]"), 422)
    err(call("POST", "/releases", FEED, raw=b"null"), 422)
    err(call("POST", "/releases", FEED, raw=b""), 422)
    err(rel("a", "1.0.0"), 201)
    err(call("POST", "/deployments/d1/scans", SCAN,
             {"day": 0, "packages": [{"package": "a", "version": "1.0.0", "extra": 1}]}), 422)
    err(call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": [{"package": "a"}]}),
        422)
    err(call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": {"a": "1.0.0"}}),
        422)
    err(call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": [["a", "1.0.0"]]}),
        422)
    err(call("POST", "/plans", OPS, {"day": 0, "slots": 1, "x": None}), 422)
    err(call("POST", "/deployments/d1/changes", OPS, {"day": 0, "criticality": 2, "y": 1}), 422)
    err(call("POST", "/advisories", FEED, {"advisory_id": "A", "package": "a",
                                           "ranges": [R(None, None)], "severity": 1,
                                           "likelihood": 1, "day": 0, "z": 0}), 422)
    err(call("POST", "/advisories", FEED, {"advisory_id": "A", "package": "a",
                                           "ranges": [R(None, None)], "severity": 1,
                                           "day": 0}), 422)
    err(adv("A1", "a", [R(None, None)]), 201)
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 0, "q": 1}), 422)
    d = err(call("GET", "/deployments/d1", OPS), 200)["deployment"]
    check(d["packages"] == [] and d["last_scan_day"] is None, f"rejected scan applied {d}")


@chk
def not_found():
    reset()
    err(call("POST", "/deployments/dX/scans", SCAN, {"day": 0, "packages": []}), 404,
        "not_found")
    err(call("POST", "/deployments/dX/changes", OPS, {"day": 0, "criticality": 1}), 404)
    err(call("GET", "/advisories/AX", OPS), 404, "not_found")
    err(call("POST", "/advisories/AX/exploited", FEED, {"day": 0}), 404, "not_found")
    # 404 path id before 422 body
    err(call("POST", "/deployments/dX/scans", SCAN, {"bogus": 1}), 404)
    err(call("POST", "/advisories/AX/exploited", FEED, {"day": -5}), 404)


@chk
def releases():
    reset()
    d = err(rel("libz", "1.2.0", day=0), 201)
    check(d == {"release": {"package": "libz", "version": "1.2.0", "day": 0}}, f"{d}")
    err(rel("libz", "1.2.0", day=1), 409, "already_released")
    err(rel("libz2", "1.2.0", day=1), 201)


@chk
def advisories():
    reset()
    for k, v in (("severity", 101), ("severity", -1), ("severity", 5.5), ("severity", True),
                 ("likelihood", 1001), ("likelihood", -1), ("likelihood", "1")):
        body = {"advisory_id": "A1", "package": "libz", "ranges": [R(None, None)],
                "severity": 1, "likelihood": 1, "day": 0, k: v}
        err(call("POST", "/advisories", FEED, body), 422, "validation_failed")
    d = err(adv("A1", "libz", [R("1.0.0", "1.2.0")], sev=100, lik=1000, day=3), 201)
    want = {"advisory": {"advisory_id": "A1", "package": "libz",
                         "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                         "severity": 100, "likelihood": 1000, "published_day": 3,
                         "exploited_day": None}}
    check(d == want, f"advisory {d}")
    err(adv("A1", "other", [R(None, None)], day=3), 409, "already_exists")
    g = err(call("GET", "/advisories/A1", OPS), 200)
    check(g == want, f"get {g}")
    x = err(call("POST", "/advisories/A1/exploited", FEED, {"day": 9}), 200)
    check(x["advisory"]["exploited_day"] == 9 and x["advisory"]["published_day"] == 3, f"{x}")
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 10}), 409, "already_exploited")
    check(err(call("GET", "/advisories/A1", OPS), 200)["advisory"]["exploited_day"] == 9, "x")


@chk
def scans():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("abc", "2.0.0"), 201)
    err(scanl("d1", 0, [("libz", "1.0.0"), ("libz", "1.0.0")]), 422, "validation_failed")
    err(scanl("d1", 0, [("libz", "1.0.0"), ("libz", "2.0.0")]), 422)
    err(scan("d1", 0, libz="1.1.0"), 409, "unknown_release")
    err(scan("d1", 0, nope="1.0.0"), 409, "unknown_release")
    d = err(scanl("d1", 1, [("libz", "1.0.0"), ("abc", "2.0.0")]), 200)["deployment"]
    check(d["packages"] == [{"package": "abc", "version": "2.0.0"},
                            {"package": "libz", "version": "1.0.0"}], f"order {d}")
    check(d["last_scan_day"] == 1, f"{d}")
    d = err(scanl("d1", 2, []), 200)["deployment"]
    check(d["packages"] == [] and d["last_scan_day"] == 2, f"empty scan {d}")


@chk
def deployment_record():
    reset()
    d = err(call("GET", "/deployments/d2", OPS), 200)
    check(d == {"deployment": {"deployment_id": "d2", "team_id": "t2", "criticality": 5,
                               "windows": [0, 3], "packages": [], "last_scan_day": None}},
          f"{d}")
    s = summary()
    check(s == {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0},
          f"summary {s}")


@chk
def changes():
    reset()
    err(call("POST", "/deployments/d1/changes", OPS, {"day": 1}), 422, "validation_failed")
    for body in ({"day": 1, "criticality": 0}, {"day": 1, "criticality": 6},
                 {"day": 1, "windows": []},
                 {"day": 1, "windows": [1, 1]}, {"day": 1, "windows": [7]},
                 {"day": 1, "windows": [-1]}, {"day": 1, "windows": "1"},
                 {"day": 1, "criticality": None}, {"day": 1, "windows": None}):
        err(call("POST", "/deployments/d1/changes", OPS, body), 422, "validation_failed")
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "2.0.0"), 201)
    err(adv("A1", "libz", [R(None, "2.0.0")], sev=80), 201)  # fix_by +30
    err(scan("d1", 0, libz="1.0.0"), 200)
    e0 = exposures()[0]
    check(summary()["risk"] == 3 * 80, "risk crit 3")
    d = err(call("POST", "/deployments/d1/changes", OPS,
                 {"day": 2, "criticality": 5, "windows": [2, 4]}), 200)["deployment"]
    check(d["criticality"] == 5 and sorted(d["windows"]) == [2, 4], f"{d}")
    check(summary()["risk"] == 5 * 80, f"risk after change {summary()}")
    e1 = exposures()[0]
    check(e1["fix_by"] == e0["fix_by"] == 30 and e1["opened_day"] == 0, f"fix_by moved {e1}")
    # windows: day 7 (mod 0) d1 no longer eligible; day 9 (mod 2) eligible
    p = err(call("POST", "/plans", OPS, {"day": 7, "slots": 5}), 201)["plan"]
    check(p["upgrades"] == [], f"d1 planned outside new windows {p}")
    p = err(call("POST", "/plans", OPS, {"day": 9, "slots": 5}), 201)["plan"]
    check(len(p["upgrades"]) == 1 and p["upgrades"][0]["deployment_id"] == "d1", f"{p}")
    d = err(call("POST", "/deployments/d1/changes", OPS, {"day": 9, "windows": [6]}),
            200)["deployment"]
    check(d["criticality"] == 5 and d["windows"] == [6], f"partial change {d}")


@chk
def plan_no_effect():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.2.0"), 201)
    err(adv("A1", "libz", [R("1.0.0", "1.2.0")]), 201)
    err(scan("d1", 0, libz="1.0.0"), 200)
    before = err(call("GET", "/deployments/d1", OPS), 200)
    p = err(call("POST", "/plans", OPS, {"day": 0, "slots": 3}), 201)
    check(p["plan"]["day"] == 0 and p["plan"]["slots"] == 3, f"{p}")
    check(len(p["plan"]["upgrades"]) == 1, f"{p}")
    check(err(call("GET", "/deployments/d1", OPS), 200) == before, "plan changed deployment")
    check(len(exposures()) == 1, "plan closed exposure")


@chk
def plan_validation():
    reset()
    for s in (-1, 1001, 1.5, True, "1", None):
        err(call("POST", "/plans", OPS, {"day": 0, "slots": s}), 422, "validation_failed")
    p = err(call("POST", "/plans", OPS, {"day": 0, "slots": 0}), 201)["plan"]
    check(p == {"day": 0, "slots": 0, "upgrades": []}, f"{p}")
    err(call("POST", "/plans", OPS, {"day": 0, "slots": 5}), 409, "already_planned")
    err(call("POST", "/plans", OPS, {"day": 1, "slots": 1000}), 201)


@chk
def plan_windows():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.2.0"), 201)
    err(adv("A1", "libz", [R("1.0.0", "1.2.0")]), 201)
    err(scan("d1", 0, libz="1.0.0"), 200)  # windows [0]
    p = err(call("POST", "/plans", OPS, {"day": 8, "slots": 5}), 201)["plan"]
    check(p["upgrades"] == [], f"day 8 planned d1 {p}")
    p = err(call("POST", "/plans", OPS, {"day": 14, "slots": 5}), 201)["plan"]
    check(len(p["upgrades"]) == 1, f"day 14 {p}")


@chk
def fix_by():
    want = {100: 7, 90: 7, 89: 30, 70: 30, 69: 90, 40: 90, 39: 180, 0: 180}
    reset()
    err(rel("libz", "1.0.0", day=5), 201)
    for i, sev in enumerate(want):
        err(adv(f"A{i}", "libz", [R(None, None)], sev=sev, day=5), 201)
    err(scan("d1", 6, libz="1.0.0"), 200)
    for e in exposures():
        sev = list(want)[int(e["advisory_id"][1:])]
        check(e["opened_day"] == 6 and e["fix_by"] == 6 + want[sev], f"sev {sev}: {e}")
    # opening through publication
    err(adv("P1", "libz", [R(None, None)], sev=95, day=8), 201)
    e = [x for x in exposures() if x["advisory_id"] == "P1"]
    check(len(e) == 1 and e[0]["opened_day"] == 8 and e[0]["fix_by"] == 15, f"pub open {e}")


@chk
def exposure_lifecycle():
    reset()
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        err(rel("libz", v), 201)
    err(adv("A1", "libz", [R("1.0.0", "1.2.0")], sev=95), 201)
    err(scan("d1", 1, libz="1.0.0"), 200)
    e = exposures()
    check(len(e) == 1 and e[0]["opened_day"] == 1 and e[0]["fix_by"] == 8, f"{e}")
    # stays in range: same exposure, new version (I2)
    err(scan("d1", 3, libz="1.1.0"), 200)
    e = exposures()
    check(len(e) == 1 and e[0]["opened_day"] == 1 and e[0]["fix_by"] == 8
          and e[0]["version"] == "1.1.0", f"in-range move {e}")
    # rescan same content: unchanged
    err(scan("d1", 4, libz="1.1.0"), 200)
    check(exposures()[0]["opened_day"] == 1, "rescan reopened")
    # close
    err(scan("d1", 5, libz="1.2.0"), 200)
    check(exposures() == [], "not closed")
    # reopen -> new exposure
    err(scan("d1", 6, libz="1.0.0"), 200)
    e = exposures()
    check(len(e) == 1 and e[0]["opened_day"] == 6 and e[0]["fix_by"] == 13, f"reopen {e}")
    # removing the package closes it
    err(scan("d1", 7), 200)
    check(exposures() == [], "removal did not close")
    full = {"deployment_id", "advisory_id", "package", "version", "opened_day", "fix_by",
            "exploited", "overdue"}
    err(scan("d1", 8, libz="1.0.0"), 200)
    check(set(exposures()[0]) >= full, f"fields {exposures()[0]}")


@chk
def overdue():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(adv("A1", "libz", [R(None, None)], sev=95), 201)
    err(scan("d1", 0, libz="1.0.0"), 200)
    err(rel("x", "1.0.0", day=7), 201)
    e = exposures()[0]
    check(e["fix_by"] == 7 and e["overdue"] is False, f"day == fix_by {e}")
    s = summary()
    check(s["overdue"] == 0 and s["risk"] == 3 * 95, f"{s}")
    err(rel("x", "1.0.1", day=8), 201)
    e = exposures()[0]
    check(e["overdue"] is True, f"day 8 {e}")
    s = summary()
    check(s["overdue"] == 1 and s["risk"] == 3 * 95 * 5, f"{s}")
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 8}), 200)
    e = exposures()[0]
    check(e["exploited"] is True, f"{e}")
    s = summary()
    check(s == {"day": 8, "open_exposures": 1, "overdue": 1, "exploited_open": 1,
                "risk": 3 * 95 * 50}, f"{s}")


@chk
def exposures_paging():
    reset(fleet(n=12, teams=2))
    err(rel("libz", "1.0.0"), 201)
    for i in range(13):
        err(adv(f"A{i:02d}", "libz", [R(None, None)]), 201)
    for i in range(12):
        err(scan(f"d{i + 1}", 0, libz="1.0.0"), 200)
    full = exposures()
    keys = [(e["deployment_id"], e["advisory_id"]) for e in full]
    check(len(keys) == 156 and keys == sorted(keys), f"order/len {len(keys)}")
    first = err(call("GET", "/exposures", OPS), 200)
    check(len(first["exposures"]) == 100 and first["has_more"] is True, "default 100")
    # string order: d10 < d2
    check(keys[0][0] == "d1" and keys[13][0] == "d10", f"string order {keys[13]}")
    p = err(call("GET", "/exposures", OPS, params={"limit": 7, "after": "d10/A05"}), 200)
    want = [k for k in keys if k > ("d10", "A05")][:7]
    check([(e["deployment_id"], e["advisory_id"]) for e in p["exposures"]] == want, "after")
    # after a key that does not exist still continues by order
    p = err(call("GET", "/exposures", OPS, params={"limit": 3, "after": "d10/A05x"}), 200)
    want = [k for k in keys if k > ("d10", "A05x")][:3]
    check([(e["deployment_id"], e["advisory_id"]) for e in p["exposures"]] == want,
          "after non-existing")
    last = err(call("GET", "/exposures", OPS, params={"limit": 1, "after": "d9/A12"}), 200)
    check(last == {"exposures": [], "has_more": False}, f"end {last}")
    p = err(call("GET", "/exposures", OPS, params={"limit": 156}), 200)
    check(p["has_more"] is False and len(p["exposures"]) == 156, "exact fit has_more")
    p = err(call("GET", "/exposures", OPS, params={"limit": 155}), 200)
    check(p["has_more"] is True, "has_more")
    for lim in ("0", "501", "abc", "-1", "1.5", ""):
        err(call("GET", "/exposures", OPS, params={"limit": lim}), 422, "validation_failed")
    for a in ("x", "a/b/c", "/A1", "d1/", "d 1/A1"):
        err(call("GET", "/exposures", OPS, params={"after": a}), 422, "validation_failed")
    err(call("GET", "/exposures", OPS, params={"limit": "500"}), 200)
    err(call("GET", "/exposures", OPS, params={"limit": "1"}), 200)


@chk
def tokens():
    reset()
    bodies = ({"token": "n1", "day": 0}, {"role": "feed", "team_id": "t1", "token": "n1",
                                          "day": 0},
              {"role": "ops", "token": "n1", "day": 0}, {"role": "team", "token": "n1", "day": 0},
              {"team_id": "t1", "day": 0}, {"team_id": "t1", "token": "", "day": 0},
              {"team_id": "t1", "token": 5, "day": 0},
              {"team_id": "t1", "token": "n1", "day": 0, "x": 1})
    for b in bodies:
        err(call("POST", "/tokens", OPS, b), 422, "validation_failed")
    err(call("POST", "/tokens", OPS, {"team_id": "tX", "token": "n1", "day": 0}), 404,
        "not_found")
    for t in (OPS, FEED, SCAN, "tok-t2"):
        err(call("POST", "/tokens", OPS, {"team_id": "t1", "token": t, "day": 0}), 409,
            "token_taken")
    d = err(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "new-t1", "day": 1}), 200)
    check(d == {"token": {"team_id": "t1", "day": 1}}, f"{d}")
    check("new-t1" not in json.dumps(d), "token echoed")
    err(call("GET", "/deployments/d1", "tok-t1"), 401, "unauthenticated")
    err(call("GET", "/deployments/d1", "new-t1"), 200)
    err(call("GET", "/deployments/d2", "new-t1"), 404)
    # old token cannot be reused
    err(call("POST", "/tokens", OPS, {"team_id": "t2", "token": "tok-t1", "day": 1}), 409,
        "token_taken")
    d = err(call("POST", "/tokens", OPS, {"role": "scanner", "token": "scan-2", "day": 1}), 200)
    check(d["token"].get("day") == 1 and "scan-2" not in json.dumps(d), f"{d}")
    err(call("POST", "/deployments/d1/scans", SCAN, {"day": 1, "packages": []}), 401)
    err(call("POST", "/deployments/d1/scans", "scan-2", {"day": 1, "packages": []}), 200)
    err(call("POST", "/tokens", OPS, {"role": "feed", "token": "feed-2", "day": 1}), 200)
    err(rel("a", "1.0.0", day=1), 401)
    err(call("POST", "/releases", "feed-2", {"package": "a", "version": "1.0.0", "day": 1}), 201)
    err(call("POST", "/tokens", OPS, {"role": "feed", "token": FEED, "day": 1}), 409,
        "token_taken")


@chk
def idem_key():
    reset()
    b = {"package": "a", "version": "1.0.0", "day": 0}
    err(call("POST", "/releases", FEED, b, key=None), 422, "validation_failed")
    err(call("POST", "/releases", FEED, b, key=""), 422, "validation_failed")
    err(call("POST", "/releases", FEED, b, key="k" * 201), 422, "validation_failed")
    err(call("POST", "/releases", FEED, b, key="k" * 200), 201)
    err(call("POST", "/plans", OPS, {"day": 0, "slots": 0}, key=None), 422)
    err(call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": []}, key=None), 422)
    err(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "q", "day": 0}, key=None), 422)
    err(call("POST", "/deployments/d1/changes", OPS, {"day": 0, "criticality": 1}, key=None),
        422)
    err(adv("A1", "a", [R(None, None)], key=None), 422)
    err(adv("A1", "a", [R(None, None)]), 201)
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 0}, key=None), 422)
    # auth before key check
    err(call("POST", "/releases", None, b, key=None), 401)


@chk
def idempotency():
    reset()
    b = {"package": "libz", "version": "1.0.0", "day": 3}
    first = call("POST", "/releases", FEED, b, key="K1")
    err(first, 201)
    again = call("POST", "/releases", FEED, b, key="K1")
    check(again == first, f"replay {again} != {first}")
    # replay of a refusal
    r1 = call("POST", "/releases", FEED, b, key="K2")
    err(r1, 409, "already_released")
    check(call("POST", "/releases", FEED, b, key="K2") == r1, "refusal replay")
    # different body / path
    err(call("POST", "/releases", FEED, {**b, "version": "1.0.1"}, key="K1"), 409,
        "idempotency_key_reuse")
    err(call("POST", "/advisories", FEED, {"advisory_id": "A1", "package": "libz",
                                           "ranges": [R(None, None)], "severity": 1,
                                           "likelihood": 1, "day": 3}, key="K1"), 409,
        "idempotency_key_reuse")
    # same body but different key order => same body
    soft(call("POST", "/releases", FEED, {"day": 3, "version": "1.0.0", "package": "libz"},
              key="K1") == first, "same JSON body with reordered keys not treated as same body")
    # replay before stale
    err(rel("libz", "2.0.0", day=10), 201)
    check(call("POST", "/releases", FEED, b, key="K1") == first, "replay after day moved")
    check(call("POST", "/releases", FEED, b, key="K2") == r1, "refusal replay after day")
    # stale refusal replay stays stale even after... and is its own response
    st = call("POST", "/releases", FEED, {"package": "z", "version": "1.0.0", "day": 1},
              key="K3")
    err(st, 409, "stale_time")
    check(call("POST", "/releases", FEED, {"package": "z", "version": "1.0.0", "day": 1},
               key="K3") == st, "stale replay")
    # keys scoped per caller: OPS can use K1 freely
    err(call("POST", "/plans", OPS, {"day": 10, "slots": 0}, key="K1"), 201)
    # key kept across token rotation
    err(call("POST", "/tokens", OPS, {"role": "feed", "token": "feed-2", "day": 10}), 200)
    check(call("POST", "/releases", "feed-2", b, key="K1") == first, "key lost on rotate")
    err(call("POST", "/releases", "feed-2", {**b, "version": "3.0.0"}, key="K1"), 409,
        "idempotency_key_reuse")
    # plan replay: no second plan, same answer
    p1 = call("POST", "/plans", OPS, {"day": 11, "slots": 2}, key="P")
    err(p1, 201)
    check(call("POST", "/plans", OPS, {"day": 11, "slots": 2}, key="P") == p1, "plan replay")
    # scan replay changes nothing
    err(call("POST", "/releases", "feed-2", {"package": "libz", "version": "1.1.0",
                                             "day": 11}), 201)
    s1 = call("POST", "/deployments/d1/scans", SCAN,
              {"day": 11, "packages": [{"package": "libz", "version": "1.0.0"}]}, key="S")
    err(call("POST", "/deployments/d1/scans", SCAN,
             {"day": 12, "packages": [{"package": "libz", "version": "1.1.0"}]}), 200)
    check(call("POST", "/deployments/d1/scans", SCAN,
               {"day": 11, "packages": [{"package": "libz", "version": "1.0.0"}]},
               key="S") == s1, "scan replay")
    d = err(call("GET", "/deployments/d1", OPS), 200)["deployment"]
    check(d["packages"] == [{"package": "libz", "version": "1.1.0"}]
          and d["last_scan_day"] == 12, f"scan replay changed state {d}")
    # a replayed 422 stays 422? (validation failure first response)
    v1 = call("POST", "/releases", "feed-2", {"package": "BAD", "version": "1.0.0",
                                              "day": 12}, key="V")
    err(v1, 422)
    check(call("POST", "/releases", "feed-2", {"package": "BAD", "version": "1.0.0",
                                               "day": 12}, key="V") == v1, "422 replay")
    # same key on different path for same caller (path id must exist: 404 precedes reuse)
    err(call("POST", "/advisories", "feed-2", {"advisory_id": "A9", "package": "libz",
                                               "ranges": [R(None, None)], "severity": 1,
                                               "likelihood": 1, "day": 12}), 201)
    err(call("POST", "/advisories/A9/exploited", "feed-2", {"day": 12}, key="K1"), 409,
        "idempotency_key_reuse")
    check(err(call("GET", "/advisories/A9", OPS), 200)["advisory"]["exploited_day"] is None,
          "reused key still flagged A9")


@chk
def summary_model():
    """Randomised scenario: an independent model of exposures, weights and plan rules."""
    rng = random.Random(1234)
    n = 25
    fl = fleet(n=n, teams=4, windows=[[0], [1, 4], [2, 5, 6], [3], list(range(7)), [0, 6]],
               crit=[1, 2, 3, 4, 5])
    reset(fl)
    deps = {d["deployment_id"]: {"crit": d["criticality"], "win": set(d["windows"]), "pk": {}}
            for d in fl["deployments"]}
    pkgs = [f"p{i}" for i in range(8)]
    released = {p: [] for p in pkgs}
    advs = {}
    open_ = {}
    day = 0
    acc = [0]

    def ok(resp, status, code=None):
        d = err(resp, status, code)
        acc[0] = max(acc[0], day)
        return d

    def vt(v):
        return tuple(int(x) for x in v.split("."))

    def inside(v, rs):
        return any((r["introduced"] is None or vt(v) >= vt(r["introduced"])) and
                   (r["fixed"] is None or vt(v) < vt(r["fixed"])) for r in rs)

    def refresh(dep):
        for aid, a in advs.items():
            v = deps[dep]["pk"].get(a["package"])
            holds = v is not None and inside(v, a["ranges"])
            k = (dep, aid)
            if holds and k not in open_:
                sev = a["severity"]
                add = 7 if sev >= 90 else 30 if sev >= 70 else 90 if sev >= 40 else 180
                open_[k] = {"opened_day": day, "fix_by": day + add}
            elif not holds:
                open_.pop(k, None)

    def weight(k, d):
        a = advs[k[1]]
        w = deps[k[0]]["crit"] * a["severity"]
        if a["exploited_day"] is not None and a["exploited_day"] <= d:
            w *= 10
        if d > open_[k]["fix_by"]:
            w *= 5
        return w

    def compare():
        got = exposures()
        want = sorted(open_)
        check([(e["deployment_id"], e["advisory_id"]) for e in got] == want,
              f"day {day}: exposures differ: service-only "
              f"{sorted(set((e['deployment_id'], e['advisory_id']) for e in got) - set(want))[:5]}"
              f" model-only {sorted(set(want) - set((e['deployment_id'], e['advisory_id']) for e in got))[:5]}")
        for e in got:
            k = (e["deployment_id"], e["advisory_id"])
            m = open_[k]
            a = advs[k[1]]
            check(e["opened_day"] == m["opened_day"] and e["fix_by"] == m["fix_by"]
                  and e["version"] == deps[k[0]]["pk"][a["package"]]
                  and e["package"] == a["package"]
                  and e["exploited"] == (a["exploited_day"] is not None)
                  and e["overdue"] == (acc[0] > m["fix_by"]), f"day {day}: {e} vs {m}")
        s = summary()
        want_s = {"day": acc[0], "open_exposures": len(open_),
                  "overdue": sum(acc[0] > m["fix_by"] for m in open_.values()),
                  "exploited_open": sum(advs[k[1]]["exploited_day"] is not None for k in open_),
                  "risk": sum(weight(k, acc[0]) for k in open_)}
        check(s == want_s, f"day {day}: summary {s} want {want_s}")

    def validate_plan(p, slots):
        ups = p["upgrades"]
        check(len(ups) <= slots, f"plan > slots {p}")
        seen = set()
        for u in ups:
            dep, pk, v = u["deployment_id"], u["package"], u["version"]
            check(dep in deps and day % 7 in deps[dep]["win"], f"day {day} out of window {u}")
            check(pk in deps[dep]["pk"], f"pkg not run {u}")
            check(v in released[pk] and vt(v) > vt(deps[dep]["pk"][pk]), f"not newer {u}")
            check((dep, pk) not in seen, f"dup dep/pkg {u}")
            seen.add((dep, pk))
        if len(ups) < slots:
            for dep, info in deps.items():
                if day % 7 not in info["win"]:
                    continue
                for pk, cur in info["pk"].items():
                    if (dep, pk) in seen:
                        continue
                    for v in released[pk]:
                        if vt(v) <= vt(cur):
                            continue
                        for (d2, aid) in open_:
                            if d2 == dep and advs[aid]["package"] == pk and \
                                    not inside(v, advs[aid]["ranges"]):
                                raise Fail(f"rule 4: day {day} plan {len(ups)}/{slots} left "
                                           f"out {dep} {pk}->{v} closing {aid}")
        return ups

    losses = 0
    plans = 0
    for day in range(0, 40):
        # releases
        for _ in range(rng.randint(0, 3)):
            p = rng.choice(pkgs)
            last = max((vt(v) for v in released[p]), default=(1, 0, 0))
            nv = rng.choice([(last[0], last[1], last[2] + 1), (last[0], last[1] + 1, 0),
                             (last[0] + 1, 0, 0)])
            if not released[p] and rng.random() < 0.5:
                nv = (1, 0, 0)
            v = ".".join(map(str, nv))
            if v in released[p]:
                continue
            ok(rel(p, v, day=day), 201)
            released[p].append(v)
        # advisories
        for _ in range(rng.randint(0, 2)):
            p = rng.choice(pkgs)
            if not released[p]:
                continue
            vs = sorted(released[p], key=vt)
            i = rng.randrange(len(vs))
            intro = rng.choice([None, vs[i]])
            later = [x for x in vs if vt(x) > vt(vs[i])]
            fixed = rng.choice(later + [None]) if later else None
            if intro is None and fixed is None and rng.random() < 0.5:
                fixed = vs[-1] if vt(vs[-1]) > vt(vs[0]) else None
            if intro is not None and fixed is not None and vt(intro) >= vt(fixed):
                fixed = None
            aid = f"A{len(advs):03d}"
            a = {"package": p, "ranges": [R(intro, fixed)], "severity": rng.randint(0, 100),
                 "exploited_day": None}
            ok(adv(aid, p, a["ranges"], sev=a["severity"], lik=rng.randint(0, 1000), day=day),
                201)
            advs[aid] = a
            for dep in deps:
                refresh(dep)
        # exploited
        if advs and rng.random() < 0.3:
            aid = rng.choice(list(advs))
            r = call("POST", f"/advisories/{aid}/exploited", FEED, {"day": day})
            if advs[aid]["exploited_day"] is None:
                ok(r, 200)
                advs[aid]["exploited_day"] = day
            else:
                err(r, 409, "already_exploited")
        # change
        if rng.random() < 0.3:
            dep = rng.choice(list(deps))
            body = {"day": day}
            if rng.random() < 0.6:
                body["criticality"] = rng.randint(1, 5)
            if rng.random() < 0.6 or "criticality" not in body:
                body["windows"] = rng.sample(range(7), rng.randint(1, 3))
            ok(call("POST", f"/deployments/{dep}/changes", OPS, body), 200)
            if "criticality" in body:
                deps[dep]["crit"] = body["criticality"]
            if "windows" in body:
                deps[dep]["win"] = set(body["windows"])
        # own deploys
        for dep in rng.sample(list(deps), rng.randint(0, 6)):
            pk = dict(deps[dep]["pk"])
            for p in rng.sample(pkgs, rng.randint(0, 3)):
                if released[p] and rng.random() < 0.8:
                    pk[p] = rng.choice(released[p])
                else:
                    pk.pop(p, None)
            if pk != deps[dep]["pk"]:
                ok(scanl(dep, day, sorted(pk.items())), 200)
                deps[dep]["pk"] = pk
                refresh(dep)
        compare()
        slots = rng.choice([0, 1, 2, 3, 5, 8, 50])
        p = ok(call("POST", "/plans", OPS, {"day": day, "slots": slots}), 201)["plan"]
        plans += 1
        check(p["day"] == day and p["slots"] == slots, f"plan echo {p}")
        ups = validate_plan(p, slots)
        compare()  # plan changed nothing
        # carry out the plan; scanner reports
        touched = {}
        for u in ups:
            touched.setdefault(u["deployment_id"], dict(deps[u["deployment_id"]]["pk"]))
            touched[u["deployment_id"]][u["package"]] = u["version"]
        for dep, pk in touched.items():
            ok(scanl(dep, day, sorted(pk.items())), 200)
            deps[dep]["pk"] = pk
            refresh(dep)
        compare()
        losses += sum(weight(k, day) for k in open_)
    print(f"    model scenario: 40 days, {plans} plans, {len(advs)} advisories, loss={losses}")


@chk
def concurrency():
    reset(fleet(n=60, teams=3))
    err(rel("libz", "1.0.0"), 201)
    err(adv("A1", "libz", [R(None, None)]), 201)
    clients = [httpx.Client(base_url=BASE, timeout=10) for _ in range(50)]

    def one(i):
        c = clients[i % 50]
        return call("POST", f"/deployments/d{i + 1}/scans", SCAN,
                    {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"}]},
                    c=c, limit=1.0)

    with cf.ThreadPoolExecutor(50) as ex:
        res = list(ex.map(one, range(50)))
    check(all(s == 200 for s, _ in res), f"concurrent scans {[s for s, _ in res]}")
    check(len(exposures()) == 50, "50 exposures")
    # same key in parallel -> exactly one effect, identical answers
    body = {"package": "race", "version": "1.0.0", "day": 1}

    def same(i):
        return call("POST", "/releases", FEED, body, key="RACE", c=clients[i], limit=1.0)

    with cf.ThreadPoolExecutor(50) as ex:
        res = list(ex.map(same, range(50)))
    check(len({json.dumps(r, sort_keys=True) for r in res}) == 1 and res[0][0] == 201,
          f"same-key race answers differ: {set(s for s, _ in res)}")
    # different keys same release -> exactly one 201
    def diff(i):
        return call("POST", "/releases", FEED, {"package": "race2", "version": "1.0.0",
                                                 "day": 1}, c=clients[i], limit=1.0)

    with cf.ThreadPoolExecutor(50) as ex:
        res = list(ex.map(diff, range(50)))
    check(sum(s == 201 for s, _ in res) == 1 and sum(s == 409 for s, _ in res) == 49,
          f"release race {sorted(s for s, _ in res)}")
    # plans race: one plan per day
    def plan(i):
        return call("POST", "/plans", OPS, {"day": 2, "slots": i}, c=clients[i], limit=1.0)

    with cf.ThreadPoolExecutor(50) as ex:
        res = list(ex.map(plan, range(50)))
    check(sum(s == 201 for s, _ in res) == 1, f"plan race {sorted(s for s, _ in res)}")
    # mixed day race: highest day monotone, no stale accepted after higher
    def dayreq(i):
        return i, call("POST", "/releases", FEED, {"package": "dr", "version": f"1.0.{i}",
                                                    "day": 2 + i}, c=clients[i], limit=1.0)

    with cf.ThreadPoolExecutor(50) as ex:
        res = list(ex.map(dayreq, range(50)))
    check(all(r[1][0] in (201, 409) for r in res), "day race statuses")
    acc = [2 + i for i, r in res if r[0] == 201]
    check(acc and summary()["day"] == max(acc), f"day race: summary {summary()} max {acc[-3:]}")
    for c in clients:
        c.close()


@chk
def volume():
    t0 = time.monotonic()
    rng = random.Random(7)
    nd = 300
    fl = fleet(n=nd, teams=20, windows=[[0], [0, 3], list(range(7)), [1, 5], [2, 4, 6]],
               crit=[1, 2, 3, 4, 5])
    reset(fl)
    pk = [f"pkg{i}" for i in range(100)]
    rels = {p: [] for p in pk}
    with cf.ThreadPoolExecutor(20) as ex:
        jobs = []
        for p in pk:
            for j in range(30):
                v = f"{1 + j // 10}.{j % 10}.0"
                rels[p].append(v)
                jobs.append(ex.submit(rel, p, v, 0))
        st = [j.result()[0] for j in jobs]
    check(all(s == 201 for s in st), "3000 releases")
    with cf.ThreadPoolExecutor(20) as ex:
        jobs = []
        for i in range(600):
            p = pk[i % 100]
            a = rng.randrange(25)
            b = rng.randrange(a + 1, 30)
            jobs.append(ex.submit(adv, f"V{i:03d}", p, [R(rels[p][a], rels[p][b])],
                                  rng.randint(0, 100), 10, 0))
        st = [j.result()[0] for j in jobs]
    check(all(s == 201 for s in st), "600 advisories")
    with cf.ThreadPoolExecutor(20) as ex:
        jobs = [ex.submit(scanl, f"d{i + 1}", 0,
                          sorted((p, rels[p][rng.randrange(10)])
                                 for p in rng.sample(pk, 30)))
                for i in range(nd)]
        st = [j.result()[0] for j in jobs]
    check(all(s == 200 for s in st), "300 scans x30")
    load = time.monotonic() - t0
    t1 = time.monotonic()
    total = len(exposures())
    tl = time.monotonic() - t1
    worst = 0.0
    for day in range(0, 7):
        t = time.monotonic()
        p = err(call("POST", "/plans", OPS, {"day": day, "slots": 1000}), 201)["plan"]
        worst = max(worst, time.monotonic() - t)
    t = time.monotonic()
    summary()
    ts = time.monotonic() - t
    print(f"    volume: load {load:.1f}s, {total} open exposures, full listing {tl:.2f}s, "
          f"worst plan {worst:.3f}s (last {len(p['upgrades'])} upgrades), summary {ts:.3f}s")


@chk
def transfer():
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(rel("libz", "1.2.0"), 201)
    err(adv("A1", "libz", [R(None, "1.2.0")], sev=95), 201)
    err(scan("d1", 2, libz="1.0.0"), 200)
    err(call("POST", "/advisories/A1/exploited", FEED, {"day": 3}), 200)
    err(call("POST", "/deployments/d2/changes", OPS, {"day": 3, "criticality": 1}), 200)
    first = call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 4},
                 key="KX")
    err(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "t1-new", "day": 4}), 200)
    plan = call("POST", "/plans", OPS, {"day": 4, "slots": 2}, key="PX")
    snap = (exposures(), summary(), call("GET", "/deployments/d2", OPS),
            call("GET", "/advisories/A1", OPS))
    global STRIP_PLAIN
    keep, STRIP_PLAIN = STRIP_PLAIN, False
    s, doc = call("GET", "/_test/export")
    STRIP_PLAIN = keep
    check(s == 200 and doc is not None, f"export {s}")
    reset()
    check(summary()["day"] == 0, "reset")
    # foreign doc refused, changes nothing
    err(call("POST", "/_test/import", body={"hello": 1}, key=None), 422, "validation_failed")
    err(call("POST", "/_test/import", raw=b"[]", key=None), 422)
    check(summary()["day"] == 0, "foreign import changed state")
    s, _ = call("POST", "/_test/import", body=doc, key=None)
    check(s == 204, f"import {s}")
    after = (exposures(), summary(), call("GET", "/deployments/d2", OPS),
             call("GET", "/advisories/A1", OPS))
    check(after == snap, f"import differs {after} vs {snap}")
    check(call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 4},
               key="KX") == first, "replay lost by import")
    check(call("POST", "/plans", OPS, {"day": 4, "slots": 2}, key="PX") == plan, "plan replay")
    err(call("POST", "/plans", OPS, {"day": 4, "slots": 2}), 409, "already_planned")
    err(rel("libz", "1.1.0", day=3), 409, "stale_time")
    err(call("GET", "/deployments/d1", "tok-t1"), 401)
    err(call("GET", "/deployments/d1", "t1-new"), 200)
    err(call("POST", "/tokens", OPS, {"team_id": "t2", "token": "tok-t1", "day": 4}), 409,
        "token_taken")
    # import over existing state replaces it
    err(rel("zzz", "1.0.0", day=5), 201)
    check(call("POST", "/_test/import", body=doc, key=None)[0] == 204, "re-import")
    err(rel("zzz", "1.0.0", day=5), 201)


@chk
def reset_validation():
    reset()
    err(rel("keep", "1.0.0", day=3), 201)
    base = fleet()
    bad = []
    b = json.loads(json.dumps(base)); b["deployments"][0]["criticality"] = 0; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["criticality"] = 6; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["windows"] = []; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["windows"] = [1, 1]; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["windows"] = [7]; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["team_id"] = "tX"; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][1]["deployment_id"] = "d1"; bad.append(b)
    b = json.loads(json.dumps(base)); b["teams"][1]["team_id"] = "t1"; bad.append(b)
    b = json.loads(json.dumps(base)); b["teams"][1]["token"] = "tok-t1"; bad.append(b)
    b = json.loads(json.dumps(base)); b["ops_token"] = FEED; bad.append(b)
    b = json.loads(json.dumps(base)); b["feed_token"] = ""; bad.append(b)
    b = json.loads(json.dumps(base)); b["extra"] = 1; bad.append(b)
    b = json.loads(json.dumps(base)); b["teams"][0]["x"] = 1; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["deployment_id"] = "d/1"; bad.append(b)
    b = json.loads(json.dumps(base)); del b["scanner_token"]; bad.append(b)
    b = json.loads(json.dumps(base)); b["deployments"][0]["criticality"] = True; bad.append(b)
    for b in bad:
        s, d = call("POST", "/_test/reset", body=b, key=None)
        check(s == 422, f"reset accepted invalid body -> {s}: {json.dumps(b)[:160]}")
    err(rel("keep", "1.0.0", day=3), 409, "already_released")
    check(summary()["day"] == 3, "invalid reset changed state")
    reset()
    check(summary()["day"] == 0, "reset day")
    err(rel("keep", "1.0.0", day=0), 201)
    s_, _ = call("POST", "/_test/reset", body={"teams": [], "deployments": [],
                                               "feed_token": "f", "scanner_token": "s",
                                               "ops_token": "o"}, key=None)
    soft(s_ == 204, f"reset with empty teams/deployments -> {s_}")


@chk
def restart():
    if not CONTAINER:
        print("    restart: SKIPPED (no --container)")
        return
    reset()
    err(rel("libz", "1.0.0"), 201)
    err(adv("A1", "libz", [R(None, None)], sev=95), 201)
    first = call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 2},
                 key="RK")
    err(scan("d1", 2, libz="1.0.0"), 200)
    err(call("POST", "/tokens", OPS, {"team_id": "t1", "token": "t1-r", "day": 2}), 200)
    p = call("POST", "/plans", OPS, {"day": 2, "slots": 1}, key="RP")
    snap = (exposures(), summary(), call("GET", "/deployments/d1", OPS))
    subprocess.run(["docker", "kill", "-s", "KILL", CONTAINER], check=True,
                   capture_output=True)
    subprocess.run(["docker", "start", CONTAINER], check=True, capture_output=True)
    global _local
    _local = None
    deadline = time.monotonic() + 60
    while True:
        try:
            if httpx.get(f"{BASE}/health", timeout=2).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        check(time.monotonic() < deadline, "no health 60s after restart")
        time.sleep(0.25)
    check((exposures(), summary(), call("GET", "/deployments/d1", OPS)) == snap,
          "state lost on kill")
    check(call("POST", "/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 2},
               key="RK") == first, "replay lost on kill")
    check(call("POST", "/plans", OPS, {"day": 2, "slots": 1}, key="RP") == p, "plan replay")
    err(call("GET", "/deployments/d1", "t1-r"), 200)
    err(call("GET", "/deployments/d1", "tok-t1"), 401)
    err(rel("libz", "1.1.0", day=1), 409, "stale_time")


def main():
    global BASE, CONTAINER, STRIP_PLAIN
    ap = argparse.ArgumentParser()
    ap.add_argument("--strip-plain", action="store_true")
    ap.add_argument("--base", required=True)
    ap.add_argument("--container")
    ap.add_argument("--only")
    a = ap.parse_args()
    BASE, CONTAINER, STRIP_PLAIN = a.base.rstrip("/"), a.container, a.strip_plain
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
            traceback.print_exc(limit=2)
    print(f"RESULT passed={passed} failed={failed} soft={len(SOFT)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
