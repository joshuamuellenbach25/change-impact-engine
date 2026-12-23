"""Strategy G against full recomputation and the independent oracle after every edit."""

import random
import subprocess

import pytest

from helpers import check_against_oracle, check_structure
from impact.algorithms import STRATEGIES
from impact.engine import ImpactEngine
from impact.extension import ledger, register
from random_worlds import World
from studies.git_history import History, Repo, SwiftHistory


@pytest.fixture(autouse=True)
def with_g(monkeypatch):
    monkeypatch.setitem(STRATEGIES, "G", ledger)   # both are taken out again after each test
    monkeypatch.setitem(STRATEGIES, "N", None)
    register(ablation=True)


@pytest.mark.parametrize("seed", range(150))
def test_same_answers_as_full_and_oracle(seed):
    world = World(seed + 3000, 6 + seed % 20)
    steps = world.start()
    full, patched, net = ImpactEngine(steps), ImpactEngine(steps), ImpactEngine(steps)
    for _ in range(15):
        change = world.edit()
        steps.append(change)
        expected, result = full.update(change, "A"), patched.update(change, "G")
        assert result.after == expected.after == net.update(change, "N").after
        assert patched.decisions == full.decisions
        check_structure(patched)
    check_against_oracle(patched, steps)


def test_long_series_uses_both_ways_and_rewinds():
    world, pick = World(4242, 30), random.Random(3)
    steps = world.start()
    engine = ImpactEngine(steps, scratch=True)
    patched = judged = 0
    for _ in range(300):
        change = world.edit()
        before = dict(engine.decisions)
        result = engine.update(change, "G")
        assert result.trace.path == ["ledger"]
        patched += result.trace.predictions["patched"]
        judged += result.trace.nodes - result.trace.predictions["patched"]
        after = dict(engine.decisions)
        engine.rewind(result)
        assert engine.decisions == before
        engine.update(change, pick.choice("ABGN"))
        assert engine.decisions == after
        steps.append(change)
    check_structure(engine)
    check_against_oracle(engine, steps)
    assert patched > 50 and judged > 50


def test_a_broken_ledger_is_caught(monkeypatch):
    """The comparison must fail when old upstream lines are left in place."""
    monkeypatch.setattr(ledger, "ARRIVED", ())
    with pytest.raises(AssertionError):
        for seed in range(150):
            test_same_answers_as_full_and_oracle(seed)


def test_renewed_links_leave_the_circle_alone():
    """Revising one member with the same targets must not split or rebuild its circle."""
    def link(name, dependent, target, own, basis):
        return {"kind": "add_link", "link": name, "dependent": dependent, "target_ref": target,
                "policy": "FOLLOW", "strength": "STRICT", "fields": ["size"],
                "dependent_revision": own, "basis_revision": basis}

    events = []
    for name in "abc":
        events += [{"kind": "add_record", "record": name, "source": "s", "type": "t",
                    "independent_evidence": True},
                   {"kind": "add_revision", "record": name, "revision": "1", "state": "APPROVED",
                    "properties": {"size": 1}}]
    events += [link("L1", "a", "b", "1", "1"), link("L2", "b", "c", "1", "1"),
               link("L3", "c", "a", "1", "1")]
    change = {"known": "2026-01-02", "events": [
        {"kind": "add_revision", "record": "a", "revision": "2", "state": "APPROVED",
         "properties": {"size": 2}}, link("L4", "a", "b", "2", "1")]}
    engine = ImpactEngine([{"known": "2026-01-01", "events": events}], scratch=True)
    result = engine.update(change, "G")
    steps = result.undo_steps[1].journal.steps
    assert steps and all(step[1] is engine.structure.transmit for step in steps)
    assert engine.decisions["c"].status == 2 and engine.decisions["b"].status == 2
    check_structure(engine)
    answer = dict(engine.decisions)
    engine.rewind(result)
    engine.update(change, "A")
    assert engine.decisions == answer


@pytest.mark.parametrize("reader, files", [
    (History, {"a.dart": "int size() => 1;", "b.dart": "import 'a.dart';", "c.dart": "int c() => 1;"}),
    (SwiftHistory, {"a.swift": "struct Size {}", "b.swift": "let x = Size()", "c.swift": "let y = 1"})])
def test_history_reader_follows_edits_and_removals(tmp_path, reader, files):
    def git(*words):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                        *words], check=True, capture_output=True)

    git("init", "-q")
    first, second, _ = files
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    git("add", "."), git("commit", "-qm", "1")
    (tmp_path / first).write_text(files[first] + chr(10) + "int more = 2;")
    git("commit", "-qam", "2")
    git("rm", "-q", first), git("commit", "-qm", "3")
    repo = Repo(tmp_path)
    history = reader(repo, 10)
    engine = ImpactEngine([history.first()], scratch=True)
    seen = []
    for commit in history.commits:
        engine.update(history.step(commit), "G")
        seen.append({name: engine.decisions[name].status for name in files})
    repo.close()
    assert seen[0] == {name: 2 if name == second else 0 for name in files}
    assert seen[1][second] == 1 and seen[1][first] == 1
