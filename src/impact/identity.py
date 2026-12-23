"""Identity review: suggest matches, and record what a person decided. Never merge alone."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .facts import Facts

MINIMUM_SCORE = 0.55


def plain(text: str) -> str:
    """Lower case letters and digits only, without the namespace."""
    return re.sub("[^a-z0-9]", "", text.split(":", 1)[-1].lower())


def suggestions(facts: Facts, ref: str, limit: int = 3) -> list[dict]:
    """Similar names. These are hints for a person and never change a decision."""
    found = []
    for name, record in facts.records.items():
        if not facts.eligible(record):
            continue
        score = SequenceMatcher(None, plain(ref), plain(name)).ratio()
        if score >= MINIMUM_SCORE:
            found.append({"record": name, "type": record.type, "name_similarity": round(score, 2)})
    return sorted(found, key=lambda item: (-item["name_similarity"], item["record"]))[:limit]


def hidden_refs(today: Facts, labels: frozenset, decided: list[tuple]) -> set[str]:
    """References that must not be shown to a viewer with these access labels.

    `decided` holds every (reference, record) pair ever decided. A reference is hidden when
    it is or ever meant a restricted record, or when only restricted records use it. Today's
    labels count, also for questions about the past.
    """
    def secret(name: str | None) -> bool:
        record = today.records.get(name)
        return record is not None and not (record.visible and record.access in labels)

    hidden = {ref for ref, record in decided if secret(record)}
    for ref in {*today.mappings, *today.links_by_ref, *(ref for ref, _ in decided)}:
        users = {link.dependent for link in today.links_by_ref.get(ref, ())}
        if secret(ref) or (users and all(map(secret, users))):
            hidden.add(ref)
    return hidden


def open_questions(facts: Facts, hidden: set[str]) -> list[dict]:
    """Every reference that is not settled, with who depends on it.

    A hidden reference is listed without its name, and only if a visible record uses it.
    """
    refs = set(facts.mappings)
    refs |= {ref for ref in facts.links_by_ref if ref not in facts.records}
    result = []
    for ref in sorted(refs):
        mapping = facts.mappings.get(ref)
        used_by = sorted({link.dependent for link in facts.links_by_ref.get(ref, ())
                          if link.visible and link.active
                          and facts.eligible(facts.records[link.dependent])})
        if ref in hidden:
            if used_by:
                result.append({"ref": "(restricted)", "state": "RESTRICTED", "note": "",
                               "record": None, "used_by": used_by, "suggestions": []})
            continue
        state = mapping.state if mapping else "UNRESOLVED"
        result.append({
            "ref": ref, "state": state, "note": mapping.note if mapping else "",
            "record": mapping.record if mapping else None,
            "used_by": used_by,
            "suggestions": [] if state == "CONFIRMED" else suggestions(facts, ref)})
    return result


def review_event(facts: Facts, ref: str, state: str, record: str | None, note: str,
                 hidden: set[str]) -> dict:
    """Turn a person's decision into an event. The reason is required.

    The refusals say the same for a restricted item and for one that does not exist.
    """
    if not all(isinstance(text, str) for text in (ref, state, note, record or "")):
        raise ValueError("reference, state, record and reason must be text")
    if ref in hidden or (ref not in facts.mappings and ref not in facts.links_by_ref):
        raise ValueError(f"nothing you can see refers to {ref}")
    if not note.strip():
        raise ValueError("say why, so the decision can be checked later")
    if state == "CONFIRMED" and not record:
        raise ValueError("a confirmed match needs a record")
    if record and not (record in facts.records and facts.eligible(facts.records[record])):
        raise ValueError(f"no visible record called {record}")
    return {"kind": "set_mapping", "ref": ref, "record": record, "state": state, "note": note}
