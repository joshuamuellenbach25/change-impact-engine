"""Atomic updates, refusals, stale state, storage rules and access."""

import sqlite3

import pytest

from helpers import check_structure
from impact.algorithms import STRATEGIES
from impact.database import Store
from impact.engine import ImpactEngine
from impact.explain import explain
from impact.facts import RefusedTransaction
from policies import EAGER_FULL, EAGER_INCREMENTAL
from random_worlds import World


def record(name, state="APPROVED", **properties):
    return [{"kind": "add_record", "record": name, "source": "engineering", "type": "part"},
            {"kind": "add_revision", "record": name, "revision": "A", "state": state,
             "properties": properties or {"size": 1}}]


def follow(link, dependent, target, fields=("size",), **more):
    return {"kind": "add_link", "link": link, "dependent": dependent, "target_ref": target,
            "policy": "FOLLOW", "strength": "STRICT", "fields": list(fields),
            "basis_revision": "A", **more}


def base():
    return [{"known": "2026-01-01", "events": [
        *record("a"), *record("b"), *record("c"), follow("ab", "b", "a"), follow("bc", "c", "b")]}]


def size_change(day="2026-01-02", revision="B", size=2):
    return {"known": day, "events": [{"kind": "add_revision", "record": "a", "revision": revision,
                                      "state": "APPROVED", "properties": {"size": size}}]}


def snapshot(engine):
    return (dict(engine.decisions), engine.facts.seq, engine.facts.clock, dict(engine.facts.links),
            engine.store.connection.execute("SELECT COUNT(*) FROM events").fetchone(),
            engine.store.decisions())


# --- All or nothing --------------------------------------------------------------------------
@pytest.mark.parametrize("policy", [EAGER_FULL, EAGER_INCREMENTAL])
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_failed_commit_leaves_no_trace(strategy, policy, monkeypatch):
    engine = ImpactEngine(base(), policy=policy)
    before = snapshot(engine)
    with monkeypatch.context() as patch:
        patch.setattr(Store, "_write_decisions", lambda *_: (_ for _ in ()).throw(OSError("full")))
        with pytest.raises(OSError):
            engine.update(size_change(), strategy)
    assert snapshot(engine) == before
    check_structure(engine)
    engine.update(size_change(), strategy)
    assert engine.decisions["c"].status == 2


@pytest.mark.parametrize("strategy", "BDE")
def test_crash_inside_a_strategy_is_undone(strategy, monkeypatch):
    from impact.algorithms.incremental import IncrementalRun
    engine = ImpactEngine(base(), policy=EAGER_INCREMENTAL)
    before = snapshot(engine)
    calls = []

    def broken(self, name):
        calls.append(name)
        if len(calls) == 2:
            raise RuntimeError("stop here")
        return original(self, name)

    original = IncrementalRun._evaluate
    with monkeypatch.context() as patch:
        patch.setattr(IncrementalRun, "_evaluate", broken)
        with pytest.raises(RuntimeError):
            engine.update({"known": "2026-01-02", "events": [
                {"kind": "set_link_state", "link": "ab", "active": False},
                *size_change()["events"], follow("ac", "c", "a")]}, strategy)
    assert snapshot(engine) == before
    check_structure(engine)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_preview_changes_nothing(strategy):
    engine = ImpactEngine(base(), policy=EAGER_FULL)
    before = snapshot(engine)
    result = engine.preview(size_change(), strategy)
    assert result.after["c"].status == 2
    assert snapshot(engine) == before
    check_structure(engine)


@pytest.mark.parametrize("bad", [
    {"known": "2025-01-01", "events": []},
    {"known": "2026-01-02", "events": [*record("d"), *record("a")]},
    {"known": "2026-01-02", "events": [{"kind": "set_link_state", "link": "no", "active": True}]},
    {"known": "2026-01-02", "events": [{"kind": "set_revision_state", "record": "a",
                                        "revision": "Z", "state": "RETIRED"}]},
    {"known": "2026-01-02", "events": [{"kind": "invent"}]},
    {"known": "2026-01-02", "events": [{"kind": "add_record"}]},
    {"known": "2026-01-02", "events": [{"kind": "set_authority", "record": "a",
                                        "authority": "BOSS"}]}])
def test_bad_transactions_are_refused_whole(bad):
    engine = ImpactEngine(base())
    before = snapshot(engine)
    with pytest.raises(RefusedTransaction):
        engine.update(bad)
    assert snapshot(engine) == before


# --- Stored state --------------------------------------------------------------------------------
def test_reopening_keeps_the_answers(tmp_path):
    path = tmp_path / "state.db"
    engine = ImpactEngine(base(), path=path)
    engine.update(size_change(), "E")
    saved = dict(engine.decisions)
    engine.store.close()
    again = ImpactEngine(path=path)
    assert again.decisions == saved and not again.notes
    again.store.close()


def test_stale_saved_decisions_are_rebuilt(tmp_path):
    path = tmp_path / "state.db"
    engine = ImpactEngine(base(), path=path)
    engine.store.close()
    with sqlite3.connect(path) as raw:
        raw.execute("UPDATE decisions SET status = 2 WHERE record = 'c'")
    raw.close()
    again = ImpactEngine(path=path)
    assert again.notes and again.decisions["c"].status == 0
    assert again.store.decisions()["c"].status == 0
    again.store.close()


def test_stale_memory_state_falls_back_to_full():
    engine = ImpactEngine(base(), policy=EAGER_INCREMENTAL)
    engine.decided_seq -= 1
    trace = engine.update(size_change(), "B").trace
    assert trace.fallback == "stale prior state" and trace.path == ["full"]
    assert engine.decisions["c"].status == 2


def test_events_are_append_only():
    engine = ImpactEngine(base())
    for statement in ("UPDATE events SET body = '{}'", "DELETE FROM events"):
        with pytest.raises(sqlite3.IntegrityError):
            engine.store.connection.execute(statement)


# --- Meaning that is easy to lose -----------------------------------------------------------------------
def test_undo_by_a_new_revision_restores_validity():
    engine = ImpactEngine(base())
    engine.update(size_change(), "B")
    assert engine.decisions["c"].status == 2
    engine.update(size_change("2026-01-03", "C", 1), "B")
    assert engine.decisions["c"].status == 0


def test_reason_can_change_while_status_stays():
    engine = ImpactEngine(base())
    engine.update(size_change(), "B")
    first = engine.decisions["b"]
    engine.update(size_change("2026-01-03", "C", 3), "B")
    second = engine.decisions["b"]
    assert first.status == second.status == 2 and first.reasons != second.reasons


def test_missing_link_target_arrives_later():
    steps = [{"known": "2026-01-01", "events": [*record("b"), follow("ab", "b", "a")]}]
    engine = ImpactEngine(steps)
    assert engine.decisions["b"].reasons[0].rule == "ID_UNRESOLVED"
    engine.update({"known": "2026-01-02", "events": record("a")}, "B")
    assert engine.decisions["b"].status == 0


def test_disconnected_edit_changes_nothing_else():
    engine = ImpactEngine(base())
    result = engine.update({"known": "2026-01-02", "events": record("z")}, "B")
    assert set(result.after) == {"z"}


def test_same_state_twice_is_a_no_op():
    engine = ImpactEngine(base())
    same = [{"kind": "set_link_state", "link": "ab", "active": True},
            {"kind": "set_access", "record": "a", "access": "public"}]
    assert not engine.update({"known": "2026-01-02", "events": same}, "B").after


def test_revoked_access_hides_names():
    engine = ImpactEngine(base())
    hide = {"kind": "set_access", "record": "a", "access": "secret"}
    engine.update({"known": "2026-01-02", "events": [hide]}, "B")
    assert "a" not in engine.decisions
    text = str([explain(engine.decisions, name) for name in "bc"])
    assert "RESTRICTED_EVIDENCE" in text and "'ab'" not in text and "'a'" not in text
    assert explain(engine.decisions, "a")["status"] == "NOT AVAILABLE"
    assert explain(engine.decisions, "a")["summary"] == explain(engine.decisions, "no")["summary"]


@pytest.mark.parametrize("seed", range(20))
def test_hidden_records_never_reach_an_explanation(seed):
    world = World(seed + 700, 14)
    engine = ImpactEngine(world.start())
    for _ in range(10):
        engine.update(world.edit(), "B")
        hidden = {name for name, item in engine.facts.records.items()
                  if item.access != "public"}
        for name in engine.decisions:
            text = str(explain(engine.decisions, name, paths=20))
            assert not any(f"'{item}'" in text for item in hidden)


def test_transaction_without_events_survives_reopening(tmp_path):
    """A review found that an empty transaction given at opening was kept only in memory."""
    path = tmp_path / "x.db"
    first = {"known": "2026-01-01", "events": [
        {"kind": "add_record", "record": "engineering:A", "source": "engineering",
         "type": "drawing"}]}
    ImpactEngine([first], path=path).store.close()
    ImpactEngine([{"known": "2026-03-01", "events": []}], path=path).store.close()
    again = ImpactEngine(path=path)
    assert [item["known"] for item in again.store.transactions()] == ["2026-01-01", "2026-03-01"]
    again.store.close()


def test_identity_history_cannot_be_rewritten(tmp_path):
    engine = ImpactEngine([{"known": "2026-01-01", "events": [
        {"kind": "set_mapping", "ref": "alias:1", "record": None, "state": "CANDIDATE"}]}],
        path=tmp_path / "x.db")
    for statement in ("DELETE FROM identity_decisions", "UPDATE identity_decisions SET note = 'x'"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            engine.store.connection.execute(statement)
    engine.store.close()
