"""Check a finished evidence bundle. Any problem gives a nonzero exit code.

The list of required trials comes from the plan generator, never from the results.
Setup times, export times, memory figures and load are reported as recorded. Nothing here can
confirm them beyond their place in a signed, consistent bundle.
  python benchmarks/verify_bundle.py RUN_FOLDER --profile t40-full --host-proof FILE
"""

from __future__ import annotations

import argparse
import hmac
import json
import math
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks import fit as fitting  # noqa: E402
from benchmarks.analyze import analyze, load_blocks  # noqa: E402
from benchmarks.machine import code_sha, file_sha  # noqa: E402
from benchmarks.plan import (LOSES_MEANING, SPLIT_SEEDS, expected_rows,  # noqa: E402
                             make_plan, split_overlap)
from benchmarks.runner import pilot_report, sign  # noqa: E402
from benchmarks.worker import ORACLE_LIMIT, TRACE_ROWS  # noqa: E402
from impact.optimizer.model import predict_log  # noqa: E402
from impact.optimizer.policy import Policy, load_policy  # noqa: E402

# What the trace of each strategy must look like when it really ran.
FIRST_STEP = {"A": "full", "B": "incremental", "C": "threshold", "D": "probe", "E": "adaptive",
              "F": "predict"}
# These ablations lose meaning on purpose. Only they may give wrong answers.
WEAKENED = tuple(name for name in LOSES_MEANING if name != "B correct rules")


def check_files(run: Path) -> list[str]:
    problems, listed = [], set()
    for line in (run / "MANIFEST.sha256").read_text().splitlines():
        digest, name = line.split("  ", 1)
        listed.add(name)
        if not (run / name).is_file():
            problems.append(f"file missing: {name}")
        elif file_sha(run / name) != digest:
            problems.append(f"file changed: {name}")
    extra = {path.relative_to(run).as_posix() for path in run.rglob("*") if path.is_file()}
    extra -= listed | {"MANIFEST.sha256", "MANIFEST.sig", "console.log"}
    return problems + [f"file not in the manifest: {name}" for name in sorted(extra)]


def check_host(run: Path, info: dict, plan: dict, proof: dict | None) -> list[str]:
    """The run must carry a signature made with the key that stays on the benchmark host."""
    if proof is None:
        return ["no host proof given, so the machine cannot be confirmed"]
    problems = []
    if info["cpu_model"] != proof["cpu_model"]:
        problems.append("wrong host: the processor is not the approved one")
    text = f"{info['run_id']}|{plan['sha256']}|{info['code_sha256']}|{info['cpu_model']}"
    if not hmac.compare_digest(info.get("host_proof", ""), sign(proof, text)):
        problems.append("wrong host: the start signature does not match")
    signature = run / "MANIFEST.sig"
    manifest = (run / "MANIFEST.sha256").read_text()
    if not signature.exists() or signature.read_text().strip() != sign(proof, manifest):
        problems.append("wrong host: the manifest signature does not match")
    return problems


def check_attempts(run: Path, plan: dict) -> list[str]:
    """Each block has one successful attempt, and nothing outside the plan was tried."""
    log = [json.loads(line) for line in (run / "attempts.jsonl").read_text().splitlines()]
    good = Counter(row["block"] for row in log if not row["problem"] and row["block"] != "resume")
    planned = {block["id"] for block in plan["blocks"]}
    # A run stopped between saving a block and logging it leaves no line for that block.
    resumed = any(row["block"] == "resume" for row in log)
    problems = [f"{name}: {count} successful attempts" for name, count in good.items()
                if count != 1]
    problems += [f"{name}: attempt for a block outside the plan"
                 for name in sorted({row["block"] for row in log} - planned - {"resume"})]
    if not resumed:
        problems += [f"{name}: no successful attempt" for name in sorted(planned - good.keys())]
    return problems


def expected_oracle_checks(block: dict) -> int:
    """How often the independent solver must have been asked in this block."""
    if block["phase"] in ("ablation", "memory"):
        return 0
    if block["size"] > ORACLE_LIMIT:
        return 1
    return len(block["fractions"]) + bool(block["stream"])


def all_finite(value) -> bool:
    """No NaN and no infinity anywhere inside."""
    if isinstance(value, dict):
        return all(map(all_finite, value.values()))
    if isinstance(value, list):
        return all(map(all_finite, value))
    return not isinstance(value, float) or math.isfinite(value)


def check_choice(row: dict) -> str:
    """The recorded choice must follow from the recorded numbers."""
    seen, strategy = row["predictions"], row["strategy"]
    names = {"C": ("share", "threshold"), "D": ("remaining_ns", "restart_ns"),
             "F": ("B_ns", "A_ns")}.get(strategy)
    if names and (row["choice"] == "A") != (seen[names[0]] > seen[names[1]]):
        return "the choice does not follow from the recorded prediction"
    if strategy == "E" and (row["choice"] == "A") != ("switch" in row["path"]):
        return "the choice does not fit the path"
    return ""


def check_batches(row: dict) -> str:
    """Saved batches of strategy E: the right number, in order, ending as the path says."""
    wanted = row["strategy"] == "E" and row["phase"] == "final" and (
        "switch" in row["path"] or row["seed"] == SPLIT_SEEDS["test"])
    if wanted != ("trace_batches" in row):
        return "batch trace missing or not expected"
    if not wanted:
        return ""
    saved, count = row["trace_batches"], row["batches"]
    places = [n for n in range(count) if n % max(1, count // TRACE_ROWS) == 0 or n == count - 1]
    if len(saved) != len(places):
        return "wrong number of saved batches"
    for one, two in zip(saved, saved[1:]):
        if one["batch"] >= two["batch"] or one["done"] > two["done"] \
                or one["spent_ns"] > two["spent_ns"] or one["decision"] != "continue":
            return "saved batches are out of order"
    ending = "switch" if "switch" in row["path"] else "continue"
    if saved and saved[-1]["decision"] != ending:
        return "the last batch does not fit the path"
    return ""


def check_trace(row: dict) -> str:
    """Return a problem when the trace does not fit the strategy's own algorithm."""
    path, strategy = row["path"], row["strategy"]
    if not path or path[0] != FIRST_STEP[strategy]:
        return "strategy did not execute its own algorithm"
    if row["fallback"]:
        return "correctness fallback instead of the strategy"
    if strategy == "A" and path != ["full"] or strategy == "B" and path != ["incremental"]:
        return "fixed strategy took another path"
    if strategy in "CDEF":
        wanted = "full" if row["choice"] == "A" else "incremental"
        if path[-1] != wanted:
            return "path does not match the recorded choice"
    if path.count("switch") > 1:
        return "switched more than once"
    if strategy == "F" and not row["predictions"].get("features"):
        return "no recorded prediction"
    return check_choice(row) or check_batches(row)


def check_row(row: dict, block: dict) -> str:
    """Does one trial fit its planned block, its own numbers and the clock?"""
    planned = block["block"]
    if not all_finite(row):
        return "a number is not finite"
    for name in ("size", "topology", "template", "seed", "phase"):
        if row[name] != planned[name]:
            return f"{name} differs from the planned block"
    share = row["workload"].removeprefix("fraction-")
    if share != row["workload"] and row["target"] != float(share):
        return "target does not match the workload"
    if row["phase"] == "memory":
        return "" if row["peak_bytes"] > 0 else "impossible memory use"
    if row["records"] != planned["size"]:
        return "wrong number of records"
    if row["total_ns"] <= 0 or min(row["apply_facts_ns"], row["decide_ns"], row["commit_ns"]) < 0:
        return "impossible time"
    if row["total_ns"] != row["apply_facts_ns"] + row["decide_ns"] + row["commit_ns"]:
        return "phase times do not add up to the total"
    if not 0 <= row["planner_ns"] <= row["decide_ns"]:
        return "planner time does not fit into the decision time"
    if row["strategy"] == "A" and row["nodes"] == 0 or not (
            0 <= row["changed"] <= row["nodes"] and 0 <= row["discarded"] <= row["nodes"]):
        return "impossible amount of work"
    if not block["began"] - 0.01 <= row["utc"] <= block["ended"]:
        return "time outside its block, so the result is stale"
    if abs(row["realized"] - row["changed"] / row["records"]) > 1e-12:
        return "realized share does not follow from the changed records"
    if share != row["workload"] and \
            abs(row["realized"] - float(share)) > 0.05 * float(share) + 2 / row["records"]:
        return "realized share is far from the planned share"
    weakened = row["phase"] == "ablation" and row["variant"] in WEAKENED
    if row["correct"] is not True and not (weakened and row["correct"] is False):
        return "wrong answer"
    if row["variant"] in LOSES_MEANING and row["correct"] != (row["wrong_records"] == 0):
        return "the count of wrong records does not fit the answer"
    return check_trace(row)


def check_rows(block: dict, wanted: list[tuple]) -> list[str]:
    """Exactly the planned trials, each of them consistent."""
    name = block["block"]["id"]
    if any(row["block"] != name for row in block["rows"]):
        return [f"{name}: trials of another block"]
    seen = Counter((row["workload"], row["strategy"], row["variant"], row["repeat"])
                   for row in block["rows"])
    missing, extra = set(wanted) - seen.keys(), seen.keys() - set(wanted)
    repeated = [key for key, count in seen.items() if count > 1]
    problems = [f"{name}: {len(items)} {text}, first: {min(items)}"
                for items, text in ((missing, "required trials missing"),
                                    (extra, "trials not in the plan"),
                                    (repeated, "trials recorded twice")) if items]
    if problems:
        return problems
    answers: dict[str, set] = defaultdict(set)
    for row in block["rows"]:
        problem = check_row(row, block)
        if problem:
            problems.append(f"{name} {row['workload']} {row['strategy']}: {problem}")
        if row["phase"] != "memory" and row["correct"]:
            answers[row["workload"]].add(row["delta"])
    return problems + [f"{name} {key}: strategies disagree" for key, found in answers.items()
                       if len(found) > 1]


def check_blocks(plan: dict, blocks: list[dict], info: dict, fit: dict, done: dict,
                 policies: dict[str, str]) -> list[str]:
    problems = []
    planned = {block["id"]: block for block in plan["blocks"]}
    names = Counter(block["block"]["id"] for block in blocks)
    for name in sorted(planned.keys() - names.keys()):
        problems.append(f"{name}: required trials missing, no such block")
    problems += [f"{name}: block not in the plan" for name in sorted(names.keys() - planned.keys())]
    problems += [f"{name}: block saved twice" for name, count in names.items() if count > 1]
    for block in blocks:
        name, phase = block["block"]["id"], block["block"]["phase"]
        if planned.get(name) != block["block"]:
            problems.append(f"{name}: block settings differ from the plan")
            continue
        if not info["started_epoch"] <= block["began"] <= block["ended"] <= done["epoch"]:
            problems.append(f"{name}: time outside this run, so the result is stale")
        if any(info[key] != value for key, value in block["machine"].items()):
            problems.append(f"{name}: ran on another machine, setup or version of the code")
        if block["policy"] != policies[phase]:
            problems.append(f"{name}: used another policy")
        tuning = phase in ("pilot", "train", "validation")
        if tuning and block["ended"] > fit["frozen_epoch"]:
            problems.append(f"{name}: tuning data recorded after the policy was frozen")
        if not tuning and block["began"] < fit["frozen_epoch"]:
            problems.append(f"{name}: final data recorded before the policy was frozen")
        if block["oracle_checks"] != expected_oracle_checks(planned[name]):
            problems.append(f"{name}: wrong number of oracle checks")
        problems += check_rows(block, expected_rows(planned[name]))
    return problems


# --- Does the policy follow from the tuning data? --------------------------------------------------
def alike(one, two) -> bool:
    """Equal, except for the last digits of numbers computed on another machine."""
    if isinstance(one, dict) and isinstance(two, dict):
        return one.keys() == two.keys() and all(alike(one[key], two[key]) for key in one)
    if isinstance(one, list) and isinstance(two, list):
        return len(one) == len(two) and all(map(alike, one, two))
    if isinstance(one, float) and isinstance(two, (int, float)):
        return math.isclose(one, two, rel_tol=1e-6, abs_tol=1e-9)
    return one == two


def check_policy(run: Path, fit: dict) -> list[str]:
    """Fit again from the saved training and validation blocks and compare."""
    problems = []
    with tempfile.TemporaryDirectory() as folder:
        prices, policy = Path(folder) / "prices.json", Path(folder) / "policy.json"
        fitting.fit_first_prices(run / "blocks", prices)
        report = json.loads(json.dumps(fitting.fit(run / "blocks", policy)))
        old, new = load_policy(run / "policy.json"), load_policy(policy)
        first, again = load_policy(run / "training-prices.json"), load_policy(prices)
    if not alike(vars(first), vars(again)):
        problems.append("the training prices do not follow from the training data")
    skip = {"frozen", "frozen_epoch", "policy_sha256"}
    if not alike({k: v for k, v in fit.items() if k not in skip},
                 {k: v for k, v in report.items() if k not in skip}):
        problems.append("the fit report does not follow from the tuning data")
    if not alike({**vars(old), "model": None}, {**vars(new), "model": None}):
        problems.append("the policy does not follow from the tuning data")
    # Two equal tree models may list their cuts differently, so their answers are compared.
    inputs = [both["A"]["features"] for both in
              fitting.pairs(fitting.load_rows(run / "blocks", "train")).values()]
    if any(not math.isclose(predict_log(old.model[s], row), predict_log(new.model[s], row),
                            rel_tol=1e-6) for s in "AB" for row in inputs):
        problems.append("the learned model does not follow from the training data")
    return problems


def check_report(run: Path) -> list[str]:
    """Every report file must come out again, byte for byte, from the raw results."""
    with tempfile.TemporaryDirectory() as folder:
        analyze(run, Path(folder))
        fresh = {path.name: path.read_bytes() for path in Path(folder).iterdir()}
    saved = {path.name: path.read_bytes() for path in (run / "report").iterdir()}
    return [f"the report does not follow from the raw results: {name}"
            for name in sorted(fresh.keys() | saved.keys()) if fresh.get(name) != saved.get(name)]


def verify(run: Path, profile: str, proof: dict | None, need_host: bool,
           check_code: bool = True) -> list[str]:
    needed = ("plan.json", "environment.json", "policy.json", "fit.json", "finished.json",
              "pilot.json", "training-prices.json",
              "attempts.jsonl", "MANIFEST.sha256", "report/summary.json",
              "report/trials.csv", "report/report.md", "report/crossover.svg")
    absent = [name for name in needed if not (run / name).exists()]
    if absent:
        return [f"required file missing: {name}" for name in absent]
    problems = check_files(run)
    plan, info, fit, done = (json.loads((run / f"{name}.json").read_text())
                             for name in ("plan", "environment", "fit", "finished"))
    fresh = make_plan(profile)
    if plan != json.loads(json.dumps(fresh)):
        problems.append("the saved plan is not the required plan")
    problems += [f"data split leak: {item}" for item in split_overlap(fresh)]
    if info["plan_sha256"] != fresh["sha256"] or info["profile"] != profile:
        problems.append("the run used another plan or profile")
    if check_code and info["code_sha256"] != code_sha():
        problems.append("the run used other code than this copy")
    final_policy = load_policy(run / "policy.json").digest()
    if fit["policy_sha256"] != final_policy:
        problems.append("the policy changed after it was frozen")
    if need_host:
        problems += check_host(run, info, fresh, proof)
    policies = {"pilot": Policy().digest(), "train": Policy().digest(),
                "validation": load_policy(run / "training-prices.json").digest(),
                **dict.fromkeys(("final", "ablation", "memory"), final_policy)}
    blocks = load_blocks(run)
    found = check_attempts(run, fresh) + check_blocks(fresh, blocks, info, fit, done, policies)
    problems += found
    if not any("missing" in item or "not in the plan" in item for item in found):
        if json.loads((run / "pilot.json").read_text()) != pilot_report(run, fresh):
            problems.append("the pilot report does not follow from its block")
        problems += check_policy(run, fit) + check_report(run)
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--profile", choices=("smoke", "t40-full"), default="t40-full")
    parser.add_argument("--host-proof", type=Path)
    options = parser.parse_args()
    proof = json.loads(options.host_proof.read_text()) if options.host_proof else None
    problems = verify(options.run.resolve(), options.profile, proof,
                      options.profile == "t40-full")
    for problem in problems[:50]:
        print("FINDING", problem)
    print(f"{'FINDINGS' if problems else 'CLEAN'}: {len(problems)} problems in {options.run.name}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
