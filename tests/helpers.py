"""Shared checks: compare the engine with a fresh run and with the independent oracle."""

from __future__ import annotations

from impact.algorithms.full import compute_all
from impact.engine import ImpactEngine
from verification.oracle import solve


def as_oracle(decisions: dict) -> dict:
    """Put engine decisions into the oracle's shape."""
    return {name: {"status": item.status, "revision": item.revision,
                   "affected": dict(item.affected), "reasons": {tuple(r) for r in item.reasons}}
            for name, item in decisions.items()}


def check_structure(engine: ImpactEngine) -> None:
    """Arrows, ranks and groups must match what a fresh build would allow."""
    fresh = compute_all(engine.facts)[1]
    kept = engine.structure
    assert kept.transmit == fresh.transmit
    assert kept.members == fresh.members
    assert kept.group_of == fresh.group_of
    for link, target in kept.transmit.items():
        dependent = engine.facts.links[link].dependent
        group = kept.group_of.get(target)
        if group is None or group != kept.group_of.get(dependent):
            assert kept.rank.get(target, 0) < kept.rank.get(dependent, 0)


def check_against_oracle(engine: ImpactEngine, transactions: list[dict]) -> None:
    expected = solve(transactions, set(engine.facts.viewer))
    actual = as_oracle(engine.decisions)
    assert actual.keys() == expected.keys()
    for name in expected:
        assert actual[name] == expected[name], (name, actual[name], expected[name])
