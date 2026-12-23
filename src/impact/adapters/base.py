"""The common shape that every source is translated into. Adapters only ever read."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class NotSupported(RuntimeError):
    """The source cannot answer this question. Its capability flag is False."""


# --- Common shape --------------------------------------------------------------------------
@dataclass(frozen=True)
class SourceLink:
    id: str
    dependent: str
    target_ref: str
    link_type: str
    policy: str = "FOLLOW"
    strength: str = "STRICT"
    fields: tuple[str, ...] | None = None
    basis_revision: str | None = None
    pinned_revision: str | None = None
    requires_authority: bool = False


@dataclass(frozen=True)
class SourceRevision:
    record: str
    revision: str
    state: str
    effective: str
    properties: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SourceRecord:
    id: str             # canonical: source name, colon, native id
    native_id: str      # exactly as the source writes it
    source: str
    type: str
    title: str
    revision: str | None
    authority: str | None = None
    access: str = "public"
    independent_evidence: bool = False
    links: tuple[SourceLink, ...] = ()


@dataclass(frozen=True)
class Provenance:
    source: str
    file: str
    location: str       # where the entry sits inside the source file
    observed: str       # when this export was taken


# --- Shared behavior ---------------------------------------------------------------------------
class Adapter:
    source = ""
    capabilities = {"revision_history": False, "effective_dates": False, "link_fields": False,
                    "checked_revision": False, "authority": False, "permissions": False}

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data = json.loads(path.read_text(encoding="ascii"))
        self._records: dict[str, SourceRecord] = {}
        self._revisions: dict[str, list[SourceRevision]] = {}
        self._places: dict[str, str] = {}
        self._read()

    def _read(self) -> None:
        raise NotImplementedError

    def _add(self, record: SourceRecord, revisions: list[SourceRevision], place: str) -> None:
        if record.id in self._records:
            raise ValueError(f"{self.path.name}: {record.native_id} appears twice")
        self._records[record.id] = record
        self._revisions[record.id] = revisions
        self._places[record.id] = place

    def _known(self, word: str, words: dict, place: str):
        """Translate a word of the source. An unknown one is refused, never guessed."""
        if word not in words:
            raise ValueError(f"{self.path.name}: {place} has the unknown value {word!r}")
        return words[word]

    def canonical(self, native_id: str) -> str:
        return f"{self.source}:{native_id}"

    # --- Questions every adapter answers ------------------------------------------------------
    def list_records(self) -> list[SourceRecord]:
        return [self._records[name] for name in sorted(self._records)]

    def get_record(self, record_id: str) -> SourceRecord:
        return self._records[record_id]

    def get_links(self, record_id: str) -> tuple[SourceLink, ...]:
        return self._records[record_id].links

    def get_current_revision(self, record_id: str) -> str | None:
        return self._records[record_id].revision

    def get_revisions(self, record_id: str) -> list[SourceRevision]:
        """Every revision. Refused when the source only keeps the newest one."""
        if not self.capabilities["revision_history"]:
            raise NotSupported(f"{self.source} keeps no revision history")
        return list(self._revisions[record_id])

    def get_provenance(self, record_id: str) -> Provenance:
        return Provenance(self.source, self.path.name, self._places[record_id],
                          self.data["exported"])

    # --- Translation into engine events -----------------------------------------------------------
    def events(self) -> list[dict]:
        records, links = [], []
        for item in self.list_records():
            records.append({"kind": "add_record", "record": item.id, "source": self.source,
                            "type": item.type, "access": item.access, "authority": item.authority,
                            "independent_evidence": item.independent_evidence,
                            "effective": min((r.effective for r in self._revisions[item.id]),
                                             default=self.data["exported"])})
            for revision in self._revisions[item.id]:
                records.append({"kind": "add_revision", "record": item.id,
                                "revision": revision.revision, "state": revision.state,
                                "properties": revision.properties,
                                "effective": revision.effective})
            for link in item.links:
                links.append({"kind": "add_link", "link": link.id, "dependent": item.id,
                              "target_ref": link.target_ref, "policy": link.policy,
                              "strength": link.strength, "link_type": link.link_type,
                              "fields": None if link.fields is None else list(link.fields),
                              "basis_revision": link.basis_revision,
                              "pinned_revision": link.pinned_revision,
                              "requires_authority": link.requires_authority})
        return records + links


def newest_approved(revisions: list[SourceRevision]) -> str | None:
    approved = [item for item in revisions if item.state == "APPROVED"]
    return max(approved, key=lambda item: item.effective).revision if approved else None
