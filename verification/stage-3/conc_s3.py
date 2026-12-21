"""Verifier: §2 limits for stage-3 reads of the past under concurrency. Loads a fleet at the
stated data volume (300 deployments, 100 packages, 600 advisories, 30 packages per
deployment, 180 days), then fires 50 simultaneous distinct-`as_of` reads per endpoint and
reports latencies. Any response over 1 s is a failure.

    python conc_s3.py --base http://127.0.0.1:PORT [--seed 1]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import random
import sys
import time
import uuid

import httpx

FEED, SCAN, OPS = "feed-tok", "scan-tok", "ops-tok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--container")
    ap.add_argument("--scans", type=int, default=60)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    c = httpx.Client(base_url=a.base, timeout=30)

    def post(path, tok, body):
        r = c.post(path, json=body, headers={"Authorization": f"Bearer {tok}",
                                             "Idempotency-Key": uuid.uuid4().hex})
        assert r.status_code in (200, 201), (path, r.status_code, r.text[:200])

    teams = [{"team_id": f"t{i}", "token": f"tok-t{i}"} for i in range(20)]
    deps = [{"deployment_id": f"d{i:03d}", "team_id": f"t{i % 20}", "criticality": 1 + i % 5,
             "windows": [i % 7]} for i in range(300)]
    r = c.post("/_test/reset", json={"teams": teams, "deployments": deps, "feed_token": FEED,
                                     "scanner_token": SCAN, "ops_token": OPS})
    assert r.status_code == 204, r.text
    pkgs = [f"p{i:03d}" for i in range(100)]
    vers = ["1.0.0", "1.1.0", "1.2.0", "2.0.0"]
    t0 = time.monotonic()
    for i, p in enumerate(pkgs):
        for v in vers:
            req = [] if i < 10 else [{"package": pkgs[j], "range": {"introduced": None,
                                                                   "fixed": None}}
                                     for j in sorted(rng.sample(range(i), 2))]
            post("/releases", FEED, {"ecosystem": "wren", "package": p, "version": v, "day": 0,
                                     "requires": req})
    adv_days = sorted(rng.randrange(a.days) for _ in range(600))
    advs = [(f"A{k:03d}", adv_days[k]) for k in range(600)]
    scan_days = {d["deployment_id"]: sorted(rng.sample(range(a.days), a.scans)) for d in deps}
    events = [(day, "adv", aid) for aid, day in advs]
    events += [(day, "scan", did) for did, days in scan_days.items() for day in days]
    events.sort()
    for day, kind, x in events:
        if kind == "adv":
            post("/advisories", FEED, {"advisory_id": x, "ecosystem": "wren",
                                       "package": rng.choice(pkgs),
                                       "ranges": [{"introduced": None, "fixed": "1.2.0"}],
                                       "severity": rng.randrange(101), "likelihood": 100,
                                       "day": day})
        else:
            chosen = sorted(rng.sample(pkgs, 30))
            post(f"/deployments/{x}/scans", SCAN, {"day": day, "packages": [
                {"ecosystem": "wren", "package": p, "version": rng.choice(vers)} for p in chosen]})
    last = events[-1][0]
    s = c.get("/summary", headers={"Authorization": f"Bearer {OPS}"}).json()
    print(f"loaded {len(events)} events to day {last} in {time.monotonic() - t0:.1f}s; "
          f"summary {s}", flush=True)

    def timed(path, params):
        with httpx.Client(base_url=a.base, timeout=30) as cc:
            t = time.monotonic()
            r = cc.get(path, params=params, headers={"Authorization": f"Bearer {OPS}"})
            return time.monotonic() - t, r.status_code

    worst = 0.0
    bad = 0
    cases = [
        ("/summary", lambda d: {"as_of": d}),
        ("/exposures", lambda d: {"as_of": d, "limit": 500}),
        ("/exposures", lambda d: {"as_of": d, "deployment_id": f"d{d % 300:03d}"}),
        ("/deployments/d007", lambda d: {"as_of": d}),
        ("/summary", lambda d: {}),
    ]
    for path, mk in cases:
        days = rng.sample(range(last + 1), 50)
        with cf.ThreadPoolExecutor(50) as ex:
            res = list(ex.map(lambda d: timed(path, mk(d)), days))
        lat = sorted(t for t, _ in res)
        over = sum(t > 1.0 for t in lat)
        codes = {s for _, s in res}
        bad += over + sum(s != 200 for _, s in res)
        worst = max(worst, lat[-1])
        print(f"{path} {sorted(mk(0))}: 50 concurrent, codes {codes}, p50 {lat[25]*1000:.0f} ms, "
              f"max {lat[-1]*1000:.0f} ms, over 1 s: {over}", flush=True)
    # §2: POST /_test/import within 10 s at full volume; restart to health within 60 s.
    ops = {"Authorization": f"Bearer {OPS}"}
    before = (c.get("/summary", headers=ops).json(),
              c.get("/summary", params={"as_of": last // 2}, headers=ops).json())
    t = time.monotonic()
    doc = c.get("/_test/export").content
    print(f"export {len(doc)} bytes in {time.monotonic() - t:.2f}s", flush=True)
    c.post("/_test/reset", json={"teams": teams[:1], "deployments": deps[:1], "feed_token": FEED,
                                 "scanner_token": SCAN, "ops_token": OPS})
    t = time.monotonic()
    r = c.post("/_test/import", content=doc, headers={"Content-Type": "application/json"})
    ti = time.monotonic() - t
    after = (c.get("/summary", headers=ops).json(),
             c.get("/summary", params={"as_of": last // 2}, headers=ops).json())
    ok = r.status_code == 204 and ti <= 10.0 and after == before
    bad += not ok
    print(f"import -> {r.status_code} in {ti:.2f}s (limit 10 s); state equal {after == before}",
          flush=True)
    if a.container:
        import subprocess
        subprocess.run(["docker", "kill", "-s", "KILL", a.container], check=True,
                       capture_output=True)
        t = time.monotonic()
        subprocess.run(["docker", "start", a.container], check=True, capture_output=True)
        while True:
            try:
                if httpx.get(f"{a.base}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() - t > 90:
                break
            time.sleep(0.2)
        tr = time.monotonic() - t
        same = (httpx.get(f"{a.base}/summary", headers=ops).json() == before[0])
        bad += not (tr <= 60 and same)
        print(f"kill -9 + start -> healthy in {tr:.1f}s (limit 60 s); state equal {same}")
    print(f"RESULT over_limit_or_error={bad} worst={worst*1000:.0f}ms")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
