"""Stress Stage 4 corrections and distinct historical reads over local HTTP.

Run python -B bench/late_volume.py [--burst]. Uses a temporary database.
Each of 300 deployments runs 30 packages, all 600 advisories cover those
packages, and the other released packages exercise catalogue volume.
"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from http.client import HTTPConnection
from math import ceil
from threading import Barrier
import sys

from history import service


def running(major):
    return [dict(package=f"p{i}", version=f"{major}.0.0") for i in range(30)]


def prepare(client):
    for i in range(100):
        for major in range(1, 31):
            client.request("/releases", dict(day=0, package=f"p{i}", version=f"{major}.0.0"), "feed")
    for did in client.ids:
        client.request(f"/deployments/{did}/scans", dict(day=0, packages=running(1)), "scanner")
    for i in range(600):
        client.request("/advisories", dict(day=i//5, advisory_id=f"a{i}", package=f"p{i%30}",
                       severity=95, likelihood=100, ranges=[dict(introduced=None, fixed="5.0.0")]), "feed")
    for day in range(120, 180):
        client.request(f"/advisories/a{day}/amendments", dict(day=day, severity=80), "feed")
    assert client.request("/summary")["open_exposures"] == 180000
    print("20 teams, 300 deployments, 100 packages, 3000 releases, 600 advisories, "
          "180 days, 180000 open exposures before late scans", flush=True)


def burst(client):
    ready = Barrier(50)

    def query(i):
        session = copy(client)
        session.conn = HTTPConnection(*client.conn.sock.getpeername(), timeout=30)
        session.request("/health")
        ready.wait(timeout=30)
        try:
            session.request(f"/summary?as_of={125+i}&known={125+i}")
            return session.ms
        finally:
            session.conn.close()

    with ThreadPoolExecutor(max_workers=50) as pool:
        return list(pool.map(query, range(50)))


def measure(client, concurrent):
    times = defaultdict(list)
    for i, did in enumerate(client.ids):
        client.request(f"/deployments/{did}/scans", dict(day=165+i%14, packages=running(5)), "scanner")
        times["late"].append(client.ms)
    for i in range(50):
        day = 130+i
        known = day if i % 2 == 0 else 179
        for path in ("summary", "exposures"):
            data = client.request(f"/{path}?as_of={day}&known={known}")
            times[path].append(client.ms)
            if path == "summary":
                closed = sum(165+j%14 <= day for j in range(300)) if known == 179 else 0
                assert data["open_exposures"] == (300-closed)*600, data
    if concurrent:
        times["summary_burst"] = burst(client)
    for label, samples in times.items():
        print(f"{label} n={len(samples)} mean_ms={sum(samples)/len(samples):.2f} "
              f"p95_ms={sorted(samples)[ceil(.95*len(samples))-1]:.2f} max_ms={max(samples):.2f} "
              f"over_1s={sum(ms > 1000 for ms in samples)}", flush=True)


if __name__ == "__main__":
    with service(300, 20) as local:
        prepare(local)
        measure(local, "--burst" in sys.argv)
