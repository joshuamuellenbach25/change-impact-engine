"""The current facts, built from append-only events, with forward and reverse indexes."""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from typing import Any, Iterable

from .models import (AUTHORITIES, MAPPING_STATES, POLICIES, REVISION_STATES, STRENGTHS,
                     Link, Mapping, Record, Revision)

MISSING = object()


class RefusedTransaction(ValueError):
    """The transaction breaks an input rule. Nothing was changed."""


@dataclass(frozen=True)
class RuleSwitches:
    """Switches for ablation studies. The defaults are the only supported rules."""

    revision_aware: bool = True
    mapping_aware: bool = True
    authority_checks: bool = True


# --- Undo journal -------------------------------------------------------------
class Journal:
    """Remembers old values so a failed or abandoned change can be reversed."""

    def __init__(self) -> None:
        self.steps: list[tuple] = []

    def set_item(self, table: dict, key: Any, value: Any) -> None:
        self.steps.append(("item", table, key, table.get(key, MISSING)))
        table[key] = value

    def del_item(self, table: dict, key: Any) -> None:
        self.steps.append(("item", table, key, table.pop(key, MISSING)))

    def set_attr(self, item: Any, name: str, value: Any) -> None:
        self.steps.append(("attr", item, name, getattr(item, name)))
        setattr(item, name, value)

    def append(self, items: list, value: Any) -> None:
        self.steps.append(("append", items, None, None))
        items.append(value)

    def undo(self) -> None:
        for kind, target, key, old in reversed(self.steps):
            if kind == "append":
                target.pop()
            elif kind == "attr":
                setattr(target, key, old)
            elif old is MISSING:
                target.pop(key, None)
            else:
                target[key] = old
        self.steps.clear()


class NoJournal(Journal):
    """Used for bulk loading, where nothing has to be reversed."""

    def set_item(self, table: dict, key: Any, value: Any) -> None:
        table[key] = value

    def del_item(self, table: dict, key: Any) -> None:
        table.pop(key, None)

    def set_attr(self, item: Any, name: str, value: Any) -> None:
        setattr(item, name, value)

    def append(self, items: list, value: Any) -> None:
        items.append(value)


# --- Fact store ----------------------------------------------------------------
class Facts:
    """Records, links and identity mappings as seen at one clock date."""

    def __init__(self, viewer: Iterable[str] = ("public",),
                 switches: RuleSwitches = RuleSwitches()) -> None:
        self.viewer = frozenset(viewer)
        self.switches = switches
        self.clock = ""
        self.seq = 0
        self.records: dict[str, Record] = {}
        self.links: dict[str, Link] = {}
        self.links_of: dict[str, list[Link]] = {}      # dependent -> its links
        self.links_by_ref: dict[str, list[Link]] = {}  # reverse index: target_ref -> links
        self.mappings: dict[str, Mapping] = {}
        self.refs_of: dict[str, dict[str, bool]] = {}  # record -> refs confirmed as it
        self.watch_counts: dict[tuple[str, str], int] = {}  # (target_ref, field) -> links
        self.pending: list[tuple] = []                 # known events, not yet effective

    # --- Questions the rules ask -------------------------------------------------
    def eligible(self, record: Record) -> bool:
        return record.visible and record.access in self.viewer

    def watchers(self, record_id: str) -> list[Link]:
        """Links whose reference resolves to this record."""
        direct = () if record_id in self.mappings else self.links_by_ref.get(record_id, ())
        refs = self.refs_of.get(record_id)
        if not refs:
            return direct  # type: ignore[return-value]
        found = list(direct)
        for ref in refs:
            found.extend(self.links_by_ref.get(ref, ()))
        return found

    # --- Applying transactions ----------------------------------------------------
    def apply(self, transaction: dict, journal: Journal) -> list[tuple]:
        """Apply one transaction and return the invalidation seeds.

        Seeds are small tuples: ("record", id), ("link", id), ("ref", ref) or
        ("watchers", id, revision or None[, previous current revision]). Any problem undoes the partial work.
        """
        seeds: list[tuple] = []
        try:
            known = transaction["known"]
            if not isinstance(known, str) or len(known) != 10 or known < self.clock:
                raise RefusedTransaction(f"known date {known!r} is not valid after {self.clock!r}")
            journal.set_attr(self, "clock", known)
            due = []
            for event in transaction["events"]:
                journal.set_attr(self, "seq", self.seq + 1)
                self._register(event, journal)
                due.append((event.get("effective") or known, self.seq, event))
            # Events already effective apply now. The others wait in a heap.
            later = [item for item in due if item[0] > known]
            if later or (self.pending and self.pending[0][0] <= known):
                waiting = list(self.pending)
                for item in later:
                    heapq.heappush(waiting, item)
                while waiting and waiting[0][0] <= known:
                    due.append(heapq.heappop(waiting))
                journal.set_attr(self, "pending", waiting)
            for effective, seq, event in due:
                if effective <= known:
                    self._apply_event(event, (effective, seq), journal, seeds)
        except RefusedTransaction:
            journal.undo()
            raise
        except (KeyError, TypeError, AttributeError) as problem:
            journal.undo()
            raise RefusedTransaction(f"malformed event: {problem!r}") from problem
        return seeds

    def apply_view(self, transaction: dict, effective_limit: str, journal: Journal) -> None:
        """Bulk apply for historical views, where the two dates may differ."""
        known = transaction["known"]
        self.clock = known
        for event in transaction["events"]:
            self.seq += 1
            self._register(event, journal)
            when = event.get("effective") or known
            if when <= effective_limit:
                self._apply_event(event, (when, self.seq), journal, [])

    def _register(self, event: dict, journal: Journal) -> None:
        """Check names and create empty shells, visible only once the event is effective."""
        kind = event["kind"]
        if kind == "add_record":
            if event["record"] in self.records:
                raise RefusedTransaction(f"record already exists: {event['record']}")
            self._check(event.get("authority"), AUTHORITIES)
            shell = Record(event["record"], event["source"], event["type"])
            journal.set_item(self.records, shell.id, shell)
        elif kind == "add_link":
            if event["link"] in self.links:
                raise RefusedTransaction(f"link already exists: {event['link']}")
            dependent = self._known_record(event["dependent"])
            wanted = event.get("dependent_revision")
            if wanted is not None and wanted not in dependent.revisions:
                raise RefusedTransaction(f"unknown revision: {wanted}")
            self._check(event["policy"], POLICIES)
            self._check(event["strength"], STRENGTHS)
            fields = event.get("fields")
            link = Link(event["link"], event["dependent"], event["target_ref"], event["policy"],
                        event["strength"], None if fields is None else tuple(fields),
                        event.get("dependent_revision"), event.get("basis_revision"),
                        event.get("pinned_revision"), bool(event.get("requires_authority", False)),
                        event.get("link_type", "depends_on"))
            journal.set_item(self.links, link.id, link)
            self._index(self.links_of, link.dependent, link, journal)
            self._index(self.links_by_ref, link.target_ref, link, journal)
            for name in ("*",) if link.fields is None else link.fields:
                count_key = (link.target_ref, name)
                journal.set_item(self.watch_counts, count_key,
                                 self.watch_counts.get(count_key, 0) + 1)
        elif kind == "add_revision":
            record = self._known_record(event["record"])
            if event["revision"] in record.revisions:
                raise RefusedTransaction(f"revision already exists: {event['revision']}")
            self._check(event.get("state", "DRAFT"), REVISION_STATES)
            shell = Revision(event["revision"], dict(event.get("properties") or {}))
            journal.set_item(record.revisions, shell.name, shell)
        elif kind == "set_revision_state":
            if event["revision"] not in self._known_record(event["record"]).revisions:
                raise RefusedTransaction(f"unknown revision: {event['revision']}")
            self._check(event["state"], REVISION_STATES)
        elif kind == "set_link_state":
            if event["link"] not in self.links:
                raise RefusedTransaction(f"unknown link: {event['link']}")
            event["active"]
        elif kind == "set_mapping":
            event["ref"]
            self._check(event["state"], MAPPING_STATES)
        elif kind in ("set_access", "set_authority", "set_independent_evidence"):
            self._known_record(event["record"])
            event[{"set_access": "access", "set_authority": "authority",
                   "set_independent_evidence": "value"}[kind]]
            if kind == "set_authority":
                self._check(event["authority"], AUTHORITIES)
        else:
            raise RefusedTransaction(f"unknown event kind: {kind}")

    def _known_record(self, record_id: str) -> Record:
        if record_id not in self.records:
            raise RefusedTransaction(f"unknown record: {record_id}")
        return self.records[record_id]

    @staticmethod
    def _check(value: Any, allowed: set) -> None:
        if value not in allowed:
            raise RefusedTransaction(f"value {value!r} is not allowed")

    @staticmethod
    def _index(index: dict, key: str, link: Link, journal: Journal) -> None:
        if key not in index:
            journal.set_item(index, key, [])
        journal.append(index[key], link)

    # --- One effective event ---------------------------------------------------------
    def _apply_event(self, event: dict, key: tuple, journal: Journal, seeds: list) -> None:
        kind = event["kind"]
        if kind == "add_record":
            record = self.records[event["record"]]
            journal.set_attr(record, "visible", True)
            self._set_latest(record, "access", event.get("access", "public"), key, journal)
            self._set_latest(record, "authority", event.get("authority"), key, journal)
            self._set_latest(record, "independent", bool(event.get("independent_evidence", False)),
                             key, journal)
            seeds += [("record", record.id), ("watchers", record.id, None)]
        elif kind in ("add_revision", "set_revision_state"):
            record = self.records[event["record"]]
            revision = record.revisions[event["revision"]]
            if kind == "add_revision":
                journal.set_attr(revision, "visible", True)
            self._set_latest(revision, "state", event.get("state", "DRAFT"), key, journal)
            self._refresh_current(record, revision.name, journal, seeds)
        elif kind == "add_link":
            link = self.links[event["link"]]
            journal.set_attr(link, "visible", True)
            self._set_latest(link, "active", True, key, journal)
            seeds.append(("link", link.id))
        elif kind == "set_link_state":
            link = self.links[event["link"]]
            if self._set_latest(link, "active", bool(event["active"]), key, journal):
                seeds.append(("link", link.id))
        elif kind == "set_mapping":
            self._apply_mapping(event, key, journal, seeds)
        elif kind == "set_access":
            record = self.records[event["record"]]
            if self._set_latest(record, "access", event["access"], key, journal):
                seeds += [("record", record.id), ("watchers", record.id, None)]
        elif kind == "set_authority":
            record = self.records[event["record"]]
            if self._set_latest(record, "authority", event["authority"], key, journal):
                seeds.append(("watchers", record.id, None))
        elif kind == "set_independent_evidence":
            record = self.records[event["record"]]
            if self._set_latest(record, "independent", bool(event["value"]), key, journal):
                seeds.append(("record", record.id))

    @staticmethod
    def _set_latest(item: Any, name: str, value: Any, key: tuple, journal: Journal) -> bool:
        """Set a dated fact unless a newer one already holds. True when the value changed."""
        key_name = f"{name}_key"
        if key < getattr(item, key_name):
            return False
        journal.set_attr(item, key_name, key)
        if getattr(item, name) == value:
            return False
        journal.set_attr(item, name, value)
        return True

    def _refresh_current(self, record: Record, touched: str, journal: Journal,
                         seeds: list) -> None:
        """Find the latest approved revision again and tell the watchers."""
        best = None
        for revision in record.revisions.values():
            if revision.visible and revision.state == "APPROVED":
                if best is None or revision.state_key > best.state_key:
                    best = revision
        current = best.name if best else None
        if current != record.current:
            seeds += [("record", record.id), ("watchers", record.id, None, record.current)]
            journal.set_attr(record, "current", current)
        else:
            seeds.append(("watchers", record.id, touched))

    def _apply_mapping(self, event: dict, key: tuple, journal: Journal, seeds: list) -> None:
        ref, old = event["ref"], self.mappings.get(event["ref"])
        if old is not None and key < old.key:
            return
        new = Mapping(event.get("record"), event["state"], event.get("note", ""), key)
        if old is not None and old.state == "CONFIRMED" and old.record is not None:
            journal.del_item(self.refs_of[old.record], ref)
        if new.state == "CONFIRMED" and new.record is not None:
            if new.record not in self.refs_of:
                journal.set_item(self.refs_of, new.record, {})
            journal.set_item(self.refs_of[new.record], ref, True)
        journal.set_item(self.mappings, ref, new)
        seeds.append(("ref", ref))
