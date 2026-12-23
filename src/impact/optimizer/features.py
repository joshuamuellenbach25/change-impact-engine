"""Signals known before any propagation starts. No answers, timings or labels."""

from __future__ import annotations

from math import log2

from ..facts import Facts
from ..models import Decision
from ..structure import Structure

NAMES = ("log_nodes", "log_links", "log_direct", "log_fanout", "log_second", "changed_fields",
         "edits", "unknown_fields", "pinned_share", "affected_share", "rank", "retirement")
SAMPLE = 16


def direct_fanout(facts: Facts, seeds: list[tuple]) -> tuple[int, int, set[str], bool]:
    """Count direct dependents: field-relevant ones, all of them, and the changed fields."""
    relevant = total = 0
    changed: set[str] = set()
    retired = False
    for seed in seeds:
        kind, name = seed[0], seed[1]
        if kind == "link":
            relevant, total = relevant + 1, total + 1
        elif kind == "ref":
            count = len(facts.links_by_ref.get(name, ()))
            relevant, total = relevant + count, total + count
        elif kind == "watchers":
            count = sum(len(facts.links_by_ref.get(ref, ()))
                        for ref in (name, *facts.refs_of.get(name, ())))
            total += count
            record = facts.records[name]
            old = record.revisions.get(seed[3]) if len(seed) > 3 and seed[3] else None
            new = record.revisions.get(record.current) if record.current else None
            if old is None or new is None:
                relevant += count
                retired = retired or new is None
                continue
            fields = {item for item in old.properties.keys() | new.properties.keys()
                      if old.properties.get(item) != new.properties.get(item)}
            changed |= fields
            if fields:
                counts = facts.watch_counts
                relevant += counts.get((name, "*"), 0)
                relevant += max(counts.get((name, item), 0) for item in fields)
    return relevant, total, changed, retired


def collect(facts: Facts, structure: Structure, decisions: dict[str, Decision],
            seeds: list[tuple]) -> tuple[float, ...]:
    """The feature vector for strategy F, in the order of NAMES."""
    relevant, total, changed, retired = direct_fanout(facts, seeds)
    sampled = second = unknown = pinned = affected = rank = 0
    for seed in seeds:
        if seed[0] != "watchers":
            continue
        rank = max(rank, structure.rank.get(seed[1], 0))
        links = facts.links_by_ref.get(seed[1], ())
        for link in links[:SAMPLE - sampled]:
            sampled += 1
            second += len(facts.links_by_ref.get(link.dependent, ()))
            unknown += link.fields is None
            pinned += link.policy == "PINNED"
            old = decisions.get(link.dependent)
            affected += old is not None and old.status > 0
        if sampled >= SAMPLE:
            break
    share = 1.0 / sampled if sampled else 0.0
    values = (log2(1 + len(decisions)), log2(1 + len(facts.links)), log2(1 + relevant),
              log2(1 + total), log2(1 + second * share * relevant), float(len(changed)),
              float(len(seeds)), unknown * share, pinned * share, affected * share,
              log2(1 + rank), float(retired))
    return tuple(round(value, 4) for value in values)
