"""Hand-made policies that push the planners toward one choice or the other."""

from impact.optimizer.policy import Policy

FLAT = [0.0] * 12


def fixed_model(log_a: float, log_b: float) -> dict:
    return {"A": {"kind": "linear", "intercept": log_a, "weights": FLAT},
            "B": {"kind": "linear", "intercept": log_b, "weights": FLAT}}


EAGER_FULL = Policy(full_ns_per_node=0.0, full_ns_per_link=0.0, abandon_ns_per_entry=0.0,
                    threshold=-1.0, probe_budget=1, batch_size=1, model=fixed_model(1.0, 2.0),
                    trained_on="test")
EAGER_INCREMENTAL = Policy(full_ns_per_node=1e12, threshold=1e9, probe_budget=1, batch_size=1,
                           model=fixed_model(2.0, 1.0), trained_on="test")
