"""Ranks and cyclic groups, so records are evaluated only after everything upstream.

`transmit[link]` is the target record of a link that can carry impact.
`rank` strictly increases along every such arrow, except inside a cyclic group, whose
members share one rank. `group_of` and `members` list only the cyclic groups.
"""

from __future__ import annotations

import heapq
from typing import Iterable

from .facts import Facts, Journal
from .models import Link, Record
from .rules import resolve, usable


class Structure:
    def __init__(self) -> None:
        self.transmit: dict[str, str] = {}
        self.rank: dict[str, int] = {}
        self.group_of: dict[str, str] = {}
        self.members: dict[str, tuple[str, ...]] = {}

    def group(self, record_id: str) -> tuple[str, ...]:
        """The record alone, or its whole cyclic group."""
        name = self.group_of.get(record_id)
        return (record_id,) if name is None else self.members[name]

    def next_records(self, facts: Facts, record_id: str) -> list[str]:
        """Dependents reached by an arrow from this record."""
        transmit = self.transmit
        return [link.dependent for link in facts.watchers(record_id)
                if transmit.get(link.id) == record_id]

    # --- Incremental upkeep ----------------------------------------------------------
    def refresh_links(self, facts: Facts, links: Iterable[Link], journal: Journal) -> set[str]:
        """Recheck arrows for touched links. Returns records whose cyclic group changed."""
        added: list[tuple[Link, str]] = []
        broken: dict[str, bool] = {}
        for link in links:
            old, new = self.transmit.get(link.id), self._target(facts, link)
            if old == new:
                continue
            if old is not None:
                journal.del_item(self.transmit, link.id)
                name = self.group_of.get(link.dependent)
                if name is not None and self.group_of.get(old) == name:
                    broken[name] = True
            if new is not None:
                added.append((link, new))
        changed: set[str] = set()
        for name in broken:
            changed |= self._split(facts, name, journal)
        for link, target in added:
            changed |= self._add(facts, link, target, journal)
        return changed

    @staticmethod
    def _target(facts: Facts, link: Link) -> str | None:
        record: Record = facts.records[link.dependent]
        if not facts.eligible(record) or record.current is None or not usable(record, link):
            return None
        found = resolve(facts, link)
        return found.target.id if found.transmits else None

    def _set_rank(self, record_id: str, rank: int, journal: Journal) -> None:
        for member in self.group(record_id):
            journal.set_item(self.rank, member, rank)

    def _raise(self, facts: Facts, start: Iterable[str], journal: Journal) -> None:
        """Push ranks up until every arrow points to a higher rank again."""
        waiting = [(self.rank.get(item, 0), item) for item in start]
        heapq.heapify(waiting)
        while waiting:
            _, item = heapq.heappop(waiting)
            floor = self.rank.get(item, 0) + 1
            name = self.group_of.get(item)
            for member in self.group(item):
                for after in self.next_records(facts, member):
                    if name is not None and self.group_of.get(after) == name:
                        continue
                    if self.rank.get(after, 0) < floor:
                        self._set_rank(after, floor, journal)
                        heapq.heappush(waiting, (floor, after))

    def _add(self, facts: Facts, link: Link, target: str, journal: Journal) -> set[str]:
        dependent = link.dependent
        journal.set_item(self.transmit, link.id, target)
        name = self.group_of.get(target)
        if name is not None and self.group_of.get(dependent) == name:
            return set()
        low, high = self.rank.get(dependent, 0), self.rank.get(target, 0)
        if high < low:
            return set()
        # A path back from dependent to target can only use ranks up to `high`.
        reached = set(self.group(dependent))
        waiting = list(reached)
        arrows: list[tuple[str, str]] = []
        while waiting:
            before = waiting.pop()
            for after in self.next_records(facts, before):
                if self.rank.get(after, 0) > high:
                    continue
                arrows.append((before, after))
                if after not in reached:
                    for member in self.group(after):
                        reached.add(member)
                        waiting.append(member)
        if target not in reached:
            self._set_rank(dependent, high + 1, journal)
            self._raise(facts, [dependent], journal)
            return set()
        # The new arrow closes a cycle. Keep the reached records that also lead to target.
        back: dict[str, list[str]] = {}
        for before, after in arrows:
            back.setdefault(after, []).append(before)
        joined, waiting = {target}, [target]
        while waiting:
            for before in back.get(waiting.pop(), ()):
                if before not in joined:
                    joined.add(before)
                    waiting.append(before)
        self._make_group(joined, high, journal)
        self._raise(facts, [target], journal)
        return joined

    def _make_group(self, joined: set[str], rank: int, journal: Journal) -> None:
        for old in {self.group_of[item] for item in joined if item in self.group_of}:
            journal.del_item(self.members, old)
        name = min(joined)
        journal.set_item(self.members, name, tuple(sorted(joined)))
        for item in joined:
            journal.set_item(self.group_of, item, name)
            journal.set_item(self.rank, item, rank)

    def _split(self, facts: Facts, name: str, journal: Journal) -> set[str]:
        """An arrow inside a cyclic group vanished. Find what is still cyclic."""
        old = self.members[name]
        inside = set(old)
        arrows = {item: [a for a in self.next_records(facts, item) if a in inside]
                  for item in old}
        base = self.rank.get(old[0], 0)
        journal.del_item(self.members, name)
        for item in old:
            journal.del_item(self.group_of, item)
        for position, group in enumerate(strong_groups(old, arrows)):
            if len(group) > 1 or group[0] in arrows[group[0]]:
                self._make_group(set(group), base + position, journal)
            else:
                journal.set_item(self.rank, group[0], base + position)
        self._raise(facts, old, journal)
        return inside


def strong_groups(items: Iterable[str], arrows: dict[str, list[str]]) -> list[list[str]]:
    """Tarjan's method without recursion. Groups come out in upstream-first order."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    groups: list[list[str]] = []

    def visit(item: str) -> tuple:
        index[item] = low[item] = len(index)
        stack.append(item)
        on_stack.add(item)
        return item, iter(arrows.get(item, ()))

    for start in items:
        if start in index:
            continue
        work = [visit(start)]
        while work:
            item, rest = work[-1]
            for after in rest:
                if after not in index:
                    work.append(visit(after))
                    break
                if after in on_stack:
                    low[item] = min(low[item], index[after])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[item])
                if low[item] == index[item]:
                    group = []
                    while not group or group[-1] != item:
                        group.append(stack.pop())
                        on_stack.discard(group[-1])
                    groups.append(group)
    groups.reverse()
    return groups
