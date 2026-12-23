"""Compare meaning, not speed: the engine against simple baselines on the labeled cases.

Predefined conversions, fixed before scoring:
- keyword match: a record sharing a name word with an edited record is OUTDATED, else STILL VALID
- all connected: every record in the same connected part is NEEDS REVIEW, else STILL VALID
- revision-blind walk: everything downstream of an edited record is OUTDATED, else STILL VALID
The labels were written without the engine. Records with old problems count as well, so the
baselines are also charged for problems that existed before the edit.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from impact.algorithms.incremental import IncrementalOptions
from impact.engine import ImpactEngine
from impact.explain import evidence_paths
from impact.facts import RuleSwitches
from impact.history import decisions_at
from impact.optimizer.policy import Policy

FOLDER = Path(__file__).resolve().parents[1] / "tests" / "labeled"
CLASSES = ("STILL VALID", "NEEDS REVIEW", "OUTDATED")


def load_cases() -> list[dict]:
    return [case for name in ("cases_dev.json", "cases_holdout.json")
            for case in json.loads((FOLDER / name).read_text())]


# --- Simple baselines -----------------------------------------------------------------------
def edited_records(case: dict, links: dict[str, dict]) -> set[str]:
    found = set()
    for event in case["change"]["events"]:
        link = links.get(event.get("link", ""))
        found.add(event.get("record") or (link or {}).get("dependent") or event.get("ref", ""))
    return found - {""}


def words(name: str) -> set[str]:
    text = "".join(letter if letter.isalpha() else " " for letter in name.split(":")[-1])
    return {word for word in text.split() if len(word) > 2}


def baseline(case: dict, method: str) -> dict[str, int]:
    links = {event["link"]: event for step in [*case["base"], case["change"]]
             for event in step["events"] if event["kind"] == "add_link"}
    starts = edited_records(case, links)
    if method == "keyword match":
        keys = set().union(*(words(name) for name in starts)) if starts else set()
        return {name: 2 if words(name) & keys else 0 for name in case["expected"]}
    near = defaultdict(set)
    for link in links.values():
        near[link["target_ref"]].add(link["dependent"])
        if method == "all connected":
            near[link["dependent"]].add(link["target_ref"])
    reached, waiting = set(starts), list(starts)
    while waiting:
        for name in near[waiting.pop()] - reached:
            reached.add(name)
            waiting.append(name)
    if method == "revision-blind walk":
        return {name: 2 if name in reached - starts else 0 for name in case["expected"]}
    return {name: 1 if name in reached else 0 for name in case["expected"]}


# --- Engine variants -----------------------------------------------------------------------------
VARIANTS = {"engine": (RuleSwitches(), {}),
            "no revision awareness": (RuleSwitches(revision_aware=False), {}),
            "no mapping resolution": (RuleSwitches(mapping_aware=False), {}),
            "no authority checks": (RuleSwitches(authority_checks=False), {}),
            "no old edges": (RuleSwitches(), {"old_edges": False})}


def engine_answer(case: dict, variant: str) -> dict:
    switches, options = VARIANTS[variant]
    engine = ImpactEngine(case["base"], viewer=case["viewer"], switches=switches, policy=Policy())
    engine.update(case["change"], "B", IncrementalOptions(**options))
    engine.store.close()
    return engine.decisions


# --- Scores -----------------------------------------------------------------------------------------
def ratio(top: int, bottom: int) -> float | None:
    return round(top / bottom, 4) if bottom else None


def score(truths: list[int], guesses: list[int]) -> dict:
    table = [[0] * 3 for _ in range(3)]
    for truth, guess in zip(truths, guesses):
        table[truth][guess] += 1
    per_class = {}
    for number, name in enumerate(CLASSES):
        hit = table[number][number]
        said, real = sum(row[number] for row in table), sum(table[number])
        per_class[name] = {"precision": ratio(hit, said), "recall": ratio(hit, real),
                           "f1": ratio(2 * hit, said + real), "labels": real, "predicted": said}
    pairs = list(zip(truths, guesses))
    hit = sum(t > 0 and g > 0 for t, g in pairs)
    said, real = sum(g > 0 for g in guesses), sum(t > 0 for t in truths)
    return {"records": len(pairs), "correct": sum(t == g for t, g in pairs), "confusion": table,
            "per_class": per_class,
            "missed_dependencies": sum(t > 0 and g == 0 for t, g in pairs),
            "incorrect_validity": sum(t == 2 and g == 0 for t, g in pairs),
            "unnecessary_invalidations": sum(t < 2 and g == 2 for t, g in pairs),
            "unnecessary_reviews": sum(t == 0 and g == 1 for t, g in pairs),
            "action_precision": ratio(hit, said), "action_recall": ratio(hit, real),
            "action_f1": ratio(2 * hit, said + real),
            "definite_coverage": ratio(sum(g != 1 for g in guesses), len(guesses))}


def evaluate_semantics() -> dict:
    cases = load_cases()
    current = [case for case in cases if case["view"] is None]
    past = [case for case in cases if case["view"] is not None]
    results: dict = {"cases": len(cases), "current_view_cases": len(current), "methods": {}}
    for method in ("keyword match", "all connected", "revision-blind walk", *VARIANTS):
        truths, guesses, exact = [], [], 0
        for case in current:
            if method in VARIANTS:
                answer = engine_answer(case, method)
                guess = {n: answer[n].status if n in answer else 0 for n in case["expected"]}
            else:
                guess = baseline(case, method)
            wanted = {name: item["status"] for name, item in case["expected"].items()}
            exact += guess == wanted
            truths += wanted.values()
            guesses += [guess[name] for name in wanted]
        results["methods"][method] = {"exact_cases": exact, **score(truths, guesses)}

    # --- Reasons, paths and history, for the engine only -----------------------------------------
    good_reasons = labels = good_paths = paths = good_past = 0
    identity = [0, 0]
    for case in cases:
        steps = [*case["base"], case["change"]]
        answer = decisions_at(steps, case["viewer"], **(case["view"] or {}))
        fits = True
        for name, item in case["expected"].items():
            wanted = {tuple(reason) for reason in item["reasons"]}
            found = {(r.rule, r.link, r.field, r.upstream) for r in answer[name].reasons}
            labels += 1
            good_reasons += wanted == found
            fits = fits and wanted == found and answer[name].status == item["status"]
        if case["view"] is not None:
            good_past += fits
        if case["category"] == "identity":
            identity = [identity[0] + fits, identity[1] + 1]
        if len(case["evidence_path"]) > 1:
            paths += 1
            shown = evidence_paths(answer, case["evidence_path"][-1], limit=200)
            good_paths += any([s.record for s in path][-len(case["evidence_path"]):]
                              == case["evidence_path"] for path in shown)
    results["explanations"] = {"records_with_exact_reasons": good_reasons, "records": labels,
                               "labeled_paths_shown": good_paths, "labeled_paths": paths}
    results["history"] = {"exact_cases": good_past, "cases": len(past)}
    results["identity"] = {"exact_cases": identity[0], "cases": identity[1]}
    return results
