"""Manufacturing source: instructions, inspections and shop tooling, with local references."""

from __future__ import annotations

from .base import Adapter, SourceLink, SourceRecord, SourceRevision, newest_approved

STATES = {"draft": "DRAFT", "effective": "APPROVED", "withdrawn": "WITHDRAWN"}


class ManufacturingAdapter(Adapter):
    source = "manufacturing"
    capabilities = {"revision_history": True, "effective_dates": True, "link_fields": True,
                    "checked_revision": True, "authority": False, "permissions": False}

    def _reference(self, text: str) -> str:
        """Own documents keep this namespace. Anything else stays a foreign shop code.

        A foreign code is never guessed to be an engineering number. It needs a mapping.
        """
        own = {item["doc"] for item in self.data["documents"]}
        return self.canonical(text) if text in own else f"shop-code:{text}"

    def _read(self) -> None:
        for number, item in enumerate(self.data["documents"]):
            name = self.canonical(item["doc"])
            revisions = [SourceRevision(name, row["version"],
                                        self._known(row["state"], STATES, name), row["from"],
                                        row["settings"]) for row in item["versions"]]
            links = tuple(SourceLink(
                id=f"{self.source}:{item['doc']}-ref-{place}", dependent=name,
                target_ref=self._reference(row["code"]), link_type=row["why"],
                strength="REVIEW" if row.get("judgment") else "STRICT",
                fields=tuple(row["settings"]) if row.get("settings") else None,
                basis_revision=row.get("validated_with"))
                for place, row in enumerate(item["references"], 1))
            self._add(SourceRecord(name, item["doc"], self.source, item["kind"], item["title"],
                                   newest_approved(revisions),
                                   independent_evidence=item.get("measured_directly", False),
                                   links=links), revisions, f"documents[{number}]")
