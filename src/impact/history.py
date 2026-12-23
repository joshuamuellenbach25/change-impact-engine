"""Questions about the past: what was in force on one date, as known on another date."""

from __future__ import annotations

from typing import Iterable

from .algorithms.full import compute_all
from .facts import Facts, NoJournal
from .models import Decision


def with_labels(transactions: Iterable[dict], labels: dict[str, str]) -> list[dict]:
    """The same history, but with one fixed access label for each listed record."""
    return [{**transaction, "events": [
        {**event, "access": labels[event["record"]]}
        if event["kind"] in ("add_record", "set_access") and event["record"] in labels else event
        for event in transaction["events"]]} for transaction in transactions]


def facts_at(transactions: Iterable[dict], viewer: Iterable[str], effective: str | None = None,
             known: str | None = None) -> Facts:
    """Rebuild the facts for one view. Later knowledge is left out completely.

    Access is the exception. Today's label always applies, so a historical question never
    shows something the viewer may no longer see.
    """
    items = list(transactions)
    today = items[-1]["known"] if items else ""
    known, effective = known or today, effective or today
    facts = Facts(viewer)
    journal = NoJournal()
    access: dict[str, tuple[tuple, str]] = {}
    seq = 0
    for transaction in items:
        inside = transaction["known"] <= known
        kept = []
        for event in transaction["events"]:
            seq += 1
            when = event.get("effective") or transaction["known"]
            if event["kind"] in ("add_record", "set_access") and when <= today:
                old = access.get(event["record"])
                if old is None or (when, seq) >= old[0]:
                    access[event["record"]] = ((when, seq), event.get("access", "public"))
            kept.append(event)
        if inside:
            facts.apply_view({"known": transaction["known"], "events": kept}, effective, journal)
    for name, (_, label) in access.items():
        if name in facts.records:
            facts.records[name].access = label
    return facts


def decisions_at(transactions: Iterable[dict], viewer: Iterable[str],
                 effective: str | None = None, known: str | None = None) -> dict[str, Decision]:
    return compute_all(facts_at(transactions, viewer, effective, known))[0]
