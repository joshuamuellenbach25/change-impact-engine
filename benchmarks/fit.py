"""Learn the planner numbers from training blocks and choose settings on validation blocks.

Final test blocks do not exist yet when this runs. The result is one frozen policy file.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from statistics import fmean, median

from impact.optimizer.features import NAMES
from impact.optimizer.model import predict_log
from impact.optimizer.policy import Policy


def load_rows(folder: Path, phase: str) -> list[dict]:
    rows: list[dict] = []
    for path in sorted(folder.glob(f"{phase}-*.json")):
        rows += json.loads(path.read_text())["rows"]
    return typical(rows)


def typical(rows: list[dict]) -> list[dict]:
    """One row per trial: the repeat with the middle total time. It is a real row, so its
    phases, choice and trace still belong together."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["block"], row["workload"], row["strategy"], row["variant"]].append(row)
    return [sorted(group, key=lambda row: (row["total_ns"], row["repeat"]))[len(group) // 2]
            for group in groups.values()]


def pairs(rows: list[dict]) -> dict[tuple[str, str], dict[str, dict]]:
    """Group plain A and B trials of the same workload."""
    found: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
    for row in rows:
        if not row["variant"] and row["strategy"] in "AB":
            found[row["block"], row["workload"]][row["strategy"]] = row
    return {key: both for key, both in found.items() if len(both) == 2}


# --- Section 1: simple prices for the cost formula of D and E ------------------------------
def fit_prices(train: dict) -> dict:
    """Least squares on relative error, with prices that cannot go below zero."""
    rows = [both["A"] for both in train.values()]
    sums = [0.0] * 5
    for row in rows:
        cost = row["decide_ns"]
        n, m = row["records"] / cost, row["links"] / cost
        for place, value in enumerate((n * n, n * m, m * m, n, m)):
            sums[place] += value
    nn, nm, mm, n1, m1 = sums
    det = nn * mm - nm * nm
    node = (n1 * mm - m1 * nm) / det if det else n1 / nn
    link = (m1 * nn - n1 * nm) / det if det else 0.0
    if link < 0:
        node, link = n1 / nn, 0.0
    if node < 0:
        node, link = 0.0, m1 / mm
    steady = [both["B"]["decide_ns"] / both["B"]["nodes"] for both in train.values()
              if both["B"]["nodes"] >= 50]
    return {"full_ns_per_node": node, "full_ns_per_link": link,
            "incremental_ns_per_node": median(steady)}


# --- Section 2: two regressors, trained with scikit-learn and exported as numbers -------------
def train_models(train: dict) -> dict[str, dict]:
    from sklearn.ensemble import GradientBoostingRegressor
    from sklearn.linear_model import Ridge

    inputs = [both["A"]["features"] for both in train.values()]
    result: dict[str, dict] = {"linear": {}, "trees": {}}
    for strategy in "AB":
        goal = [math.log(both[strategy]["total_ns"]) for both in train.values()]
        line = Ridge(alpha=1.0).fit(inputs, goal)
        result["linear"][strategy] = {"kind": "linear", "intercept": float(line.intercept_),
                                      "weights": [float(w) for w in line.coef_]}
        forest = GradientBoostingRegressor(n_estimators=80, max_depth=3, learning_rate=0.1,
                                           min_samples_leaf=5, random_state=0).fit(inputs, goal)
        result["trees"][strategy] = export_trees(forest, inputs)
        for kind, fitted in (("linear", line), ("trees", forest)):
            for row, wanted in zip(inputs, fitted.predict(inputs)):
                if abs(predict_log(result[kind][strategy], row) - wanted) > 1e-6:
                    raise RuntimeError(f"exported {kind} model differs from the trained one")
    return result


def export_trees(forest, inputs) -> dict:
    trees = []
    for (tree,) in forest.estimators_:
        inner = tree.tree_
        # scikit-learn compares 32-bit feature values, so cuts are kept exactly as stored.
        trees.append({"left": inner.children_left.tolist(), "right": inner.children_right.tolist(),
                      "feature": inner.feature.tolist(), "cut": inner.threshold.tolist(),
                      "value": [float(value[0][0]) for value in inner.value]})
    start = float(forest.init_.predict(inputs[:1])[0])
    return {"kind": "trees", "start": start, "rate": float(forest.learning_rate), "trees": trees}


# --- Section 3: choose on validation data --------------------------------------------------------
def regret(chosen_ns: float, both: dict) -> float:
    """Log of the time against the better of A and B. Zero is as good as the better one."""
    return math.log(chosen_ns / min(both["A"]["total_ns"], both["B"]["total_ns"]))


def model_scores(models: dict, valid: dict) -> dict:
    scores = {}
    for kind, both_models in models.items():
        errors, picks, right = [], [], []
        for both in valid.values():
            features = both["A"]["features"]
            guess = {s: predict_log(both_models[s], features) for s in "AB"}
            errors += [abs(guess[s] - math.log(both[s]["total_ns"])) for s in "AB"]
            pick = "A" if guess["A"] < guess["B"] else "B"
            picks.append(regret(both[pick]["total_ns"], both))
            right.append(both[pick]["total_ns"] <= 1.05 * min(both[s]["total_ns"] for s in "AB"))
        scores[kind] = {"mean_absolute_log_error": fmean(errors), "mean_log_regret": fmean(picks),
                        "choice_accuracy": fmean(right), "samples": len(picks)}
    return scores


def fit_first_prices(folder: Path, output: Path) -> None:
    """Prices from training data alone. Validation must tune D and E with the prices they
    will really use."""
    replace(Policy(), **fit_prices(pairs(load_rows(folder, "train"))),
            trained_on="training prices only").save(output)


def fit(folder: Path, output: Path) -> dict:
    train, valid_rows = pairs(load_rows(folder, "train")), load_rows(folder, "validation")
    valid = pairs(valid_rows)
    prices = fit_prices(train)
    models = train_models(train)
    scores = model_scores(models, valid)
    kind = min(scores, key=lambda name: (round(scores[name]["mean_log_regret"], 3), name))

    thresholds = {}
    from benchmarks.plan import GRID_C
    for cut in GRID_C:
        thresholds[str(cut)] = fmean(
            regret(both["A" if both["A"]["share"] > cut else "B"]["total_ns"], both)
            for both in valid.values())
    best_cut = min(GRID_C, key=lambda cut: (thresholds[str(cut)], -cut))

    settings: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in valid_rows:
        if row["variant"]:
            both = valid[row["block"], row["workload"]]
            settings[row["strategy"], row["variant"]].append(regret(row["total_ns"], both))
    chosen = {}
    for strategy in "DE":
        options = {name: fmean(values) for (s, name), values in settings.items() if s == strategy}
        chosen[strategy] = json.loads(min(options, key=lambda name: (options[name], name)))

    policy = replace(Policy(), **prices, threshold=best_cut, **chosen["D"], **chosen["E"],
                     model=models[kind],
                     trained_on=f"{len(train)} training and {len(valid)} validation workloads")
    policy.save(output)
    return {"train_workloads": len(train), "validation_workloads": len(valid), "prices": prices,
            "features": list(NAMES), "model_scores": scores, "chosen_model": kind,
            "threshold_scores": thresholds, "chosen_threshold": best_cut, "chosen": chosen,
            "setting_scores": {f"{s} {name}": {"mean_log_regret": fmean(v), "samples": len(v)}
                               for (s, name), v in sorted(settings.items())},
            "fixed_regret": {s: fmean(regret(b[s]["total_ns"], b) for b in valid.values())
                             for s in "AB"},
            "policy_sha256": policy.digest()}
