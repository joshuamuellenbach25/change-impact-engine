"""Every strategy must give the independently labeled answers."""

import hashlib
import json
from pathlib import Path

import pytest

from impact.algorithms import STRATEGIES
from impact.engine import ImpactEngine
from impact.explain import evidence_paths
from impact.history import decisions_at
from helpers import as_oracle, solve
from policies import EAGER_FULL, EAGER_INCREMENTAL

FOLDER = Path(__file__).parent / "labeled"
CASES = [case for name in ("cases_dev.json", "cases_holdout.json")
         for case in json.loads((FOLDER / name).read_text())]


def simplify(decisions: dict) -> dict:
    return {name: {"status": item["status"], "revision": item["revision"],
                   "reasons": {(r[0], r[2], r[5], r[3]) for r in item["reasons"]}}
            for name, item in decisions.items()}


def expected_of(case: dict) -> dict:
    return {name: {"status": item["status"], "revision": item["revision"],
                   "reasons": {tuple(reason) for reason in item["reasons"]}}
            for name, item in case["expected"].items()}


def test_labels_are_frozen():
    for line in (FOLDER / "CHECKSUMS.txt").read_text().splitlines():
        digest, name = line.split()
        assert hashlib.sha256((FOLDER / name).read_bytes()).hexdigest() == digest, name


def test_enough_cases():
    assert len(CASES) >= 100
    assert len({case["id"] for case in CASES}) == len(CASES)


@pytest.mark.parametrize("policy", [EAGER_FULL, EAGER_INCREMENTAL], ids=["full", "incremental"])
@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_case(case, strategy, policy):
    engine = ImpactEngine(case["base"], viewer=case["viewer"], policy=policy)
    engine.update(case["change"], strategy)
    decisions = engine.decisions
    if case["view"]:
        decisions = decisions_at([*case["base"], case["change"]], case["viewer"], **case["view"])
    assert simplify(as_oracle(decisions)) == expected_of(case)
    assert not set(case["expected_absent"]) & set(decisions)
    engine.store.close()


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_oracle_agrees(case):
    found = solve([*case["base"], case["change"]], set(case["viewer"]), **(case["view"] or {}))
    assert simplify(found) == expected_of(case)


@pytest.mark.parametrize("case", [c for c in CASES if len(c["evidence_path"]) > 1],
                         ids=lambda case: case["id"])
def test_evidence_path(case):
    """The labeled path must be shown. A shown path may start at an even earlier cause."""
    transactions = [*case["base"], case["change"]]
    decisions = decisions_at(transactions, case["viewer"], **(case["view"] or {}))
    found = evidence_paths(decisions, case["evidence_path"][-1], limit=200)
    wanted = case["evidence_path"]
    assert any([step.record for step in path][-len(wanted):] == wanted for path in found)
