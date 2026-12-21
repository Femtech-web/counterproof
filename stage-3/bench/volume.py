"""Time the planner and replay checker at the Stage 3 fleet and release limits."""
import random
import sys
from collections import defaultdict
from time import perf_counter

from compare import fleet, publish, scan
from domain import make_plan, plan_valid, version_key


def volume(seed, slots):
    rng = random.Random(seed)
    deps, releases = fleet(rng, 300, 30, 30, 100, all_open=True)
    advisories, grouped = {}, defaultdict(list)
    for _ in range(600):
        publish(rng, 0, releases, advisories, grouped)
    exposures = list(scan(0, deps, advisories, grouped, {}).values())
    # Make dependent chains within each ecosystem. A client accepts its
    # dependency up through the client's own release, inclusive.
    previous, requires = {}, {}
    for p, versions in releases.items():
        eco, name = p
        if eco in previous:
            requires[p] = {version_key(eco, v): [
                dict(package=previous[eco], range=dict(introduced=None, fixed=hi))]
                for v, hi in zip(versions, versions[1:] + [None])}
        previous[eco] = name
    args = (90, slots, deps, releases, advisories, exposures)
    start = perf_counter()
    upgrades = make_plan(*args, requires=requires)
    stop = perf_counter()
    assert plan_valid(*args, upgrades, requires=requires)
    end = perf_counter()
    print(f"seed={seed} slots={slots} exposures={len(exposures)} upgrades={len(upgrades)} "
          f"plan_ms={(stop-start)*1000:.2f} replay_ms={(end-stop)*1000:.2f}")


if __name__ == "__main__":
    for s in list(map(int, sys.argv[1:])) or [17, 29, 43]:
        for budget in (10, 1000):
            volume(s, budget)
