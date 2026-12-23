"""The expected benchmark matrix. It is written before any timing and never edited after."""

from __future__ import annotations

import hashlib
import json
import random

from .generator import FRACTIONS, MIXED_KINDS, TOPOLOGIES, feasible

STRATEGY_IDS = ("A", "B", "C", "D", "E", "F")
HELD_OUT_TOPOLOGIES = ("dense", "cyclic")        # never seen in training or validation
SEEN = tuple(name for name in TOPOLOGIES if name not in HELD_OUT_TOPOLOGIES)
SPLIT_TEMPLATES = {"train": ("t0", "t1", "t2"), "validation": ("t3",), "test": ("t4", "t5")}
SPLIT_SEEDS = {"train": 1000, "validation": 2000, "test": 3000, "ablation": 4000}

PHASES = ("pilot", "train", "validation", "final", "ablation", "memory")

PROFILES = {
    "t40-full": {"sizes": [1000, 10000, 100000], "test_seeds": 5,
                 "train_seeds": {1000: 3, 10000: 3, 100000: 1},
                 "validation_seeds": {1000: 2, 10000: 2, 100000: 1}, "stream": 12,
                 "repeats": {1000: 3, 10000: 3, 100000: 3},
                 "topologies": list(TOPOLOGIES), "ablation_size": 10000, "ablation_seeds": 3,
                 "memory_size": 10000, "block_timeout_s": 5400},
    "smoke": {"sizes": [300, 1000], "test_seeds": 1, "train_seeds": {300: 1, 1000: 1},
              "validation_seeds": {300: 1, 1000: 1}, "stream": 12,
              "repeats": {300: 1, 1000: 3},
              "topologies": ["sparse", "hub", "cyclic"], "ablation_size": 300,
              "ablation_seeds": 1, "memory_size": 300, "block_timeout_s": 600},
}

# Candidate settings for the validation phase. Nothing else may be tuned.
GRID_C = [0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.1]
GRID_D = [{"probe_budget": b, "probe_margin": m} for b in (64, 256, 1024) for m in (0.0, 0.3)]
GRID_E = [{"batch_size": b, "switch_margin": m, "patience": p}
          for b in (64, 256) for m in (0.1, 0.4) for p in (0.5, 1.5)]

# Ablations: name -> (strategy, options of B, options of the planner, frozen collector).
KEEPS_ANSWERS = {
    "A full features": ("A", {}, {}, False), "A frozen heap": ("A", {}, {}, True),
    "B full features": ("B", {}, {}, False), "B frozen heap": ("B", {}, {}, True),
    "B no reverse index": ("B", {"reverse_index": False}, {}, False),
    "B no cached reuse": ("B", {"reuse_cache": False}, {}, False),
    "B no field filter": ("B", {"field_filter": False}, {}, False),
    "D full features": ("D", {}, {}, False), "D no probe reuse": ("D", {}, {"reuse_probe": False},
                                                                  False),
    "E full features": ("E", {}, {}, False), "E no switching": ("E", {}, {"may_switch": False},
                                                                False)}
SLOW = ("B no reverse index", "B no cached reuse", "B no field filter")
LOSES_MEANING = ("B correct rules", "B no revision awareness", "B no mapping resolution",
                 "B no authority checks", "B no old edges")
ABLATION_FRACTIONS = (0.001, 0.01, 0.1, 1.0)
ABLATION_EDITS = ("finish-popular", "note-popular", "local-0", "local-1", "local-2", "local-3")
MEMORY_FRACTIONS = (0.01, 1.0)


def ablation_variants(workload: str) -> list[str]:
    """The slow variants are skipped where everything changes; small edits need only them."""
    if workload == "fraction-1.0":
        return [name for name in KEEPS_ANSWERS if name not in SLOW]
    if workload.startswith("fraction"):
        return list(KEEPS_ANSWERS)
    return ["B full features", *SLOW]


def _block(phase: str, split: str, size: int, topology: str, template: str, seed: int,
           stream: int, strategies: list[str], repeats: int = 1) -> dict:
    return {"id": f"{phase}-{size}-{topology}-{template}-{seed}", "phase": phase, "split": split,
            "size": size, "topology": topology, "template": template, "seed": seed,
            "fractions": [f for f in FRACTIONS if feasible(size, f)],
            "stream": stream, "strategies": strategies, "repeats": repeats}


def _learning_blocks(settings: dict, size: int, shape: str) -> list[dict]:
    """Training and validation graphs, only for topologies that are not held out."""
    train = [_block("train", "train", size, shape, template, SPLIT_SEEDS["train"] + number,
                    settings["stream"], ["A", "B"], settings["repeats"][size])
             for template in SPLIT_TEMPLATES["train"]
             for number in range(settings["train_seeds"][size])]
    return train + [_block("validation", "validation", size, shape, "t3",
                           SPLIT_SEEDS["validation"] + number, 0, ["A", "B"],
                           settings["repeats"][size])
                    for number in range(settings["validation_seeds"][size])]


def make_plan(profile: str) -> dict:
    """List every block and count every required trial."""
    settings = PROFILES[profile]
    test_templates = SPLIT_TEMPLATES["test"]
    largest = max(settings["sizes"])
    blocks = [_block("pilot", "train", largest, "hub", "t0", SPLIT_SEEDS["train"],
                     settings["stream"], ["A", "B"])]
    for shape in settings["topologies"]:
        for size in settings["sizes"]:
            if shape in SEEN:
                blocks += _learning_blocks(settings, size, shape)
            blocks += [_block("final", "test", size, shape, test_templates[number % 2],
                              SPLIT_SEEDS["test"] + number, settings["stream"],
                              list(STRATEGY_IDS), settings["repeats"][size])
                       for number in range(settings["test_seeds"])]
        blocks += [_block("ablation", "test", settings["ablation_size"], shape,
                          test_templates[number % 2], SPLIT_SEEDS["ablation"] + number, 0, [], 3)
                   for number in range(settings["ablation_seeds"])]
        blocks.append(_block("memory", "test", settings["memory_size"], shape, "t4",
                             SPLIT_SEEDS["ablation"] + 100, 0, list(STRATEGY_IDS)))
    # Phases stay in order. Blocks inside a phase are shuffled against machine drift.
    order = {name: place for place, name in enumerate(PHASES)}
    random.Random(20260101).shuffle(blocks)
    blocks.sort(key=lambda block: order[block["phase"]])
    final = [block for block in blocks if block["phase"] == "final"]
    plan = {
        "profile": profile, "settings": json.loads(json.dumps(settings)),
        "strategies": list(STRATEGY_IDS), "held_out_topologies": list(HELD_OUT_TOPOLOGIES),
        "grids": {"C": GRID_C, "D": GRID_D, "E": GRID_E}, "mixed_kinds": list(MIXED_KINDS),
        "infeasible": [[size, f] for size in settings["sizes"] for f in FRACTIONS
                       if not feasible(size, f)],
        "blocks": blocks,
        "final_fraction_trials": sum(len(b["fractions"]) * len(STRATEGY_IDS) * b["repeats"]
                                     for b in final),
        "final_stream_trials": sum(b["stream"] * len(STRATEGY_IDS) * b["repeats"] for b in final),
        "repeat_rule": "each strategy is timed `repeats` times per workload, interleaved in random "
                       "order; the repeat with the middle total time represents it",
        "warm_up": "one untimed pass per strategy and block", "tie_band": 0.05,
        "exclusions": "none; a timeout or error is kept and counted as a failure"}
    plan["sha256"] = plan_digest(plan)
    return plan


def plan_digest(plan: dict) -> str:
    body = {key: value for key, value in plan.items() if key != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def expected_rows(block: dict) -> list[tuple[str, str, str, int]]:
    """Every (workload, strategy, variant, repeat) a block must hold exactly once."""
    phase, repeats = block["phase"], range(block["repeats"])
    if phase == "memory":
        return [(f"fraction-{f}", s, "", 0) for f in MEMORY_FRACTIONS for s in block["strategies"]]
    if phase == "ablation":
        workloads = [f"fraction-{f}" for f in block["fractions"] if f in ABLATION_FRACTIONS]
        rows = [(name, KEEPS_ANSWERS[variant][0], variant, r)
                for name in [*workloads, *ABLATION_EDITS]
                for variant in ablation_variants(name) for r in repeats]
        return rows + [(f"stream-{number:02d}", "B", variant, 0) for number in range(12)
                       for variant in LOSES_MEANING]
    names = [f"fraction-{f}" for f in block["fractions"]]
    rows = [(name, s, "", r) for name in [*names, *(f"stream-{number:02d}" for number in
                                                    range(block["stream"]))]
            for s in block["strategies"] for r in repeats]
    if phase == "validation":
        rows += [(name, s, setting_name(setting), r) for name in names
                 for s, grid in (("D", GRID_D), ("E", GRID_E)) for setting in grid
                 for r in repeats]
    return rows


def setting_name(setting: dict) -> str:
    return json.dumps(setting, sort_keys=True)


def split_overlap(plan: dict) -> list[str]:
    """Templates, seeds or held-out topologies used by more than one split. Must be empty."""
    owners: dict[tuple, set[str]] = {}
    for block in plan["blocks"]:
        owners.setdefault(("template", block["template"]), set()).add(block["split"])
        owners.setdefault(("seed", block["seed"]), set()).add(block["split"])
        if block["topology"] in plan["held_out_topologies"]:
            owners.setdefault(("topology", block["topology"]), {"test"}).add(block["split"])
    return [f"{kind} {name} in {sorted(splits)}" for (kind, name), splits in owners.items()
            if len(splits) > 1]
