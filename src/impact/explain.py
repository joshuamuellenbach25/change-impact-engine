"""Turn a decision into plain words, a next action and a readable evidence path."""

from __future__ import annotations

from dataclasses import dataclass

from .models import STATUS_NAMES, Decision, Reason

# --- One sentence and one next action per rule ---------------------------------------
TEXTS = {
    "NO_APPROVED_REVISION": ("This record has no approved revision.",
                             "Approve a revision or retire the record."),
    "ID_CANDIDATE": ("The referenced item only has a suggested identity match.",
                     "Confirm or reject the suggested match."),
    "ID_REJECTED": ("The identity match for the referenced item was rejected.",
                    "Point the link at the correct record."),
    "ID_CONFLICTING": ("Sources disagree about which record is meant.",
                       "Settle the conflicting identity."),
    "ID_UNRESOLVED": ("The referenced item is not matched to any record.",
                      "Find and confirm the matching record."),
    "MISSING_RECORD": ("The confirmed target record does not exist here.",
                       "Load the missing record or correct the match."),
    "RESTRICTED_EVIDENCE": ("Some evidence is hidden from this viewer.",
                            "Ask someone with access to review it."),
    "PIN_MISSING": ("The pinned revision does not exist.", "Pin an existing revision."),
    "PIN_DRAFT": ("The pinned revision is only a draft.", "Approve it or pin an approved one."),
    "PIN_RETIRED": ("The pinned revision {before} is now {after}.",
                    "Move to an approved revision and validate again."),
    "NO_APPROVED_TARGET": ("The upstream record has no approved revision.",
                           "Wait for an approval or change the source."),
    "AUTHORITY_SUPERSEDED": ("The governing document was superseded.",
                             "Use the document that now controls."),
    "AUTHORITY_UNVERIFIED": ("The authority of the governing document is not verified.",
                             "Verify which document controls."),
    "NO_BASIS": ("No record says which upstream revision this was checked against.",
                 "Record the revision that was checked."),
    "FIELD_MISSING": ("The value of {field} is missing in one revision (before '{before}', "
                      "after '{after}').", "Supply the missing value."),
    "FIELD_CHANGED": ("{field} changed from {before} to {after}.",
                      "Update this record for the new value."),
    "UNKNOWN_FIELDS": ("The upstream record changed from {before} to {after} and the fields used "
                       "here are not known.", "List the fields this record depends on."),
    "REVISION_NOT_RELEVANT": ("Revision {after} changed nothing this record uses.",
                              "No action."),
    "PIN_HELD": ("This record stays on authorized revision {before}. The newest approved one is "
                 "'{after}'.", "No action."),
    "UPSTREAM_OUTDATED": ("An upstream record is outdated in {field}.",
                          "Fix the upstream record first, then this one."),
    "UPSTREAM_REVIEW": ("An upstream record needs review in {field}.",
                        "Review the upstream record first."),
    "CYCLE_UNSUPPORTED": ("Records support each other in a circle without independent evidence.",
                          "Add independent evidence or remove one link."),
}
UPSTREAM_RULES = ("UPSTREAM_OUTDATED", "UPSTREAM_REVIEW")


def sentence(reason: Reason) -> str:
    field = "an unknown field" if reason.field == "*" else reason.field
    return TEXTS[reason.rule][0].format(field=field, before=reason.before, after=reason.after)


def next_action(reason: Reason) -> str:
    return TEXTS[reason.rule][1]


# --- Paths: walk the reasons backwards --------------------------------------------------
@dataclass(frozen=True)
class Step:
    record: str
    link: str        # link that leads from the previous step to this record
    rule: str


def evidence_paths(decisions: dict[str, Decision], record: str, limit: int = 5,
                   budget: int = 20000) -> list[list[Step]]:
    """Shortest simple paths from a root cause to the record, found breadth first.

    The reasons already form a compact predecessor graph, so no walk is stored anywhere.
    `limit` and `budget` stop path explosion. Hidden records never appear: a reason about
    restricted evidence has no names in it.
    """
    if record not in decisions:
        return []
    found: list[list[Step]] = []
    waiting: list[tuple[str, list[Step], frozenset]] = [(record, [], frozenset([record]))]
    position = 0
    while position < len(waiting) and len(found) < limit and position < budget:
        current, tail, seen = waiting[position]
        position += 1
        by_source: dict[tuple[str, str], Reason] = {}
        needs_action = decisions[current].status > 0
        for reason in sorted(decisions[current].reasons, key=lambda r: -r.severity):
            if needs_action and reason.severity == 0:
                continue               # a harmless note is not the cause of a problem
            by_source.setdefault((reason.upstream, reason.link), reason)
        rooted = False
        for (upstream, link), reason in by_source.items():
            step = Step(current, link, reason.rule)
            if reason.rule in UPSTREAM_RULES and upstream in decisions:
                if upstream not in seen:
                    waiting.append((upstream, [step, *tail], seen | {upstream}))
                continue
            if upstream and upstream not in seen:
                found.append([Step(upstream, "", ""), step, *tail])
            elif not rooted:
                rooted = True
                found.append([step, *tail])
            if len(found) >= limit:
                break
    return found


# --- The full explanation as plain data ----------------------------------------------------
def explain(decisions: dict[str, Decision], record: str, paths: int = 3) -> dict:
    decision = decisions.get(record)
    if decision is None:
        return {"record": record, "status": "NOT AVAILABLE",
                "summary": "This record does not exist in this view or is not visible to you.",
                "reasons": [], "paths": []}
    ordered = sorted(decision.reasons, key=lambda r: (-r.severity, r))
    unaffected = not decision.reasons
    reasons = [{**reason._asdict(), "status": STATUS_NAMES[reason.severity],
                "text": sentence(reason), "next_action": next_action(reason)}
               for reason in ordered]
    gaps = [item["text"] for item in reasons if item["severity"] == 1
            and item["rule"] not in UPSTREAM_RULES and item["rule"] != "FIELD_CHANGED"]
    return {"record": record, "status": STATUS_NAMES[decision.status],
            "revision": decision.revision, "unaffected": unaffected,
            "summary": "Unaffected by any known change." if unaffected else reasons[0]["text"],
            "next_action": "No action." if unaffected else reasons[0]["next_action"],
            "affected_fields": dict(decision.affected), "gaps": gaps, "reasons": reasons,
            "paths": [[vars(step) for step in path]
                      for path in evidence_paths(decisions, record, paths)]}
