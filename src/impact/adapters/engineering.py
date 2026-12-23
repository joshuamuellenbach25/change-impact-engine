"""Engineering source: parts, drawings and assemblies with a revision table and a parts list."""

from __future__ import annotations

from .base import Adapter, SourceLink, SourceRecord, SourceRevision, newest_approved

EXACT = {"exact": True, "latest": False}
STATES = {"in_work": "DRAFT", "released": "APPROVED", "obsolete": "RETIRED"}


class EngineeringAdapter(Adapter):
    source = "engineering"
    capabilities = {"revision_history": True, "effective_dates": True, "link_fields": True,
                    "checked_revision": True, "authority": False, "permissions": False}

    def _read(self) -> None:
        # The parts list names a parent and a child. The parent is the dependent record.
        uses: dict[str, list[SourceLink]] = {}
        numbers = {item["number"] for item in self.data["items"]}
        for number, row in enumerate(self.data["uses"], 1):
            if row["parent"] not in numbers:
                raise ValueError(f"{self.path.name}: use {number} has the unknown parent "
                                 f"{row['parent']}")
            exact = self._known(row["revision_rule"], EXACT, f"use {number}")
            uses.setdefault(row["parent"], []).append(SourceLink(
                id=f"{self.source}:use-{number}", dependent=self.canonical(row["parent"]),
                target_ref=self.canonical(row["child"]), link_type=row["relation"],
                policy="PINNED" if exact else "FOLLOW", strength=row.get("strength", "STRICT"),
                fields=tuple(row["characteristics"]) if row.get("characteristics") else None,
                basis_revision=row.get("checked_at"),
                pinned_revision=row["child_revision"] if exact else None))
        for number, item in enumerate(self.data["items"]):
            name = self.canonical(item["number"])
            revisions = [SourceRevision(name, row["rev"], self._known(row["status"], STATES, name),
                                        row["date"], row["characteristics"])
                         for row in item["revisions"]]
            self._add(SourceRecord(name, item["number"], self.source, item["category"],
                                   item["title"], newest_approved(revisions),
                                   links=tuple(uses.get(item["number"], ()))),
                      revisions, f"items[{number}]")
