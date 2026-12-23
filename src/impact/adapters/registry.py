"""Governance registry: a flat table of standards and approvals. It keeps no old versions."""

from __future__ import annotations

from .base import Adapter, SourceLink, SourceRecord, SourceRevision

STATES = {"ACTIVE": "APPROVED", "PROPOSED": "DRAFT", "CLOSED": "RETIRED"}


class RegistryAdapter(Adapter):
    source = "registry"
    capabilities = {"revision_history": False, "effective_dates": True, "link_fields": True,
                    "checked_revision": True, "authority": True, "permissions": True}

    def _links(self, row: dict) -> tuple[SourceLink, ...]:
        """RELIES_ON holds text such as "manufacturing:X @2 #size !authority; registry:Y"."""
        links = []
        parts = [part for part in row["RELIES_ON"].split(";") if part.strip()]
        for number, part in enumerate(parts, 1):
            target, *marks = part.split()
            fields = tuple(mark[1:] for mark in marks if mark.startswith("#"))
            basis = next((mark[1:] for mark in marks if mark.startswith("@")), None)
            links.append(SourceLink(
                id=f"{self.source}:{row['ID']}-relies-{number}",
                dependent=self.canonical(row["ID"]), target_ref=target, link_type="relies_on",
                fields=fields or None, basis_revision=basis,
                requires_authority="!authority" in marks))
        return tuple(links)

    def _read(self) -> None:
        for number, row in enumerate(self.data["rows"]):
            name = self.canonical(row["ID"])
            state = self._known(row["STATUS"], STATES, name)
            only = SourceRevision(name, row["VERSION"], state, row["SINCE"], row["VALUES"])
            self._add(SourceRecord(name, row["ID"], self.source, row["KIND"], row["TITLE"],
                                   row["VERSION"] if state == "APPROVED" else None,
                                   authority=row["AUTHORITY"] or None,
                                   access=row["ACCESS"], links=self._links(row)),
                      [only], f"rows[{number}]")
