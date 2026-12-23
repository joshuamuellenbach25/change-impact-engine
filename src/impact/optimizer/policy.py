"""The frozen numbers used by the planners. Tuning writes this file, runs only read it."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("policy.json")


@dataclass(frozen=True)
class Policy:
    # Predicted full recomputation time: node and link prices in nanoseconds.
    full_ns_per_node: float = 6000.0
    full_ns_per_link: float = 3000.0
    # Starting guess for the incremental price per record, before anything is measured.
    incremental_ns_per_node: float = 15000.0
    abandon_ns_per_entry: float = 500.0
    # Strategy C
    threshold: float = 0.3
    # Strategy D
    probe_budget: int = 256
    probe_margin: float = 0.0
    # Strategy E
    batch_size: int = 128
    switch_margin: float = 0.1
    patience: float = 1.0
    # Strategy F: exported regressors, or None when no model was trained
    model: dict | None = None
    trained_on: str = "untrained defaults"

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=1, sort_keys=True) + "\n",
                        encoding="ascii", newline="\n")

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


def load_policy(path: Path | None = None) -> Policy:
    source = path or DEFAULT_PATH
    if not source.exists():
        if path is not None:
            raise FileNotFoundError(source)
        return Policy()
    return Policy(**json.loads(source.read_text(encoding="ascii")))
