"""Compare strategy G with B, and with A on a sample, on real commits. Saves counts and times only.

G was developed on the newest commits. The evaluation window lies before them (--skip) and was
fixed before it was timed: every commit in it counts, B, G and N run three times each in changing
order, the middle time counts, A runs on every 25th commit. G has no settings to tune. All answers
to one commit must be equal. N is B with only G's cheaper order repair.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import random
import statistics
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks.machine import code_sha as frozen_sha  # noqa: E402
from impact.engine import ImpactEngine  # noqa: E402
from impact.extension import register  # noqa: E402
from studies.git_history import History, Repo, SwiftHistory  # noqa: E402

REPEATS, FULL_EVERY = 3, 25


def code_sha() -> str:
    """Fingerprint of the frozen study code plus the code added for this comparison."""
    total = hashlib.sha256(frozen_sha().encode())
    for path in sorted([*ROOT.glob("src/impact/extension/*.py"), *ROOT.glob("studies/*.py")]):
        total.update(path.read_bytes().replace(bytes([13, 10]), bytes([10])))
    return total.hexdigest()


# --- Numbers ---------------------------------------------------------------------------------
def interval(logs: list[float], seed: int = 1, block: int = 10) -> list[float]:
    """Geometric mean with a 95 percent interval over blocks of neighboring commits."""
    blocks = [logs[i:i + block] for i in range(0, len(logs), block)]
    pick, means = random.Random(seed), []
    for _ in range(2000):
        rows = [x for part in pick.choices(blocks, k=len(blocks)) for x in part]
        means.append(sum(rows) / len(rows))
    means.sort()
    return [round(math.exp(x), 3) for x in (sum(logs) / len(logs), means[49], means[1949])]


def compare(rows: list[dict], one: str, two: str, key: str) -> dict:
    pairs = [(r[one][key], r[two][key]) for r in rows if one in r and two in r]
    return {"commits": len(pairs), "ratio": interval([math.log(a / b) for a, b in pairs]),
            "ratio_of_sums": round(sum(a for a, _ in pairs) / sum(b for _, b in pairs), 3)}


# --- One commit: every strategy from the same state ------------------------------------------------
def measure(engine: ImpactEngine, change: dict, strategies: list[str]) -> tuple[dict, int]:
    row = {s: {"total": [], "decide": []} for s in strategies}
    answers: dict = {}
    wrong = 0
    for repeat in range(REPEATS):
        for strategy in strategies if repeat % 2 == 0 else strategies[::-1]:
            engine.store.settle()
            gc.collect()
            gc.disable()
            result = engine.update(change, strategy)
            gc.enable()
            item = row[strategy]
            item["total"].append(result.total_ns)
            item["decide"].append(result.phases["decide"])
            item.update(nodes=result.trace.nodes, edges=result.trace.edges,
                        patched=result.trace.predictions.get("patched", 0))
            first = next(iter(answers.values()), result.after)
            wrong += result.after != first
            answers.setdefault(strategy, result.after)
            engine.rewind(result)
    for item in row.values():
        item["total"] = statistics.median(item["total"])
        item["decide"] = statistics.median(item["decide"])
    row["changed"] = len(answers["B"])
    return row, wrong


def summarize(rows: list[dict]) -> dict:
    def middle(strategy: str, key: str) -> float:
        return round(statistics.median(r[strategy][key] for r in rows if strategy in r) / 1e6, 4)

    keys = ("total", "decide")
    return {"changed_decisions": {"median": statistics.median(r["changed"] for r in rows),
                                  "largest": max(r["changed"] for r in rows)},
            "records_judged": sum(r["G"]["nodes"] for r in rows),
            "records_patched_by_G": sum(r["G"]["patched"] for r in rows),
            "median_ms": {s: {k: middle(s, k) for k in keys} for s in "ABNG"},
            **{f"{a}_against_{b}": {k: compare(rows, a, b, k) for k in keys}
               for a, b in ("GB", "NB", "GN", "AB", "AG")}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--commits", type=int, default=600)
    parser.add_argument("--swift", action="store_true")
    parser.add_argument("--private", action="store_true",
                        help="leave commit names out of the saved file")
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    register(ablation=True)
    repo = Repo(options.repo)
    history = (SwiftHistory if options.swift else History)(repo, options.commits, options.skip)
    rows, wrong = [], 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        engine = ImpactEngine([history.first()], path=Path(folder) / "state.db", scratch=True)
        size = {"files": len(history.alive), "links": history.links,
                "files_in_circles": len(engine.structure.group_of),
                "largest_circle": max(map(len, engine.structure.members.values()), default=0)}
        print(size, dict(history.skipped), flush=True)
        for number, commit in enumerate(history.commits):
            change = history.step(commit)
            strategies = list(("BGN", "GNB", "NBG")[number % 3]) + ["A"] * (number % FULL_EVERY == 0)
            row, bad = measure(engine, change, strategies)
            wrong += bad
            rows.append(row)
            engine.update(change, "B")
            if number % 50 == 0:
                print(number, "wrong", wrong, flush=True)
        engine.store.close()
    repo.close()
    summary = {"code_sha256": code_sha(), "start": history.start, "end": history.commits[-1], "commits": len(rows),
               "size_at_start": size, "imports_left_out": dict(history.skipped),
               "wrong_answers": wrong, **summarize(rows)}
    if options.private:
        del summary["start"], summary["end"]
    options.output.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary, indent=1))
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
