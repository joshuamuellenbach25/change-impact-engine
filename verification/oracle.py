"""Independent oracle for the decision rules in docs/rules.md.

This file was written from the rules alone, without looking at the engine.
It favors plain steps over speed:

1. check every transaction (section 1)
2. keep the visible events and read each fact from them (section 2)
3. judge each link by itself, steps 1 to 6 (section 4)
4. find cyclic groups (section 5)
5. push upstream impact along the links until nothing changes (step 7)
6. write out the reasons
"""

import json
from collections import deque
from dataclasses import dataclass, field
from typing import Any, NamedTuple

UNKNOWN = "*"  # the name that means "unknown fields"

# (rule, severity, link, upstream, upstream_revision, field, before, after)
Reason = tuple[str, int, str, str, str, str, str, str]
Affected = dict[str, int]
Graph = dict[str, list[str]]


class Entry(NamedTuple):
    """One event with its dates filled in and its sequence number."""

    effective: str
    seq: int
    known: str
    event: dict[str, Any]


# --------------------------------------------------------------------------
# Section 1: refuse bad transactions and number the events
# --------------------------------------------------------------------------

# Events that change a fact of a record that already exists.
RECORD_CHANGES = {"set_access", "set_authority", "set_independent_evidence"}


@dataclass
class Names:
    """Every name used so far, whether or not a viewer can see it."""

    records: set[str] = field(default_factory=set)
    revisions: set[tuple[str, str]] = field(default_factory=set)
    links: set[str] = field(default_factory=set)


def add_new(name: Any, names: set) -> None:
    """Add a name that must not have been used before."""
    if name in names:
        raise ValueError(f"name used twice: {name}")
    names.add(name)


def need_known(name: Any, names: set) -> None:
    """Refuse a name that has not been added yet."""
    if name not in names:
        raise ValueError(f"unknown name: {name}")


def check_event(event: dict[str, Any], names: Names) -> None:
    """Raise ValueError when one event breaks section 1."""
    kind = event.get("kind")
    if kind == "add_record":
        add_new(event["record"], names.records)
    elif kind == "add_revision":
        need_known(event["record"], names.records)
        add_new((event["record"], event["revision"]), names.revisions)
    elif kind == "set_revision_state":
        need_known(event["record"], names.records)
        need_known((event["record"], event["revision"]), names.revisions)
    elif kind == "add_link":
        check_new_link(event, names)
    elif kind == "set_link_state":
        need_known(event["link"], names.links)
    elif kind in RECORD_CHANGES:
        need_known(event["record"], names.records)
    elif kind != "set_mapping":
        raise ValueError(f"unknown event kind: {kind}")


def check_new_link(event: dict[str, Any], names: Names) -> None:
    """Check the names in an add_link event.

    The basis and pinned revisions belong to the target. The target may not
    exist yet, so those two are judged later, when a question is asked.
    """
    need_known(event["dependent"], names.records)
    if event.get("dependent_revision") is not None:
        need_known((event["dependent"], event["dependent_revision"]), names.revisions)
    add_new(event["link"], names.links)


def read_entries(transactions: list[dict]) -> list[Entry]:
    """Check all transactions and return their events in sequence order."""
    names = Names()
    entries: list[Entry] = []
    latest_known = ""
    for transaction in transactions:
        known = transaction["known"]
        if known < latest_known:
            raise ValueError(f"known date goes backward: {known}")
        latest_known = known
        for event in transaction["events"]:
            check_event(event, names)
            effective = event.get("effective") or known
            entries.append(Entry(effective, len(entries), known, event))
    return entries


# --------------------------------------------------------------------------
# Section 2: the view, meaning every fact in force on the two dates
# --------------------------------------------------------------------------


@dataclass
class View:
    """Plain lookup tables built from the visible events."""

    records: set[str]
    eligible: set[str]
    properties: dict[tuple[str, str], dict[str, Any]]
    states: dict[tuple[str, str], str]
    current: dict[str, str]
    links: list[dict[str, Any]]
    authority: dict[str, Any]
    independent: dict[str, bool]
    mappings: dict[str, tuple[str, Any]]


def visible_entries(entries: list[Entry], effective: str, known: str) -> list[Entry]:
    """Keep the visible events, sorted so that the winning event comes last."""
    seen = [e for e in entries if e.known <= known and e.effective <= effective]
    return sorted(seen, key=lambda e: (e.effective, e.seq))


def events_of(entries: list[Entry], *kinds: str) -> list[dict[str, Any]]:
    """Return the events of the given kinds, in the order of the entries."""
    return [e.event for e in entries if e.event["kind"] in kinds]


def find_states(visible: list[Entry]) -> dict[tuple[str, str], str]:
    """Return the state in force for each visible revision."""
    created = {(e["record"], e["revision"]) for e in events_of(visible, "add_revision")}
    states: dict[tuple[str, str], str] = {}
    for event in events_of(visible, "add_revision", "set_revision_state"):
        states[(event["record"], event["revision"])] = event.get("state", "DRAFT")
    return {key: state for key, state in states.items() if key in created}


def find_current(visible: list[Entry], states: dict[tuple[str, str], str]) -> dict[str, str]:
    """Return the approved revision with the latest approval for each record."""
    # Visible events are sorted, so a later approval overwrites an earlier one.
    # A revision that later lost its approval is skipped by the states test.
    current: dict[str, str] = {}
    for event in events_of(visible, "add_revision", "set_revision_state"):
        key = (event["record"], event["revision"])
        approves = event.get("state", "DRAFT") == "APPROVED"
        if approves and states.get(key) == "APPROVED":
            current[event["record"]] = event["revision"]
    return current


def find_links(visible: list[Entry]) -> list[dict[str, Any]]:
    """Return the add_link events of links that are visible and active."""
    active: dict[str, bool] = {}
    for event in events_of(visible, "add_link", "set_link_state"):
        active[event["link"]] = event["kind"] == "add_link" or event["active"]
    return [e for e in events_of(visible, "add_link") if active[e["link"]]]


def find_record_fact(
    visible: list[Entry], name: str, change_kind: str, change_name: str, default: Any
) -> dict[str, Any]:
    """Return one record fact that add_record starts and a set event changes."""
    facts: dict[str, Any] = {}
    for event in events_of(visible, "add_record", change_kind):
        if event["kind"] == "add_record":
            facts[event["record"]] = event.get(name, default)
        else:
            facts[event["record"]] = event[change_name]
    return facts


def find_access(entries: list[Entry], now: str) -> dict[str, str]:
    """Return the access labels in force now, whatever dates were asked about."""
    # The creating label is the fallback for a record that starts after now.
    access = {e["record"]: e.get("access", "public") for e in events_of(entries, "add_record")}
    in_force = visible_entries(entries, now, now)
    access.update(find_record_fact(in_force, "access", "set_access", "access", "public"))
    return access


def build_view(entries: list[Entry], viewer: set[str], effective: str, known: str, now: str) -> View:
    """Read every fact from the filtered event list."""
    visible = visible_entries(entries, effective, known)
    records = {e["record"] for e in events_of(visible, "add_record")}
    access = find_access(entries, now)
    states = find_states(visible)
    return View(
        records=records,
        eligible={r for r in records if access[r] in viewer},
        properties={
            (e["record"], e["revision"]): e.get("properties") or {}
            for e in events_of(visible, "add_revision")
        },
        states=states,
        current=find_current(visible, states),
        links=find_links(visible),
        authority=find_record_fact(visible, "authority", "set_authority", "authority", None),
        independent=find_record_fact(
            visible, "independent_evidence", "set_independent_evidence", "value", False
        ),
        mappings={
            e["ref"]: (e["state"], e.get("record")) for e in events_of(visible, "set_mapping")
        },
    )


# --------------------------------------------------------------------------
# Section 4, steps 1 to 6: judge one link without looking at upstream impact
# --------------------------------------------------------------------------


@dataclass
class Judged:
    """What steps 1 to 6 say about one link."""

    link: dict[str, Any]
    reasons: list[Reason] = field(default_factory=list)
    affected: Affected = field(default_factory=dict)
    target: str = ""
    resolved: str = ""
    transmits: bool = False


def raise_to(affected: Affected, name: str, severity: int) -> bool:
    """Keep the greatest severity for a field. Return True when it changed."""
    if severity <= affected.get(name, 0):
        return False
    affected[name] = severity
    return True


def watched(link: dict[str, Any]) -> list[str]:
    """Return the names a link watches, or the unknown name."""
    fields = link.get("fields")
    return [UNKNOWN] if fields is None else fields


def add_watched_reason(judged: Judged, reason: Reason) -> None:
    """Add a reason that affects every watched field."""
    judged.reasons.append(reason)
    for name in watched(judged.link):
        raise_to(judged.affected, name, reason[1])


def find_target(link: dict[str, Any], view: View) -> tuple[str, str]:
    """Step 1. Return (target record, "") or ("", rule name of the problem)."""
    ref = link["target_ref"]
    if ref not in view.mappings:
        return (ref, "") if ref in view.records else ("", "ID_UNRESOLVED")
    state, record = view.mappings[ref]
    if state != "CONFIRMED":
        return "", "ID_" + state
    return (record, "") if record in view.records else ("", "MISSING_RECORD")


def resolve_pinned(judged: Judged, view: View) -> str | None:
    """Step 3 for a PINNED link. Return the resolved revision, or None."""
    name, target = judged.link["link"], judged.target
    pinned = judged.link.get("pinned_revision")
    state = view.states.get((target, pinned))
    if state == "APPROVED":
        return pinned
    if state is None:
        reason = ("PIN_MISSING", 1, name, target, pinned or "", UNKNOWN, "", "")
    elif state == "DRAFT":
        reason = ("PIN_DRAFT", 1, name, target, pinned, UNKNOWN, "", "")
    else:
        reason = ("PIN_RETIRED", 2, name, target, pinned, UNKNOWN, pinned, state)
    add_watched_reason(judged, reason)
    return None


def resolve_follow(judged: Judged, view: View) -> str | None:
    """Step 3 for a FOLLOW link. Return the resolved revision, or None."""
    current = view.current.get(judged.target)
    if current is None:
        reason = ("NO_APPROVED_TARGET", 1, judged.link["link"], judged.target, "", UNKNOWN, "", "")
        add_watched_reason(judged, reason)
    return current


def check_authority(judged: Judged, view: View) -> None:
    """Step 4. Check the target's authority when the link asks for it."""
    if not judged.link.get("requires_authority", False):
        return
    authority = view.authority.get(judged.target)
    if authority == "CONTROLLING":
        return
    rule, severity = "AUTHORITY_UNVERIFIED", 1
    if authority == "SUPERSEDED":
        rule, severity = "AUTHORITY_SUPERSEDED", 2
    name = judged.link["link"]
    add_watched_reason(
        judged, (rule, severity, name, judged.target, judged.resolved, UNKNOWN, "", "")
    )


def as_json(value: Any) -> str:
    """Return compact JSON. Two values are equal when this text is equal."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def show(properties: dict[str, Any], name: str) -> str:
    """Return a property as display text, empty when it is absent."""
    if name not in properties:
        return ""
    value = properties[name]
    return value if isinstance(value, str) else as_json(value)


def compare_field(judged: Judged, name: str, old: dict[str, Any], new: dict[str, Any]) -> None:
    """Step 5 for one watched field."""
    if name not in old or name not in new:
        rule, severity = "FIELD_MISSING", 1
    elif as_json(old[name]) != as_json(new[name]):
        rule = "FIELD_CHANGED"
        severity = 2 if judged.link["strength"] == "STRICT" else 1
    else:
        return
    before, after = show(old, name), show(new, name)
    judged.reasons.append(
        (rule, severity, judged.link["link"], judged.target, judged.resolved, name, before, after)
    )
    raise_to(judged.affected, name, severity)


def compare_revisions(judged: Judged, view: View) -> None:
    """Step 5. Compare the basis revision with the resolved revision."""
    link, target, resolved = judged.link, judged.target, judged.resolved
    basis = link.get("basis_revision")
    if basis is None and link["policy"] == "PINNED":
        basis = link["pinned_revision"]
    start = (link["link"], target, resolved, UNKNOWN)
    if (target, basis) not in view.properties:
        add_watched_reason(judged, ("NO_BASIS", 1, *start, "", ""))
        return
    old, new = view.properties[(target, basis)], view.properties[(target, resolved)]
    count_before = len(judged.reasons)
    if link.get("fields") is not None:
        for name in link["fields"]:
            compare_field(judged, name, old, new)
    elif as_json(old) != as_json(new):
        add_watched_reason(judged, ("UNKNOWN_FIELDS", 1, *start, basis, resolved))
    if basis != resolved and len(judged.reasons) == count_before:
        judged.reasons.append(("REVISION_NOT_RELEVANT", 0, *start, basis, resolved))


def note_held_pin(judged: Judged, view: View) -> None:
    """Step 6. Note a pin that is not on the current revision."""
    current = view.current.get(judged.target)
    if judged.link["policy"] == "PINNED" and judged.resolved != current:
        judged.reasons.append(
            ("PIN_HELD", 0, judged.link["link"], judged.target, judged.resolved, UNKNOWN,
             judged.resolved, current or "")
        )


def judge_link(link: dict[str, Any], view: View) -> Judged:
    """Apply steps 1 to 6 in order, stopping where the rules end the link."""
    judged = Judged(link)
    target, problem = find_target(link, view)
    if problem:
        add_watched_reason(judged, (problem, 1, link["link"], "", "", UNKNOWN, "", ""))
        return judged
    if target not in view.eligible:
        add_watched_reason(judged, ("RESTRICTED_EVIDENCE", 1, "", "", "", UNKNOWN, "", ""))
        return judged
    judged.target = target
    resolve = resolve_pinned if link["policy"] == "PINNED" else resolve_follow
    resolved = resolve(judged, view)
    if resolved is None:
        return judged
    judged.resolved = resolved
    check_authority(judged, view)
    compare_revisions(judged, view)
    note_held_pin(judged, view)
    judged.transmits = resolved == view.current.get(target)
    return judged


def is_evaluated(link: dict[str, Any], view: View) -> bool:
    """Tell whether a visible, active link takes part in its record's decision."""
    dependent = link["dependent"]
    current = view.current.get(dependent)
    if dependent not in view.eligible or current is None or link["strength"] == "INFO":
        return False
    return link.get("dependent_revision") in (None, current)


# --------------------------------------------------------------------------
# Section 5: cyclic groups, found with Kosaraju's two walks (no recursion)
# --------------------------------------------------------------------------


def finish_order(graph: Graph) -> list[str]:
    """First walk. List each record after everything reachable from it."""
    order: list[str] = []
    seen: set[str] = set()
    for start in graph:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(graph[start]))]
        while stack:
            record, arrows = stack[-1]
            following = next((r for r in arrows if r not in seen), None)
            if following is None:
                order.append(record)
                stack.pop()
            else:
                seen.add(following)
                stack.append((following, iter(graph[following])))
    return order


def collect_group(start: str, graph: Graph, seen: set[str]) -> list[str]:
    """Second walk. Collect every unseen record reachable from start."""
    seen.add(start)
    group = [start]
    for record in group:  # the list grows while we walk it
        for following in graph[record]:
            if following not in seen:
                seen.add(following)
                group.append(following)
    return group


def cyclic_groups(records: set[str], arrows: list[tuple[str, str]]) -> list[list[str]]:
    """Return the strongly connected groups that contain a cycle."""
    forward: Graph = {record: [] for record in records}
    backward: Graph = {record: [] for record in records}
    for source, dependent in arrows:
        forward[source].append(dependent)
        backward[dependent].append(source)
    seen: set[str] = set()
    groups = []
    for record in reversed(finish_order(forward)):
        if record not in seen:
            groups.append(collect_group(record, backward, seen))
    return [g for g in groups if len(g) > 1 or g[0] in forward[g[0]]]


# --------------------------------------------------------------------------
# Section 4, step 7: upstream impact as a least fixed point
# --------------------------------------------------------------------------


def upstream_effect(link: dict[str, Any], name: str, severity: int) -> tuple[int, list[str]]:
    """Return (severity, affected fields) for one affected field upstream."""
    fields = link.get("fields")
    if fields is None:
        return 1, [name]
    if name in fields:
        return (2 if severity == 2 and link["strength"] == "STRICT" else 1), [name]
    if name == UNKNOWN:
        return 1, fields
    return 0, []


def spread(affected: dict[str, Affected], judged_links: list[Judged]) -> None:
    """Push affected fields downstream until nothing changes.

    Maps only grow and severities only rise, so this stops at the least
    fixed point, for chains and for cycles.
    """
    outgoing: dict[str, list[Judged]] = {record: [] for record in affected}
    for judged in judged_links:
        if judged.transmits:
            outgoing[judged.target].append(judged)
    queue = deque(affected)
    waiting = set(affected)
    while queue:
        record = queue.popleft()
        waiting.remove(record)
        for judged in outgoing[record]:
            dependent = judged.link["dependent"]
            if push(affected[record], affected[dependent], judged.link) and dependent not in waiting:
                waiting.add(dependent)
                queue.append(dependent)


def push(source: Affected, destination: Affected, link: dict[str, Any]) -> bool:
    """Apply one link once. Return True when the destination map changed."""
    changed = False
    for name, severity in list(source.items()):
        new_severity, names = upstream_effect(link, name, severity)
        for affected_name in names:
            changed = raise_to(destination, affected_name, new_severity) or changed
    return changed


def upstream_reasons(judged: Judged, source: Affected) -> list[Reason]:
    """Write the step 7 reasons of one link from the final upstream map."""
    reasons: list[Reason] = []
    link = judged.link
    for name, severity in source.items():
        new_severity, _ = upstream_effect(link, name, severity)
        if new_severity:
            rule = "UPSTREAM_OUTDATED" if severity == 2 else "UPSTREAM_REVIEW"
            reasons.append(
                (rule, new_severity, link["link"], judged.target, judged.resolved, name, "", "")
            )
    return reasons


# --------------------------------------------------------------------------
# Put the parts together
# --------------------------------------------------------------------------


def add_record_reasons(
    view: View, judged_links: list[Judged], reasons: dict[str, set[Reason]],
    affected: dict[str, Affected],
) -> None:
    """Add the two reasons that belong to a record and not to a link."""
    for record in view.eligible:
        if record not in view.current:
            reasons[record].add(("NO_APPROVED_REVISION", 1, "", "", "", UNKNOWN, "", ""))
            raise_to(affected[record], UNKNOWN, 1)
    arrows = [(j.target, j.link["dependent"]) for j in judged_links if j.transmits]
    for group in cyclic_groups(view.eligible, arrows):
        if any(view.independent[record] for record in group):
            continue
        for record in group:
            reasons[record].add(("CYCLE_UNSUPPORTED", 1, "", "", "", UNKNOWN, "", ""))
            raise_to(affected[record], UNKNOWN, 1)


def decide(view: View) -> dict[str, dict]:
    """Return the decision for every eligible record."""
    reasons: dict[str, set[Reason]] = {record: set() for record in view.eligible}
    affected: dict[str, Affected] = {record: {} for record in view.eligible}
    judged_links = [judge_link(link, view) for link in view.links if is_evaluated(link, view)]
    for judged in judged_links:
        dependent = judged.link["dependent"]
        reasons[dependent].update(judged.reasons)
        for name, severity in judged.affected.items():
            raise_to(affected[dependent], name, severity)
    add_record_reasons(view, judged_links, reasons, affected)
    spread(affected, judged_links)
    for judged in judged_links:
        if judged.transmits:
            found = upstream_reasons(judged, affected[judged.target])
            reasons[judged.link["dependent"]].update(found)
    return {
        record: {
            "status": max((reason[1] for reason in reasons[record]), default=0),
            "revision": view.current.get(record),
            "affected": affected[record],
            "reasons": reasons[record],
        }
        for record in sorted(view.eligible)
    }


def solve(
    transactions: list[dict], viewer: set[str],
    effective: str | None = None, known: str | None = None,
) -> dict[str, dict]:
    """Answer the question for one viewer. A missing date means the newest known date."""
    entries = read_entries(transactions)
    if not transactions:
        return {}
    now = transactions[-1]["known"]
    view = build_view(
        entries, viewer,
        effective=now if effective is None else effective,
        known=now if known is None else known,
        now=now,
    )
    return decide(view)
