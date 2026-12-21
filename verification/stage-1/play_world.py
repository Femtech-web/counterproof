"""Verifier: play seeded stage-1 quarters with the kit's world_1 simulator against a service and
compare the service's quarter loss with the spec §14 starting policy on the same quarter.

    <kit>/.venv/bin/python play_world.py --base http://127.0.0.1:PORT --kit <kit> \
        [--seeds 1,2,3] [--size small|large]

The simulator checks rules 3/4 and the exposure listing every day (WorldError on a breach).
The baseline run asks the service for its plan (so day/state stay consistent) but carries out
the §14 policy's upgrades instead, computed from what the world has told the service.
"""
from __future__ import annotations

import argparse
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--kit", required=True)
    ap.add_argument("--seeds", default="11,12,13")
    ap.add_argument("--size", default="small")
    ap.add_argument("--stage", type=int, default=1)
    a = ap.parse_args()
    sys.path.insert(0, a.kit)
    sys.path.insert(0, f"{a.kit}/challenges/exposure/test")
    import importlib
    import functools
    w = importlib.import_module(f"world_{a.stage}")
    w1 = importlib.import_module("world_1")

    class Baseline(w.World):
        def plan(self, slots):
            if a.stage >= 2:
                return self.plan2(slots)
            return self.plan1(slots)

        def plan2(self, slots):
            """Stage-2 starting policy: slots counted by cost; oldest closer that fits; walk
            to the end of the list."""
            self.send("/plans", self.ops, {"day": self.day, "slots": slots}, 201)
            rows = []
            for dep, aid, e in self.pairs():
                if not self.windowed(dep):
                    continue
                closers = self.closers(aid, e)
                if not closers:
                    continue
                adv = self.advisories[aid]
                due = self.due(aid, e["opened_day"], self.day)
                wt = w1.weight(self.criticality(dep, self.day), adv["severity"],
                               self.exploited_day(aid), self.day, due)
                rows.append((-wt, dep, aid, e["package"], closers))
            rows.sort(key=lambda r: r[:3])
            done, ups = set(), []
            for _, dep, _, key, closers in rows:
                if (dep, key) in done:
                    continue
                cmp = lambda x, y: -1 if self.older(key, x, y) else (1 if self.older(key, y, x) else 0)  # noqa: E731
                for v in sorted(closers, key=functools.cmp_to_key(cmp)):
                    u = {"deployment_id": dep, **self.named(key), "version": v}
                    if self.cost(ups + [u]) <= slots:
                        ups.append(u)
                        done.add((dep, key))
                        break
            for u in ups:
                self.truth[u["deployment_id"]][self.key_of(u)] = u["version"]

        def plan1(self, slots):
            self.send("/plans", self.ops, {"day": self.day, "slots": slots}, 201)
            rows = []
            for dep, aid, e in self.pairs():
                if not self.windowed(dep):
                    continue
                closers = self.closers(aid, e)
                if not closers:
                    continue
                adv = self.advisories[aid]
                due = w1.fix_by(e["opened_day"], adv["severity"])
                wt = w1.weight(self.criticality(dep, self.day), adv["severity"],
                              adv["exploited_day"], self.day, due)
                oldest = sorted(closers, key=w1.version)[0]
                rows.append((-wt, dep, aid, e["package"], oldest))
            rows.sort()
            done, ups = set(), []
            for _, dep, _, pkg, v in rows:
                if len(ups) >= slots:
                    break
                if (dep, pkg) in done:
                    continue
                done.add((dep, pkg))
                ups.append({"deployment_id": dep, "package": pkg, "version": v})
            for u in ups:
                self.truth[u["deployment_id"]][u["package"]] = u["version"]

    sizes = {"small": dict(deployments=60, teams=4, packages=30, advisories=120, days=60),
             "large": w1.largest()}[a.size]
    total_s = total_b = 0
    for seed in [int(s) for s in a.seeds.split(",")]:
        q = w.make_quarter(seed, **sizes)
        t = time.monotonic()
        http = w1.Http(a.base)
        world = w.World(q, http)
        svc = world.play()
        getattr(w, "audit", w1.audit)(world)
        ts = time.monotonic() - t
        http.close()
        http = w1.Http(a.base)
        base = Baseline(q, http).play()
        http.close()
        total_s += svc.loss
        total_b += base.loss
        print(f"seed {seed} size {a.size}: service loss {svc.loss} baseline loss {base.loss} "
              f"ratio {svc.loss / base.loss if base.loss else float('nan'):.4f} "
              f"days {svc.days} play {ts:.1f}s")
    print(f"TOTAL service {total_s} baseline {total_b} "
          f"{'BETTER' if total_s < total_b else 'NOT BETTER'}")


if __name__ == "__main__":
    main()
