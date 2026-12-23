"""Strategy B: always propagate from the change. It has no cost-driven switch."""

from ..telemetry import Trace
from .common import Context, Outcome, begin_incremental, finish_incremental

ID = "B"
NAME = "Always incremental"


def run(context: Context) -> Outcome:
    trace = Trace(ID)
    return finish_incremental(begin_incremental(context, trace), trace)
