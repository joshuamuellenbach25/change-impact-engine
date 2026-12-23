"""Find the answer for one cyclic group: the least fixed point from empty maps."""

from __future__ import annotations

from typing import Callable

from .facts import Facts
from .models import Decision
from .rules import evaluate


def settle_group(facts: Facts, members: tuple[str, ...], prepared: dict[str, list],
                 outside: Callable[[str], Decision]) -> tuple[dict[str, Decision], int]:
    """Evaluate members until nothing changes. Returns the decisions and the work done.

    It stops because affected maps only grow, each field has at most two severities and
    the names come from a finite set.
    """
    unsupported = not any(facts.records[item].independent for item in members)
    inside: dict[str, Decision] = {
        item: Decision(0, facts.records[item].current, (), ()) for item in members}
    arrows: dict[str, list[str]] = {item: [] for item in members}
    for item in members:
        for _, found in prepared[item]:
            if found.transmits and found.target.id in inside:
                arrows[found.target.id].append(item)

    def lookup(record_id: str) -> Decision:
        return inside[record_id] if record_id in inside else outside(record_id)

    waiting = list(reversed(members))
    queued = set(members)
    work = 0
    while waiting:
        item = waiting.pop()
        queued.discard(item)
        work += 1
        new = evaluate(facts, facts.records[item], prepared[item], lookup, unsupported)
        grew = new.affected != inside[item].affected
        inside[item] = new
        if grew:
            for after in arrows[item]:
                if after not in queued:
                    queued.add(after)
                    waiting.append(after)
    return inside, work
