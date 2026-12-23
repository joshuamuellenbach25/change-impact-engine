"""Strategy G against B on the synthetic graphs of the main study, 10,000 records. Local timing."""

from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks.generator import TOPOLOGIES, build, fraction_edit, mixed_edits  # noqa: E402
from impact.engine import ImpactEngine  # noqa: E402
from impact.extension import register  # noqa: E402
from studies.ledger_study import code_sha, compare, measure  # noqa: E402

RECORDS, TEMPLATES, SEEDS = 10000, ("t4", "t5"), (3000, 3001)


def main() -> int:
    register(ablation=True)
    rows, wrong = {"planned shares": [], "mixed edits": []}, 0
    for topology in TOPOLOGIES:
        for template, seed in zip(TEMPLATES, SEEDS):
            graph = build(RECORDS, topology, template, seed)
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                engine = ImpactEngine(graph.transactions, path=Path(folder) / "s.db", scratch=True)
                for number, share in enumerate(sorted(graph.roots)):
                    order = list(("BGN", "GNB", "NBG")[number % 3])
                    row, bad = measure(engine, fraction_edit(graph, share), order)
                    rows["planned shares"].append(row)
                    wrong += bad
                for number, (_, change) in enumerate(mixed_edits(graph, 12, seed)):
                    row, bad = measure(engine, change, list(("BGN", "GNB", "NBG")[number % 3]))
                    rows["mixed edits"].append(row)
                    wrong += bad
                    engine.update(change, "B")
                engine.store.close()
            print(topology, template, "wrong", wrong, flush=True)
    summary = {"code_sha256": code_sha(), "wrong_answers": wrong, **{
        name: {f"{a}_against_{b}": compare(found, a, b, "total")
               for a, b in ("GB", "NB", "GN")} for name, found in rows.items()}}
    text = json.dumps(summary, indent=1)
    (ROOT / "runs" / "synthetic-ledger.json").write_text(text)
    print(text)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
