"""Verifier: play seeded stage-4 quarters with the kit world_4 simulator against a service
(amendments, withdrawals, late scans and flags, acceptances, failed upgrades; world_4.audit incl. `known` reads) and compare the
service's loss with the stage-4 starting policy (stage-3 policy, accepted exposures left off) on the same quarter.

    <kit>/.venv/bin/python play_world4.py --base http://127.0.0.1:PORT --kit <kit> \
        [--seeds 1,2] [--size small|large] [--profiles standard,shared,staggered] [--audit default|all]

The baseline asks the service for its plan (to keep day/state consistent) but carries out the
policy's upgrades instead, computed from what the world has told the service.
"""
from __future__ import annotations

import argparse
import functools
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--kit", required=True)
    ap.add_argument("--seeds", default="31,59")
    ap.add_argument("--size", default="small")
    ap.add_argument("--profiles", default="standard,shared,staggered,interrupted")
    ap.add_argument("--audit", default="default")
    ap.add_argument("--no-baseline", action="store_true")
    a = ap.parse_args()
    sys.path.insert(0, a.kit)
    sys.path.insert(0, f"{a.kit}/challenges/exposure/test")
    import world_1 as w1
    import world_4 as w

    class Baseline(w.World):
        def plan(self, slots):
            self.send("/plans", self.ops, {"day": self.day, "slots": slots}, 201)
            rows = []
            for dep, aid, e in self.pairs():
                if not self.windowed(dep) or not self.owed(dep, aid):
                    continue
                closers = self.closers(aid, e)
                if not closers:
                    continue
                key = e["package"]
                cmp = lambda x, y, k=key: -1 if self.older(k, x, y) else (1 if self.older(k, y, x) else 0)  # noqa: E731
                closers = sorted(closers, key=functools.cmp_to_key(cmp))
                adv = self.advisories[aid]
                due = self.due(aid, e["opened_day"], self.day)
                wt = w1.weight(self.criticality(dep, self.day), adv["severity"],
                               self.exploited_day(aid), self.day, due)
                rows.append((-wt, dep, aid, key, closers))
            rows.sort(key=lambda r: r[:3])
            done, ups = set(), []
            while True:
                added = True
                while added:
                    added = False
                    for _, dep, _, key, closers in rows:
                        if (dep, key) in done:
                            continue
                        for v in closers:
                            u = {"deployment_id": dep, **self.named(key), "version": v}
                            if self.cost(ups + [u]) <= slots and self.broken(dep, ups + [u]) is None:
                                ups.append(u)
                                done.add((dep, key))
                                added = True
                                break
                found = None
                for _, dep, _, key, closers in rows:
                    if (dep, key) in done:
                        continue
                    found = self.closing(ups, slots, done, dep, closers, key)
                    if found:
                        break
                if not found:
                    break
                ups += found
                done |= {(u["deployment_id"], self.key_of(u)) for u in found}
            for u in ups:
                if self.carried(u):
                    self.truth[u["deployment_id"]][self.key_of(u)] = u["version"]

    sizes = {"small": dict(deployments=60, teams=4, packages=30, advisories=120, days=60),
             "large": None}[a.size]
    total_s = total_b = 0
    for profile in a.profiles.split(","):
        for seed in [int(s) for s in a.seeds.split(",")]:
            size = sizes or w.largest(profile)
            q = w.make_quarter(seed, **size, profile=profile)
            t = time.monotonic()
            http = w1.Http(a.base)
            world = w.World(q, http)
            svc = world.play()
            tp = time.monotonic() - t
            w.audit(world, days="all" if a.audit == "all" else None)
            ta = time.monotonic() - t - tp
            http.close()
            line = (f"profile {profile} seed {seed} size {a.size}: service loss {svc.loss} "
                    f"days {svc.days} play {tp:.1f}s audit {ta:.1f}s")
            if not a.no_baseline:
                http = w1.Http(a.base)
                base = Baseline(q, http).play()
                http.close()
                total_s += svc.loss
                total_b += base.loss
                line += (f" baseline loss {base.loss} ratio "
                         f"{svc.loss / base.loss if base.loss else float('nan'):.4f}")
            print(line, flush=True)
    if not a.no_baseline:
        print(f"TOTAL service {total_s} baseline {total_b} "
              f"{'BETTER' if total_s < total_b else 'NOT BETTER'}")


if __name__ == "__main__":
    main()
