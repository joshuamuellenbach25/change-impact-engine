"""The trace of what a strategy really did. Tests read it to tell strategies apart."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Trace:
    strategy: str
    path: list[str] = field(default_factory=list)      # algorithm steps, in order
    choice: str = ""                                   # planner decision, when there is one
    reason: str = ""
    planner_ns: int = 0                                # time spent on features and predictions
    nodes: int = 0                                     # records evaluated in every attempt
    edges: int = 0
    seeds: int = 0
    duplicates: int = 0
    changed: int = 0
    discarded_nodes: int = 0                           # work thrown away by a switch
    fallback: str = ""                                 # set only for a correctness fallback
    predictions: dict = field(default_factory=dict)
    batches: list[dict] = field(default_factory=list)  # strategy E, one row per batch

    def as_dict(self) -> dict:
        return asdict(self)
