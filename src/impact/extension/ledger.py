"""Strategy G, evidence ledger: patch the saved reasons instead of judging a record again.

B evaluates a touched record from nothing: it resolves and checks every link the record has, and
for a circle it does that for every member. G uses three ideas:

1. The saved reasons are a ledger. Each reason names its link and its field, and that says which
   affected fields it supports. So G removes the lines of the touched links, writes their new
   lines and takes the maximum over what is left. Untouched links are not looked at.
2. A circle settles over ledgers too. Lines that arrived from inside the circle are dropped, and
   only affected fields travel around it until nothing grows. The rules are not checked again.
3. Order repair works on net arrows. When a record is revised its links are renewed, and most of
   them point where the old ones did. Only pairs that really appear or vanish need a repair.

A record is judged in full when its own facts changed or when its evidence is restricted, because
a restricted reason hides the name of its link on purpose.
"""

from __future__ import annotations

from typing import Iterable

from ..algorithms.common import Context, Outcome, finish_incremental
from ..algorithms.incremental import GONE, IncrementalRun
from ..facts import Facts, Journal
from ..models import Decision, Link, Reason
from ..rules import UNKNOWN, _check_target, _receive, resolve, usable
from ..structure import Structure
from ..telemetry import Trace

ID = "G"
NAME = "Evidence ledger"

FACTS, UPSTREAM = 2, 1             # how much of a link has to be judged again
ARRIVED = ("UPSTREAM_OUTDATED", "UPSTREAM_REVIEW")
CIRCLE = Reason("CYCLE_UNSUPPORTED", 1, "", "", "", "*", "", "")


# --- The ledger: which affected fields do these reasons support? ---------------------------------
def watched(link: Link) -> tuple[str, ...]:
    """The fields a link reads. An empty list means none, which differs from unknown."""
    return UNKNOWN if link.fields is None else link.fields


def raise_to(affected: dict[str, int], names: Iterable[str], severity: int) -> None:
    for name in names:
        if affected.get(name, 0) < severity:
            affected[name] = severity


def fold(reasons: list[Reason], links: dict[str, Link]) -> dict[str, int]:
    """Affected fields as the maximum over the reasons."""
    affected: dict[str, int] = {}
    for reason in reasons:
        if reason.severity:
            raise_to(affected, watched(links[reason.link]) if reason.field == "*"
                     else (reason.field,), reason.severity)
    return affected


# --- Order repair on net arrows --------------------------------------------------------------------
def refresh_net(structure: Structure, facts: Facts, links: Iterable[Link],
                journal: Journal) -> set[str]:
    """Like `Structure.refresh_links`, but a renewed link that points where an old one did is free."""
    transmit = structure.transmit
    moved: dict[str, tuple[Link, str | None, str | None]] = {}
    for link in links:
        old, new = transmit.get(link.id), structure._target(facts, link)
        if old != new:
            moved[link.id] = (link, old, new)
    before = {(link.dependent, old) for link, old, _ in moved.values() if old is not None}
    after = {(link.dependent, new) for link, _, new in moved.values() if new is not None}

    def held(pair: tuple[str, str]) -> bool:
        """Does an untouched link keep this arrow alive?"""
        return any(transmit.get(link.id) == pair[1] and link.id not in moved
                   for link in facts.links_of.get(pair[0], ()))

    gone = {pair for pair in before - after if not held(pair)}
    fresh = {pair for pair in after - before if not held(pair)}
    waiting = []
    for link, old, new in moved.values():
        if new is None:
            journal.del_item(transmit, link.id)
        elif (link.dependent, new) in fresh:
            if old is not None:
                journal.del_item(transmit, link.id)
            waiting.append((link, new))
        else:
            journal.set_item(transmit, link.id, new)
    broken = {structure.group_of[one]: True for one, two in sorted(gone)
              if one in structure.group_of
              and structure.group_of[one] == structure.group_of.get(two)}
    changed: set[str] = set()
    for name in broken:
        changed |= structure._split(facts, name, journal)
    for link, target in waiting:
        changed |= structure._add(facts, link, target, journal)
    return changed


class LedgerRun(IncrementalRun):
    """B's queue, with cheaper steps for records, circles and order repair."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.touched: dict[str, dict[str, int]] = {}   # record -> link id -> FACTS or UPSTREAM
        self.whole: set[str] = set()                   # records whose own facts changed
        self.patched = 0

    # --- Start: like B, but remember which links were touched ---------------------------------
    def start(self) -> None:
        facts = self.facts
        links: dict[str, Link] = {}
        records: dict[str, bool] = {}
        for seed in self.seeds:
            kind, name = seed[0], seed[1]
            if kind == "record":
                records[name] = True
                self.whole.add(name)
                for link in facts.links_of.get(name, ()):
                    links[link.id] = link
            elif kind == "link":
                links[name] = facts.links[name]
            elif kind == "ref":
                for link in facts.links_by_ref.get(name, ()):
                    links[link.id] = link
            else:
                revision = seed[2]
                for link in facts.watchers(name):
                    if revision is None or revision in (link.pinned_revision, link.basis_revision):
                        links[link.id] = link
        self.work.edges += len(links)
        regrouped = refresh_net(self.structure, facts, links.values(), self.journal)
        for link in links.values():
            records[link.dependent] = True
            self.touched.setdefault(link.dependent, {})[link.id] = FACTS
        for name in sorted(regrouped):
            records[name] = True
        self.work.seeds = len(records)
        for name in records:
            self._push(name)

    # --- One queue entry: a record or a circle -----------------------------------------------------
    def _evaluate(self, name: str) -> None:
        members = self.structure.members.get(name)
        if members is not None:
            self._settle(members)
            return
        record = self.facts.records[name]
        self.work.nodes += 1
        if not self.facts.eligible(record):
            self.touched.pop(name, None)
            if name in self.decisions:
                self.overlay[name] = GONE
                self.work.changed += 1
            return
        if record.current is None:
            self.touched.pop(name, None)
            reason = Reason("NO_APPROVED_REVISION", 1, "", "", "", "*", "", "")
            self._store(name, Decision(1, None, (("*", 1),), (reason,)), ())
            return
        self._store(name, self._decision(name, *self._base(name, ())), ())

    def _decision(self, name: str, reasons: list[Reason], affected: dict[str, int]) -> Decision:
        current = self.facts.records[name].current
        if not reasons:
            return Decision(0, current, (), ())
        unique = tuple(sorted(set(reasons)))
        return Decision(max(reason.severity for reason in unique), current,
                        tuple(sorted(affected.items())), unique)

    def _base(self, name: str, inside) -> tuple[list[Reason], dict[str, int]]:
        """Reasons and affected fields, without what arrives from inside the same circle."""
        facts, transmit = self.facts, self.structure.transmit
        touched = self.touched.pop(name, {})
        old = self.decisions.get(name)
        kept: list[Reason] = []
        affected: dict[str, int] = {}
        judge_all = old is None or old.revision is None or name in self.whole
        if not judge_all:
            for reason in old.reasons:
                if not reason.link:
                    if reason.rule == CIRCLE.rule:
                        continue                   # the circle adds it again when it still holds
                    judge_all = True               # restricted evidence hides its link
                    break
                level = touched.get(reason.link)
                if reason.rule in ARRIVED:
                    if level is None and transmit.get(reason.link) not in inside:
                        kept.append(reason)
                elif level != FACTS:
                    kept.append(reason)
        if judge_all:
            kept = []
            touched = {link.id: FACTS for link in facts.links_of.get(name, ())}
        else:
            self.patched += 1
            if len(kept) == len(old.reasons):
                affected = dict(old.affected)
            else:
                affected = fold(kept, facts.links)
        self.work.edges += len(touched)
        record = facts.records[name]
        for link_id, level in touched.items():
            link = facts.links[link_id]
            if level == FACTS:
                if not usable(record, link):
                    continue
                found = resolve(facts, link)
                if found.problem is not None:
                    kept.append(found.problem)
                    raise_to(affected, watched(link), found.problem.severity)
                    continue
                _check_target(facts, link, found.target, found.revision, kept, affected)
                if not found.transmits:
                    continue
                target = found.target
            else:
                target = facts.records[transmit[link_id]]
            if target.id in inside:
                continue
            upstream = self._lookup(target.id)     # impact only travels to the current revision
            if upstream.affected:
                _receive(link, target, target.current, upstream, kept, affected)
        return kept, affected

    def _settle(self, members: tuple[str, ...]) -> None:
        """Least fixed point of a circle: affected fields go around until nothing grows."""
        facts, transmit, inside = self.facts, self.structure.transmit, set(members)
        self.work.groups += 1
        self.work.nodes += len(members)
        base = {item: self._base(item, inside) for item in members}
        if not any(facts.records[item].independent for item in members):
            for reasons, affected in base.values():
                reasons.append(CIRCLE)
                raise_to(affected, UNKNOWN, 1)
        arrows: dict[str, list[Link]] = {}
        waiting = [item for item in members if base[item][1]]
        queued = set(waiting)
        while waiting:
            item = waiting.pop()
            queued.discard(item)
            if item not in arrows:
                arrows[item] = [link for link in facts.watchers(item)
                                if transmit.get(link.id) == item and link.dependent in inside]
                self.work.edges += len(arrows[item])
            now = Decision(0, None, tuple(base[item][1].items()), ())
            for link in arrows[item]:
                affected = base[link.dependent][1]
                size, total = len(affected), sum(affected.values())
                _receive(link, facts.records[item], "", now, [], affected)
                if (len(affected) != size or sum(affected.values()) != total) \
                        and link.dependent not in queued:
                    queued.add(link.dependent)
                    waiting.append(link.dependent)
        for item, links in arrows.items():         # now that nothing grows, write the lines
            target = facts.records[item]
            now = Decision(0, None, tuple(base[item][1].items()), ())
            for link in links:
                _receive(link, target, target.current, now, *base[link.dependent])
        for item in members:
            self._store(item, self._decision(item, *base[item]), inside)

    # --- Passing a change on -------------------------------------------------------------------------
    def _store(self, name: str, new: Decision, inside) -> None:
        old = self.decisions.get(name)
        if new == old:
            return
        self.overlay[name] = new
        self.work.changed += 1
        before = old.affected if old is not None else ()
        if before == new.affected:
            return
        moved = {pair[0] for pair in set(before) ^ set(new.affected)}
        everything = "*" in moved
        transmit = self.structure.transmit
        links = self.facts.watchers(name)
        self.work.edges += len(links)
        for link in links:
            dependent = link.dependent
            if transmit.get(link.id) != name or dependent in inside:
                continue
            if everything or link.fields is None or not moved.isdisjoint(link.fields):
                self.touched.setdefault(dependent, {}).setdefault(link.id, UPSTREAM)
                self._push(dependent)


class NetRun(LedgerRun):
    """Ablation: B exactly, except for order repair on net arrows. Shows what idea 3 is worth."""

    _evaluate = IncrementalRun._evaluate
    _store = IncrementalRun._store


def run(context: Context, kind: type[LedgerRun] = LedgerRun) -> Outcome:
    trace = Trace(ID)
    trace.path.append("ledger")
    work = kind(context.facts, context.decisions, context.structure, context.seeds,
                context.options)
    context.open_run = work
    work.start()
    outcome = finish_incremental(work, trace)
    trace.predictions["patched"] = work.patched
    return outcome
