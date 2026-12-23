"""Strategy D: explore a bounded queue prefix, then decide once.

The probe is real incremental work. Continuing reuses it. Choosing A throws it away, and
its time stays in the total.
"""

from time import perf_counter_ns

from ..optimizer.estimates import full_cost, remaining_records
from ..telemetry import Trace
from .common import (Context, Outcome, begin_incremental, drop_incremental, finish_full,
                     finish_incremental)

ID = "D"
NAME = "Bounded exploration"


def run(context: Context, reuse_probe: bool = True) -> Outcome:
    trace = Trace(ID, path=["probe"])
    policy, facts = context.policy, context.facts
    attempt = begin_incremental(context, trace)
    started = perf_counter_ns()
    entries = attempt.run_batch(policy.probe_budget)
    probe_ns = perf_counter_ns() - started

    # --- One decision from frontier growth and the measured price per record ----------
    started = perf_counter_ns()
    growth = (attempt.work.pushed - attempt.work.seeds) / max(1, entries)
    left = remaining_records(attempt.pending, attempt.work.nodes, growth,
                             len(facts.records), policy.patience)
    price = probe_ns / max(1, attempt.work.nodes)
    restart = full_cost(policy, len(facts.records), len(facts.links)) * (1 + policy.probe_margin)
    trace.choice = "A" if left * price > restart else "B"
    trace.reason = f"{left:.0f} records left predicted after {entries} probed entries"
    trace.predictions = {"remaining_records": left, "remaining_ns": left * price,
                         "restart_ns": restart, "growth": growth,
                         "duplicates": attempt.work.duplicates, "edges": attempt.work.edges}
    trace.planner_ns = perf_counter_ns() - started

    if trace.choice == "A":
        drop_incremental(attempt, trace)
        return finish_full(context, trace)
    if not reuse_probe:  # ablation: pay for the probe, then start again
        drop_incremental(attempt, trace)
        attempt = begin_incremental(context, trace)
    return finish_incremental(attempt, trace)
