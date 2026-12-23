"""Plain data shapes shared by every part of the engine."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, NamedTuple

# --- Decision statuses -------------------------------------------------------
STILL_VALID, NEEDS_REVIEW, OUTDATED = 0, 1, 2
STATUS_NAMES = {0: "STILL VALID", 1: "NEEDS REVIEW", 2: "OUTDATED"}

# --- Allowed words in events --------------------------------------------------
REVISION_STATES = {"DRAFT", "APPROVED", "RETIRED", "WITHDRAWN"}
MAPPING_STATES = {"CONFIRMED", "CANDIDATE", "REJECTED", "CONFLICTING", "UNRESOLVED"}
AUTHORITIES = {"CONTROLLING", "SUPERSEDED", "UNVERIFIED", None}
POLICIES = {"FOLLOW", "PINNED"}
STRENGTHS = {"STRICT", "REVIEW", "INFO"}

NO_KEY = ("", -1)  # older than every real (effective date, sequence) pair


class Reason(NamedTuple):
    """One explained cause behind a decision."""

    rule: str
    severity: int
    link: str
    upstream: str
    upstream_revision: str
    field: str
    before: str
    after: str


class Decision(NamedTuple):
    """The answer for one record. `affected` holds sorted (field, severity) pairs."""

    status: int
    revision: str | None
    affected: tuple[tuple[str, int], ...]
    reasons: tuple[Reason, ...]


# --- Facts, built from events -------------------------------------------------
@dataclass(slots=True)
class Revision:
    name: str
    properties: dict[str, Any]
    visible: bool = False
    state: str = "DRAFT"
    state_key: tuple = NO_KEY


@dataclass(slots=True)
class Record:
    id: str
    source: str
    type: str
    visible: bool = False
    access: str = "public"
    access_key: tuple = NO_KEY
    authority: str | None = None
    authority_key: tuple = NO_KEY
    independent: bool = False
    independent_key: tuple = NO_KEY
    current: str | None = None
    revisions: dict[str, Revision] = field(default_factory=dict)


@dataclass(slots=True)
class Link:
    id: str
    dependent: str
    target_ref: str
    policy: str
    strength: str
    fields: tuple[str, ...] | None
    dependent_revision: str | None
    basis_revision: str | None
    pinned_revision: str | None
    requires_authority: bool
    link_type: str
    visible: bool = False
    active: bool = True
    active_key: tuple = NO_KEY


@dataclass(slots=True)
class Mapping:
    record: str | None
    state: str
    note: str
    key: tuple


def show(value: Any) -> str:
    """Turn a property value into stable text."""
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
