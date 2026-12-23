"""Strategy A: always recompute everything."""

from ..telemetry import Trace
from .common import Context, Outcome, finish_full

ID = "A"
NAME = "Full recomputation"


def run(context: Context) -> Outcome:
    return finish_full(context, Trace(ID))
