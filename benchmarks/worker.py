"""Run one block in its own process: one graph, all its workloads, all its strategies.

The result file appears only when the block is complete, so an interrupted block leaves
nothing that looks finished.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import random
import sys
import tempfile
import time
import tracemalloc
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks.generator import build, fraction_edit, mixed_edits, named_edit  # noqa: E402
from benchmarks.machine import fingerprint  # noqa: E402
from benchmarks.plan import (ABLATION_EDITS, ABLATION_FRACTIONS, GRID_D, GRID_E,  # noqa: E402
                             KEEPS_ANSWERS, MEMORY_FRACTIONS, SPLIT_SEEDS, ablation_variants,
                             setting_name)
from impact.algorithms.full import compute_all  # noqa: E402
from impact.algorithms.incremental import IncrementalOptions  # noqa: E402
from impact.engine import ImpactEngine, UpdateResult  # noqa: E402
from impact.facts import Journal, RuleSwitches  # noqa: E402
from impact.optimizer.features import collect, direct_fanout  # noqa: E402
from impact.optimizer.policy import Policy, load_policy  # noqa: E402
from verification.oracle import solve  # noqa: E402

ORACLE_LIMIT = 10000       # larger graphs get the oracle on one rotating workload per block
ALL_FEATURES = IncrementalOptions()
TRACE_ROWS = 120           # saved batches of strategy E for the page


# --- Small measurements -------------------------------------------------------------------
def peak_memory_kb() -> int:
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except ImportError:    # not available on Windows, where only smoke tests run
        return 0


def load_average() -> float:
    return round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else -1.0


def delta_digest(delta: dict) -> str:
    """A stable fingerprint of the exact change in decisions and evidence."""
    text = "|".join(f"{name}={tuple(item) if item else None}"
                    for name, item in sorted(delta.items()))
    return hashlib.sha256(text.encode()).hexdigest()


def changes_from(base: dict, now: dict) -> dict:
    """Every record whose decision differs from the state before the block's trials."""
    found = {name: item for name, item in now.items()
             if base.get(name) is not item and base.get(name) != item}
    if len(now) != len(base) or found:
        found.update((name, None) for name in base if name not in now)
    return found


class Block:
    def __init__(self, block: dict, policy: Policy, folder: Path) -> None:
        self.block, self.policy = block, policy
        self.rows: list[dict] = []
        self.random = random.Random("order|" + block["id"])
        started = time.perf_counter_ns()
        self.graph = build(block["size"], block["topology"], block["template"], block["seed"])
        generated = time.perf_counter_ns()
        self.engine = ImpactEngine(self.graph.transactions, path=folder / "bench.db",
                                   policy=policy, scratch=True)
        self.setup = {"generate": generated - started,
                      "open": time.perf_counter_ns() - generated, **self.engine.setup_ns}
        self.base = dict(self.engine.decisions)

    # --- One timed trial -----------------------------------------------------------------------
    def trial(self, workload: str, change: dict, strategy: str, expected: dict, order: int,
              label: str = "", options: IncrementalOptions = ALL_FEATURES,
              strict: bool = True, repeat: int = 0, **extra) -> UpdateResult:
        self.engine.store.settle()
        gc.collect()
        began, load = time.time(), load_average()
        result = self.engine.update(change, strategy, options, **extra)
        trace = result.trace
        correct = changes_from(self.base, self.engine.decisions) == expected
        if strict and not correct:
            print(f"MISMATCH {self.block['id']} {workload} {strategy}", file=sys.stderr)
        self.rows.append({
            "block": self.block["id"], "phase": self.block["phase"], "size": self.block["size"],
            "topology": self.block["topology"], "template": self.block["template"],
            "seed": self.block["seed"], "workload": workload, "strategy": strategy,
            "variant": label, "repeat": repeat, "order": order, "utc": round(began, 3), "load1": load,
            "total_ns": result.total_ns, **{f"{k}_ns": v for k, v in result.phases.items()},
            "planner_ns": trace.planner_ns, "nodes": trace.nodes, "edges": trace.edges,
            "seeds": trace.seeds, "links": len(self.engine.facts.links), "duplicates": trace.duplicates, "changed": trace.changed,
            "discarded": trace.discarded_nodes, "choice": trace.choice, "path": trace.path,
            "fallback": trace.fallback, "reason": trace.reason,
            "predictions": trace.predictions, "batches": len(trace.batches),
            "records": len(self.base), "realized": trace.changed / len(self.base),
            "correct": correct, "delta": delta_digest(result.after)})
        if strategy == "E" and self.block["phase"] == "final" and (
                "switch" in trace.path or self.block["seed"] == SPLIT_SEEDS["test"]):
            step = max(1, len(trace.batches) // TRACE_ROWS)
            self.rows[-1]["trace_batches"] = [row for place, row in enumerate(trace.batches)
                                              if place % step == 0
                                              or row is trace.batches[-1]]
        return result

    # --- Checks outside the timer ------------------------------------------------------------------
    def check_base(self) -> None:
        if self.engine.decisions != self.base:
            raise RuntimeError("the state before the trial was not restored")

    def expected_for(self, change: dict) -> dict:
        """The reference answer from a fresh full evaluation."""
        journal = Journal()
        self.engine.facts.apply(change, journal)
        expected = changes_from(self.base, compute_all(self.engine.facts)[0])
        journal.undo()
        return expected

    def check_oracle(self, changes: list[dict], expected: dict) -> None:
        """The independently written solver must agree with the reference."""
        found = solve([*self.graph.transactions, *changes], {"public"})
        merged = {name: item for name, item in {**self.base, **expected}.items()
                  if item is not None}
        if found.keys() != merged.keys():
            raise RuntimeError("oracle and reference list different records")
        for name, item in merged.items():
            other = found[name]
            same = (item.status == other["status"] and item.revision == other["revision"]
                    and dict(item.affected) == other["affected"]
                    and {tuple(reason) for reason in item.reasons} == other["reasons"])
            if not same:
                raise RuntimeError(f"oracle disagrees about {name}")

    def signals(self, change: dict) -> dict:
        """What strategies C and F can see before a run, saved for training."""
        journal, engine = Journal(), self.engine
        seeds = engine.facts.apply(change, journal)
        found = {"features": collect(engine.facts, engine.structure, engine.decisions, seeds),
                 "share": direct_fanout(engine.facts, seeds)[0] / max(1, len(engine.decisions))}
        journal.undo()
        return found

    # --- Phases -----------------------------------------------------------------------------------
    def warm_up(self) -> None:
        change = fraction_edit(self.graph, self.block["fractions"][-1])
        for strategy in self.block["strategies"] or ["A", "B"]:
            self.engine.rewind(self.engine.update(change, strategy))

    def fractions(self) -> int:
        checks = 0
        fractions = list(self.block["fractions"])
        chosen = fractions[self.block["seed"] % len(fractions)]
        self.random.shuffle(fractions)
        for fraction in fractions:
            change = fraction_edit(self.graph, fraction)
            expected = self.expected_for(change)
            if self.block["size"] <= ORACLE_LIMIT or fraction == chosen:
                self.check_oracle([change], expected)
                checks += 1
            signals = self.signals(change)
            name = f"fraction-{fraction}"
            strategies = list(self.block["strategies"])
            for repeat in range(self.block["repeats"]):
                self.random.shuffle(strategies)
                for order, strategy in enumerate(strategies):
                    self.engine.rewind(self.trial(name, change, strategy, expected, order,
                                                  repeat=repeat))
                    self.rows[-1].update(signals, target=fraction)
                    self.check_base()
            if self.block["phase"] == "validation":
                self.tuning(name, change, expected, fraction)
        return checks

    def tuning(self, name: str, change: dict, expected: dict, fraction: float) -> None:
        """Validation only: time every allowed setting of D and E."""
        trials = [("D", item) for item in GRID_D] + [("E", item) for item in GRID_E]
        for repeat in range(self.block["repeats"]):
            self.random.shuffle(trials)
            for order, (strategy, setting) in enumerate(trials):
                self.engine.policy = replace(self.policy, **setting)
                self.engine.rewind(self.trial(name, change, strategy, expected, order,
                                              setting_name(setting), repeat=repeat))
                self.rows[-1]["target"] = fraction
        self.engine.policy = self.policy

    def stream(self) -> int:
        """The same series of edits for each strategy, keeping state between edits."""
        edits = mixed_edits(self.graph, self.block["stream"], self.block["seed"])
        expected, signals, results = [], [], []
        for _, change in edits:
            signals.append(self.signals(change))
            results.append(self.engine.update(change, "B"))
            expected.append(changes_from(self.base, compute_all(self.engine.facts)[0]))
        self._unwind(results)
        checked = self.block["size"] <= ORACLE_LIMIT
        if checked:
            self.check_oracle([change for _, change in edits], expected[-1])
        strategies = list(self.block["strategies"])
        for repeat in range(self.block["repeats"]):
            self.random.shuffle(strategies)
            for order, strategy in enumerate(strategies):
                results = []
                for number, (kind, change) in enumerate(edits):
                    results.append(self.trial(f"stream-{number:02d}", change, strategy,
                                              expected[number], order, repeat=repeat))
                    self.rows[-1].update(signals[number], kind=kind)
                self._unwind(results)
        return int(checked)

    def _unwind(self, results: list[UpdateResult]) -> None:
        for result in reversed(results):
            self.engine.rewind(result)
        self.check_base()

    def ablations(self) -> None:
        """Paired runs with exactly one feature removed. All of these must stay correct."""
        workloads = [(f"fraction-{f}", f, fraction_edit(self.graph, f))
                     for f in self.block["fractions"] if f in ABLATION_FRACTIONS]
        workloads += [(name, None, named_edit(self.graph, name, self.block["seed"]))
                      for name in ABLATION_EDITS]
        for workload, fraction, change in workloads:
            expected = self.expected_for(change)
            names = ablation_variants(workload)
            for repeat in range(self.block["repeats"]):
                self.random.shuffle(names)
                for order, name in enumerate(names):
                    strategy, options, extra, frozen = KEEPS_ANSWERS[name]
                    if frozen:                   # the collector then skips the loaded graph
                        gc.collect()
                        gc.freeze()
                    result = self.trial(workload, change, strategy, expected, order, name,
                                        IncrementalOptions(**options), repeat=repeat, **extra)
                    gc.unfreeze()
                    self.engine.rewind(result)
                    self.rows[-1]["target"] = fraction
        self.weakened()

    def weakened(self) -> None:
        """Variants that lose meaning on purpose. Wrong answers are counted, not hidden."""
        edits = mixed_edits(self.graph, 12, self.block["seed"])
        expected, results = [], []
        for _, change in edits:
            results.append(self.engine.update(change, "B"))
            expected.append(changes_from(self.base, compute_all(self.engine.facts)[0]))
        self._unwind(results)
        variants = {"B correct rules": (RuleSwitches(), {}),
                    "B no revision awareness": (RuleSwitches(revision_aware=False), {}),
                    "B no mapping resolution": (RuleSwitches(mapping_aware=False), {}),
                    "B no authority checks": (RuleSwitches(authority_checks=False), {}),
                    "B no old edges": (RuleSwitches(), {"old_edges": False})}
        original, names = self.engine, list(variants)
        self.random.shuffle(names)
        for order, name in enumerate(names):
            switches, options = variants[name]
            self.engine = ImpactEngine(self.graph.transactions, policy=self.policy,
                                       switches=switches, scratch=True)
            for number, (kind, change) in enumerate(edits):
                self.trial(f"stream-{number:02d}", change, "B", expected[number], order, name,
                           IncrementalOptions(**options), strict=False)
                found, truth = changes_from(self.base, self.engine.decisions), expected[number]
                wrong = sum(found.get(k, self.base.get(k)) != truth.get(k, self.base.get(k))
                            for k in found.keys() | truth.keys())
                self.rows[-1].update(kind=kind, wrong_records=wrong)
            self.engine.store.close()
        self.engine = original

    def memory(self) -> None:
        """Untimed: extra memory at its highest point, per strategy."""
        for fraction in MEMORY_FRACTIONS:
            change = fraction_edit(self.graph, fraction)
            for strategy in self.block["strategies"]:
                gc.collect()
                tracemalloc.start()
                result = self.engine.update(change, strategy)
                peak = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                self.engine.rewind(result)
                self.rows.append({"block": self.block["id"], "phase": "memory",
                                  "size": self.block["size"], "topology": self.block["topology"],
                                  "template": self.block["template"], "seed": self.block["seed"],
                                  "workload": f"fraction-{fraction}", "variant": "", "repeat": 0,
                                  "strategy": strategy, "target": fraction, "peak_bytes": peak})

    def export_time(self) -> int:
        started = time.perf_counter_ns()
        json.dumps(self.engine.decisions)
        return time.perf_counter_ns() - started


# --- Entry point ---------------------------------------------------------------------------------
def run_block(block: dict, policy: Policy, output: Path) -> dict:
    began, machine = time.time(), fingerprint()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="work-") as folder:
        job = Block(block, policy, Path(folder))
        job.warm_up()
        oracle_checks = 0
        if block["phase"] == "ablation":
            job.ablations()
        elif block["phase"] == "memory":
            job.memory()
        else:
            oracle_checks = job.fractions()
            if block["stream"]:
                oracle_checks += job.stream()
        summary = {"block": block, "began": began, "setup_ns": job.setup,
                   "links": job.graph.links, "export_ns": job.export_time(),
                   "database_bytes": (Path(folder) / "bench.db").stat().st_size,
                   "peak_memory_kb": peak_memory_kb(), "oracle_checks": oracle_checks,
                   "policy": policy.digest(), "machine": machine, "rows": job.rows, "ended": time.time()}
        job.engine.store.close()
    temporary = output.with_suffix(".partial")
    temporary.write_text(json.dumps(summary), encoding="ascii")
    os.replace(temporary, output)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--block", required=True)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    plan = json.loads(options.plan.read_text())
    block = next(item for item in plan["blocks"] if item["id"] == options.block)
    run_block(block, load_policy(options.policy) if options.policy else Policy(), options.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
