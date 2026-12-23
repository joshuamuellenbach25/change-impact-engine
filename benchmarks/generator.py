"""Deterministic synthetic graphs for performance work.

One graph holds separate regions of known reach, so editing one region root touches a
planned share of the graph. A global specification sits above every region. Planners never
see these targets: a workload hands them only the change transaction.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

TOPOLOGIES = ("sparse", "dense", "chain", "hub", "diamond", "nested", "cyclic")
FRACTIONS = (0.0001, 0.001, 0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 1.0)
REGIONS = (0.0001, 0.001, 0.01, 0.05, 0.10)      # hang below the global specification
UPPER_REGIONS = (0.50, 0.25)                     # hang below a second specification: 75 percent
SOURCES = ("engineering", "manufacturing", "registry")
TYPES = {"engineering": "drawing", "manufacturing": "instruction", "registry": "approval"}
START, EDIT_DAY = "2026-01-05", "2026-02-01"

# Shape numbers per template. Each data split owns different templates.
TEMPLATES = {
    "t0": {"width": 8, "inputs": 3, "strands": 1, "lead": 0, "branch": 3, "ring": 3, "loose": 0.3},
    "t1": {"width": 16, "inputs": 2, "strands": 4, "lead": 8, "branch": 6, "ring": 6, "loose": 0.6},
    "t2": {"width": 32, "inputs": 4, "strands": 2, "lead": 40, "branch": 12, "ring": 4,
           "loose": 0.1},
    "t3": {"width": 24, "inputs": 3, "strands": 3, "lead": 20, "branch": 8, "ring": 5,
           "loose": 0.4},
    "t4": {"width": 12, "inputs": 4, "strands": 2, "lead": 120, "branch": 4, "ring": 8,
           "loose": 0.5},
    "t5": {"width": 48, "inputs": 2, "strands": 6, "lead": 3, "branch": 10, "ring": 12,
           "loose": 0.2},
}


@dataclass
class Graph:
    transactions: list[dict]
    records: int
    links: int
    roots: dict[float, str]                      # fraction -> record to edit
    ordered: list[str] = field(default_factory=list)  # upstream first, for safe new links
    link_ids: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    governed: list[str] = field(default_factory=list)  # records whose authority matters
    popular: str = ""                            # widest reach within two steps


def feasible(records: int, fraction: float) -> bool:
    """At least one whole record must fit the target share."""
    return records * fraction >= 1.0


# --- Shapes: each returns (dependent, upstream) index pairs. Index 0 is the region root ----
def shape_edges(topology: str, count: int, numbers: dict, pick: random.Random
                ) -> list[tuple[int, int]]:
    edges: list[tuple[int, int]] = []
    if topology == "sparse":
        return [(item, pick.randrange(item)) for item in range(1, count)]
    if topology == "hub":
        lead = min(numbers["lead"], count // 4)
        edges = [(item, item - 1) for item in range(1, lead + 1)]
        return edges + [(item, lead) for item in range(lead + 1, count)]
    if topology == "chain":
        strands = numbers["strands"]
        return [(item, max(0, item - strands)) for item in range(1, count)]
    if topology == "nested":
        branch = numbers["branch"]
        return [(item, (item - 1) // branch) for item in range(1, count)]
    if topology == "dense":
        width = numbers["width"]
        for item in range(1, count):
            layer = (item - 1) // width
            if layer == 0:
                edges.append((item, 0))
                continue
            first = 1 + (layer - 1) * width
            for upstream in pick.sample(range(first, first + width), numbers["inputs"]):
                edges.append((item, upstream))
        return edges
    if topology == "diamond":
        step = numbers["width"] // 4 + 1         # one top, `step - 1` middles, one bottom
        for item in range(1, count):
            place = (item - 1) % step
            top = item - 1 - place
            if place < step - 1:
                edges.append((item, top))
            else:
                edges += [(item, middle) for middle in range(top + 1, item)]
        return edges
    if topology == "cyclic":
        ring = numbers["ring"]
        for item in range(1, count):
            group = (item - 1) // ring
            place = (item - 1) % ring
            if place:
                edges.append((item, item - 1))
            else:                                # each ring hangs below an earlier ring
                edges.append((item, 0 if group == 0 else 1 + pick.randrange(group) * ring))
                last = item + ring - 1
                if last < count:
                    edges.append((item, last))
        return edges
    raise ValueError(topology)


# --- Whole graph ---------------------------------------------------------------------------
def build(records: int, topology: str, template: str, seed: int) -> Graph:
    pick = random.Random(f"{records}|{topology}|{template}|{seed}")
    numbers = TEMPLATES[template]
    codes = list(range(records))
    pick.shuffle(codes)                          # names say nothing about position
    names = [f"{SOURCES[code % 3]}:N{code:07d}" for code in codes]
    pairs: list[tuple[int, int]] = []
    roots: dict[float, str] = {1.0: names[0]}
    independent: set[int] = set()

    # --- Reserve index ranges: global spec, upper spec, regions, then loose filler ------------
    upper = 1
    pairs.append((upper, 0))
    roots[0.75] = names[upper]
    position = 2
    plan = [(share, upper) for share in UPPER_REGIONS] + [(share, 0) for share in REGIONS]
    for share, above in plan:
        if not feasible(records, share):
            continue
        size = round(records * share)
        if share == 0.25:
            size -= 1                            # the upper specification counts too
        roots[share] = names[position]
        pairs.append((position, above))
        for dependent, upstream in shape_edges(topology, size, numbers, pick):
            pairs.append((position + dependent, position + upstream))
        if topology == "cyclic":
            independent.update(range(position + 1, position + size, numbers["ring"]))
        position += size
    first_filler = position
    while position < records:                    # filler in small groups below the global spec
        size = min(pick.randint(5, 60), records - position)
        pairs.append((position, 0))
        for dependent, upstream in shape_edges(topology, size, numbers, pick):
            pairs.append((position + dependent, position + upstream))
        if topology == "cyclic":
            independent.update(range(position + 1, position + size, numbers["ring"]))
        position += size

    # --- Three links in a hundred also require a controlling document ---------------------------
    strict_authority = {place for place in range(len(pairs)) if pick.random() < 0.03}
    governed = sorted({pairs[place][1] for place in strict_authority} or {0})
    controlling = set(governed)

    # --- Events: records in random order, then links ---------------------------------------------
    events: list[dict] = []
    for index in pick.sample(range(records), records):
        name = names[index]
        source = name.split(":")[0]
        event = {"kind": "add_record", "record": name, "source": source, "type": TYPES[source]}
        if index in independent:
            event["independent_evidence"] = True
        if index in controlling:
            event["authority"] = "CONTROLLING"
        events.append(event)
        events.append({"kind": "add_revision", "record": name, "revision": "A",
                       "properties": {"size": 40, "finish": "plain", "note": "first"},
                       "state": "APPROVED"})
    link_ids: list[str] = []
    aliases: list[str] = []

    def add(dependent: int, target_ref: str, fields: list | None, strength: str,
            authority: bool = False) -> None:
        link_ids.append(f"L{len(link_ids):07d}")
        events.append({"kind": "add_link", "link": link_ids[-1], "dependent": names[dependent],
                       "target_ref": target_ref, "policy": "FOLLOW", "strength": strength,
                       "fields": fields, "basis_revision": "A",
                       **({"requires_authority": True} if authority else {})})

    for place, (dependent, upstream) in enumerate(pairs):
        ref = names[upstream]
        if pick.random() < 0.02:                 # two in a hundred cross by a mapped name
            ref = f"alias:{len(aliases):07d}"
            aliases.append(ref)
            events.append({"kind": "set_mapping", "ref": ref, "record": names[upstream],
                           "state": "CONFIRMED", "note": "synthetic"})
        fields = None if pick.random() < 0.02 else ["size"]
        add(dependent, ref, fields, "STRICT" if pick.random() < 0.9 else "REVIEW",
            place in strict_authority)
    # Loose links watch other fields inside the filler, so they add edges without adding reach.
    span = records - first_filler
    if span > 2:
        for _ in range(int(records * numbers["loose"])):
            low, high = sorted(pick.sample(range(first_filler, records), 2))
            add(high, names[low], ["finish"], "REVIEW")
    for number in range(records // 200):         # some evidence was never matched
        add(pick.randrange(first_filler, records) if span > 2 else records - 1,
            f"unmatched:{number:06d}", ["finish"], "REVIEW")
    return Graph([{"known": START, "events": events}], records, len(link_ids), roots,
                 names, link_ids, aliases, [names[index] for index in governed],
                 names[widest(pairs)])


def widest(pairs: list[tuple[int, int]]) -> int:
    """The record with the most dependents of dependents, for tests of the field filter."""
    after: dict[int, list[int]] = {}
    for dependent, upstream in pairs:
        after.setdefault(upstream, []).append(dependent)
    return max(after, key=lambda item: (sum(len(after.get(d, ())) for d in after[item]), -item))


# --- Workloads ---------------------------------------------------------------------------------
def fraction_edit(graph: Graph, fraction: float) -> dict:
    """Approve a new revision of one region root with another size."""
    return {"known": EDIT_DAY, "events": [
        {"kind": "add_revision", "record": graph.roots[fraction], "revision": "B",
         "properties": {"size": 45, "finish": "plain", "note": "first"}, "state": "APPROVED"}]}


def named_edit(graph: Graph, name: str, seed: int) -> dict:
    """Small edits for the ablations: a widely used record, or a random one anywhere."""
    kind, place = name.split("-")
    changes = {"finish": {"finish": "matte"}, "note": {"note": "second"}, "local": {"size": 41}}
    record = graph.popular if place == "popular" else random.Random(
        f"local|{graph.records}|{seed}|{place}").choice(graph.ordered)
    properties = {"size": 40, "finish": "plain", "note": "first", **changes[kind]}
    return {"known": EDIT_DAY, "events": [
        {"kind": "add_revision", "record": record, "revision": "B", "properties": properties,
         "state": "APPROVED"}]}


MIXED_KINDS = ("cosmetic", "finish", "retire", "remove_link", "add_link", "identity", "access",
               "backdated", "no_change", "authority", "size", "withdraw")


def mixed_edits(graph: Graph, count: int, seed: int) -> list[tuple[str, dict]]:
    """A realistic stream of different edits. Every edit is valid after the earlier ones."""
    pick = random.Random(f"mixed|{graph.records}|{graph.links}|{seed}")
    kinds = list(MIXED_KINDS)
    pick.shuffle(kinds)
    result, used = [], set()
    for number in range(count):
        kind = kinds[number % len(kinds)]
        day = f"2026-03-{number + 1:02d}"
        # An authority edit only means something where a link asks for authority.
        choices = graph.governed if kind == "authority" else graph.ordered
        record = pick.choice(choices)
        while record in used and len(choices) > len(used):
            record = pick.choice(choices)
        used.add(record)
        result.append((kind, {"known": day, "events": _mixed_events(kind, record, graph, pick,
                                                                    number)}))
    return result


def _mixed_events(kind: str, record: str, graph: Graph, pick: random.Random, number: int
                  ) -> list[dict]:
    def revise(state: str = "APPROVED", **changes) -> dict:
        return {"kind": "add_revision", "record": record, "revision": f"M{number}", "state": state,
                "properties": {"size": 40, "finish": "plain", "note": "first", **changes}}

    if kind == "cosmetic":
        return [revise(note="second")]
    if kind == "finish":
        return [revise(finish="matte")]
    if kind == "size":
        return [revise(size=41)]
    if kind == "retire":
        return [{"kind": "set_revision_state", "record": record, "revision": "A",
                 "state": "RETIRED"}]
    if kind == "withdraw":
        return [{"kind": "set_revision_state", "record": record, "revision": "A",
                 "state": "WITHDRAWN"}, revise(finish="matte")]
    if kind == "remove_link":
        return [{"kind": "set_link_state", "link": pick.choice(graph.link_ids), "active": False}]
    if kind == "add_link":                       # may close a cycle on purpose
        return [{"kind": "add_link", "link": f"X{number}", "dependent": record,
                 "target_ref": pick.choice(graph.ordered), "policy": "FOLLOW",
                 "strength": "STRICT", "fields": ["size"], "basis_revision": "A"}]
    if kind == "identity":
        ref = pick.choice(graph.aliases) if graph.aliases else "alias:none"
        return [{"kind": "set_mapping", "ref": ref, "record": None, "state": "CONFLICTING"}]
    if kind == "access":
        return [{"kind": "set_access", "record": record, "access": "restricted"}]
    if kind == "backdated":
        return [{**revise(size=39), "effective": "2025-12-01"}]
    if kind == "authority":
        return [{"kind": "set_authority", "record": record, "authority": "SUPERSEDED"}]
    return []
