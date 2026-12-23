"""Each strategy must run its own algorithm, take both of its paths and stay correct."""

import json
from dataclasses import replace

import pytest

from benchmarks.generator import build, fraction_edit
from impact.algorithms import STRATEGIES, adaptive, exploration
from impact.algorithms.full import compute_all
from impact.engine import ImpactEngine
from impact.optimizer.estimates import remaining_records
from policies import EAGER_FULL, EAGER_INCREMENTAL, fixed_model

FIRST = {"A": "full", "B": "incremental", "C": "threshold", "D": "probe", "E": "adaptive",
         "F": "predict"}


def small_engine(policy, topology="nested", size=1000):
    graph = build(size, topology, "t0", 7)
    return graph, ImpactEngine(graph.transactions, policy=policy, scratch=True)


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("policy,choice", [(EAGER_FULL, "A"), (EAGER_INCREMENTAL, "B")])
def test_trace_shows_the_real_algorithm(strategy, policy, choice):
    graph, engine = small_engine(policy)
    trace = engine.update(fraction_edit(graph, 0.05), strategy).trace
    assert trace.strategy == strategy
    assert trace.path[0] == FIRST[strategy]
    if strategy in "CDEF":
        assert trace.choice == choice
        assert trace.path[-1] == {"A": "full", "B": "incremental"}[choice]
    if strategy in "DE":
        assert ("switch" in trace.path) == (choice == "A")
    assert not trace.fallback
    assert engine.decisions == compute_all(engine.facts)[0]


def test_full_never_reads_old_decisions():
    graph, engine = small_engine(EAGER_FULL)
    good = dict(engine.decisions)
    engine.decisions = {name: None for name in good}
    result = engine.update({"known": "2026-02-01", "events": []}, "A")
    assert engine.decisions == good and len(result.after) == len(good)


def test_incremental_touches_only_what_it_needs():
    graph, engine = small_engine(EAGER_INCREMENTAL)
    result = engine.update(fraction_edit(graph, 0.01), "B")
    assert result.trace.nodes == len(result.after) == 10


def test_probe_is_reused_or_paid_twice():
    graph, engine = small_engine(EAGER_INCREMENTAL)
    change = fraction_edit(graph, 0.10)
    first = engine.update(change, "D")
    engine.rewind(first)
    second = engine.update(change, "D", reuse_probe=False)
    assert first.trace.discarded_nodes == 0 < second.trace.discarded_nodes
    assert second.trace.nodes == first.trace.nodes + second.trace.discarded_nodes
    assert first.after == second.after


# --- Strategy E in detail ---------------------------------------------------------------------
def late_burst():
    """A long thin chain that suddenly fans out to most of the graph."""
    events = []
    names = [f"engineering:P{number:04d}" for number in range(1200)]
    for number, name in enumerate(names):
        events += [{"kind": "add_record", "record": name, "source": "engineering", "type": "part"},
                   {"kind": "add_revision", "record": name, "revision": "A", "state": "APPROVED",
                    "properties": {"size": 1}}]
        if number:
            events.append({"kind": "add_link", "link": f"L{number}", "dependent": name,
                           "target_ref": names[min(number - 1, 200)], "policy": "FOLLOW",
                           "strength": "STRICT", "fields": ["size"], "basis_revision": "A"})
    change = {"known": "2026-02-01", "events": [
        {"kind": "add_revision", "record": names[0], "revision": "B", "state": "APPROVED",
         "properties": {"size": 2}}]}
    return [{"known": "2026-01-01", "events": events}], change


def burst_policy():
    """Prices at which 1000 waiting records cost more than a rebuild, but 200 do not."""
    return replace(EAGER_INCREMENTAL, full_ns_per_node=1e6, full_ns_per_link=0.0,
                   incremental_ns_per_node=1e4, batch_size=10, patience=0.1, switch_margin=0.0)


def test_adaptive_switches_after_a_late_burst(monkeypatch):
    base, change = late_burst()
    engine = ImpactEngine(base, policy=burst_policy())
    # A fixed clock makes every batch cost the same per record, so the test is repeatable.
    ticks = iter(range(0, 10**12, 20_000_000))
    monkeypatch.setattr(adaptive, "perf_counter_ns", lambda: next(ticks))
    trace = engine.update(change, "E").trace
    decisions = [row["decision"] for row in trace.batches]
    assert decisions[-1] == "switch" and decisions.count("switch") == 1
    assert len(decisions) > 15, "the switch must come late, after the chain"
    assert trace.path == ["adaptive", "incremental", "switch", "full"]
    assert trace.discarded_nodes >= 200
    assert engine.decisions == compute_all(engine.facts)[0]
    follow_up = {"known": "2026-02-02", "events": [
        {"kind": "add_revision", "record": "engineering:P0000", "revision": "C",
         "state": "APPROVED", "properties": {"size": 1}}]}
    engine.update(follow_up, "B")
    assert engine.decisions == compute_all(engine.facts)[0]


def test_adaptive_continues_when_the_rest_is_small():
    base, change = late_burst()
    engine = ImpactEngine(base, policy=EAGER_INCREMENTAL)
    trace = engine.update(change, "E").trace
    assert trace.choice == "B" and trace.path == ["adaptive", "incremental"]
    assert trace.batches and all(row["decision"] == "continue" for row in trace.batches)


def test_remaining_work_guess():
    assert remaining_records(0, 50, 0.0, 100, 1.0) == 0
    assert remaining_records(10, 0, 0.5, 1000, 1.0) == pytest.approx(20)
    assert remaining_records(1, 400, 1.0, 1000, 1.0) == 400
    assert remaining_records(50, 990, 2.0, 1000, 1.0) == 50


# --- Strategy F in detail ----------------------------------------------------------------------------
def test_learned_without_a_model_is_marked():
    graph, engine = small_engine(replace(EAGER_FULL, model=None))
    trace = engine.update(fraction_edit(graph, 0.01), "F").trace
    assert trace.fallback == "missing model" and trace.path == ["incremental"]


def test_learned_features_hold_no_answers():
    from impact.optimizer.features import NAMES
    graph, engine = small_engine(replace(EAGER_FULL, model=fixed_model(1.0, 2.0)))
    result = engine.update(fraction_edit(graph, 0.05), "F")
    features = result.trace.predictions["features"]
    assert len(features) == len(NAMES)
    assert float(len(result.after)) not in features
    json.dumps(result.trace.as_dict())


def test_strategies_are_different_functions():
    assert len({module.run for module in STRATEGIES.values()}) == 6
    assert exploration.run is not adaptive.run


def test_mislabeled_strategy_is_caught(monkeypatch):
    """Negative control: running B under the name A must fail the trace check."""
    from benchmarks.verify_bundle import check_trace
    monkeypatch.setitem(STRATEGIES, "A", STRATEGIES["B"])
    graph, engine = small_engine(EAGER_FULL)
    trace = engine.update(fraction_edit(graph, 0.05), "A").trace
    row = {"strategy": "A", "path": trace.path, "fallback": "", "choice": "", "predictions": {}}
    assert check_trace(row) == "strategy did not execute its own algorithm"
