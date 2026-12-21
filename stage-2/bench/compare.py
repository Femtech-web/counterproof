"""Run from stage-2 with python -B bench/compare.py [SEED ...].

Offline synthetic workloads. Each policy sees the same releases, advisories,
windows, freezes, yanks and initial scans. A simulated scan applies its upgrades before loss
is measured. The separate full-volume case times only make_plan.
"""
import random
import sys
from collections import defaultdict
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from domain import ECOSYSTEMS, fix_by, in_ranges, make_plan, parse_version, weight


def package(row):
    return row["ecosystem"], row["package"]


def slot(did, key, version):
    return key, parse_version(version, key[0]), did if key[0] == "plain" else None


def starting_plan(day, slots, deployments, releases, advisories, exposures):
    """Stage 2 §14. Even at capacity a shared slot may still fit."""
    ranked = []
    for e in exposures:
        did, aid = e["deployment_id"], e["advisory_id"]
        dep, adv = deployments[did], advisories[aid]
        if not dep.get("frozen") and day % 7 in dep["windows"]:
            score = weight(dep["criticality"], adv["severity"], adv["exploited_day"],
                           e["fix_by"], day)
            ranked.append((-score, did, aid, package(e), e["version"]))
    selected, occupied = {}, set()
    for _, did, aid, key, current in sorted(ranked):
        if (did, key) in selected:
            continue
        eco, name = key
        # The synthetic release lists are generated in ascending order.
        for v in releases[key]:
            if parse_version(v, eco) <= parse_version(current, eco):
                continue
            if in_ranges(eco, v, advisories[aid]["ranges"]):
                continue
            cost_key = slot(did, key, v)
            if len(occupied) < slots or cost_key in occupied:
                occupied.add(cost_key)
                selected[did, key] = dict(deployment_id=did, ecosystem=eco, package=name, version=v)
                break
    return list(selected.values())


def fleet(rng, count, packages, installs, size, all_open=False):
    releases = {(ECOSYSTEMS[i % len(ECOSYSTEMS)], f"pkg-{i // len(ECOSYSTEMS)}"):
                [f"1.{j}.0" for j in range(size)] for i in range(packages)}
    deployments = {}
    for i in range(count):
        picked = rng.sample(list(releases), installs)
        windows = list(range(7)) if all_open else rng.sample(range(7), rng.randint(1, 4))
        deployments[f"d{i}"] = dict(criticality=rng.randint(1, 5), windows=windows,
                                     packages={p: rng.choice(releases[p][:-1]) for p in picked})
    return deployments, releases


def publish(rng, day, releases, advisories, by_package):
    pkg = rng.choice(list(releases))
    versions = releases[pkg]
    lo, hi = sorted(rng.sample(versions, 2), key=lambda v: parse_version(v, pkg[0]))
    aid = f"adv-{len(advisories)}"
    advisories[aid] = dict(ecosystem=pkg[0], package=pkg[1], severity=rng.randint(0, 100),
                           ranges=[dict(introduced=lo, fixed=hi)],
                           likelihood=rng.randint(0, 500), published_day=day, exploited_day=None)
    by_package[pkg].append(aid)


def scan(day, deployments, advisories, by_package, previous):
    current = {}
    for did, dep in deployments.items():
        for pkg, version in dep["packages"].items():
            for aid in by_package[pkg]:
                a = advisories[aid]
                if in_ranges(pkg[0], version, a["ranges"]):
                    old = previous.get((did, aid))
                    opened = old["opened_day"] if old else day
                    current[did, aid] = dict(deployment_id=did, advisory_id=aid,
                                              ecosystem=pkg[0], package=pkg[1],
                                              version=version, opened_day=opened,
                                              fix_by=fix_by(opened, a["severity"]))
    return current


def quarter(seed, policy):
    rng = random.Random(seed)
    deps, releases = fleet(rng, 35, 16, 7, 8)
    advisories, grouped, active = {}, defaultdict(list), {}
    yanked = defaultdict(set)
    loss = 0
    for day in range(90):
        versions = rng.choice(list(releases.values()))
        versions.append(f"1.{len(versions)}.0")
        for _ in range(rng.randint(1, 3)):
            publish(rng, day, releases, advisories, grouped)
        for adv in advisories.values():
            if day == adv["published_day"] + 5 and rng.randrange(1000) < adv["likelihood"]:
                adv["exploited_day"] = day
        active = scan(day, deps, advisories, grouped, active)
        for dep in deps.values():
            dep["frozen"] = rng.randrange(15) == 0
        if day % 4 == 0:
            key = rng.choice(list(releases))
            yanked[key].add(rng.choice(releases[key]))
        live = {key: [v for v in versions if v not in yanked[key]]
                for key, versions in releases.items()}
        slots = rng.randint(2, 10)
        plan = policy(day, slots, deps, live, advisories, list(active.values()))
        occupied = {slot(u["deployment_id"], package(u), u["version"]) for u in plan}
        assert len(occupied) <= slots
        used = set()
        for u in plan:
            did, pkg, v = u["deployment_id"], package(u), u["version"]
            dep = deps[did]
            assert (did, pkg) not in used and day % 7 in dep["windows"]
            assert not dep["frozen"] and v in live[pkg]
            assert parse_version(v, pkg[0]) > parse_version(dep["packages"][pkg], pkg[0])
            used.add((did, pkg))
            dep["packages"][pkg] = v
        if len(occupied) < slots:
            remaining = [e for e in active.values()
                         if (e["deployment_id"], package(e)) not in used]
            assert not starting_plan(day, 1, deps, live, advisories, remaining)
        active = scan(day, deps, advisories, grouped, active)
        for (did, aid), e in active.items():
            adv = advisories[aid]
            loss += weight(deps[did]["criticality"], adv["severity"], adv["exploited_day"],
                           e["fix_by"], day)
    return loss


def full_volume(seed):
    rng = random.Random(seed)
    deps, releases = fleet(rng, 300, 30, 30, 100, all_open=True)
    advisories, grouped = {}, defaultdict(list)
    for _ in range(600):
        publish(rng, 0, releases, advisories, grouped)
    exposures = list(scan(0, deps, advisories, grouped, {}).values())
    start = perf_counter()
    upgrades = make_plan(90, 1000, deps, releases, advisories, exposures)
    elapsed = perf_counter() - start
    print(f"seed={seed} exposures={len(exposures)} upgrades={len(upgrades)} plan_ms={elapsed*1000:.2f}")


if __name__ == "__main__":
    seeds = list(map(int, sys.argv[1:])) or [17, 29, 43]
    base_total = chosen_total = 0
    for seed in seeds:
        base = quarter(seed, starting_plan)
        chosen = quarter(seed, make_plan)
        print(f"seed={seed} starting_loss={base} planner_loss={chosen}")
        base_total += base
        chosen_total += chosen
        full_volume(seed)
    print(f"total starting_loss={base_total} planner_loss={chosen_total}")
