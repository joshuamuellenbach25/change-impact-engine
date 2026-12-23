"""The common shape of a strategy run."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..facts import Facts
from ..models import Decision
from ..optimizer.policy import Policy
from ..structure import Structure
from ..telemetry import Trace
from .full import compute_all
from .incremental import IncrementalOptions, IncrementalRun


@dataclass
class Context:
    """Everything a strategy may read. The prior state is never changed in place."""

    facts: Facts
    decisions: dict[str, Decision]
    structure: Structure
    seeds: list[tuple]
    policy: Policy
    options: IncrementalOptions = field(default_factory=IncrementalOptions)
    open_run: IncrementalRun | None = None  # lets the engine clean up after an error


@dataclass
class Outcome:
    """A finished proposal. Nothing is committed yet."""

    delta: dict[str, Decision | None]
    trace: Trace
    rebuilt: tuple[dict[str, Decision], Structure] | None = None  # after a full run
    run: IncrementalRun | None = None                             # after an incremental run

    def cancel(self) -> None:
        if self.run is not None:
            self.run.abandon()


def finish_full(context: Context, trace: Trace) -> Outcome:
    """Run A from the clean facts, then find which rows differ from the prior state.

    The comparison happens after every decision exists. It only limits what is written,
    and every strategy must report the same exact delta.
    """
    trace.path.append("full")
    counts: dict[str, int] = {}
    new, structure = compute_all(context.facts, counts)
    old = context.decisions
    delta: dict[str, Decision | None] = {
        name: decision for name, decision in new.items() if old.get(name) != decision}
    if len(new) != len(old) or any(name not in old for name in delta):
        delta.update((name, None) for name in old if name not in new)
    trace.nodes += counts["nodes"]
    trace.edges += counts["edges"]
    trace.changed = len(delta)
    return Outcome(delta, trace, rebuilt=(new, structure))


def begin_incremental(context: Context, trace: Trace) -> IncrementalRun:
    trace.path.append("incremental")
    run = IncrementalRun(context.facts, context.decisions, context.structure, context.seeds,
                         context.options)
    context.open_run = run
    run.start()
    return run


def finish_incremental(run: IncrementalRun, trace: Trace) -> Outcome:
    run.run_batch(None)
    record_work(run, trace)
    trace.changed = len(run.overlay)
    return Outcome(run.overlay, trace, run=run)


def drop_incremental(run: IncrementalRun, trace: Trace) -> None:
    """Abandon provisional work but keep its cost in the trace."""
    record_work(run, trace)
    trace.discarded_nodes += run.work.nodes
    trace.path.append("switch")
    run.abandon()


def record_work(run: IncrementalRun, trace: Trace) -> None:
    trace.nodes += run.work.nodes
    trace.edges += run.work.edges
    trace.duplicates += run.work.duplicates
    trace.seeds = run.work.seeds
