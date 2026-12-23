"""Simple cost predictions shared by strategies D and E."""

from __future__ import annotations

from .policy import Policy

STEADY_GROWTH = 0.95


def full_cost(policy: Policy, nodes: int, links: int) -> float:
    """Predicted nanoseconds for a full recomputation of this graph."""
    return policy.full_ns_per_node * nodes + policy.full_ns_per_link * links


def remaining_records(pending: int, done: int, growth: float, total: int,
                      patience: float) -> float:
    """Guess how many records are still to be evaluated.

    `growth` is the number of new queue entries per evaluated entry. Below one the queue
    dies out like a geometric series. Near or above one there is no end in sight, so we
    expect at least as much work again as we have already done, times `patience`.
    """
    if not pending:
        return 0.0
    fading = pending / (1.0 - min(growth, STEADY_GROWTH))
    return min(max(fading, patience * done), float(max(total - done, pending)))
