"""Exhaustive oracle on small random installed graphs. Run with python -B bench/check_plans.py."""
from itertools import product
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from domain import ECOSYSTEMS, make_plan, plan_valid, version_key, in_ranges
from compare import scan, package, slot


def instance(rng):
    eco = rng.choice(ECOSYSTEMS)
    names = [(eco, str(i)) for i in range(rng.randint(2, 5))]
    versions = ["1.0.0", "2.0.0", "3.0.0"]
    deps, releases, requires, advisories, grouped = {}, {}, {}, {}, {}
    for p in names:
        releases[p] = [v for v in versions if rng.random() < .85]
        requires[p] = {}
        for v in versions:
            edges = []
            for q in names:
                if q == p or rng.random() > .3:
                    continue
                a, b = sorted(rng.sample(range(4), 2))
                edges.append(dict(package=q[1], range=dict(
                    introduced=versions[a] if a else None, fixed=versions[b] if b < 3 else None)))
            requires[p][version_key(eco, v)] = edges
        grouped[p] = []
        for _ in range(rng.randint(0, 2)):
            aid = str(len(advisories))
            grouped[p].append(aid)
            advisories[aid] = dict(ecosystem=eco, package=p[1], severity=rng.randint(0, 100),
                                   likelihood=100, exploited_day=None,
                                   ranges=[dict(introduced=None, fixed=rng.choice(versions[1:] + [None]))])
    for did in ("a", "b"):
        packages = {p: rng.choice(versions[:2]) for p in names if rng.random() < .9}
        deps[did] = dict(criticality=3, packages=packages, frozen=rng.random() < .1,
                         windows=[1] if rng.random() < .1 else [0])
    active = list(scan(0, deps, advisories, grouped, {}).values())
    for entry in active:
        entry["accepted_until"] = rng.choice([None, None, 0, 10])
    return (0, rng.randint(0, 6), deps, releases, advisories, active), requires


def enumerate_legal(args, requires):
    day, _, deployments, releases, advisories, exposures = args
    legal = {}
    for did, dep in deployments.items():
        installed = dep["packages"]
        choices = [[v] + [w for w in releases[p] if version_key(p[0], w) > version_key(p[0], v)
                          and not dep["frozen"] and day % 7 in dep["windows"]]
                   for p, v in installed.items()]
        legal[did] = {}
        for combo in product(*choices):
            after = dict(zip(installed, combo))
            changes = frozenset(after.items() - installed.items())
            moved = dict(changes)
            for p, v in after.items():
                if any((p in moved or (p[0], r["package"]) in moved) and
                       not in_ranges(p[0], after.get((p[0], r["package"])), [r["range"]])
                       for r in requires[p][version_key(p[0], v)]):
                    break
            else:
                closes = {package(e) for e in exposures if e["deployment_id"] == did
                          and e["accepted_until"] is None
                          and not in_ranges(e["ecosystem"], after[package(e)],
                                            advisories[e["advisory_id"]]["ranges"])}
                legal[did][changes] = closes
    return legal


def oracle(args, legal, upgrades):
    _, slots, deps, *_ = args
    moves = {did: frozenset((package(u), u["version"]) for u in upgrades
                            if u["deployment_id"] == did) for did in deps}
    used = {slot(u["deployment_id"], package(u), u["version"]) for u in upgrades}
    if len(used) > slots or sum(map(len, moves.values())) != len(upgrades):
        return False
    for did, chosen in moves.items():
        if chosen not in legal[did]:
            return False
        if len(used) < slots:
            for extension, closes in legal[did].items():
                if extension > chosen and closes - dict(chosen).keys():
                    if len(used | {slot(did, p, v) for p, v in extension}) <= slots:
                        return False
    return True


def run(n):
    counts = [0, 0]
    for seed in range(n):
        rng = random.Random(seed)
        args, requirements = instance(rng)
        legal = enumerate_legal(args, requirements)
        plan = make_plan(*args, requires=requirements)
        assert oracle(args, legal, plan), (seed, plan)
        alternative = [dict(deployment_id=did, ecosystem=p[0], package=p[1], version=v)
                       for did, choices in legal.items() for p, v in rng.choice(list(choices))]
        for case in (plan, [], plan[:-1], alternative, plan + plan[:1]):
            expected = oracle(args, legal, case)
            assert plan_valid(*args, case, requires=requirements) == expected, (seed, case)
            counts[expected] += 1
    print(f"{n} plans, {sum(counts)} replay checks: {counts[1]} valid, {counts[0]} invalid")


def accepted_risk():
    """A paid slot must target the unaccepted exposure even at zero weight."""
    p = ("plain", "p")
    deps = {"d": dict(packages={p: "1.0.0"}, windows=[0], criticality=2)}
    releases = {p: ["1.0.0", "2.0.0", "3.0.0"]}
    advisories = {}
    for aid, fixed, severity in [("a", "2.0.0", 100), ("b", "3.0.0", 0)]:
        advisories[aid] = dict(ecosystem="plain", package="p", likelihood=0, severity=severity,
                               exploited_day=None, ranges=[dict(introduced=None, fixed=fixed)])
    args = (0, 1, deps, releases, advisories)
    rows = [dict(ecosystem="plain", package="p", deployment_id="d", advisory_id=aid,
                 version="1.0.0", accepted_until=0, fix_by=7 if aid == "a" else 180)
            for aid in advisories]
    assert make_plan(*args, rows) == []
    assert plan_valid(*args, rows, [])
    rows[1]["accepted_until"] = None
    assert not plan_valid(*args, rows, [])
    expected = [dict(deployment_id="d", ecosystem="plain", package="p", version="3.0.0")]
    assert make_plan(*args, rows) == expected
    # No scan followed. A plan alone must not remove the old installation.
    deps["d"]["windows"].append(1)
    rows[0]["accepted_until"] = None
    assert make_plan(1, *args[1:], rows) == expected


def impossible_chain():
    """Many equivalent client versions, with no valid release at the end."""
    keys = [("plain", f"p{i}") for i in range(30)]
    versions = [f"1.{i}.0" for i in range(100)]
    releases = dict.fromkeys(keys, versions)
    deps = {"d": dict(criticality=5, windows=[0], packages=dict.fromkeys(keys, versions[0]))}
    requires = {}
    for i, p in enumerate(keys):
        child = keys[i + 1][1] if i + 1 < len(keys) else "absent"
        edge = dict(package=child, range=dict(introduced=versions[1], fixed=None))
        requires[p] = {version_key(p[0], v): [edge] for v in versions[1:]}
    adv = {"a": dict(ecosystem="plain", package=keys[0][1], severity=100,
                     likelihood=100, exploited_day=None,
                     ranges=[dict(introduced=None, fixed=versions[1])])}
    active = [dict(deployment_id="d", ecosystem="plain", package=keys[0][1],
                   advisory_id="a", version=versions[0], fix_by=7)]
    args = (0, 30, deps, releases, adv, active)
    assert not make_plan(*args, requires=requires)
    assert plan_valid(*args, [], requires=requires)


if __name__ == "__main__":
    accepted_risk()
    impossible_chain()
    run(int(sys.argv[1]) if len(sys.argv) > 1 else 2000)
