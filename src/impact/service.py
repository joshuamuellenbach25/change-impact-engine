"""One set of questions shared by the command line, the web page and the MCP server.

Everything returned here is plain data that the chosen viewer may see.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from . import demo, identity
from .algorithms import STRATEGIES
from .database import Store
from .engine import ImpactEngine, UpdateResult
from .explain import explain
from .facts import Facts
from .history import decisions_at, facts_at, with_labels
from .models import STATUS_NAMES, Decision

SOURCE_ORDER = ("engineering", "manufacturing", "registry")


class NotFound(LookupError):
    """No visible record fits the question."""


def label(decision: Decision | None) -> str:
    if decision is None:
        return "NOT IN VIEW"
    return STATUS_NAMES[decision.status]


def checked_date(text: str | None) -> str | None:
    """A date such as 2026-01-31, or None when it was left out."""
    if text in (None, ""):
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f"{text!r} is not a date like 2026-01-31") from None


def read_transactions(path: Path) -> list[dict]:
    """Copy a saved history into memory. The file is opened for reading only.

    SQLite may leave two small helper files beside it. The saved file itself stays the same.
    """
    source = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    copy = Store(":memory:")
    try:
        source.backup(copy.connection)
        return list(copy.transactions())
    finally:
        copy.close()
        source.close()


class View:
    """Facts and decisions for one viewer and one pair of dates."""

    def __init__(self, facts: Facts, decisions: dict[str, Decision]) -> None:
        self.facts, self.decisions = facts, decisions


class Service:
    def __init__(self, state: Path | None = None, viewer: tuple[str, ...] = ("public",),
                 write: bool = False) -> None:
        """Open saved state, or build the synthetic demo in memory without a state folder.

        Only `write` may create or change files. Reading works on a copy in memory.
        """
        path = state / "impact.db" if state else None
        if state and state.exists() and not state.is_dir():
            raise ValueError(f"{state} is a file, but --state needs a folder")
        saved = path is not None and path.exists()
        if path and not saved and not write:
            raise NotFound(f"no saved state in {state}. Create it with: impact demo --state {state}")
        if path and write:
            state.mkdir(parents=True, exist_ok=True)
            self.engine = ImpactEngine([] if saved else [demo.first_transaction()], viewer=viewer,
                                       path=path)
        else:
            self.engine = ImpactEngine(read_transactions(path) if saved else
                                       [demo.first_transaction()], viewer=viewer)
        self.titles = demo.titles()

    def close(self) -> None:
        self.engine.store.close()

    # --- Views ------------------------------------------------------------------------------
    def view(self, effective: str | None = None, known: str | None = None,
             viewer: tuple[str, ...] | None = None) -> View:
        engine = self.engine
        effective, known = checked_date(effective), checked_date(known)
        same = viewer is None or frozenset(viewer) == engine.facts.viewer
        if same and not effective and not known:
            return View(engine.facts, engine.decisions)
        labels = viewer or tuple(engine.facts.viewer)
        saved = list(engine.store.transactions())
        return View(facts_at(saved, labels, effective, known),
                    decisions_at(saved, labels, effective, known))

    def find(self, view: View, name: str, revisions: tuple[str, ...] = ()) -> str:
        """Accept a full id or a short one. A short name shared by sources is not merged."""
        hits = [name] if name in view.decisions else [
            record for source in SOURCE_ORDER if (record := f"{source}:{name}") in view.decisions]
        hits = [hit for hit in hits
                if set(revisions) <= {item["revision"] for item in self.revisions(view, hit)}]
        if not hits:
            wanted = f" with revisions {' and '.join(revisions)}" if revisions else ""
            raise NotFound(f"no visible record called {name}{wanted}")
        return hits[0]

    # --- Lists and explanations -------------------------------------------------------------------
    def records(self, view: View, source: str | None = None) -> list[dict]:
        rows = []
        for name, decision in sorted(view.decisions.items()):
            record = view.facts.records[name]
            if source and record.source != source:
                continue
            rows.append({"record": name, "title": self.titles.get(name, ""),
                         "source": record.source, "type": record.type,
                         "revision": decision.revision, "status": label(decision),
                         "unaffected": not decision.reasons,
                         "why": explain(view.decisions, name, 0)["summary"]})
        return rows

    def explanation(self, view: View, name: str, paths: int = 3) -> dict:
        found = explain(view.decisions, name, paths)
        found["title"] = self.titles.get(name, "")
        if name in view.decisions:
            found["revisions"] = self.revisions(view, name)
        return found

    def revisions(self, view: View, name: str) -> list[dict]:
        record = view.facts.records[name]
        return [{"revision": item.name, "state": item.state, "since": item.state_key[0],
                 "current": item.name == record.current, "properties": item.properties}
                for item in record.revisions.values() if item.visible]

    # --- Changes ---------------------------------------------------------------------------------
    def differences(self, view: View, name: str, old: str, new: str) -> list[dict]:
        revisions = view.facts.records[name].revisions
        before, after = revisions[old].properties, revisions[new].properties
        return [{"field": field, "before": before.get(field), "after": after.get(field)}
                for field in sorted(before.keys() | after.keys())
                if before.get(field) != after.get(field)]

    def result_rows(self, result: UpdateResult, now: dict[str, Decision]) -> list[dict]:
        rows = []
        for name in sorted(result.after, key=lambda n: (-(result.after[n].status
                                                          if result.after[n] else 0), n)):
            before, after = result.before[name], result.after[name]
            why = explain({**now, **{k: v for k, v in result.after.items() if v}}, name, 0)
            rows.append({"record": name, "title": self.titles.get(name, ""),
                         "before": label(before), "after": label(after),
                         "status_changed": label(before) != label(after),
                         "why": why["summary"], "next_action": why.get("next_action", "")})
        return rows

    def run(self, transaction: dict, strategy: str, keep: bool,
            engine: ImpactEngine | None = None) -> dict:
        """Preview or commit one transaction and describe exactly what changed."""
        engine = engine or self.engine
        before = dict(engine.decisions)
        action = engine.update if keep else engine.preview
        result = action(transaction, strategy)
        after = {**before, **{k: v for k, v in result.after.items() if v is not None}}
        for name, item in result.after.items():
            if item is None:
                after.pop(name, None)
        rows = self.result_rows(result, after)
        for row in rows:
            row["paths"] = explain(after, row["record"], 3)["paths"]
        return {"committed": keep, "strategy": strategy, "changes": rows,
                "unchanged_records": len(after) - sum(name in after for name in result.after),
                "total_ms": round(result.total_ns / 1e6, 3),
                "phases_ms": {k: round(v / 1e6, 3) for k, v in result.phases.items()},
                "trace": result.trace.as_dict()}

    def analyze(self, name: str, old: str, new: str, strategy: str = "E") -> dict:
        """What follows when revision `new` takes over from `old`? Nothing is saved."""
        if old == new:
            raise ValueError("the old and the new revision are the same")
        view = self.view()
        record = self.find(view, name, (old, new))
        current = view.facts.records[record].current
        if current == new:
            return self._replay(record, old, new, strategy)
        if current != old:
            raise NotFound(f"{record} is on revision {current}, so {old} to {new} is not the next "
                           "step. Use history to look at the past")
        event = {"kind": "set_revision_state", "record": record, "revision": new,
                 "state": "APPROVED"}
        answer = self.run({"known": view.facts.clock, "events": [event]}, strategy, False)
        return {"record": record, "from": old, "to": new, "kind": "what-if",
                "differences": self.differences(view, record, old, new), **answer}

    def _replay(self, record: str, old: str, new: str, strategy: str) -> dict:
        """The change already happened, so run it again on a private copy of the past.

        The copy uses today's access labels. The past must not show what is restricted now.
        """
        facts = self.engine.facts
        saved = with_labels(self.engine.store.transactions(),
                            {name: item.access for name, item in facts.records.items()
                             if item.visible})
        copy = ImpactEngine(saved[:1], viewer=facts.viewer, policy=self.engine.policy)
        try:
            for transaction in saved[1:]:
                was = copy.facts.records[record].current if record in copy.facts.records else None
                result = copy.preview(transaction, strategy)
                now = result.after[record].revision if result.after.get(record) else was
                if was == old and now == new:
                    return {"record": record, "from": old, "to": new, "kind": "already happened",
                            "date": transaction["known"],
                            "differences": self.differences(self.view(), record, old, new),
                            **self.run(transaction, strategy, False, copy)}
                copy.update(transaction, "B")
        finally:
            copy.store.close()
        raise NotFound(f"{record} never moved directly from {old} to {new}")

    # --- Neighborhood graph -------------------------------------------------------------------------
    def graph(self, view: View, name: str, depth: int = 1, limit: int = 60) -> dict:
        """Records around one record. The page asks again to open more of the graph."""
        facts, chosen, frontier = view.facts, {name: 0}, [name]
        cut = False
        for distance in range(1, depth + 1):
            following = []
            for current in frontier:
                near = [link.dependent for link in facts.watchers(current)
                        if link.visible and link.active]
                near += [t for link in facts.links_of.get(current, ())
                         if link.visible and link.active
                         and (t := self._target(facts, link.target_ref))]
                for other in near:
                    if other in chosen or other not in view.decisions:
                        continue
                    if len(chosen) >= limit:
                        cut = True
                        break
                    chosen[other] = distance
                    following.append(other)
            frontier = following
        nodes = [{"id": n, "distance": d, "status": label(view.decisions[n]),
                  "unaffected": not view.decisions[n].reasons, "type": facts.records[n].type,
                  "source": facts.records[n].source, "title": self.titles.get(n, "")}
                 for n, d in chosen.items()]
        edges = []
        for dependent in chosen:
            for link in facts.links_of.get(dependent, ()):
                target = self._target(facts, link.target_ref)
                if link.visible and link.active and target in chosen:
                    edges.append({"id": link.id, "from": target, "to": dependent,
                                  "type": link.link_type, "policy": link.policy,
                                  "fields": link.fields})
        return {"center": name, "depth": depth, "nodes": nodes, "edges": edges, "cut_off": cut}

    @staticmethod
    def _target(facts: Facts, ref: str) -> str | None:
        mapping = facts.mappings.get(ref)
        if mapping is None:
            return ref if ref in facts.records else None
        return mapping.record if mapping.state == "CONFIRMED" else None

    # --- History --------------------------------------------------------------------------------------
    def history(self, name: str, viewer: tuple[str, ...] | None = None,
                effective: str | None = None, known: str | None = None) -> list[dict]:
        """How the answer moved as more became known, up to the date `known`.

        Each row answers for its own date, or for the date `effective` when that is given.
        """
        effective, limit = checked_date(effective), checked_date(known) or "9999"
        labels = viewer or tuple(self.engine.facts.viewer)
        saved = list(self.engine.store.transactions())
        rows, last = [], None
        for known in sorted({item["known"] for item in saved if item["known"] <= limit}):
            decision = decisions_at(saved, labels, effective or known, known).get(name)
            row = {"known": known, "revision": decision.revision if decision else None,
                   "status": label(decision),
                   "why": explain({name: decision}, name, 0)["summary"] if decision else ""}
            if last is None or decision != last:
                rows.append(row)
            last = decision
        return rows

    # --- Identity ----------------------------------------------------------------------------------------
    def _identity_rows(self) -> list[tuple]:
        """Every identity decision with the date on which it became known."""
        return self.engine.store.connection.execute(
            "SELECT i.ref, i.record, i.state, i.note, i.effective, t.known "
            "FROM identity_decisions i JOIN events e ON e.seq = i.seq "
            "JOIN transactions t ON t.id = e.transaction_id ORDER BY i.seq").fetchall()

    def _hidden(self, labels: frozenset) -> set[str]:
        """References that would tell this viewer something about a restricted record."""
        return identity.hidden_refs(self.engine.facts, labels,
                                    [(row[0], row[1]) for row in self._identity_rows()])

    def matches(self, view: View, effective: str | None = None, known: str | None = None) -> dict:
        """Open questions of one view, and the decisions known by then."""
        effective, known = checked_date(effective) or "9999", checked_date(known) or "9999"
        hidden = self._hidden(view.facts.viewer)
        history = [{"ref": ref, "record": record, "state": state, "note": note, "effective": since}
                   for ref, record, state, note, since, learned in self._identity_rows()
                   if ref not in hidden and since <= effective and learned <= known]
        return {"questions": identity.open_questions(view.facts, hidden), "history": history}

    def review(self, ref: str, state: str, record: str | None, note: str, strategy: str = "E",
               known: str | None = None, keep: bool = True) -> dict:
        facts, known = self.engine.facts, checked_date(known)
        if known and known > max(facts.clock, date.today().isoformat()):
            raise ValueError("a decision cannot be known on a future date")
        event = identity.review_event(facts, ref, state, record, note, self._hidden(facts.viewer))
        return self.run({"known": known or facts.clock, "events": [event]}, strategy, keep)

    # --- Demo steps and strategies ------------------------------------------------------------------------
    def next_change(self) -> dict | None:
        """The first demo change that this state has not seen."""
        seen = {str(t["events"]) for t in self.engine.store.transactions()}
        return next((c for c in demo.changes() if str(c["events"]) not in seen
                     and c["known"] >= self.engine.facts.clock), None)

    def compare(self, transaction: dict) -> list[dict]:
        """Run all six on isolated previews. Timings of a tiny demo are only a curiosity."""
        rows, answers = [], []
        for strategy, module in STRATEGIES.items():
            result = self.engine.preview(transaction, strategy)
            answers.append(result.after)
            rows.append({"strategy": strategy, "name": module.NAME,
                         "path": result.trace.path, "records_evaluated": result.trace.nodes,
                         "changed": result.trace.changed, "fallback": result.trace.fallback,
                         "total_ms": round(result.total_ns / 1e6, 3),
                         "same_answer_as_full": result.after == answers[0]})
        return rows
