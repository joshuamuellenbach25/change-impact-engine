"""Random graphs and long edit series: every strategy against the independent oracle."""

import random

import pytest

from helpers import as_oracle, check_against_oracle, check_structure, solve
from impact.algorithms import STRATEGIES
from impact.algorithms.incremental import IncrementalOptions, IncrementalRun
from impact.engine import ImpactEngine
from impact.history import decisions_at
from policies import EAGER_FULL, EAGER_INCREMENTAL
from random_worlds import World


@pytest.mark.parametrize("seed", range(60))
def test_all_strategies_agree_after_each_edit(seed):
    world = World(seed, 6 + seed % 14)
    steps = world.start()
    policy = (EAGER_FULL, EAGER_INCREMENTAL)[seed % 2]
    engines = {name: ImpactEngine(steps, policy=policy) for name in STRATEGIES}
    for _ in range(12):
        change = world.edit()
        steps.append(change)
        results = {name: engine.update(change, name) for name, engine in engines.items()}
        assert all(result.after == results["A"].after for result in results.values())
        for engine in engines.values():
            check_structure(engine)
        check_against_oracle(engines["B"], steps)


def test_long_series_with_mixed_strategies():
    """Whatever strategy ran before, the next one must start from a good state."""
    world, pick = World(99, 25), random.Random(5)
    steps = world.start()
    engine = ImpactEngine(steps, policy=EAGER_INCREMENTAL)
    for _ in range(250):
        change = world.edit()
        steps.append(change)
        engine.policy = pick.choice([EAGER_FULL, EAGER_INCREMENTAL])
        engine.update(change, pick.choice(list(STRATEGIES)))
        check_structure(engine)
    check_against_oracle(engine, steps)


@pytest.mark.parametrize("seed", range(40))
def test_history_matches_the_oracle(seed):
    world, pick = World(seed + 500, 10), random.Random(seed)
    steps = world.start() + [world.edit() for _ in range(15)]
    for _ in range(4):
        dates = {"effective": world.date(world.day - pick.randint(0, 40)),
                 "known": world.date(world.day - pick.randint(0, 25))}
        found = as_oracle(decisions_at(steps, ["public"], **dates))
        assert found == solve(steps, {"public"}, **dates), dates


@pytest.mark.parametrize("seed", range(25))
def test_rewind_and_exact_ablations(seed):
    world = World(seed + 900, 12)
    engine = ImpactEngine(world.start(), scratch=True)
    for _ in range(8):
        change, before = world.edit(), dict(engine.decisions)
        first = engine.update(change, "B")
        engine.rewind(first)
        assert engine.decisions == before
        check_structure(engine)
        for options in (IncrementalOptions(reverse_index=False),
                        IncrementalOptions(reuse_cache=False),
                        IncrementalOptions(field_filter=False)):
            again = engine.update(change, "B", options)
            assert again.after == first.after
            engine.rewind(again)
        engine.update(change, "B")


@pytest.mark.parametrize("seed", range(20))
def test_event_order_does_not_matter(seed):
    """Loading the same dated facts in another record order gives the same answers."""
    base = World(seed + 300, 12).start()
    records = [e for e in base[0]["events"] if e["kind"] != "add_link"]
    links = [e for e in base[0]["events"] if e["kind"] == "add_link"]
    pairs = [records[i:i + 2] for i in range(0, len(records), 2)]
    pick = random.Random(seed)
    pick.shuffle(pairs)
    pick.shuffle(links)
    other = [{"known": base[0]["known"], "events": [e for p in pairs for e in p] + links}]
    assert ImpactEngine(base).decisions == ImpactEngine(other).decisions


def test_dropped_removal_is_caught(monkeypatch):
    """Negative control: forget that removed links matter, and the oracle check must fail."""
    original = IncrementalRun.start

    def forgetful(self):
        self.options = IncrementalOptions(old_edges=False)
        original(self)

    monkeypatch.setattr(IncrementalRun, "start", forgetful)
    failures = 0
    for seed in range(30):
        world = World(seed, 10)
        steps = world.start()
        engine = ImpactEngine(steps, policy=EAGER_INCREMENTAL)
        for _ in range(12):
            change = world.edit()
            steps.append(change)
            engine.update(change, "B")
        try:
            check_against_oracle(engine, steps)
        except AssertionError:
            failures += 1
    assert failures > 0
