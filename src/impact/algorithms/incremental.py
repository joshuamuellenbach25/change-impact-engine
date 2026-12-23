"""Strategy B: update only what a change can reach, using the reverse indexes.

`IncrementalRun` works in batches so that strategies D and E can pause and look.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from ..facts import Facts, Journal
from ..groups import settle_group
from ..models import Decision, Link
from ..rules import evaluate, prepare, usable
from ..structure import Structure

GONE = None  # overlay value for a record that no longer gets a decision


@dataclass(frozen=True)
class IncrementalOptions:
    """Ablation switches. All true in normal use."""

    reverse_index: bool = True
    reuse_cache: bool = True
    field_filter: bool = True
    old_edges: bool = True  # turning this off weakens the answer on purpose


@dataclass
class Work:
    nodes: int = 0
    edges: int = 0
    pushed: int = 0
    duplicates: int = 0
    changed: int = 0
    groups: int = 0
    seeds: int = 0


@dataclass
class IncrementalRun:
    facts: Facts
    decisions: dict[str, Decision]   # the prior state, read only
    structure: Structure             # updated in place, reversible
    seeds: list[tuple]
    options: IncrementalOptions = IncrementalOptions()
    work: Work = field(default_factory=Work)
    overlay: dict[str, Decision | None] = field(default_factory=dict)
    journal: Journal = field(default_factory=Journal)

    def __post_init__(self) -> None:
        self.buckets: dict[int, list[str]] = {}
        self.ranks: list[int] = []
        self.queued: set[str] = set()
        self.memo: dict[str, Decision] = {}

    # --- Start: turn seeds into touched links and records -----------------------------
    def start(self) -> None:
        facts = self.facts
        links: dict[str, Link] = {}
        records: dict[str, bool] = {}
        for seed in self.seeds:
            kind, name = seed[0], seed[1]
            if kind == "record":
                records[name] = True
                for link in facts.links_of.get(name, ()):
                    links[link.id] = link
            elif kind == "link":
                links[name] = facts.links[name]
            elif kind == "ref":
                for link in facts.links_by_ref.get(name, ()):
                    links[link.id] = link
            else:
                revision = seed[2]
                for link in self._watchers(name):
                    # News about another revision matters only to links that name it.
                    if revision is None or revision in (link.pinned_revision, link.basis_revision):
                        links[link.id] = link
        self.work.edges += len(links)
        regrouped = self.structure.refresh_links(facts, links.values(), self.journal)
        for link in links.values():
            if not self.options.old_edges and not usable(facts.records[link.dependent], link):
                continue
            records[link.dependent] = True
        for name in sorted(regrouped):
            records[name] = True
        self.work.seeds = len(records)
        for name in records:
            self._push(name)

    # --- The deterministic work queue ---------------------------------------------------
    def _push(self, record_id: str) -> None:
        name = self.structure.group_of.get(record_id, record_id)
        if name in self.queued:
            self.work.duplicates += 1
            return
        self.queued.add(name)
        self.work.pushed += 1
        rank = self.structure.rank.get(name, 0)
        bucket = self.buckets.get(rank)
        if bucket is None:
            self.buckets[rank] = [name]
            heapq.heappush(self.ranks, rank)
        else:
            bucket.append(name)

    @property
    def pending(self) -> int:
        return len(self.queued)

    def run_batch(self, limit: int | None = None) -> int:
        """Evaluate up to `limit` queue entries, lowest rank first."""
        done = 0
        while self.ranks and (limit is None or done < limit):
            bucket = self.buckets[self.ranks[0]]
            if not bucket:
                del self.buckets[heapq.heappop(self.ranks)]
                continue
            name = bucket.pop()
            self.queued.discard(name)
            self._evaluate(name)
            done += 1
        return done

    # --- One queue entry: a record or a cyclic group ---------------------------------------
    def _evaluate(self, name: str) -> None:
        members = self.structure.members.get(name)
        if members is None:
            record = self.facts.records[name]
            self.work.nodes += 1
            if not self.facts.eligible(record):
                if name in self.decisions:
                    self.overlay[name] = GONE
                    self.work.changed += 1
                return
            links = prepare(self.facts, record)
            self.work.edges += len(links)
            self._store(name, evaluate(self.facts, record, links, self._lookup), ())
            return
        prepared = {item: prepare(self.facts, self.facts.records[item]) for item in members}
        self.work.edges += sum(len(links) for links in prepared.values())
        settled, count = settle_group(self.facts, members, prepared, self._lookup)
        self.work.nodes += count
        self.work.groups += 1
        inside = set(members)
        for item in members:
            self._store(item, settled[item], inside)

    def _lookup(self, record_id: str) -> Decision:
        found = self.overlay.get(record_id)
        if found is not None:
            return found
        if self.options.reuse_cache:
            return self.decisions[record_id]
        return self._recompute(record_id)

    def _store(self, name: str, new: Decision, inside) -> None:
        old = self.decisions.get(name)
        if new == old:
            return
        self.overlay[name] = new
        self.work.changed += 1
        before = old.affected if old is not None else ()
        filtering = self.options.field_filter
        if filtering and before == new.affected:
            return
        moved = {pair[0] for pair in set(before) ^ set(new.affected)}
        everything = not filtering or "*" in moved
        transmit = self.structure.transmit
        links = self._watchers(name)
        self.work.edges += len(links)
        for link in links:
            if transmit.get(link.id) != name or link.dependent in inside:
                continue
            if everything or link.fields is None or not moved.isdisjoint(link.fields):
                self._push(link.dependent)

    # --- Reverse lookup, with the slow version used by one ablation ---------------------------
    def _watchers(self, record_id: str) -> list[Link]:
        if self.options.reverse_index:
            return self.facts.watchers(record_id)
        self.work.edges += len(self.facts.links)
        refs = set(self.facts.refs_of.get(record_id, ()))
        if record_id not in self.facts.mappings:
            refs.add(record_id)
        return [link for link in self.facts.links.values() if link.target_ref in refs]

    def _recompute(self, record_id: str) -> Decision:
        """Ablation without cached conclusions: derive the upstream part again."""
        facts, structure, memo = self.facts, self.structure, self.memo
        waiting = [record_id]
        while waiting:
            item = waiting[-1]
            if item in memo:
                waiting.pop()
                continue
            members = structure.group(item)
            inside = set(members)
            prepared = {name: prepare(facts, facts.records[name]) for name in members}
            needed = [found.target.id for links in prepared.values() for _, found in links
                      if found.transmits and found.target.id not in inside
                      and found.target.id not in memo]
            if needed:
                waiting.extend(needed)
                continue
            self.work.nodes += len(members)
            if item in structure.group_of:
                memo.update(settle_group(facts, members, prepared, memo.__getitem__)[0])
            else:
                memo[item] = evaluate(facts, facts.records[item], prepared[item],
                                      memo.__getitem__)
        return memo[record_id]

    # --- Leaving --------------------------------------------------------------------------------
    def abandon(self) -> None:
        """Throw away provisional work and restore the ranks and groups."""
        self.journal.undo()
        self.overlay.clear()
        self.buckets.clear()
        self.ranks.clear()
        self.queued.clear()
