"""Strategy C: compare direct fan-out with a frozen threshold, once, before starting."""

from time import perf_counter_ns

from ..optimizer.features import direct_fanout
from ..telemetry import Trace
from .common import Context, Outcome, begin_incremental, finish_full, finish_incremental

ID = "C"
NAME = "Fixed threshold"


def run(context: Context) -> Outcome:
    started = perf_counter_ns()
    trace = Trace(ID, path=["threshold"])
    relevant = direct_fanout(context.facts, context.seeds)[0]
    share = relevant / max(1, len(context.decisions))
    trace.choice = "A" if share > context.policy.threshold else "B"
    trace.reason = f"direct fan-out share {share:.6f} against {context.policy.threshold:.6f}"
    trace.predictions = {"share": share, "threshold": context.policy.threshold}
    trace.planner_ns = perf_counter_ns() - started
    if trace.choice == "A":
        return finish_full(context, trace)
    return finish_incremental(begin_incremental(context, trace), trace)
