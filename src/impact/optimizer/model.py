"""Run exported regressors without the training library.

Training uses scikit-learn. The fitted numbers are exported as plain JSON, so prediction
needs no binary files and its cost inside a timed run stays small and visible.
"""

from __future__ import annotations

from math import exp
from typing import Sequence


def predict_log(model: dict, features: Sequence[float]) -> float:
    if model["kind"] == "linear":
        return model["intercept"] + sum(w * x for w, x in zip(model["weights"], features))
    if model["kind"] == "trees":
        return model["start"] + model["rate"] * sum(_leaf(t, features) for t in model["trees"])
    raise ValueError(f"unknown model kind: {model['kind']}")


def _leaf(tree: dict, features: Sequence[float]) -> float:
    node = 0
    left, right = tree["left"], tree["right"]
    while left[node] != -1:
        node = left[node] if features[tree["feature"][node]] <= tree["cut"][node] else right[node]
    return tree["value"][node]


def predict_costs(models: dict, features: Sequence[float]) -> tuple[float, float]:
    """Predicted nanoseconds for strategies A and B."""
    return exp(predict_log(models["A"], features)), exp(predict_log(models["B"], features))
