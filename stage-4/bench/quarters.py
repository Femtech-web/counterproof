"""Compare the Stage 4 starting policy with make_plan in the kit simulator.

Set PYTHONPATH to the kit's challenges/exposure/test and use its Python.
This adapter calls Fleet in process. World checks plans, exposures and loss,
but this benchmark does not measure HTTP, authorization or persistence.
"""
from collections import defaultdict
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import domain
from fleet import Fleet
import world_4


def starting_plan(day, slots, deployments, releases, advisories, exposures, requires):
    """§14 with Stage 3 repeated walks and minimum-cardinality bundles."""
    graph = domain._Graph(deployments, releases, requires)
    states, masks, ranked = {}, {}, []
    for e in exposures:
        if e.get("accepted_until") is not None:
            continue
        did, aid = e["deployment_id"], e["advisory_id"]
        dep, adv = deployments[did], advisories[aid]
        if not domain._eligible(dep, day):
            continue
        p = e["ecosystem"], e["package"]
        if aid not in masks:
            masks[aid] = graph.closers(p, adv["ranges"])
        if did not in states:
            states[did] = domain._Selection(graph, dep["packages"])
        if masks[aid] & states[did].domains[p]:
            score = domain.weight(dep["criticality"], adv["severity"], adv["exploited_day"],
                                  e["fix_by"], day)
            ranked.append((-score, did, aid, p))
    ranked.sort()
    free, result = defaultdict(int), []

    def add(did, moves):
        nonlocal slots
        assert states[did].accept(moves)
        for p, i in moves.items():
            slots -= int(not (free[p] & (1 << i)))
            if p[0] != "plain":
                free[p] |= 1 << i
            result.append(dict(deployment_id=did, ecosystem=p[0], package=p[1],
                               version=graph.names[p][i]))

    while True:
        count = len(result)
        for _, did, aid, p in ranked:
            state = states[did]
            # In the single-upgrade walk, an older target must come first
            # even if a newer one could share a slot.
            options = masks[aid] & state.domains.get(p, 0)
            if not slots:
                options &= free[p]
            while options:
                bit = options & -options
                moves = state.find(p, bit, free, slots, limit=1)
                if moves:
                    add(did, moves)
                    break
                options ^= bit
        if len(result) != count:
            continue
        for _, did, aid, p in ranked:
            state = states[did]
            moves = state.find(p, masks[aid], free, slots, oldest=True)
            if moves:
                for limit in range(2, len(moves)):
                    smaller = state.find(p, masks[aid], free, slots, limit=limit, oldest=True)
                    if smaller:
                        moves = smaller
                        break
                add(did, moves)
                break
        else:
            return result


class Local:
    def __init__(self, policy):
        self.policy = policy
        self.times = []

    def reset(self, body):
        self.fleet = Fleet(body)

    def get(self, path, token, **params):
        assert path == "/exposures"
        return self.fleet.exposures(self.fleet.callers[token], {k: str(v) for k, v in params.items()})

    def post(self, path, token, body, key):
        parts = path.strip("/").split("/")
        if path != "/plans":
            target = parts[1] if len(parts) == 3 else self.fleet.callers[token]
            return self.fleet.apply(parts[-1], target, body)
        day = body["day"]
        start = perf_counter()
        upgrades = self.policy(day, body["slots"], *self.fleet.plan_inputs(day),
                               requires=self.fleet.requires)
        self.times.append((perf_counter() - start) * 1000)
        self.fleet.day = day
        return 201, {"plan": {**body, "upgrades": upgrades}}


def compare(seeds):
    totals = [0, 0]
    for profile in world_4.PROFILES:
        for seed in seeds:
            quarter = world_4.make_quarter(seed, profile=profile)
            for i, policy in enumerate((starting_plan, domain.make_plan)):
                adapter = Local(policy)
                result = world_4.World(quarter, adapter).play()
                totals[i] += result.loss
                print(f"{profile} {seed} {policy.__name__} days={result.days} loss={result.loss} "
                      f"mean_ms={sum(adapter.times)/len(adapter.times):.2f} "
                      f"max_ms={max(adapter.times):.2f}", flush=True)
    print(f"starting={totals[0]} planner={totals[1]} ratio={totals[1]/totals[0]:.5f}")


if __name__ == "__main__":
    compare(list(map(int, sys.argv[1:])) or [17, 29])
