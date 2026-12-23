"""Strategy F: predict the time of A and of B with trained regressors, then pick one."""

from time import perf_counter_ns

from ..optimizer.features import collect
from ..optimizer.model import predict_costs
from ..telemetry import Trace
from .common import Context, Outcome, begin_incremental, finish_full, finish_incremental

ID = "F"
NAME = "Learned cost prediction"


def run(context: Context) -> Outcome:
    started = perf_counter_ns()
    if context.policy.model is None:
        # Not a valid F result: verification rejects a benchmark trial with this fallback.
        trace = Trace(ID, choice="B", reason="no trained model", fallback="missing model")
        return finish_incremental(begin_incremental(context, trace), trace)
    trace = Trace(ID, path=["predict"])
    features = collect(context.facts, context.structure, context.decisions, context.seeds)
    cost_a, cost_b = predict_costs(context.policy.model, features)
    trace.choice = "A" if cost_a < cost_b else "B"
    trace.reason = f"predicted A {cost_a / 1e6:.3f} ms, B {cost_b / 1e6:.3f} ms"
    trace.predictions = {"A_ns": cost_a, "B_ns": cost_b, "features": list(features)}
    trace.planner_ns = perf_counter_ns() - started
    if trace.choice == "A":
        return finish_full(context, trace)
    return finish_incremental(begin_incremental(context, trace), trace)
