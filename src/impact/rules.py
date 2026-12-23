"""The business rules from docs/rules.md. Every strategy calls these same functions."""

from __future__ import annotations

from typing import Callable, NamedTuple

from .facts import Facts
from .models import NEEDS_REVIEW, OUTDATED, Decision, Link, Reason, Record, show

UNKNOWN = ("*",)


class Resolved(NamedTuple):
    """Steps 1 to 3 for one link: a stopping problem, or a target and its revision."""

    problem: Reason | None
    target: Record | None
    revision: str
    transmits: bool


# --- Which links count ----------------------------------------------------------
def usable(record: Record, link: Link) -> bool:
    return (link.visible and link.active and link.strength != "INFO"
            and (link.dependent_revision is None or link.dependent_revision == record.current))


# --- Steps 1 to 3: identity, access, revision -------------------------------------
def resolve(facts: Facts, link: Link) -> Resolved:
    ref = link.target_ref
    mapping = facts.mappings.get(ref)
    if mapping is None:
        target = facts.records.get(ref)
        if target is None or not target.visible:
            return _stop("ID_UNRESOLVED", 1, link)
    else:
        if mapping.state != "CONFIRMED" and facts.switches.mapping_aware:
            return _stop("ID_" + mapping.state, 1, link)
        target = facts.records.get(mapping.record) if mapping.record else None
        if target is None or not target.visible:
            return _stop("MISSING_RECORD", 1, link)
    if target.access not in facts.viewer:
        return Resolved(Reason("RESTRICTED_EVIDENCE", 1, "", "", "", "*", "", ""),
                        None, "", False)
    if link.policy == "FOLLOW" or not facts.switches.revision_aware:
        if target.current is None:
            return _stop("NO_APPROVED_TARGET", 1, link, target.id)
        return Resolved(None, target, target.current, True)
    pinned = link.pinned_revision
    revision = target.revisions.get(pinned) if pinned is not None else None
    if revision is None or not revision.visible:
        return _stop("PIN_MISSING", 1, link, target.id, pinned or "")
    if revision.state == "DRAFT":
        return _stop("PIN_DRAFT", 1, link, target.id, revision.name)
    if revision.state != "APPROVED":
        return _stop("PIN_RETIRED", 2, link, target.id, revision.name,
                     revision.name, revision.state)
    return Resolved(None, target, revision.name, revision.name == target.current)


def _stop(rule: str, severity: int, link: Link, upstream: str = "", revision: str = "",
          before: str = "", after: str = "") -> Resolved:
    return Resolved(Reason(rule, severity, link.id, upstream, revision, "*", before, after),
                    None, "", False)


# --- Steps 4 to 6: authority, comparison, pin note ----------------------------------
def _check_target(facts: Facts, link: Link, target: Record, resolved: str,
                  reasons: list[Reason], affected: dict[str, int]) -> None:
    watched = UNKNOWN if link.fields is None else link.fields

    def add(rule: str, severity: int, name: str, before: str = "", after: str = "") -> None:
        reasons.append(Reason(rule, severity, link.id, target.id, resolved, name, before, after))
        if severity:
            for item in (watched if name == "*" else (name,)):
                if affected.get(item, 0) < severity:
                    affected[item] = severity

    if link.requires_authority and facts.switches.authority_checks:
        if target.authority == "SUPERSEDED":
            add("AUTHORITY_SUPERSEDED", OUTDATED, "*")
        elif target.authority != "CONTROLLING":
            add("AUTHORITY_UNVERIFIED", NEEDS_REVIEW, "*")

    pinned = link.policy == "PINNED"
    basis_name = link.basis_revision
    if basis_name is None and pinned:
        basis_name = link.pinned_revision
    if not facts.switches.revision_aware:
        basis_name = resolved
    basis = target.revisions.get(basis_name) if basis_name is not None else None
    if basis is None or not basis.visible:
        add("NO_BASIS", NEEDS_REVIEW, "*")
    else:
        count = len(reasons)
        new = target.revisions[resolved].properties
        old = basis.properties
        if link.fields is None:
            if old != new:
                add("UNKNOWN_FIELDS", NEEDS_REVIEW, "*", basis.name, resolved)
        else:
            for name in link.fields:
                if name not in old or name not in new:
                    add("FIELD_MISSING", NEEDS_REVIEW, name,
                        show(old[name]) if name in old else "",
                        show(new[name]) if name in new else "")
                elif old[name] != new[name]:
                    add("FIELD_CHANGED", OUTDATED if link.strength == "STRICT" else NEEDS_REVIEW,
                        name, show(old[name]), show(new[name]))
        if basis.name != resolved and len(reasons) == count:
            add("REVISION_NOT_RELEVANT", 0, "*", basis.name, resolved)
    if pinned and resolved != target.current and facts.switches.revision_aware:
        add("PIN_HELD", 0, "*", resolved, target.current or "")


# --- Step 7: impact that arrives through an upstream record ----------------------------
def _receive(link: Link, target: Record, resolved: str, upstream: Decision,
             reasons: list[Reason], affected: dict[str, int]) -> None:
    fields = link.fields
    for name, severity in upstream.affected:
        if fields is None:
            result, touched = 1, (name,)
        elif name in fields:
            result = 2 if severity == 2 and link.strength == "STRICT" else 1
            touched = (name,)
        elif name == "*":
            result, touched = 1, fields
        else:
            continue
        rule = "UPSTREAM_OUTDATED" if severity == 2 else "UPSTREAM_REVIEW"
        reasons.append(Reason(rule, result, link.id, target.id, resolved, name, "", ""))
        for item in touched:
            if affected.get(item, 0) < result:
                affected[item] = result


# --- The whole decision for one record ---------------------------------------------------
def prepare(facts: Facts, record: Record) -> list[tuple[Link, Resolved]]:
    """Resolve the links that count for this record."""
    if record.current is None:
        return []
    return [(link, resolve(facts, link)) for link in facts.links_of.get(record.id, ())
            if usable(record, link)]


def evaluate(facts: Facts, record: Record, prepared: list[tuple[Link, Resolved]],
             lookup: Callable[[str], Decision], unsupported_cycle: bool = False) -> Decision:
    if record.current is None:
        reason = Reason("NO_APPROVED_REVISION", 1, "", "", "", "*", "", "")
        return Decision(1, None, (("*", 1),), (reason,))
    reasons: list[Reason] = []
    affected: dict[str, int] = {}
    if unsupported_cycle:
        reasons.append(Reason("CYCLE_UNSUPPORTED", 1, "", "", "", "*", "", ""))
        affected["*"] = 1
    for link, found in prepared:
        if found.problem is not None:
            reasons.append(found.problem)
            for item in (UNKNOWN if link.fields is None else link.fields):
                if affected.get(item, 0) < found.problem.severity:
                    affected[item] = found.problem.severity
            continue
        _check_target(facts, link, found.target, found.revision, reasons, affected)
        if found.transmits:
            upstream = lookup(found.target.id)
            if upstream.affected:
                _receive(link, found.target, found.revision, upstream, reasons, affected)
    if not reasons:
        return Decision(0, record.current, (), ())
    unique = tuple(sorted(set(reasons))) if len(reasons) > 1 else tuple(reasons)
    status = max(reason.severity for reason in unique)
    return Decision(status, record.current, tuple(sorted(affected.items())), unique)
