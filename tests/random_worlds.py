"""Random small graphs and random edits, used to attack every strategy."""

from __future__ import annotations

import random

FIELDS = ["hole_spacing", "material", "finish"]
STATES = ["APPROVED", "APPROVED", "APPROVED", "DRAFT", "RETIRED", "WITHDRAWN"]
SOURCES = ["engineering", "manufacturing", "registry"]


class World:
    """Creates valid transactions and remembers which names exist."""

    def __init__(self, seed: int, size: int = 12) -> None:
        self.random = random.Random(seed)
        self.day = 100
        self.records: list[str] = []
        self.revisions: dict[str, list[str]] = {}
        self.links: list[str] = []
        self.refs = [f"alias:{number}" for number in range(3)]
        self.size = size
        self.cyclic = self.random.random() < 0.6

    def date(self, day: int) -> str:
        return f"{2000 + day // 336:04d}-{day // 28 % 12 + 1:02d}-{day % 28 + 1:02d}"

    def start(self) -> list[dict]:
        events: list[dict] = []
        for _ in range(self.size):
            events += self.new_record()
        for _ in range(int(self.size * 1.6)):
            events.append(self.new_link())
        return [{"known": self.date(self.day), "events": events}]

    def new_record(self) -> list[dict]:
        pick = self.random
        name = f"{pick.choice(SOURCES)}:R{len(self.records):03d}"
        self.records.append(name)
        self.revisions[name] = ["A"]
        return [{"kind": "add_record", "record": name, "source": name.split(":")[0],
                 "type": "part", "access": pick.choice(["public"] * 7 + ["secret"]),
                 "authority": pick.choice([None, "CONTROLLING", "SUPERSEDED", "UNVERIFIED"]),
                 "independent_evidence": pick.random() < 0.2},
                {"kind": "add_revision", "record": name, "revision": "A",
                 "properties": self.properties(),
                 "state": pick.choice(["APPROVED"] * 8 + ["DRAFT"])}]

    def properties(self) -> dict:
        return {name: self.random.randint(1, 3) for name in FIELDS if self.random.random() < 0.93}

    def new_link(self) -> dict:
        pick = self.random
        first, second = pick.sample(range(len(self.records)), 2)
        if not self.cyclic and first < second:
            first, second = second, first
        if self.cyclic and pick.random() < 0.03:
            second = first
        target = self.records[second]
        dependent = self.records[first]
        ref = target if pick.random() < 0.88 else pick.choice(self.refs + ["nobody:0"])
        name = f"L{len(self.links):03d}"
        self.links.append(name)
        known = self.revisions[target]
        return {"kind": "add_link", "link": name, "dependent": dependent, "target_ref": ref,
                "policy": "PINNED" if pick.random() < 0.25 else "FOLLOW",
                "strength": pick.choice(["STRICT"] * 5 + ["REVIEW"] * 2 + ["INFO"]),
                "fields": None if pick.random() < 0.15 else pick.sample(FIELDS, pick.randint(0, 2)),
                "dependent_revision": pick.choice(self.revisions[dependent])
                if pick.random() < 0.15 else None,
                "basis_revision": pick.choice(known + ["Z", None]) if pick.random() < 0.3
                else known[-1],
                "pinned_revision": pick.choice(known),
                "requires_authority": pick.random() < 0.1}

    def edit(self) -> dict:
        """One transaction with zero to three edits, sometimes backdated or in the future."""
        pick = self.random
        self.day += pick.randint(0, 5)
        events: list[dict] = []
        for _ in range(pick.choice([0, 1, 1, 1, 1, 2, 3])):
            batch = self.one_edit()
            if pick.random() < 0.2:
                when = self.date(max(1, self.day + pick.randint(-30, 12)))
                for event in batch:
                    event["effective"] = when
            events += batch
        return {"known": self.date(self.day), "events": events}

    def one_edit(self) -> list[dict]:
        pick = self.random
        record = pick.choice(self.records)
        kind = pick.randint(0, 11)
        if kind <= 3:
            name = f"V{len(self.revisions[record])}"
            self.revisions[record].append(name)
            return [{"kind": "add_revision", "record": record, "revision": name,
                     "properties": self.properties(), "state": pick.choice(STATES)}]
        if kind == 4:
            return [{"kind": "set_revision_state", "record": record,
                     "revision": pick.choice(self.revisions[record]),
                     "state": pick.choice(STATES)}]
        if kind == 5:
            return [self.new_link()]
        if kind == 6:
            return [{"kind": "set_link_state", "link": pick.choice(self.links),
                     "active": pick.random() < 0.3}]
        if kind == 7:
            return [{"kind": "set_access", "record": record,
                     "access": pick.choice(["public", "public", "secret"])}]
        if kind == 8:
            return [{"kind": "set_mapping", "ref": pick.choice(self.refs + [record]),
                     "record": pick.choice(self.records + ["ghost:1", None]),
                     "state": pick.choice(["CONFIRMED"] * 4 + ["CANDIDATE", "REJECTED",
                                                              "CONFLICTING", "UNRESOLVED"])}]
        if kind == 9:
            return [{"kind": "set_authority", "record": record, "authority":
                     pick.choice(["CONTROLLING", "SUPERSEDED", "UNVERIFIED"])}]
        if kind == 10:
            return [{"kind": "set_independent_evidence", "record": record,
                     "value": pick.random() < 0.5}]
        return self.new_record() + [self.new_link()]
