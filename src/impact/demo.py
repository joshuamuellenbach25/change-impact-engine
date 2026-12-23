"""The synthetic bracket story: load three sources, then apply three changes."""

from __future__ import annotations

import json
from pathlib import Path

from .adapters import ADAPTERS, Adapter

FOLDER = Path(__file__).with_name("examples")


def load_adapters(folder: Path = FOLDER) -> dict[str, Adapter]:
    return {name: kind(folder / f"{name}.json") for name, kind in ADAPTERS.items()}


def first_transaction(folder: Path = FOLDER) -> dict:
    """Everything known on the day the sources were exported, plus the identity table."""
    adapters = load_adapters(folder)
    identity = json.loads((folder / "identity.json").read_text(encoding="ascii"))["mappings"]
    events = [event for adapter in adapters.values() for event in adapter.events()]
    links = [event for event in events if event["kind"] == "add_link"]
    others = [event for event in events if event["kind"] != "add_link"]
    mappings = [{"kind": "set_mapping", **row} for row in identity]
    return {"known": max(adapter.data["exported"] for adapter in adapters.values()),
            "events": [*others, *mappings, *links]}


def titles(folder: Path = FOLDER) -> dict[str, str]:
    return {record.id: record.title for adapter in load_adapters(folder).values()
            for record in adapter.list_records()}


def changes(folder: Path = FOLDER) -> list[dict]:
    return json.loads((folder / "changes.json").read_text(encoding="ascii"))


def transaction_of(change: dict) -> dict:
    return {"known": change["known"], "events": change["events"]}
