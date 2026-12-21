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
    a = ap.parse_args()
    sys.path.insert(0, a.kit)
    sys.path.insert(0, f"{a.kit}/challenges/exposure/test")
    import world_1 as w  # noqa: E402

    class Baseline(w.World):
        def plan(self, slots):
            self.send("/plans", self.ops, {"day": self.day, "slots": slots}, 201)
            rows = []
            for dep, aid, e in self.pairs():
                if not self.windowed(dep):
                    continue
                closers = self.closers(aid, e)
                if not closers:
                    continue
                adv = self.advisories[aid]
                due = w.fix_by(e["opened_day"], adv["severity"])
                wt = w.weight(self.criticality(dep, self.day), adv["severity"],
                              adv["exploited_day"], self.day, due)
                oldest = sorted(closers, key=w.version)[0]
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
             "large": w.largest()}[a.size]
    total_s = total_b = 0
    for seed in [int(s) for s in a.seeds.split(",")]:
        q = w.make_quarter(seed, **sizes)
        t = time.monotonic()
        http = w.Http(a.base)
        world = w.World(q, http)
        svc = world.play()
        w.audit(world)
        ts = time.monotonic() - t
        http.close()
        http = w.Http(a.base)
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
