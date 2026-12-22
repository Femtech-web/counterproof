"""Verifier ad-hoc stage-4 probes (added during S4-I1 verification): summary of a withdrawn
advisory's past, plans after a late scan becomes current, `via` after a late scan.

    python probe_s4.py --base http://127.0.0.1:PORT
"""
import sys
import check_s4 as v
from check_s4 import R, err, check, call, OPS, FEED
import check_s1 as c1


def withdrawn_summary():
    v.reset(); v.libz()
    err(v.scan("d3", 0, libz="1.0.0"), 200)
    err(v.scan("d1", 1, libz="1.0.0"), 200)
    err(v.withdraw("A1", 4), 200)
    s3, s4 = v.summary(as_of=3), v.summary(as_of=4)
    check(s3["open_exposures"] == 2 and s3["risk"] == (1 + 3) * 50, f"as_of 3 {s3}")
    check(s4["open_exposures"] == 0 and s4["risk"] == 0, f"as_of 4 {s4}")
    check(v.summary(as_of=3, known=3) == s3, "known 3 before withdrawal")


def plan_after_late_scan():
    v.reset(); v.libz()
    err(v.scan("d1", 0, libz="1.0.0"), 200)
    v.tick(10)
    err(v.scan("d1", 5, libz="1.1.0"), 200)
    p = err(call("POST", "/plans", OPS, {"day": 10, "slots": 5}), 201)["plan"]
    for u in p["upgrades"]:
        check(not (u["deployment_id"] == "d1" and u["version"] in ("1.0.0", "1.1.0")),
              f"upgrade not newer than late-scanned version: {p}")
    check(("d1", "A1") not in v.rows(), "late scan current")


def via_after_late_scan():
    v.reset()
    for p_, ver in (("libz", "1.0.0"), ("libz", "1.1.0")):
        err(v.rel(p_, ver), 201)
    err(call("POST", "/releases", FEED, {"package": "api", "version": "1.0.0", "day": 0,
                                         "requires": [{"package": "libz",
                                                       "range": R(None, None)}]}), 201)
    err(v.adv("A1", "libz", [R(None, "1.1.0")]), 201)
    err(v.scan("d1", 0, libz="1.0.0"), 200)
    v.tick(10)
    err(v.scan("d1", 4, api="1.0.0", libz="1.0.0"), 200)
    check(v.rows(as_of=2)[("d1", "A1")]["via"] == ["libz"], "via as_of 2")
    check(v.rows(as_of=4)[("d1", "A1")]["via"] == ["api"], f"via as_of 4 {v.rows(as_of=4)}")
    check(v.rows()[("d1", "A1")]["via"] == ["api"] and v.rows()[("d1", "A1")]["opened_day"] == 0,
          f"current {v.rows()}")
    check(v.rows(as_of=4, known=9)[("d1", "A1")]["via"] == ["libz"], "known 9 before late scan")


if __name__ == "__main__":
    c1.BASE = sys.argv[sys.argv.index("--base") + 1]
    bad = 0
    for fn in (withdrawn_summary, plan_after_late_scan, via_after_late_scan):
        try:
            fn(); print("PASS", fn.__name__)
        except Exception as e:  # noqa: BLE001
            bad += 1; print("FAIL", fn.__name__, e)
    print(f"RESULT passed={3 - bad} failed={bad}")
    sys.exit(1 if bad else 0)
