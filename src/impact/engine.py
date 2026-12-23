"""The engine: apply a change, run one strategy, commit the result or leave no trace."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter_ns
from typing import Iterable

from . import RULES_VERSION
from .algorithms import STRATEGIES
from .algorithms.common import Context, Outcome
from .algorithms.full import compute_all
from .algorithms.incremental import IncrementalOptions
from .database import Store
from .facts import Facts, Journal, NoJournal, RuleSwitches
from .models import Decision
from .optimizer.policy import Policy, load_policy
from .structure import Structure
from .telemetry import Trace


class StaleState(RuntimeError):
    """The saved decisions do not belong to the current facts."""


@dataclass
class UpdateResult:
    """What changed, how it was computed and how long each part took."""

    before: dict[str, Decision | None]
    after: dict[str, Decision | None]
    trace: Trace
    total_ns: int = 0
    phases: dict[str, int] = field(default_factory=dict)
    undo_steps: list = field(default_factory=list, repr=False)


class ImpactEngine:
    def __init__(self, transactions: Iterable[dict] = (), viewer: Iterable[str] = ("public",),
                 path: Path | str = ":memory:", policy: Policy | None = None,
                 switches: RuleSwitches = RuleSwitches(), scratch: bool = False) -> None:
        self.policy = policy or load_policy()
        self.store = Store(path, scratch)
        self.facts = Facts(viewer, switches)
        self.decisions: dict[str, Decision] = {}
        self.structure = Structure()
        self.decided_seq = 0
        self.notes: list[str] = []
        self.setup_ns: dict[str, int] = {}
        self._load(list(transactions))

    # --- Opening: facts first, then a checked materialization ----------------------------
    def _load(self, new: list[dict]) -> None:
        started = perf_counter_ns()
        journal = NoJournal()
        for transaction in self.store.transactions():
            self.facts.apply(transaction, journal)
        numbered = []
        for transaction in new:
            numbered.append((transaction, self.facts.seq + 1))
            self.facts.apply(transaction, journal)
        loaded = perf_counter_ns()
        saved = self.store.decisions()
        self.decisions, self.structure = compute_all(self.facts)
        self.decided_seq = self.facts.seq
        computed = perf_counter_ns()
        label = f"{RULES_VERSION}|{','.join(sorted(self.facts.viewer))}"
        fresh = (self.store.get_meta("scope") == label
                 and self.store.get_meta("decided_seq") == str(self.facts.seq)
                 and saved == self.decisions)
        if saved and not fresh and not new:
            self.notes.append("Saved decisions were stale or for another viewer. Rebuilt in full.")
        if not fresh or numbered:
            delta: dict = {name: None for name in saved if name not in self.decisions}
            delta.update((name, item) for name, item in self.decisions.items()
                         if saved.get(name) != item)
            self.store.commit(numbered, delta, self.facts.seq)
            self.store.set_meta("scope", label)
        self.setup_ns = {"load_and_index": loaded - started, "materialize": computed - loaded,
                         "save": perf_counter_ns() - computed}

    # --- One update ---------------------------------------------------------------------------
    def update(self, transaction: dict, strategy: str = "E",
               options: IncrementalOptions = IncrementalOptions(), **extra) -> UpdateResult:
        """Apply a transaction atomically with the chosen strategy."""
        return self._run(transaction, strategy, options, True, extra)

    def preview(self, transaction: dict, strategy: str = "E") -> UpdateResult:
        """Answer "what if" and put everything back."""
        return self._run(transaction, strategy, IncrementalOptions(), False, {})

    def _run(self, transaction: dict, strategy: str, options: IncrementalOptions,
             keep: bool, extra: dict) -> UpdateResult:
        started = perf_counter_ns()
        fallback = ""
        if self.decided_seq != self.facts.seq:
            fallback, strategy = "stale prior state", "A"
        journal = Journal()
        old_seq = self.facts.seq
        seeds = self.facts.apply(transaction, journal)
        applied = perf_counter_ns()
        context = Context(self.facts, self.decisions, self.structure, seeds, self.policy, options)
        try:
            outcome = STRATEGIES[strategy].run(context, **extra)
            if fallback:
                outcome.trace.fallback = fallback
            decided = perf_counter_ns()
            before = {name: self.decisions.get(name) for name in outcome.delta}
            if keep:
                self.store.commit([(transaction, old_seq + 1)], outcome.delta, self.facts.seq)
        except BaseException:
            if context.open_run is not None:
                context.open_run.abandon()
            journal.undo()
            raise
        result = UpdateResult(before, dict(outcome.delta) if not keep else outcome.delta,
                              outcome.trace)
        if keep:
            self._adopt(outcome, result, journal, old_seq)
        else:
            outcome.cancel()
            journal.undo()
        finished = perf_counter_ns()
        result.total_ns = finished - started
        result.phases = {"apply_facts": applied - started, "decide": decided - applied,
                         "commit": finished - decided}
        return result

    def _adopt(self, outcome: Outcome, result: UpdateResult, journal: Journal,
               old_seq: int) -> None:
        """Make the committed proposal the new in-memory state."""
        result.undo_steps = [journal, outcome.run, self.decisions, self.structure, old_seq,
                             self.decided_seq]
        if outcome.rebuilt is not None:
            self.decisions, self.structure = outcome.rebuilt
        else:
            for name, decision in outcome.delta.items():
                if decision is None:
                    self.decisions.pop(name, None)
                else:
                    self.decisions[name] = decision
        self.decided_seq = self.facts.seq

    def rewind(self, result: UpdateResult) -> None:
        """Benchmark and test helper: return to the state before the newest update."""
        journal, run, decisions, structure, old_seq, decided_seq = result.undo_steps
        self.store.rewind(old_seq, result.before)
        if run is not None:
            for name, decision in result.before.items():
                if decision is None:
                    decisions.pop(name, None)
                else:
                    decisions[name] = decision
            run.journal.undo()
        self.decisions, self.structure, self.decided_seq = decisions, structure, decided_seq
        journal.undo()
