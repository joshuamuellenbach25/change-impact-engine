"""Strategy E: start incremental, look after every batch, switch to A at most once.

The switch rule compares two futures only: finish the queue, or drop it and rebuild. Time
already spent is gone in both, so it is left out of the comparison and kept in the total.
"""

from time import perf_counter_ns

from ..optimizer.estimates import full_cost, remaining_records
from ..telemetry import Trace
from .common import (Context, Outcome, begin_incremental, drop_incremental, finish_full,
                     finish_incremental)

ID = "E"
NAME = "Adaptive switching"
PRIOR_RECORDS = 64  # how many records of evidence the starting price counts for
MAX_LOGGED = 400    # long runs keep every decision but log a bounded number of rows


def run(context: Context, may_switch: bool = True) -> Outcome:
    trace = Trace(ID, path=["adaptive"], choice="B", reason="queue finished before a switch paid")
    policy, facts = context.policy, context.facts
    attempt = begin_incremental(context, trace)
    total = len(facts.records)
    restart = full_cost(policy, total, len(facts.links)) * (1 + policy.switch_margin)
    spent_ns, growth, before, batch = 0, 0.0, attempt.work.pushed, 0

    while attempt.pending:
        # --- Predict both futures from what has been seen so far ----------------------
        started = perf_counter_ns()
        done = attempt.work.nodes
        price = (spent_ns + PRIOR_RECORDS * policy.incremental_ns_per_node) / (done + PRIOR_RECORDS)
        left = remaining_records(attempt.pending, done, growth, total, policy.patience)
        leave = restart + policy.abandon_ns_per_entry * len(attempt.overlay)
        switch = may_switch and left * price > leave
        if len(trace.batches) < MAX_LOGGED or switch:
            trace.batches.append({
                "batch": batch, "done": done, "frontier": attempt.pending,
                "growth": round(growth, 4), "remaining_records": round(left, 1),
                "remaining_ns": round(left * price), "restart_ns": round(leave),
                "spent_ns": spent_ns, "decision": "switch" if switch else "continue"})
        now = perf_counter_ns()
        trace.planner_ns += now - started
        if switch:
            trace.choice = "A"
            trace.reason = f"batch {batch}: finishing looked dearer than rebuilding"
            drop_incremental(attempt, trace)
            return finish_full(context, trace)

        # --- Do the next batch and update the running averages --------------------------
        entries = attempt.run_batch(policy.batch_size)
        spent_ns += perf_counter_ns() - now
        fresh = (attempt.work.pushed - before) / max(1, entries)
        growth = fresh if batch == 0 else 0.5 * growth + 0.5 * fresh
        before = attempt.work.pushed
        batch += 1
    trace.predictions = {"batches": batch, "restart_ns": restart, "spent_ns": spent_ns}
    return finish_incremental(attempt, trace)
