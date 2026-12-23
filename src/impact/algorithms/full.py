"""Strategy A: rebuild every decision from the facts, never reading an old decision."""

from __future__ import annotations

from ..facts import Facts
from ..groups import settle_group
from ..models import Decision
from ..rules import evaluate, prepare
from ..structure import Structure, strong_groups


def compute_all(facts: Facts, counts: dict | None = None) -> tuple[dict[str, Decision], Structure]:
    """Walk the whole eligible graph once in upstream-first order."""
    structure = Structure()
    transmit, rank = structure.transmit, structure.rank
    prepared: dict[str, list] = {}
    after: dict[str, list[str]] = {}
    missing: dict[str, int] = {}

    # --- Section 1: resolve links and count unfinished inputs per record ------------
    edges = 0
    ready: list[str] = []
    for record_id, record in facts.records.items():
        if not facts.eligible(record):
            continue
        links = prepare(facts, record)
        prepared[record_id] = links
        inputs = 0
        for link, found in links:
            if found.transmits:
                target = found.target.id
                transmit[link.id] = target
                if target in after:
                    after[target].append(record_id)
                else:
                    after[target] = [record_id]
                inputs += 1
        edges += len(links)
        rank[record_id] = 0
        if inputs:
            missing[record_id] = inputs
        else:
            ready.append(record_id)

    # --- Section 2: evaluate records whose inputs are all finished --------------------
    decisions: dict[str, Decision] = {}
    lookup = decisions.__getitem__
    records = facts.records
    work = 0
    for record_id in ready:  # the list grows while we walk it
        decisions[record_id] = evaluate(facts, records[record_id], prepared[record_id], lookup)
        work += 1
        if record_id not in after:
            continue
        floor = rank[record_id] + 1
        for item in after[record_id]:
            missing[item] -= 1
            if rank[item] < floor:
                rank[item] = floor
            if not missing[item]:
                ready.append(item)

    # --- Section 3: what is left sits in or behind a cycle ------------------------------
    if len(decisions) < len(prepared):
        left = [item for item in prepared if item not in decisions]
        waiting = set(left)
        arrows = {item: [a for a in after.get(item, ()) if a in waiting] for item in left}
        for group in strong_groups(left, arrows):
            members = tuple(sorted(group))
            if len(members) == 1 and members[0] not in arrows[members[0]]:
                item = members[0]
                decisions[item] = evaluate(facts, records[item], prepared[item], lookup)
                work += 1
            else:
                settled, extra = settle_group(facts, members, prepared, lookup)
                decisions.update(settled)
                work += extra
                shared = max(rank[item] for item in members)
                structure.members[members[0]] = members
                for item in members:
                    structure.group_of[item] = members[0]
                    rank[item] = shared
            floor = rank[members[0]] + 1
            inside = set(members)
            for item in members:
                for later in arrows[item]:
                    if later not in inside and rank[later] < floor:
                        rank[later] = floor
    if counts is not None:
        counts["nodes"] = counts.get("nodes", 0) + work
        counts["edges"] = counts.get("edges", 0) + edges
    return decisions, structure
