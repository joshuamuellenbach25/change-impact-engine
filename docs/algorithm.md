# Algorithms

N is the number of records, L the number of links. For one change, n is the number of records that
B evaluates and l the number of links it looks at.

## What every strategy must produce

A decision is a status, a set of affected fields and a set of reasons. It follows from the facts and
from the affected fields of upstream records. `docs/rules.md` defines it, and the definition does
not mention any strategy.

## Circles

Records in a circle support each other. The answer is the least fixed point: start with no affected
fields, evaluate the members again and again, and stop when nothing changes. A circle without a
member that has independent evidence also gets `CYCLE_UNSUPPORTED`.

This stops. The fields that can appear come from a finite set: the watched fields, the changed
fields and `*`. A field's severity only goes up, from 0 to 1 to 2. Each round raises at least one
value or is the last one. After a removed link the group starts again from empty, so an old
conclusion cannot keep itself alive.

## A: full recomputation

1. Order the records so that causes come first (Kahn's method).
2. Whatever cannot be ordered contains circles. Tarjan's method finds them.
3. Evaluate every eligible record once, and every circle until it settles.

Cost: O(N + L) evaluations plus extra rounds inside circles. It never reads an old decision.
Then it compares old and new, so it writes only real differences. That favors A in the comparison,
because a plain rebuild would write everything.

## B: always incremental

1. Turn the change into touched links and records. Links are found through the reverse index, for
   both the old and the new situation.
2. Repair the order. Every record has a rank, and a cause has a lower rank than its dependents. A
   new link can raise ranks or join records into a circle. A removed link can split a circle.
3. Take the waiting record with the lowest rank, evaluate it, and compare with the old decision.
4. If its affected fields changed, queue the dependents that watch one of those fields.
5. Stop when the queue is empty.

Why one visit is enough: a record is evaluated only when nothing of lower rank is waiting, and
evaluation only queues higher ranks. So all its causes are final by then. A circle is one queue
entry. Ranks are finite and each entry leaves the queue for good, so this stops.

Why nothing is missed: a decision depends on the record, its links, the targets, the identity
mappings and the affected fields upstream. Each kind of event seeds every record that reads it, and
step 4 covers the rest. The tests compare the result with a fresh rebuild and with the independent
solver after each edit.

Cost: O(n + l) evaluations and lookups, O(R log R) for R distinct ranks, plus order repair. Repair
is cheap for most edits, but a link that joins two large parts can cost O(N + L). Memory: the
indexes and saved decisions cost O(N + L) and must be kept up on every change.

## C: fixed threshold

Count the direct dependents that watch a changed field and divide by the number of records. Above the
frozen threshold use A, else B. It sees one step, so it cannot see a small start that spreads far.

## D: bounded exploration

Run B for a fixed number of queue entries. From the growth of the queue, guess how many records are
left, multiply by the measured price per record and compare with the predicted price of A. Decide
once. Going on reuses the probe. Choosing A throws it away, and its time still counts.

## E: adaptive switching

```
restart = predicted time of A for this graph, plus a margin
while records are waiting:
    left   = predicted records still to do, from queue size and recent growth
    price  = measured time per record so far
    if left * price > restart + cost of dropping the overlay:
        undo the provisional work, run A, stop
    do the next batch
```

- Time already spent is gone in both futures, so it is not in the comparison. It is in the total.
- After a switch nothing can switch back, so it cannot oscillate.
- With growth g below one the queue fades like a geometric series, so the guess is
  `waiting / (1 - g)`. Near one there is no end in sight, and the guess is at least as much work
  again as is already done, times a tuned factor.
- The worst case is all of B's work up to the switch, plus dropping it, plus all of A. There is no
  promise to be near the better of A and B. How near it got is measured.

## F: learned cost prediction

Two regressors predict the logarithm of the time of A and of B from twelve features that are known
before any work starts, such as graph size, direct fan-out and the number of changed fields. A linear
model and small boosted trees are trained with scikit-learn on training graphs. Validation graphs
choose between them. The winner is exported as plain numbers, and prediction is plain Python.
Collecting features and predicting is part of the measured time.

## G: evidence ledger

Added after the study and described in [evidence-ledger.md](evidence-ledger.md). It uses B's queue, but patches the
saved reasons, settles circles without checking rules again and repairs the order only for net arrows.

## When plain incremental work is better

A planner can only win if A is sometimes clearly faster than B. If B matches A on most workloads, the best
a planner can do is choose B and lose the time it took to decide. `docs/results.md` shows where that
happened here.

This is known technique put together with care: incremental view maintenance, topological ordering,
strongly connected components and cost-based planning.
